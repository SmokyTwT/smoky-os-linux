//! Ce que Helper lit, envoie et lance. Tout ce qui peut attendre (socket, programme) est appelé hors du fil de la fenêtre, avec
//! une durée maximale.

use smoky_session::commande::{commande, lancer};
use smoky_session::ecrit::{self, Objet, config, faire, plein, remplacer, run, t, texte, var};
use smoky_session::temps;
use smokyd::json::{self, Val};
use std::io::{self, Read, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

// ---------------------------------------------------------------- smokyd

const DELAI: Duration = Duration::from_secs(5);
const REPONSE_MAX: usize = 1 << 16;
pub const PAS_DE_REPONSE: &str = "smokyd ne répond pas (systemctl status smokyd)";

/// Un fichier publié dans /run/smoky : un objet, vide s'il est absent ou illisible.
pub fn publie(nom: &str) -> Val {
    Val::Objet(ecrit::objet(&run().join(nom)))
}

fn demander(ordre: &str) -> io::Result<String> {
    let fin = Instant::now() + DELAI;
    let mut s = UnixStream::connect(run().join("control.sock"))?;
    s.set_write_timeout(Some(DELAI))?;
    s.write_all(format!("{ordre}\n").as_bytes())?;
    let (mut lu, mut morceau) = (vec![], [0; 512]);
    while !lu.contains(&b'\n') && lu.len() < REPONSE_MAX {
        let reste = fin.saturating_duration_since(Instant::now());
        if reste.is_zero() {
            return Err(io::ErrorKind::TimedOut.into());
        }
        s.set_read_timeout(Some(reste))?;
        match s.read(&mut morceau)? {
            0 => break,
            n => lu.extend_from_slice(&morceau[..n]),
        }
    }
    Ok(String::from_utf8_lossy(&lu).lines().next().unwrap_or_default().trim().into())
}

/// Une commande de smokyd : `Ok` s'il l'a faite, `Err` avec la raison sinon. La phrase est à montrer telle quelle.
pub fn envoyer(ordre: &str) -> Result<String, String> {
    match demander(ordre) {
        Ok(r) if r == "ok" => Ok(r),
        Ok(r) => match r.strip_prefix("ok ") {
            Some(fait) => Ok(fait.into()),
            None => Err(Some(r.strip_prefix("err ").unwrap_or(&r)).filter(|m| !m.is_empty()).unwrap_or("pas de réponse").into()),
        },
        Err(e) if e.kind() == io::ErrorKind::PermissionDenied => Err("ton compte doit être administrateur (groupe wheel)".into()),
        Err(_) => Err(PAS_DE_REPONSE.into()),
    }
}

/// `systemctl reboot` (ou ce que dit `variable`, dans les tests) : lancé tout de suite, la réponse attendue à part. `Err` : pourquoi
/// le PC ne redémarre pas.
pub fn redemarrer(variable: &str) -> impl FnOnce() -> Result<(), String> + Send + 'static {
    let ligne = var(variable).unwrap_or_else(|| "systemctl reboot".into());
    let argv: Vec<&str> = ligne.split_whitespace().collect();
    let enfant = commande(&argv).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::piped()).spawn();
    move || {
        let s = enfant.map_err(|e| format!("redémarrage impossible : {e}"))?.wait_with_output();
        let s = s.map_err(|e| format!("redémarrage impossible : {e}"))?;
        let dit = String::from_utf8_lossy(&s.stderr);
        let raison = dit.trim().lines().last().unwrap_or("refusé par le système");
        s.status.success().then_some(()).ok_or_else(|| format!("redémarrage impossible : {raison}"))
    }
}

/// Une commande faite dans `duree` secondes ?
fn reussit(argv: &[&str], duree: f64) -> bool {
    lancer(commande(argv), duree).is_ok_and(|s| s.ok)
}

// ---------------------------------------------------------------- écran (KDE)

#[derive(Debug, Clone, PartialEq, Default)]
pub struct Ecran {
    pub actuel: i64,
    pub taux: Vec<i64>,
    pub auto: bool,
}

fn hz_auto() -> PathBuf {
    config().join("smoky/hz-auto")
}

fn arrondi(v: Option<&Val>) -> i64 {
    v.and_then(Val::nombre).unwrap_or(0.0).round_ties_even() as i64
}

/// L'écran du PC, allumé, dans la réponse de kscreen-doctor. Un écran externe n'est jamais réglé ici.
fn ecran_du_pc() -> Option<Val> {
    let s = lancer(commande(&["kscreen-doctor", "-j"]), 5.0).ok()?;
    let interne = |o: &&Val| {
        let nom = texte(o.get("name"));
        plein(o.get("connected")) && plein(o.get("enabled")) && smoky_session::bureau::INTERNES.iter().any(|p| nom.starts_with(p))
    };
    json::lire(&s.texte)?.get("outputs")?.liste().iter().find(interne).cloned()
}

/// Son mode actuel, puis tous ceux de la même taille.
fn modes(o: &Val) -> Option<(&Val, Vec<&Val>)> {
    let tous = o.get("modes")?.liste();
    let courant = tous.iter().find(|m| texte(m.get("id")) == texte(o.get("currentModeId")))?;
    Some((courant, tous.iter().filter(|m| m.get("size") == courant.get("size")).collect()))
}

pub fn lire_ecran() -> Ecran {
    let auto = !std::fs::read_to_string(hz_auto()).is_ok_and(|t| t.trim().to_lowercase() == "non");
    let o = ecran_du_pc();
    let Some((courant, memes)) = o.as_ref().and_then(modes) else { return Ecran { auto, ..Default::default() } };
    let mut taux: Vec<i64> = memes.iter().map(|m| arrondi(m.get("refreshRate"))).filter(|r| *r >= 48).collect();
    taux.sort();
    taux.dedup();
    Ecran { actuel: arrondi(courant.get("refreshRate")), taux, auto }
}

/// Un choix à la main (`Some`) garde l'écran à cette fréquence ; `None` : automatique, `voulu` tout de suite puis smoky-session au
/// fil du chargeur. Rend ce qu'il faut dire, et si c'est fait.
pub fn regler_ecran(choix: Option<i64>, voulu: i64) -> Result<String, String> {
    let garde = remplacer(&hz_auto(), if choix.is_none() { "oui\n" } else { "non\n" });
    let pose = || {
        let o = ecran_du_pc()?;
        let (_, memes) = modes(&o)?;
        let ecart = |m: &Val| (m.get("refreshRate").and_then(Val::nombre).unwrap_or(0.0) - voulu as f64).abs();
        let cible = memes.into_iter().min_by(|a, b| ecart(a).total_cmp(&ecart(b)))?;
        let ordre = format!("output.{}.mode.{}", texte(o.get("name")), texte(cible.get("id")));
        reussit(&["kscreen-doctor", &ordre], 10.0).then(|| arrondi(cible.get("refreshRate")))
    };
    let Some(hz) = pose() else { return Err("fréquence d'écran non modifiable ici".into()) };
    let fait = if choix.is_none() { "écran automatique : 60 Hz sur batterie, 120 Hz sur secteur".into() } else { format!("écran à {hz} Hz") };
    garde.map(|()| fait.clone()).map_err(|e| format!("{fait}, mais choix non enregistré : {e}"))
}

// ---------------------------------------------------------------- outils du système

/// Variable d'environnement (tests), sinon l'outil de l'image
fn outil(variable: &str, defaut: &str) -> String {
    var(variable).unwrap_or_else(|| defaut.into())
}

fn etat_outil(cmd: &str, connus: &[&str], defaut: &str) -> String {
    let lu = lancer(commande(&[cmd, "etat"]), 5.0).map(|s| s.texte.trim().to_string()).unwrap_or_default();
    if connus.contains(&lu.as_str()) { lu } else { defaut.into() }
}

fn police() -> String {
    outil("SMOKY_POLICE_CMD", "/usr/libexec/smoky/police")
}

pub fn lire_police() -> String {
    etat_outil(&police(), &["maquette", "fumee", "liquide", "classique"], "classique")
}

pub fn regler_police(choix: &str) -> Result<String, String> {
    if reussit(&[&police(), choix], 30.0) {
        Ok(format!("police {choix} : déconnecte-toi puis reconnecte-toi pour tout redessiner"))
    } else {
        Err("police non modifiée (outil police introuvable)".into())
    }
}

fn animations() -> String {
    outil("SMOKY_ANIMATIONS_CMD", "/usr/libexec/smoky/animations")
}

pub fn lire_animations() -> String {
    etat_outil(&animations(), &["normales", "reduites"], "normales")
}

pub fn regler_animations(choix: &str) -> Result<String, String> {
    if reussit(&[&animations(), choix], 15.0) {
        Ok(if choix == "reduites" { "animations réduites" } else { "animations normales" }.into())
    } else {
        Err("réglage des animations impossible (outil introuvable)".into())
    }
}

/// Préréglage des jeux : smoky-jeu l'enregistre et l'applique, Helper montre et transmet.
pub fn lire_prereglage() -> String {
    let lu = std::fs::read_to_string(config().join("smoky/jeu.conf")).unwrap_or_default();
    let choix = lu.lines().find_map(|l| l.trim().strip_prefix("prereglage="));
    choix.filter(|c| ["qualite", "equilibre", "perf"].contains(c)).unwrap_or("jeu").into()
}

pub fn regler_prereglage(nom: &str) -> Result<String, String> {
    if reussit(&[&outil("SMOKY_JEU", "smoky-jeu"), "regler", nom], 5.0) {
        Ok("préréglage enregistré : ferme puis rouvre Steam ou Epic".into())
    } else {
        Err("préréglage non enregistré".into())
    }
}

/// Le rapport de diagnostic (lecture seule) : son chemin, écrit en dernière ligne.
pub fn rapport() -> Option<String> {
    let s = lancer(commande(&[&outil("SMOKY_DIAG_CMD", "/usr/libexec/smoky/diag")]), 180.0).ok().filter(|s| s.ok)?;
    s.texte.trim().lines().last().map(String::from).filter(|l| !l.is_empty())
}

pub fn maison() -> String {
    var("HOME").unwrap_or_else(|| "/".into())
}

// ---------------------------------------------------------------- versions et nouveautés

/// « SMOKY OS 0.48 (Fedora 44) » ou « 0.48 » → [0, 48] ; vide si aucun numéro.
pub fn numero(t: &str) -> Vec<u64> {
    for bout in t.split(|c: char| !c.is_ascii_digit() && c != '.') {
        for suite in bout.split("..") {
            let n: Vec<u64> = suite.trim_matches('.').split('.').filter_map(|x| x.parse().ok()).collect();
            if n.len() > 1 {
                return n;
            }
        }
    }
    vec![]
}

fn en_texte(n: &[u64]) -> String {
    n.iter().map(u64::to_string).collect::<Vec<_>>().join(".")
}

pub fn version_os() -> String {
    let lu = std::fs::read_to_string(var("SMOKY_OS_RELEASE").unwrap_or_else(|| "/etc/os-release".into())).unwrap_or_default();
    lu.lines().find_map(|l| l.strip_prefix("PRETTY_NAME=")).map_or("SMOKY OS".into(), |v| v.trim().trim_matches('"').into())
}

#[derive(Debug, Clone, PartialEq)]
pub struct Version {
    pub version: String,
    pub points: Vec<String>,
}

fn vues() -> PathBuf {
    config().join("smoky/nouveautes-vues")
}

fn liste(f: &Path) -> Vec<Val> {
    match std::fs::read_to_string(f).ok().and_then(|t| json::lire(&t)) {
        Some(Val::Liste(l)) => l,
        _ => vec![],
    }
}

/// Ce qui a changé depuis la dernière version lue : trois versions au plus ; la dernière seule la première fois.
pub fn nouveautes(version_os: &str) -> Vec<Version> {
    let actuelle = numero(version_os);
    let vue = std::fs::read_to_string(vues()).ok().map(|t| numero(&t)).filter(|n| !n.is_empty());
    let mut l: Vec<(Vec<u64>, Version)> = liste(Path::new(&outil("SMOKY_NOUVEAUTES", "/usr/share/smoky/nouveautes.json")))
        .iter()
        .map(|e| {
            let version = texte(e.get("version"));
            let points = e.get("points").map(Val::liste).unwrap_or_default().iter().map(|p| texte(Some(p))).collect();
            (numero(&version), Version { version, points })
        })
        .filter(|(n, _)| !n.is_empty() && *n <= actuelle && vue.as_ref().is_none_or(|v| n > v))
        .collect();
    l.sort_by(|a, b| b.0.cmp(&a.0));
    l.truncate(if vue.is_none() { 1 } else { 3 });
    l.into_iter().map(|(_, v)| v).collect()
}

/// « Compris » : la carte ne revient qu'à la prochaine mise à jour.
pub fn nouveautes_lues(version_os: &str) -> io::Result<()> {
    match numero(version_os) {
        n if n.is_empty() => Ok(()),
        n => remplacer(&vues(), &(en_texte(&n) + "\n")),
    }
}

// ---------------------------------------------------------------- parcours « À essayer »
// Même fichier que essais.py, gardé pour le rapport de diagnostic.

#[derive(Debug, Clone, PartialEq)]
pub struct Essai {
    pub id: String,
    pub titre: String,
    pub comment: String,
    /// vide, « ok » ou « probleme »
    pub etat: String,
}

fn reponses() -> PathBuf {
    config().join("smoky/essais.json")
}

/// Ce qui n'est pas encore essayé d'abord. Une réponse donnée avant une nouvelle version de la fonction est à refaire.
pub fn essais() -> Vec<Essai> {
    let rep = Val::Objet(ecrit::objet(&reponses()));
    let mut l: Vec<Essai> = liste(Path::new(&outil("SMOKY_ESSAIS", "/usr/share/smoky/essais.json")))
        .iter()
        .filter(|e| e.get("id").is_some() && e.get("titre").is_some())
        .map(|e| {
            let champ = |c: &str| texte(e.get(c));
            let r = rep.get(&champ("id"));
            let lu = |c: &str| texte(r.and_then(|r| r.get(c)));
            let perime = numero(&lu("version")) < numero(&champ("depuis"));
            let etat = if perime { String::new() } else { lu("etat") };
            Essai { id: champ("id"), titre: champ("titre"), comment: champ("comment"), etat }
        })
        .collect();
    l.sort_by_key(|e| !e.etat.is_empty());
    l
}

pub fn marquer(id: &str, etat: &str, version_os: &str) -> io::Result<()> {
    let mut rep: Objet = ecrit::objet(&reponses());
    if etat.is_empty() {
        rep.remove(id);
    } else {
        let quand = temps::maintenant().iso()[..16].replace('T', " ");
        rep.insert(id.into(), faire([("etat", t(etat)), ("quand", t(quand)), ("version", t(en_texte(&numero(version_os))))]));
    }
    remplacer(&reponses(), &ecrit::json_indente(&Val::Objet(rep)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn numeros() {
        for (t, n) in [
            ("SMOKY OS 0.48 (Fedora 44)", vec![0, 48]),
            ("0.48", vec![0, 48]),
            ("Fedora 44, v1.2.3.", vec![1, 2, 3]),
            ("1.00", vec![1, 0]),
            ("44", vec![]),
            ("...", vec![]),
            ("", vec![]),
        ] {
            assert_eq!(numero(t), n, "{t}");
        }
        assert!(numero("1.10") > numero("1.9") && numero("1.2") > numero(""));
    }
}
