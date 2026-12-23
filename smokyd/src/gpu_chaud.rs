//! Éco → Standard sans redémarrer, sur demande explicite seulement (`smokyctl gpu standard --maintenant`).
//!
//! Le chemin normal reste celui du redémarrage (`asus::apply_gpu_at_boot`), inchangé. Étude, sources et protocole
//! d'essai : docs/gpu-sans-redemarrer.md. En résumé :
//! - AJOUTER une carte (ici) : aucune application ne la tient encore ; même suite d'écritures qu'au démarrage.
//! - RETIRER une carte (Standard → Éco) : jamais ici. Le pilote NVIDIA attend sans fin dans `nv_pci_remove` tant qu'un
//!   processus la tient ouverte ; rien ne peut l'arrêter, pas même un redémarrage normal.
//! - XG Mobile : jamais ici. Décharger les pilotes a gelé d'autres Flow, écrire `egpu_enable` les a redémarrés net, et
//!   la seule méthode qui marche ailleurs écrit dans la configuration PCI, ce que Secure Boot interdit.
//!
//! Exécuté par smoky-gpu-chaud.service, jamais dans smokyd : une écriture bloquée dans le noyau ne se tue pas et
//! figerait ventilateurs, PL1 et modes. Une seule tentative par démarrage. Pas de retour à Éco après un échec : ce
//! serait un retrait de carte ; un redémarrage repart d'un état connu.

use crate::asus::{self, GpuMode};
use crate::Sys;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

/// Unité qui fait la bascule (jamais activée au démarrage).
pub const UNITE: &str = "smoky-gpu-chaud.service";
/// Suivi lu par smokyctl, dans /run/smoky.
pub const SUIVI: &str = "gpu-chaud.log";
/// Même journal, forcé sur le disque à chaque étape : après un gel, sa dernière ligne dit où ça s'est arrêté.
pub const JOURNAL: &str = "/var/lib/smoky/gpu-chaud.log";
/// Repère dans /run (effacé au redémarrage) : une bascule a été tentée, pas d'autre avant le prochain démarrage.
pub const TENTATIVE: &str = "gpu-chaud.tentative";
/// Dernière ligne du suivi.
pub const FIN_OK: &str = "FIN ok : ";
pub const FIN_ECHEC: &str = "FIN échec : ";

/// Batterie minimale sans chargeur. Marge de prudence (redémarrer après un échec), pas une mesure.
pub const BATTERIE_MIN: u8 = 30;
/// Temps maximal d'une écriture (le même que smoky-boot.service pour tout le changement de carte).
pub const DELAI_ECRITURE: Duration = Duration::from_secs(40);
/// Pause entre l'allumage et la détection. Le démarrage attend 0,3 s et marche sur le Z13 ; ici, plus long par
/// prudence : sur un Flow X16, le pilote chargé pendant les notifications ACPI d'une bascule s'est bloqué.
const PAUSE_ALLUMAGE: Duration = Duration::from_secs(2);
const PAS: Duration = Duration::from_millis(250);
const ATTENTE_FIRMWARE: Duration = Duration::from_secs(5);
const ATTENTE_CARTE: Duration = Duration::from_secs(20);

const NVIDIA: &str = "0x10de";
const BUS: &str = "sys/bus/pci/devices";

fn lire(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

fn dossiers(p: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = fs::read_dir(p).map(|d| d.flatten().map(|e| e.path()).collect()).unwrap_or_default();
    v.sort();
    v
}

fn nom(p: &Path) -> String {
    p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
}

/// Fonctions PCI NVIDIA présentes (carte et son HDMI).
fn fonctions_nvidia(root: &Path) -> Vec<PathBuf> {
    dossiers(&root.join(BUS)).into_iter().filter(|d| lire(&d.join("vendor")).as_deref() == Some(NVIDIA)).collect()
}

/// Cartes d'affichage (« card1 ») d'une fonction PCI.
fn cartes_drm(fonction: &Path) -> Vec<String> {
    dossiers(&fonction.join("drm")).iter().map(|p| nom(p)).filter(|n| n.starts_with("card")).collect()
}

/// Écrans externes allumés ou branchés (tout connecteur « connected » autre que la dalle eDP).
pub fn ecrans_externes(root: &Path) -> Vec<String> {
    dossiers(&root.join("sys/class/drm"))
        .iter()
        .filter(|c| lire(&c.join("status")).as_deref() == Some("connected"))
        .map(|c| nom(c))
        .filter(|n| !n.contains("-eDP-"))
        .collect()
}

/// Processus qui ont ouvert /dev/nvidia* ou une carte d'affichage NVIDIA : « kwin_wayland (1234) ». Lire /proc ne
/// réveille pas la carte. Sans être root, la liste est incomplète (KWin a des droits spéciaux et reste caché).
pub fn tenants(root: &Path) -> Vec<String> {
    let mut noeuds: Vec<String> = Vec::new();
    for f in fonctions_nvidia(root) {
        noeuds.extend(dossiers(&f.join("drm")).iter().map(|p| format!("/dev/dri/{}", nom(p))));
    }
    dossiers(&root.join("proc"))
        .iter()
        .filter(|p| nom(p).bytes().all(|b| b.is_ascii_digit()))
        .filter(|p| {
            dossiers(&p.join("fd")).iter().filter_map(|fd| fs::read_link(fd).ok()).any(|c| {
                let c = c.to_string_lossy();
                c.starts_with("/dev/nvidia") || noeuds.iter().any(|n| *n == c)
            })
        })
        .map(|p| format!("{} ({})", lire(&p.join("comm")).unwrap_or_default(), nom(p)))
        .collect()
}

/// Pourquoi ce mode ne se change pas à chaud ; None pour Standard, seul mode possible.
pub fn refus_du_mode(cible: GpuMode) -> Option<&'static str> {
    match cible {
        GpuMode::Standard => None,
        GpuMode::Eco => Some(
            "couper la RTX 3050 Ti à chaud peut bloquer le PC pour de bon (le pilote NVIDIA attend sans fin si une \
             application la tient) ; en Standard elle s'endort toute seule",
        ),
        GpuMode::Ultimate => Some("le passage en Ultimate est fait par le micrologiciel, au redémarrage seulement"),
        GpuMode::Xg => Some(
            "aucune méthode sûre pour le XG Mobile sans redémarrer avec Secure Boot (gel ou redémarrage brutal \
             constatés sur d'autres ROG Flow)",
        ),
    }
}

/// Tout ce qui interdit Éco → Standard maintenant (liste vide : possible). Lecture seule. Un état illisible interdit.
pub fn refus(root: &Path, run: &Path) -> Vec<String> {
    let mut r: Vec<String> = Vec::new();
    if run.join(TENTATIVE).exists() {
        r.push("une bascule a déjà été tentée depuis le démarrage : redémarre d'abord".into());
    }

    // État du micrologiciel : exactement « Éco », rien en attente.
    match asus::read_flag(root, "dgpu_disable") {
        Some(true) => {}
        Some(false) => r.push("la RTX 3050 Ti est déjà active (pas en mode Éco)".into()),
        None => r.push("état de la RTX 3050 Ti illisible".into()),
    }
    if asus::attr_path(root, "gpu_mux_mode").is_some() && asus::read_attr(root, "gpu_mux_mode").as_deref() != Some("1") {
        r.push("l'écran n'est pas sur la puce Intel (Ultimate, ou état illisible)".into());
    }
    if run.join(asus::MUX_EN_ATTENTE).exists() {
        r.push("un passage en Ultimate attend le prochain redémarrage".into());
    }
    for (attribut, oui, illisible) in [
        ("egpu_enable", "le XG Mobile est la carte active", "état du XG Mobile illisible"),
        ("egpu_connected", "le XG Mobile est branché : débranche-le", "câble du XG Mobile illisible"),
    ] {
        if asus::attr_path(root, attribut).is_some() {
            match asus::read_flag(root, attribut) {
                Some(false) => {}
                Some(true) => r.push(oui.into()),
                None => r.push(illisible.into()),
            }
        }
    }
    if !root.join("sys/bus/pci/rescan").exists() {
        r.push("ce noyau ne permet pas de redétecter les cartes".into());
    }
    if !fonctions_nvidia(root).is_empty() {
        r.push("une carte NVIDIA est déjà sur le bus alors que le mode est Éco".into());
    }
    let t = tenants(root);
    if !t.is_empty() {
        r.push(format!("le pilote NVIDIA est ouvert par {}", t.join(", ")));
    }

    // Ce que l'utilisateur est en train de faire.
    let ecrans = ecrans_externes(root);
    if !ecrans.is_empty() {
        r.push(format!("écran externe branché ({}) : débranche-le", ecrans.join(", ")));
    }
    if lire(&run.join("state.env")).is_some_and(|t| t.lines().any(|l| l == "GAME=1")) {
        r.push("un jeu est ouvert : ferme-le".into());
    }
    if lire(&run.join("update.json")).is_some_and(|t| t.replace(' ', "").contains("\"state\":\"checking\"")) {
        r.push("une mise à jour est en préparation : attends qu'elle soit finie".into());
    }
    let s = Sys::new(root).snapshot();
    if !s.on_ac {
        match s.battery {
            Some(b) if b.percent >= BATTERIE_MIN => {}
            Some(b) => r.push(format!("batterie à {} % : branche le chargeur ({} % au moins sinon)", b.percent, BATTERIE_MIN)),
            None => r.push("alimentation illisible : branche le chargeur".into()),
        }
    }
    r
}

/// Actions sur la machine, remplacées dans les tests pour simuler un échec à chaque étape.
pub trait Machine {
    fn ecrire(&self, p: &Path, v: &str) -> io::Result<()>;
    fn synchroniser(&self) -> io::Result<()>;
    fn patienter(&self, d: Duration) {
        thread::sleep(d);
    }
}

/// La vraie machine : chaque action a un temps maximal.
pub struct Reelle {
    pub delai: Duration,
}

impl Machine for Reelle {
    /// Une écriture bloquée dans le noyau ne s'interrompt pas : elle reste dans son fil, on rend la main.
    fn ecrire(&self, p: &Path, v: &str) -> io::Result<()> {
        let (tx, rx) = mpsc::channel();
        let (p, v) = (p.to_path_buf(), v.to_string());
        thread::spawn(move || {
            let r = OpenOptions::new().write(true).open(&p).and_then(|mut f| f.write_all(v.as_bytes()));
            let _ = tx.send(r);
        });
        rx.recv_timeout(self.delai).unwrap_or_else(|_| {
            Err(io::Error::new(io::ErrorKind::TimedOut, format!("sans réponse en {} s", self.delai.as_secs())))
        })
    }

    /// Les fichiers déjà enregistrés vont sur le disque avant de toucher à la carte.
    fn synchroniser(&self) -> io::Result<()> {
        let mut c = Command::new("sync").stdin(Stdio::null()).spawn()?;
        let fin = Instant::now() + self.delai;
        loop {
            match c.try_wait()? {
                Some(s) if s.success() => return Ok(()),
                Some(s) => return Err(io::Error::other(format!("sync : {}", s))),
                None if Instant::now() >= fin => {
                    let _ = c.kill();
                    return Err(io::Error::new(io::ErrorKind::TimedOut, "sync sans réponse"));
                }
                None => thread::sleep(Duration::from_millis(20)),
            }
        }
    }
}

/// Suivi dans /run pour smokyctl, et copie sur le disque dès que les vérifications sont passées (une demande refusée
/// ne doit pas effacer la trace d'un vrai échec).
struct Journal {
    debut: Instant,
    fichiers: Vec<File>,
}

impl Journal {
    fn ouvrir(suivi: &Path) -> io::Result<Journal> {
        if let Some(d) = suivi.parent() {
            fs::create_dir_all(d)?;
        }
        Ok(Journal { debut: Instant::now(), fichiers: vec![File::create(suivi)?] })
    }

    fn sur_disque(&mut self, durable: &Path) -> io::Result<()> {
        if let Some(d) = durable.parent() {
            fs::create_dir_all(d)?;
        }
        if durable.exists() {
            fs::rename(durable, durable.with_extension("log.precedent"))?;
        }
        self.fichiers.push(File::create(durable)?);
        Ok(())
    }

    fn ligne(&mut self, m: &str) {
        let _ = writeln!(io::stderr(), "{}", m); // journalctl -u smoky-gpu-chaud
        let t = self.debut.elapsed().as_secs_f32();
        for f in &mut self.fichiers {
            let _ = f.write_all(format!("[{:>5.1} s] {}\n", t, m).as_bytes());
            let _ = f.sync_all();
        }
    }
}

const APRES_ECHEC: &str = "enregistre ton travail et redémarre : le PC reviendra en mode Standard";

/// Éco → Standard. Tout est revérifié ici. Renvoie le message final, aussi écrit en dernière ligne du suivi.
pub fn basculer(root: &Path, run: &Path, durable: &Path, m: &dyn Machine) -> Result<String, String> {
    let mut j = Journal::ouvrir(&run.join(SUIVI))
        .map_err(|e| format!("journal impossible, rien n'a changé : {}", e))?;
    let r = etapes(root, run, durable, m, &mut j);
    match &r {
        Ok(t) => j.ligne(&format!("{}{}", FIN_OK, t)),
        Err(t) => j.ligne(&format!("{}{}", FIN_ECHEC, t)),
    }
    r
}

fn etapes(root: &Path, run: &Path, durable: &Path, m: &dyn Machine, j: &mut Journal) -> Result<String, String> {
    j.ligne("vérifications");
    let refus = refus(root, run);
    if !refus.is_empty() {
        return Err(format!("rien n'a changé : {}", refus.join(" ; ")));
    }
    let marque = run.join(TENTATIVE);
    // create_new : deux demandes en même temps, une seule passe
    OpenOptions::new().write(true).create_new(true).open(&marque)
        .map_err(|e| format!("rien n'a changé : une autre bascule est en cours ({})", e))?;
    let intact = |pourquoi: String| {
        let _ = fs::remove_file(&marque);
        format!("rien n'a changé : {}", pourquoi)
    };

    j.sur_disque(durable).map_err(|e| intact(format!("journal impossible ({})", e)))?;
    j.ligne("enregistrement des fichiers sur le disque");
    m.synchroniser().map_err(|e| intact(e.to_string()))?;

    j.ligne("allumage de la RTX 3050 Ti (dgpu_disable = 0)");
    let dgpu = asus::attr_path(root, "dgpu_disable").ok_or_else(|| intact("réglage dgpu_disable disparu".into()))?;
    match m.ecrire(&dgpu, "0") {
        Ok(()) => {}
        Err(e) if e.kind() == io::ErrorKind::TimedOut => {
            return Err(format!("le micrologiciel ne répond pas ({}) ; {}", e, APRES_ECHEC));
        }
        Err(e) => return Err(intact(format!("le noyau a refusé ({})", e))),
    }
    if !jusqua(m, ATTENTE_FIRMWARE, || asus::read_flag(root, "dgpu_disable") == Some(false)) {
        return Err(format!("le micrologiciel n'a pas suivi ; {}", APRES_ECHEC));
    }
    m.patienter(PAUSE_ALLUMAGE);

    j.ligne("détection de la carte (rescan PCI)");
    m.ecrire(&root.join("sys/bus/pci/rescan"), "1")
        .map_err(|e| format!("détection de la carte impossible ({}) ; {}", e, APRES_ECHEC))?;

    j.ligne("attente du pilote NVIDIA");
    if !jusqua(m, ATTENTE_CARTE, || carte_prete(root).is_some()) {
        let vue = if fonctions_nvidia(root).is_empty() { "la carte n'est pas apparue" }
                  else { "la carte est là mais son pilote n'a pas fini de démarrer" };
        return Err(format!("{} ; {}", vue, APRES_ECHEC));
    }
    let carte = carte_prete(root).unwrap_or_default();
    // La veille D3cold demande « auto » (règle udev du pilote) : sans elle, la carte resterait allumée sur batterie.
    let veille = fonctions_nvidia(root).iter().all(|f| lire(&f.join("power/control")).as_deref() == Some("auto"));
    j.ligne(&format!("carte {} prête, veille automatique : {}", carte, if veille { "oui" } else { "NON" }));
    Ok(if veille {
        "RTX 3050 Ti disponible (mode Standard). Relance les jeux et lanceurs déjà ouverts".into()
    } else {
        "RTX 3050 Ti disponible, mais elle risque de ne pas s'endormir : redémarre avant de passer sur batterie".into()
    })
}

/// Attend une condition, vérifiée toutes les 250 ms, pendant `max`.
fn jusqua(m: &dyn Machine, max: Duration, ok: impl Fn() -> bool) -> bool {
    for _ in 0..(max.as_millis() / PAS.as_millis()) {
        if ok() {
            return true;
        }
        m.patienter(PAS);
    }
    ok()
}

/// La carte dont le pilote a vraiment fini. Le lien « driver » ne suffit pas : le noyau le pose AVANT de lancer le
/// pilote, il existe donc aussi quand celui-ci est bloqué. NVIDIA crée /proc/driver/nvidia/gpus/… puis la carte DRM.
fn carte_prete(root: &Path) -> Option<String> {
    let slot = crate::gpu::rtx_interne(root)?;
    let drm = !cartes_drm(&root.join(BUS).join(&slot)).is_empty();
    (drm && root.join("proc/driver/nvidia/gpus").join(&slot).exists()).then_some(slot)
}

/// Relevé pour l'étude (« smokyctl gpu diagnostic ») : sysfs et /proc seulement, n'écrit rien, ne réveille rien.
pub fn diagnostic(root: &Path, run: &Path) -> String {
    let mut t = vec![format!("mode graphique : {}", asus::current_gpu(root).map_or("inconnu", |g| g.label()))];
    let verrou = lire(&root.join("sys/kernel/security/lockdown")).unwrap_or_else(|| "illisible".into());
    t.push(format!("verrouillage du noyau (Secure Boot) : {}", verrou));
    for f in fonctions_nvidia(root) {
        let v = |n: &str| lire(&f.join(n)).unwrap_or_else(|| "?".into());
        t.push(format!("carte {} : classe {}, veille {} (control {}, D3cold permis {}), {}", nom(&f), v("class"),
                       v("power/runtime_status"), v("power/control"), v("d3cold_allowed"),
                       cartes_drm(&f).join(" ")));
        if let Some(port) = fs::canonicalize(&f).ok().and_then(|p| p.parent().map(Path::to_path_buf)) {
            t.push(format!("  port {} : reset_subordinate {}", nom(&port),
                           if port.join("reset_subordinate").exists() { "présent" } else { "absent" }));
        }
    }
    let slots: Vec<String> = dossiers(&root.join("sys/bus/pci/slots"))
        .iter()
        .map(|s| format!("{} = {}", nom(s), lire(&s.join("address")).unwrap_or_default()))
        .collect();
    t.push(format!("emplacements à chaud : {}", if slots.is_empty() { "aucun".into() } else { slots.join(", ") }));
    let ten = tenants(root);
    t.push(format!("processus qui tiennent la carte NVIDIA : {}",
                   if ten.is_empty() { "aucun vu (liste complète seulement avec sudo)".into() } else { ten.join(", ") }));
    let ecrans = ecrans_externes(root);
    t.push(format!("écrans externes : {}", if ecrans.is_empty() { "aucun".into() } else { ecrans.join(", ") }));
    let r = refus(root, run);
    if r.is_empty() {
        t.push("Éco → Standard maintenant : possible".into());
    } else {
        t.push("Éco → Standard maintenant : non".into());
        t.extend(r.iter().map(|x| format!("  - {}", x)));
    }
    t.join("\n") + "\n"
}
