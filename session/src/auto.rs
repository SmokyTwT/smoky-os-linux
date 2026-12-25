//! La session s'adapte seule en jeu, en cours et au vidéoprojecteur. Interrupteurs : SMOKY Helper, carte « Automatique »
//! (~/.config/smoky/auto.json, écrit par smoky_auto.py) ; une clé absente ou illisible vaut « oui », l'effet est immédiat.
//!
//! EN JEU (clé « game » de state.json, publiée par smokyd) : notifications en silence (elles vont dans l'historique, les avis
//! critiques s'affichent) ; sauvegarde, synchro du NAS et Flatpak du compte ne démarrent pas ; indexation en pause (service.rs).
//! EN COURS (CM, TD, TP ou examen de SMOKY Planner, en ce moment) : silence, levé 45 s au moment du rappel du cours suivant ; son
//! coupé une fois, au début (remis à la main, il le reste ; rendu à la fin, même après un plantage) ; sur batterie, ni
//! sauvegarde ni synchronisation.
//! ÉCRAN EXTERNE, hors BEAST et XG Mobile, quand les notifications s'afficheraient dessus (seul, ou choisi comme principal) :
//! silence. Remises depuis Plasma, elles le restent, et cet écran-là est retenu (auto-ecrans.json, une empreinte par écran).
//! À la fin, tout revient et ce qui a été sauté démarre.

use crate::bureau;
use crate::commande::{self, sortie};
use crate::ecrit::{self, faire, nombre, plein, t as texte};
use crate::emploi::Emploi;
use crate::silence::Silence;
use crate::temps::{HEURE, JOUR, MINUTE, Quand, SECONDE};
use sha2::{Digest, Sha256};
use smokyd::json::Val;
use std::collections::BTreeMap;
use std::fs;
use std::path::PathBuf;

/// L'emploi du temps vient de l'université : une « séance » ou une suite de séances plus longue est une erreur, ignorée.
const SEANCE_MAX: i64 = 6 * HEURE;
const SUITE_MAX: i64 = 12 * HEURE;
/// Silence levé au moment d'un rappel de cours : l'avis reste affiché le temps d'être lu.
const RAPPEL_OUVERT: i64 = 45 * SECONDE;
/// s laissées à l'avis de la première fois avant le silence
const LIRE_AVIS: f64 = 8.0;
/// Plasma ou PipeWire pas encore prêts (ouverture de session en plein cours)
const ENCORE: f64 = 5.0;
pub const ESSAIS: u32 = 10;
/// s sans state.json (smokyd relancé) avant de conclure « plus de jeu »
const REPOS: f64 = 30.0;
/// s avec le même état : smokyd est bloqué (il écrit au moins toutes les 60 s)
const FIGE: f64 = 150.0;
/// Unités avec « ConditionPathExists=!%t/smoky-notify/pause »
pub const UNITES: [&str; 3] = ["smoky-sauvegarde.service", "smoky-nas-sync.service", "flatpak-user-update.service"];

// ---------------------------------------------------------------- interrupteurs
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Reglages {
    pub jeu: bool,
    pub cours: bool,
    pub son: bool,
    pub ecran: bool,
}

pub fn reglages() -> Reglages {
    let o = ecrit::objet(&ecrit::config().join("smoky/auto.json"));
    // 0 vaut « non » : la version Python le comprenait ainsi
    let oui = |c: &str| match o.get(c) {
        Some(Val::Texte(t)) => t != "non",
        Some(v @ (Val::Bool(_) | Val::Nombre(_))) => plein(Some(v)),
        _ => true,
    };
    Reglages { jeu: oui("jeu"), cours: oui("cours"), son: oui("son"), ecran: oui("ecran") }
}

/// Change un interrupteur (« jeu », « cours », « son », « ecran ») et garde les autres clés du fichier, aussi celles d'une autre
/// version : le même fichier que smoky_auto.py.
pub fn regler(cle: &str, oui: bool) -> std::io::Result<()> {
    let r = reglages();
    if cle == "ecran" && oui && !r.ecran {
        // on repart de zéro : les écrans pour lesquels Smoky avait remis les notifications sont oubliés
        fs::remove_file(Ecrans::retenus()).or_else(|e| if e.kind() == std::io::ErrorKind::NotFound { Ok(()) } else { Err(e) })?;
    }
    let f = ecrit::config().join("smoky/auto.json");
    let mut o = ecrit::objet(&f);
    for (c, v) in [("jeu", r.jeu), ("cours", r.cours), (cle, oui)] {
        o.insert(c.into(), Val::Bool(v));
    }
    ecrit::remplacer(&f, &(ecrit::json_indente(&Val::Objet(o)) + "\n"))
}

// ---------------------------------------------------------------- cours
/// Cours qui se suivent ou se chevauchent réunis. Durées impossibles écartées.
pub fn periodes(seances: &[(Quand, Quand, bool)]) -> Vec<(Quand, Quand)> {
    let mut l: Vec<_> = seances.iter().filter(|(b, e, cours)| *cours && e > b && e.0 - b.0 <= SEANCE_MAX).map(|(b, e, _)| (*b, *e)).collect();
    l.sort();
    let mut out: Vec<(Quand, Quand)> = Vec::new();
    for (b, e) in l {
        match out.last_mut() {
            Some(d) if b <= d.1 => d.1 = d.1.max(e),
            _ => out.push((b, e)),
        }
    }
    out.retain(|(b, e)| e.0 - b.0 <= SUITE_MAX);
    out
}

/// Moments où SMOKY Planner rappelle une séance : [(début, fin)] du silence à lever.
fn rappels(seances: &[(Quand, Quand, bool)], minutes: i64) -> Vec<(Quand, Quand)> {
    if minutes <= 0 {
        return Vec::new();
    }
    seances.iter().map(|(b, _, _)| {
        let r = b.0 - minutes * MINUTE;
        (Quand(r), Quand((r + RAPPEL_OUVERT).min(b.0)))
    }).collect()
}

// ---------------------------------------------------------------- son
/// Sortie de wpctl (WirePlumber, déjà utilisé par le centre de contrôle), ou None.
fn wpctl(args: &[&str]) -> Option<String> {
    let mut argv = vec!["wpctl"];
    argv.extend(args);
    let mut c = commande::commande(&argv);
    c.env("LC_ALL", "C.UTF-8");
    commande::lancer(c, 5.0).ok().filter(|s| s.ok).map(|s| s.texte)
}

/// Nombre juste avant la position `fin`, seul (pas collé à une lettre).
fn nombre_avant(t: &str, fin: usize) -> Option<&str> {
    let debut = t[..fin].rfind(|c: char| !c.is_ascii_digit()).map_or(0, |i| i + t[i..].chars().next().map_or(1, char::len_utf8));
    let colle = t[..debut].chars().next_back().is_some_and(|c| c.is_alphanumeric() || c == '_');
    (debut < fin && !colle).then(|| &t[debut..fin])
}

/// Numéro de la sortie de ce nom dans « wpctl status --name » : « 57. alsa_output… ».
fn numero_de(liste: &str, nom: &str) -> Option<String> {
    let motif = format!(". {nom}");
    liste.match_indices(&motif).find_map(|(i, _)| {
        let suite = liste[i + motif.len()..].chars().next();
        suite.is_none_or(char::is_whitespace).then(|| nombre_avant(liste, i)).flatten().map(str::to_string)
    })
}

/// Sortie par défaut coupée au début d'un cours. PipeWire garde ce réglage d'une session à l'autre : ce qui est à rendre est donc
/// noté sur le disque AVANT de couper, par nom de sortie (les numéros changent).
struct Son;

enum Coupe {
    Fait,
    /// déjà fait pour ce cours, ou déjà coupé par Smoky
    Rien,
    Reessayer,
}

impl Son {
    /// {"cours": début, "sorties": [noms à rendre]}
    fn fichier() -> PathBuf {
        ecrit::etat().join("auto-son.json")
    }

    fn noter(cours: Option<&str>, sorties: &[String]) -> std::io::Result<()> {
        let l = Val::Liste(sorties.iter().map(texte).collect());
        ecrit::remplacer(&Self::fichier(), &ecrit::json(&faire([("cours", cours.map_or(Val::Nul, texte)), ("sorties", l)])))
    }

    fn notees() -> Vec<String> {
        let o = Val::Objet(ecrit::objet(&Self::fichier()));
        o.get("sorties").map(Val::liste).unwrap_or_default().iter().filter_map(Val::texte).map(str::to_string).collect()
    }

    /// (numéro, nom) de la sortie par défaut
    fn defaut() -> Option<(String, String)> {
        let t = wpctl(&["inspect", "@DEFAULT_AUDIO_SINK@"])?;
        let numero = t.match_indices("id ").filter(|(i, _)| !t[..*i].chars().next_back().is_some_and(|c| c.is_alphanumeric() || c == '_'))
            .map(|(i, _)| t[i + 3..].chars().take_while(char::is_ascii_digit).collect::<String>()).find(|n| !n.is_empty())?;
        let nom = t.split_once("node.name = \"")?.1.split_once('"')?.0;
        (!nom.is_empty()).then(|| (numero, nom.to_string()))
    }

    fn couper(cours: &str) -> std::io::Result<Coupe> {
        if ecrit::objet(&Self::fichier()).get("cours").and_then(Val::texte) == Some(cours) {
            return Ok(Coupe::Rien);
        }
        // PipeWire pas prêt, ou sortie factice en attendant la carte son : à réessayer
        let Some((numero, nom)) = Self::defaut().filter(|(_, nom)| nom != "auto_null") else { return Ok(Coupe::Reessayer) };
        let Some(volume) = wpctl(&["get-volume", &numero]).filter(|v| !v.is_empty()) else { return Ok(Coupe::Reessayer) };
        let (avant, muet) = (Self::notees(), volume.contains("[MUTED]"));
        let mut sorties = avant.clone();
        if !muet && !avant.contains(&nom) {
            sorties.push(nom);
        }
        Self::noter(Some(cours), &sorties)?;
        if muet {
            return Ok(Coupe::Rien);
        }
        if wpctl(&["set-mute", &numero, "1"]).is_none() {
            Self::noter(None, &avant)?;
            return Ok(Coupe::Reessayer);
        }
        Ok(Coupe::Fait)
    }

    /// Rend le son de ce qui est encore coupé. false : PipeWire ne répond pas. Une sortie débranchée reste notée.
    fn rendre() -> std::io::Result<bool> {
        let notees = Self::notees();
        let defaut = if notees.is_empty() { None } else { Self::defaut() };
        let mut reste = Vec::new();
        for nom in notees {
            let numero = match &defaut {
                Some((n, d)) if *d == nom => Some(n.clone()),
                _ => match wpctl(&["status", "--name"]) {
                    Some(liste) => numero_de(&liste, &nom),
                    None => return Ok(false),
                },
            };
            let Some(numero) = numero else {
                reste.push(nom);
                continue;
            };
            match wpctl(&["get-volume", &numero]) {
                None => return Ok(false),
                Some(v) if v.contains("[MUTED]") && wpctl(&["set-mute", &numero, "0"]).is_none() => return Ok(false),
                Some(_) => {}
            }
        }
        if reste.is_empty() {
            let _ = fs::remove_file(Self::fichier());
        } else {
            Self::noter(None, &reste)?;
        }
        Ok(true)
    }
}

// ---------------------------------------------------------------- écrans
/// Les notifications de Plasma iraient-elles sur un écran externe ? Branché ou non : lu dans /sys (gratuit). Disposition :
/// demandée à KWin seulement si un écran externe est branché et que quelque chose a changé.
#[derive(Default)]
pub struct Ecrans {
    /// (branchés, date du fichier de KWin) de la dernière réponse demandée
    cle: Option<(BTreeMap<String, String>, Option<i128>)>,
    /// heure (monotone) de la prochaine question
    quand: Option<f64>,
    essais: u32,
    /// empreinte de l'écran externe qui recevrait les notifications
    dessus: Option<String>,
    /// l'écran du PC est éteint, pour autant qu'on sache
    pub pc_eteint: bool,
}

fn externe(nom: &str) -> bool {
    !bureau::INTERNES.iter().chain(&["Writeback", "Virtual"]).any(|p| nom.starts_with(p))
}

impl Ecrans {
    /// Disposition des écrans, réécrite par KWin à chaque changement : c'est ce qui réveille le service.
    pub fn fichier() -> PathBuf {
        ecrit::config().join("kwinoutputconfig.json")
    }

    fn retenus() -> PathBuf {
        ecrit::etat().join("auto-ecrans.json")
    }

    /// Écrans externes branchés : nom → empreinte de leur EDID
    fn branches() -> BTreeMap<String, String> {
        let mut out = BTreeMap::new();
        for d in fs::read_dir(ecrit::sys("class/drm")).into_iter().flatten().flatten() {
            let dossier = d.file_name().to_string_lossy().into_owned();
            // card1-HDMI-A-1 → HDMI-A-1, comme KWin
            let Some((_, nom)) = dossier.split_once('-').filter(|(c, _)| c.starts_with("card")) else { continue };
            if !externe(nom) || !fs::read_to_string(d.path().join("status")).is_ok_and(|s| s.trim() == "connected") {
                continue;
            }
            if let Ok(edid) = fs::read(d.path().join("edid")) {
                let h = Sha256::digest(if edid.is_empty() { nom.as_bytes() } else { &edid });
                out.insert(nom.to_string(), h[..8].iter().map(|o| format!("{o:02x}")).collect());
            }
        }
        out
    }

    pub fn laisses() -> Vec<String> {
        let o = Val::Objet(ecrit::objet(&Self::retenus()));
        o.get("laisses").map(Val::liste).unwrap_or_default().iter().filter_map(Val::texte).map(str::to_string).collect()
    }

    fn laisser(empreinte: &str) {
        let mut l = Self::laisses();
        l.push(empreinte.into());
        let l = l.split_off(l.len().saturating_sub(50));
        let _ = ecrit::remplacer(&Self::retenus(), &(ecrit::json(&faire([("laisses", Val::Liste(l.into_iter().map(texte).collect()))])) + "\n"));
    }

    /// Rend les secondes jusqu'à la question à poser à KWin, ou None.
    fn suivre(&mut self, t: f64, sorties: &dyn Fn() -> Option<Vec<Val>>) -> Option<f64> {
        let b = Self::branches();
        if b.is_empty() {
            // débranché, même pendant la veille : pas besoin de KWin pour le savoir
            *self = Ecrans::default();
            return None;
        }
        let cle = Some((b.clone(), ecrit::date(&Self::fichier())));
        if cle != self.cle {
            (self.cle, self.essais) = (cle, ESSAIS);
            // luminosité réglée au doigt : une question par seconde au plus
            self.quand.get_or_insert(t + nombre("SMOKY_AUTO_STABLE", 1.0));
        }
        let quand = self.quand?;
        if t < quand {
            return Some(quand - t);
        }
        self.quand = None;
        let Some(liste) = sorties() else {
            // KWin occupé : on garde ce qu'on savait
            self.essais = self.essais.saturating_sub(1);
            self.quand = (self.essais > 0).then_some(t + ENCORE);
            return self.quand.map(|q| q - t);
        };
        let mut actifs: Vec<&Val> = liste.iter().filter(|o| plein(o.get("connected")) && plein(o.get("enabled"))).collect();
        actifs.sort_by_key(|o| o.get("priority").and_then(Val::nombre).filter(|p| *p != 0.0).unwrap_or(99.0) as i64);
        let nom = |o: &Val| ecrit::texte(o.get("name"));
        let copie = actifs.iter().any(|o| plein(o.get("replicationSource")));
        self.pc_eteint = actifs.iter().all(|o| externe(&nom(o)));
        self.dessus = actifs.first().map(|o| nom(o)).filter(|n| externe(n) && !copie).and_then(|n| b.get(&n).cloned());
        None
    }
}

// ---------------------------------------------------------------- l'ensemble
/// Démarre ce que la pause a fait sauter : systemd note lui-même quand il a sauté une unité et pourquoi.
fn reprendre(depuis: u64) {
    for u in UNITES {
        let Some(r) = sortie(&["systemctl", "--user", "show", "-p", "ConditionResult", "-p", "ConditionTimestampMonotonic", u], 10.0) else { continue };
        let v = |cle: &str| r.lines().find_map(|l| l.strip_prefix(cle)?.strip_prefix('=')).unwrap_or_default();
        if v("ConditionResult") == "no" && v("ConditionTimestampMonotonic").parse::<u64>().unwrap_or(0) >= depuis {
            sortie(&["systemctl", "--user", "start", "--no-block", u], 10.0);
        }
    }
}

/// Un seul fichier « pause » dans le dossier d'exécution du service : il survit à un plantage (relancé 10 s après,
/// RuntimeDirectoryPreserve=restart) et systemd l'efface avec la session.
fn pause(voulue: bool) {
    let f = ecrit::session().join("smoky-notify/pause");
    if voulue && !f.exists() {
        let _ = ecrit::remplacer(&f, &format!("{}", (crate::temps::monotone() * 1e6) as u64)); // même horloge que systemd
    } else if !voulue && let Ok(depuis) = fs::read_to_string(&f) && fs::remove_file(&f).is_ok() {
        commande::a_part(move || reprendre(depuis.trim().parse().unwrap_or(0)));
    }
}

/// Avis montré une fois pour toutes ; `aussi` : ceux qu'il rend inutiles. true s'il vient d'être affiché.
fn dire_une_fois(marque: &str, titre: &str, corps: &str, aussi: &[&str]) -> bool {
    if ecrit::etat().join(marque).exists() {
        return false;
    }
    // Plasma pas prêt : redit à la prochaine période
    sortie(&["notify-send", "-a", "SMOKY OS", "-i", "smoky-helper", titre, corps], 10.0).is_some()
        && [marque].iter().chain(aussi).all(|m| ecrit::remplacer(&ecrit::etat().join(m), "").is_ok())
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Raison {
    Jeu,
    Cours,
    Ecran,
}

impl Raison {
    /// (celle donnée à Plasma, celle du journal)
    fn textes(self) -> (&'static str, &'static str) {
        match self {
            Raison::Jeu => ("Jeu en cours", "jeu"),
            Raison::Cours => ("Cours en ce moment (SMOKY Planner)", "cours"),
            Raison::Ecran => ("Écran externe", "écran"),
        }
    }

    /// Une seule fois pour ce compte : ce qui se passe et où le couper.
    fn annoncer(self) -> bool {
        if self == Raison::Ecran {
            return dire_une_fois("auto-annonce-ecran", "Silence sur l'écran externe",
                "Les notifications iraient sur cet écran : elles vont dans l'historique jusqu'au débranchement. Pour les garder : SMOKY \
                 Helper, carte « Automatique ».", &[]);
        }
        dire_une_fois("auto-annonce", "Silence en jeu et en cours",
            "Les notifications vont dans l'historique ; sauvegarde et synchro attendent. En cours, le son est aussi coupé. La batterie \
             basse reste affichée. Pour couper : SMOKY Helper, carte « Automatique ».", &["auto-annonce-son"])
    }
}

/// (cours, sinon jour et secteur) d'un passage du son
type Lieu = (Option<String>, Option<(i64, bool)>);

pub struct Auto {
    /// « Inhibited » de Plasma : Some(true), Some(false), ou None (pas de réponse)
    pub inhibe: Box<dyn Fn() -> Option<bool>>,
    /// écrans vus par KWin, ou None
    pub sorties: Box<dyn Fn() -> Option<Vec<Val>>>,
    pub silence: Box<dyn Silence>,
    pub ecrans: Ecrans,
    pub jeu: bool,
    /// Le silence vient d'être levé pour un rappel de cours : à annoncer juste après.
    pub leve: bool,
    /// empreinte de l'écran externe pour lequel on se tait
    ecran: Option<String>,
    /// BEAST ou XG Mobile : l'écran externe sert à jouer
    joue: bool,
    secteur: bool,
    /// dernier état nouveau de smokyd (horloge monotone), et sa date chez lui
    pub vu: f64,
    date: Option<Val>,
    son_pour: Option<Lieu>,
    son_essais: u32,
    pub essais: u32,
    raison: Option<Raison>,
    /// Smoky a rendu les notifications pendant cette période : on n'y revient pas
    laisse: bool,
    /// pas de silence avant (horloge monotone)
    pub apres: f64,
}

impl Auto {
    pub fn new(t: f64, silence: Box<dyn Silence>) -> Auto {
        Auto {
            inhibe: Box::new(crate::avis::inhibe), sorties: Box::new(bureau::sorties), silence, ecrans: Ecrans::default(), jeu: false,
            leve: false, ecran: None, joue: false, secteur: true, vu: t, date: None, son_pour: None, son_essais: 0, essais: 0,
            raison: None, laisse: false, apres: 0.0,
        }
    }

    /// Applique ce qu'il faut et rend les secondes jusqu'à la prochaine échéance (début ou fin d'un cours…).
    pub fn passer(&mut self, etat: Option<&Val>, emploi: &Emploi, t: f64, n: Quand) -> Option<f64> {
        let r = reglages();
        self.leve = false;
        if let Some(e) = etat {
            self.jeu = e.get("game").and_then(|g| g.get("active")).is_some_and(Val::vrai);
            self.secteur = e.get("on_ac").is_some_and(Val::vrai);
            self.joue = e.get("mode").and_then(Val::texte) == Some("BEAST") || e.get("egpu_enabled").is_some_and(Val::vrai);
            let date = e.get("time").cloned();
            if self.date.is_none() || date != self.date {
                (self.date, self.vu) = (date, t);
            }
        }
        let mut echeances = Vec::new();
        // horloge sans la veille : un réveil ne coupe pas une partie
        let patience = if etat.is_some() { FIGE } else { REPOS };
        if t - self.vu >= patience {
            self.jeu = false;
        } else if self.jeu && etat.is_none() {
            echeances.push(self.vu + patience - t);
        }
        self.jeu &= r.jeu;
        let (mut cours, mut ouvert) = (None, false);
        if r.cours {
            let (p, o) = (periodes(&emploi.seances), rappels(&emploi.seances, emploi.rappel));
            let dans = |(b, e): &(Quand, Quand)| *b <= n && n < *e;
            cours = p.iter().find(|x| dans(x)).map(|(b, _)| b.iso());
            ouvert = cours.is_some() && o.iter().any(dans);
            let ici = n.instant();
            let dans_un_cours = |x: Quand| p.iter().any(|(d, f)| *d < x && x < *f);
            echeances.extend(p.iter().flat_map(|(b, e)| [*b, *e])
                .chain(o.iter().flat_map(|(b, e)| [*b, *e]).filter(|x| dans_un_cours(*x)))
                .filter(|x| *x > n).map(|x| x.instant() - ici));
        }
        // disque plein ou protégé : rien n'a été noté, donc rien n'a été coupé
        let _ = self.son(cours.clone().filter(|_| r.son), (n.0.div_euclid(JOUR), self.secteur), t);
        echeances.extend(self.ecrans.suivre(t, &*self.sorties));
        let mut ecran = self.ecrans.dessus.clone().filter(|_| !self.joue && r.ecran);
        if ecran != self.ecran {
            self.retenir(self.jeu || cours.is_some());
            self.ecran = ecran.clone();
        }
        if ecran.as_ref().is_some_and(|e| Ecrans::laisses().contains(e)) {
            ecran = None;
        }
        let raison = if self.jeu { Some(Raison::Jeu) } else if cours.is_some() { Some(Raison::Cours) } else { ecran.as_ref().map(|_| Raison::Ecran) };
        self.taire(raison, ouvert && !self.jeu && ecran.is_none(), t);
        pause(self.jeu || (cours.is_some() && !self.secteur));
        if self.apres > t {
            echeances.push(self.apres - t);
        }
        echeances.into_iter().filter(|s| *s > 0.0).min_by(f64::total_cmp)
    }

    /// Un passage au début du cours, un à la fin, et un au changement de chargeur ou de jour pour une sortie absente alors.
    /// PipeWire pas prêt : quelques essais, aux réveils qui ont lieu de toute façon.
    fn son(&mut self, cours: Option<String>, lieu: (i64, bool), t: f64) -> std::io::Result<()> {
        let pour = Some((cours.clone(), cours.is_none().then_some(lieu)));
        if pour != self.son_pour {
            (self.son_pour, self.son_essais) = (pour, ESSAIS);
        }
        if self.son_essais == 0 {
            return Ok(());
        }
        self.son_essais -= 1;
        let fait = match &cours {
            Some(c) => Son::couper(c)?,
            None if !Son::fichier().exists() || Son::rendre()? => Coupe::Rien,
            None => Coupe::Reessayer,
        };
        if !matches!(fait, Coupe::Reessayer) {
            self.son_essais = 0;
        }
        if matches!(fait, Coupe::Fait) && ecrit::etat().join("auto-annonce").exists()
            && dire_une_fois("auto-annonce-son", "Son coupé pendant les cours",
                "La touche de volume le remet ; il revient seul à la fin. Pour le garder : SMOKY Helper, carte « Automatique ».", &[]) {
            self.apres = t + LIRE_AVIS;
        }
        Ok(())
    }

    /// Fin du silence pour un écran : si Smoky avait remis les notifications depuis Plasma, il est retenu. Pas de conclusion si un
    /// jeu ou un cours est aussi en jeu, ou si Plasma a été relancé entre-temps.
    fn retenir(&mut self, autre: bool) {
        if let Some(e) = &self.ecran
            && !autre && self.raison == Some(Raison::Ecran) && self.silence.pris() && self.silence.meme_plasma() && (self.inhibe)() == Some(false) {
            Ecrans::laisser(e);
        }
    }

    fn taire(&mut self, raison: Option<Raison>, ouvert: bool, t: f64) {
        if raison.is_some() && self.silence.perdu() {
            self.silence.rendre();
            (self.essais, self.apres) = (0, 0.0);
        }
        let Some(raison) = raison else {
            self.silence.rendre();
            (self.essais, self.laisse, self.apres) = (0, false, 0.0);
            return;
        };
        if self.silence.pris() {
            if ouvert {
                self.laisse = (self.inhibe)() == Some(false);
                self.silence.rendre();
                self.leve = true;
            }
        } else if !ouvert && !self.laisse && self.essais < ESSAIS && t >= self.apres {
            if raison.annoncer() {
                self.apres = t + LIRE_AVIS;
            } else if self.silence.prendre(raison.textes().0) {
                (self.essais, self.raison) = (0, Some(raison));
                println!("SMOKY notify : notifications en silence ({})", raison.textes().1);
            } else {
                (self.essais, self.apres) = (self.essais + 1, t + ENCORE);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn numeros_de_wpctl() {
        let l = " │  *   57. alsa.hp   [vol: 0.45]\n │      x58. hdmi [vol]\n │ 9. hdmi-2 [vol]\n 60. hdmi";
        assert_eq!(numero_de(l, "alsa.hp").as_deref(), Some("57"));
        assert_eq!(numero_de(l, "hdmi").as_deref(), Some("60"));
        assert_eq!(numero_de(l, "alsa"), None);
        assert_eq!(numero_de("é57. hp", "hp"), None);
    }
}
