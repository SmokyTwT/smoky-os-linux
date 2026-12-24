//! smoky-appli : un document Word, une vidéo, un scanner ou une calculatrice s'ouvre avec l'appli officielle de Flathub,
//! installée au premier besoin, après une question qui donne la taille. Rien n'est ajouté à l'image, rien ne tourne en fond ;
//! les mises à jour sont celles des autres Flatpak. Une autre appli déjà installée pour le même usage est prise telle quelle.
//! Hors ligne ou sur une connexion limitée (partage du téléphone), rien n'est téléchargé.
//!
//!   smoky-appli <usage> [fichiers…]
//!   smoky-appli retirer <usage>     désinstalle l'appli proposée (les documents et les réglages restent)
//!   smoky-appli liste               ce qui est installé (lecture seule)
//!
//! Pas d'usage « archives » : Ark est dans l'image. Écran seul : Spectacle est dans l'image (Impr. écran). Choisir une autre
//! appli : Paramètres → Associations de fichiers. Les fiches du menu sans document portent l'identifiant de l'appli : une fois
//! installée, sa propre fiche (dossiers Flatpak lus en premier) prend la place, jamais deux icônes.

use crate::commun::*;
use std::ffi::{OsStr, OsString};
use std::fs::{File, OpenOptions, TryLockError};
use std::io::{Seek, SeekFrom};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

struct Usage {
    cle: &'static str,
    nom: &'static str,
    /// Page Flathub, déc. 2026 (téléchargement) : ne sert que si Flathub ne donne pas la taille du jour.
    taille: &'static str,
    phrase: &'static str,
    /// La première est celle qu'on propose. Identifiants vérifiés dans les dépôts officiels (github.com/flathub).
    applis: &'static [&'static str],
}

const USAGES: [Usage; 10] = [
    Usage {
        cle: "bureautique", nom: "LibreOffice", taille: "environ 320 Mo",
        phrase: "Les documents Word, Excel et PowerPoint s'ouvrent avec LibreOffice (gratuit, hors ligne)",
        applis: &["org.libreoffice.LibreOffice", "org.onlyoffice.desktopeditors"],
    },
    Usage {
        cle: "lecteur", nom: "Haruna", taille: "environ 25 Mo",
        phrase: "Les vidéos et la musique s'ouvrent avec Haruna, le lecteur de KDE",
        applis: &["org.kde.haruna", "org.videolan.VLC", "io.mpv.Mpv", "info.smplayer.SMPlayer"],
    },
    Usage {
        cle: "pdf", nom: "Okular", taille: "environ 40 Mo",
        phrase: "Remplir un formulaire ou signer un PDF se fait avec Okular, le lecteur de documents de KDE",
        applis: &["org.kde.okular"],
    },
    Usage {
        cle: "numeriser", nom: "Skanpage", taille: "environ 110 Mo",
        phrase: "Numériser des feuilles en un seul PDF se fait avec Skanpage, l'outil de numérisation de KDE",
        applis: &["org.kde.skanpage", "org.gnome.SimpleScan", "org.kde.skanlite"],
    },
    Usage {
        cle: "camera", nom: "Kamoso", taille: "environ 2 Mo",
        phrase: "Prendre une photo ou une vidéo avec la caméra se fait avec Kamoso, l'appli de KDE",
        applis: &["org.kde.kamoso", "org.gnome.Snapshot", "org.gnome.Cheese"],
    },
    Usage {
        cle: "calculatrice", nom: "KCalc", taille: "environ 1 Mo",
        phrase: "Calculer se fait avec KCalc, la calculatrice scientifique de KDE",
        applis: &["org.kde.kcalc", "org.gnome.Calculator", "org.kde.kalk"],
    },
    Usage {
        cle: "enregistrer", nom: "OBS Studio", taille: "environ 200 Mo, 535 Mo une fois installé",
        phrase: "Enregistrer l'écran avec la voix et la caméra se fait avec OBS Studio. Pour l'écran seul, « Capture d'écran » suffit (touche Impr. écran)",
        applis: &["com.obsproject.Studio"],
    },
    Usage {
        cle: "dictaphone", nom: "KRecorder", taille: "environ 1 Mo",
        phrase: "Enregistrer la voix se fait avec KRecorder, le dictaphone de KDE",
        applis: &["org.kde.krecorder", "org.gnome.SoundRecorder"],
    },
    Usage {
        cle: "motsdepasse", nom: "KeePassXC", taille: "quelques dizaines de Mo",
        phrase: "Garder tes mots de passe dans un coffre chiffré, sur ce PC, se fait avec KeePassXC",
        applis: &["org.keepassxc.KeePassXC", "org.gnome.World.Secrets"],
    },
    // l'appli de Spotify, emballée par Flathub ; SMOKY Musique la propose quand elle ne peut pas lire
    Usage {
        cle: "spotify", nom: "Spotify", taille: "environ 150 Mo",
        phrase: "Écouter Spotify avec l'appli officielle (gratuite avec de la publicité, ou Premium)",
        applis: &["com.spotify.Client"],
    },
];

const SYSTEME: &str = "/var/lib/flatpak";

fn dossiers() -> Vec<PathBuf> {
    if let Some(d) = variable("SMOKY_FLATPAK_DIRS") {
        return d.to_string_lossy().split_whitespace().map(PathBuf::from).collect();
    }
    let compte = variable("XDG_DATA_HOME").map_or_else(|| maison().join(".local/share"), PathBuf::from);
    vec![SYSTEME.into(), compte.join("flatpak")]
}

impl Usage {
    fn trouver(cle: Option<&OsString>) -> Result<&'static Usage, i32> {
        USAGES.iter().find(|u| cle.is_some_and(|c| c == u.cle)).ok_or_else(|| {
            let cles: Vec<_> = USAGES.iter().map(|u| u.cle).collect();
            eprintln!("usage : smoky-appli {} [fichiers…] | retirer <usage> | liste", cles.join("|"));
            2
        })
    }

    fn dire(&self, message: &str) {
        dire("SMOKY OS", "plasmadiscover", self.nom, message, false)
    }

    fn alerter(&self, message: &str) {
        dire("SMOKY OS", "plasmadiscover", self.nom, message, true)
    }

    fn installee(&self, dossiers: &[PathBuf]) -> Option<&'static str> {
        self.applis.iter().copied().find(|a| dossiers.iter().any(|d| presente(d, a)))
    }

    fn kdialog(&self) -> Command {
        let mut c = Command::new("kdialog");
        c.args(["--title", self.nom, "--icon", "plasmadiscover"]);
        c
    }
}

fn presente(dossier: &Path, appli: &str) -> bool {
    dossier.join("app").join(appli).join("current").exists()
}

/// @@ … @@ : seuls ces fichiers sont montrés à l'appli si son bac à sable ne les voit pas.
fn ouvrir(appli: &str, fichiers: &[OsString]) -> ! {
    let mut c = Command::new("flatpak");
    c.arg("run");
    if fichiers.is_empty() {
        remplacer(c.arg(appli))
    }
    c.args(["--file-forwarding", appli, "@@"]);
    for f in fichiers {
        if f.as_bytes().starts_with(b"/") || f.as_bytes().starts_with(b"file:///") {
            c.arg(f);
        } else {
            c.arg(std::env::current_dir().unwrap_or_else(|_| "/".into()).join(f)); // jamais pris pour une option de flatpak
        }
    }
    remplacer(c.arg("@@"))
}

/// Pourquoi on ne peut pas télécharger maintenant (None = on peut). NetworkManager : Connectivity 1 aucune, 2 page de connexion,
/// 3 limitée, 4 complète ; Metered 1 oui, 3 sans doute (partage du téléphone). Illisible : on essaie.
fn empechement() -> Option<&'static str> {
    let t = sortie(
        Command::new("busctl").args(["--system", "get-property", "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
                                     "org.freedesktop.NetworkManager", "Connectivity", "Metered"]),
        Duration::from_secs(5),
    );
    let t = String::from_utf8_lossy(&t);
    let mut valeurs = t.lines().map(|l| l.split_whitespace().nth(1).unwrap_or(""));
    match (valeurs.next().unwrap_or(""), valeurs.next().unwrap_or("")) {
        ("1" | "3", _) => Some("Pas d'accès à Internet pour le moment."),
        ("2", _) => Some("Ce réseau attend que tu te connectes sur sa page web : ouvre Firefox d'abord."),
        (_, "1" | "3") => Some("Cette connexion est limitée (partage du téléphone ?) : rien n'est téléchargé pour ne pas vider ton forfait. Réessaie sur le Wi-Fi."),
        _ => None,
    }
}

fn infos(reference: &str) -> String {
    let t = sortie(Command::new("flatpak").env("LC_ALL", "C.UTF-8").args(["remote-info", "--system", "flathub", reference]), Duration::from_secs(8));
    String::from_utf8_lossy(&t).replace('\u{a0}', " ")
}

fn champ<'a>(infos: &'a str, noms: &[&str]) -> Option<&'a str> {
    infos.lines()
        .find_map(|l| l.trim_start_matches(' ').split_once(':').filter(|(k, _)| noms.contains(k)))
        .map(|(_, v)| v.trim())
        .filter(|v| !v.is_empty())
}

/// « 110.1 MB » → « 110,1 Mo »
fn taille(infos: &str) -> Option<String> {
    let t = champ(infos, &["Download Size", "Download"])?.replacen('.', ",", 1);
    let unites = [(" kB", " ko"), (" MB", " Mo"), (" GB", " Go"), (" bytes", " octets")];
    Some(unites.iter().find_map(|(a, f)| t.strip_suffix(a).map(|n| format!("{}{}", n, f))).unwrap_or(t))
}

/// Taille du jour, donnée par Flathub : l'appli, et sa base commune si elle n'est pas encore là.
fn taille_du_jour(u: &Usage, dossiers: &[PathBuf]) -> String {
    let i = infos(u.applis[0]);
    let Some(t) = taille(&i) else {
        return format!("{} ; la première fois, une base commune de plusieurs centaines de Mo s'y ajoute", u.taille);
    };
    let base = champ(&i, &["Runtime"]);
    if base.is_some_and(|b| dossiers.iter().any(|d| d.join("runtime").join(b).join("active").exists())) {
        return t;
    }
    let b = base.and_then(|b| taille(&infos(&format!("runtime/{}", b)))).unwrap_or_else(|| "plusieurs centaines de Mo".into());
    format!("{}, plus {} pour la base commune, partagée avec les autres applis", t, b)
}

fn liste(dossiers: &[PathBuf]) -> i32 {
    for u in &USAGES {
        match u.installee(dossiers) {
            Some(a) => println!("{:<13} {:<12} installée : {}", u.cle, u.nom, a),
            None => println!("{:<13} {:<12} à la demande : {}", u.cle, u.nom, u.applis[0]),
        }
    }
    0
}

/// Seulement l'appli proposée par SMOKY OS, jamais une autre choisie par le compte.
fn retirer(u: &Usage, dossiers: &[PathBuf]) -> i32 {
    let Some(d) = dossiers.iter().find(|d| presente(d, u.applis[0])) else {
        u.dire(&format!("{} n'est pas installé : rien à retirer.", u.nom));
        return 0;
    };
    if !dans_le_path("kdialog") {
        u.dire(&format!("Retire {} depuis la Logithèque → Installées.", u.nom));
        return 1;
    }
    let question = format!("Retirer {} ? Tes documents et ses réglages restent. Il pourra être réinstallé au prochain besoin.", u.nom);
    if !u.kdialog().args(["--yes-label", "Retirer", "--no-label", "Garder", "--yesno", &question]).status().is_ok_and(|s| s.success()) {
        return 0;
    }
    let ou = if d == Path::new(SYSTEME) { "--system" } else { "--user" };
    let mut c = Command::new("flatpak");
    c.args(["uninstall", ou, "-y", "--noninteractive", u.applis[0]]).stdout(std::io::stderr());
    if !c.status().is_ok_and(|s| s.success()) {
        u.alerter(&format!("Retrait impossible : ferme {}, puis réessaie (ou passe par la Logithèque).", u.nom));
        return 1;
    }
    u.dire(&format!("{} est retiré. La base commune reste pour les autres applis.", u.nom));
    0
}

/// Une seule installation à la fois et par usage. Err : une autre est en cours. Ok(None) : verrou impossible à ouvrir, flatpak a
/// de toute façon le sien.
fn verrou(cle: &str) -> Result<Option<File>, ()> {
    let d = variable("XDG_RUNTIME_DIR").unwrap_or_else(|| "/tmp".into());
    let chemin = Path::new(&d).join(format!("smoky-appli-{}.lock", cle));
    let Ok(f) = OpenOptions::new().write(true).create(true).truncate(false).open(chemin) else { return Ok(None) };
    match f.try_lock() {
        Err(TryLockError::WouldBlock) => Err(()),
        _ => Ok(Some(f)),
    }
}

/// Journal de flatpak, montré seulement en cas d'échec ; sans nom sur le disque, il disparaît avec le lanceur.
fn journal() -> Option<File> {
    Temp::creer(&std::env::temp_dir(), "smoky-appli.").ok().map(|(_efface, f)| f)
}

/// Télécharge avec une fenêtre : la fermer annule. Rien ne continue sans elle ni après ce lanceur. Rend le code de sortie s'il
/// faut s'arrêter là.
fn telecharger(u: &Usage, dossiers: &[PathBuf]) -> Result<(), i32> {
    let mut journal = journal();
    let vers = |j: &Option<File>| j.as_ref().and_then(|f| f.try_clone().ok()).map_or_else(Stdio::null, Stdio::from);
    let echec = || {
        u.alerter("Installation impossible : vérifie la connexion Internet et la place libre, puis réessaie.");
        Err(1)
    };
    surveiller_l_arret();
    let mut c = Command::new("flatpak");
    c.args(["install", "--system", "-y", "--noninteractive", "flathub", u.applis[0]]);
    let Ok(travail) = c.stdin(Stdio::null()).stdout(vers(&journal)).stderr(vers(&journal)).spawn() else { return echec() };
    let texte = format!(
        "Téléchargement de {} en cours…\n\nL'ouverture suivra toute seule. Fermer cette fenêtre annule le téléchargement.",
        u.nom
    );
    let fenetre = u.kdialog().args(["--ok-label", "Annuler", "--msgbox", &texte])
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().ok();
    let mut duo = Duo::nouveau(travail, fenetre);
    let mut fini = duo.attendre();
    if let Some((1, s)) = fini {
        if arrete().is_none() && s.success() {
            duo.arreter(0);
            if u.installee(dossiers).is_some() {
                u.dire(&format!("L'installation venait de finir : {} est dans le menu.", u.nom));
            } else {
                u.dire(&format!("Téléchargement annulé : {} n'est pas installé.", u.nom));
            }
            return Err(0);
        }
        fini = duo.attendre(); // fenêtre impossible à afficher : on termine sans elle
    }
    duo.arreter(1);
    if let Some(code) = arrete() {
        return Err(code);
    }
    ne_plus_surveiller();
    if !fini.is_some_and(|(_, s)| s.success()) {
        if let Some(f) = &mut journal {
            let _ = f.seek(SeekFrom::Start(0)).and_then(|_| std::io::copy(f, &mut std::io::stderr())); // journal de la session
        }
        return echec();
    }
    Ok(())
}

fn flathub_connu() -> bool {
    Command::new("flatpak").args(["remotes", "--system", "--columns=name"]).stderr(Stdio::null()).output()
        .is_ok_and(|s| s.stdout.split(|b| *b == b'\n').any(|l| l == b"flathub"))
}

pub fn principal(args: &[OsString]) -> i32 {
    faire(args).unwrap_or_else(|code| code)
}

fn faire(args: &[OsString]) -> Result<i32, i32> {
    let dossiers = dossiers();
    match args.first().map(OsString::as_os_str) {
        Some(a) if a == OsStr::new("liste") => return Ok(liste(&dossiers)),
        Some(a) if a == OsStr::new("retirer") => return Ok(retirer(Usage::trouver(args.get(1))?, &dossiers)),
        _ => {}
    }
    let u = Usage::trouver(args.first())?;
    let fichiers = &args[1..];
    if let Some(a) = u.installee(&dossiers) {
        ouvrir(a, fichiers)
    }
    let Ok(_verrou) = verrou(u.cle) else {
        u.dire(&format!("Installation déjà en cours : le document s'ouvrira avec {} une fois prêt.", u.nom));
        return Ok(0);
    };
    if let Some(non) = empechement() {
        u.dire(&format!("{} n'est pas encore installé. {}", u.nom, non));
        return Ok(1);
    }
    if !dans_le_path("kdialog") {
        u.dire(&format!("{}. Installe {} depuis la Logithèque, puis rouvre le document.", u.phrase, u.nom));
        return Ok(1);
    }
    let question = format!(
        "{}.\n\n{} n'est pas encore installé. Le télécharger maintenant depuis Flathub ?\nÀ télécharger : {}.\n\
Pour le retirer un jour : Logithèque → Installées.",
        u.phrase, u.nom, taille_du_jour(u, &dossiers)
    );
    if !u.kdialog().args(["--yes-label", "Installer", "--no-label", "Plus tard", "--yesno", &question]).status().is_ok_and(|s| s.success()) {
        return Ok(0);
    }
    if !flathub_connu() {
        let _ = Command::new("flatpak")
            .args(["remote-add", "--system", "--if-not-exists", "flathub", "https://dl.flathub.org/repo/flathub.flatpakrepo"]).status();
    }
    telecharger(u, &dossiers)?;
    match u.installee(&dossiers) {
        Some(a) => ouvrir(a, fichiers), // le verrou se ferme avec ce programme
        None => {
            u.alerter("Installé, mais introuvable : ouvre-le depuis le menu.");
            Ok(1)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tailles_en_francais() {
        let i = "\nAppli\n\n   ID: x\n Download Size: 110.1 MB\nInstalled Size: 152.4 MB\n   Runtime: org.kde.Platform/x86_64/6.11\n";
        assert_eq!(taille(i).as_deref(), Some("110,1 Mo"));
        assert_eq!(champ(i, &["Runtime"]), Some("org.kde.Platform/x86_64/6.11"));
        assert_eq!(taille("Download: 999 bytes\n").as_deref(), Some("999 octets"));
        assert_eq!(taille("Installed Size: 1 MB\nDownload Size: \n"), None);
    }

    #[test]
    fn usages_distincts() {
        for (i, u) in USAGES.iter().enumerate() {
            assert!(!["liste", "retirer"].contains(&u.cle) && !u.applis.is_empty());
            assert!(USAGES[..i].iter().all(|v| v.cle != u.cle && v.applis[0] != u.applis[0]));
        }
    }
}
