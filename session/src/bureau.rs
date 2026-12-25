//! Le bureau suit le mode et le chargeur : fond, thème, écran de verrouillage, fréquence de l'écran, effets de KWin, indexation.
//! Un choix personnel (fond, thème, fréquence) n'est jamais touché.

use crate::avis::Avis;
use crate::commande::{Echec, commande, lancer};
use crate::ecrit::{self, var};
use smokyd::json::{self, Val};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

fn dire(t: &str) {
    println!("SMOKY notify : {t}");
}

fn source(secteur: bool) -> &'static str {
    if secteur { "secteur" } else { "batterie" }
}

/// KWin et Plasma se joignent par l'affichage Wayland, même si le service a démarré avant qu'il soit connu.
fn de_session(mut c: Command) -> Command {
    let d = ecrit::session();
    if var("WAYLAND_DISPLAY").is_none() {
        let mut noms: Vec<String> = fs::read_dir(&d).into_iter().flatten().flatten().map(|e| e.file_name().to_string_lossy().into_owned())
            .filter(|n| n.strip_prefix("wayland-").is_some_and(|r| r.len() == 1 && r.as_bytes()[0].is_ascii_digit())).collect();
        noms.sort();
        if let Some(n) = noms.first() {
            c.env("WAYLAND_DISPLAY", n);
        }
    }
    c.env("XDG_RUNTIME_DIR", d);
    c
}

/// Valeurs de `cle` dans les groupes choisis d'un fichier de réglages de KDE.
fn lire_kde(f: &Path, groupe: impl Fn(&str) -> bool, cle: &str) -> Vec<String> {
    let mut dedans = false;
    let mut v = Vec::new();
    for l in fs::read_to_string(f).unwrap_or_default().lines() {
        if l.starts_with('[') {
            dedans = groupe(l.trim_end());
        } else if dedans && let Some(x) = l.strip_prefix(cle).and_then(|x| x.strip_prefix('=')) {
            v.push(x.trim().to_string());
        }
    }
    v
}

// ---------------------------------------------------------------- fonds et thème
fn fonds() -> PathBuf {
    var("SMOKY_WALLPAPERS").unwrap_or_else(|| "/usr/share/wallpapers".into()).into()
}

/// Fond SMOKY (hors BEAST, BEAST) : le chrome liquide sombre, seul fond SMOKY depuis la v0.86.
const LIQUIDE: [&str; 2] = ["SmokyLiquide", "SmokyLiquideBeast"];
/// Fonds retirés de l'image en v0.86 : un compte resté dessus afficherait un fond vide, il passe au chrome liquide.
const ANCIENS: [&str; 4] = ["Smoky", "SmokyBraise", "SmokyChrome", "SmokyFumee"];

/// Fond SMOKY pour ce mode, ou None si un des fonds n'en est pas un (choix personnel, jamais touché).
fn fond_voulu(noms: &[Option<String>], mode: &str) -> Option<&'static str> {
    let smoky = |n: &Option<String>| n.as_deref().is_some_and(|n| LIQUIDE.contains(&n) || ANCIENS.contains(&n));
    (!noms.is_empty() && noms.iter().all(smoky)).then_some(LIQUIDE[usize::from(mode == "BEAST")])
}

fn chemin(image: &str) -> &str {
    image.strip_prefix("file://").unwrap_or(image).trim_end_matches('/')
}

/// Session « SMOKY (léger) » : smoky-bureau change lui-même son fond, et les réglages de Plasma restent tels quels.
fn session_legere() -> bool {
    var("SMOKY_LEGER").is_some()
}

/// Fond de chaque bureau assorti au mode. true s'il a été changé.
pub fn fond(mode: &str) -> bool {
    if session_legere() {
        return false;
    }
    let d = fonds();
    let noms: Vec<Option<String>> = lire_kde(&ecrit::config().join("plasma-org.kde.plasma.desktop-appletsrc"),
        |g| g.ends_with("[Wallpaper][org.kde.image][General]"), "Image").iter()
        .map(|i| Path::new(chemin(i)).strip_prefix(&d).ok()?.iter().next().map(|n| n.to_string_lossy().into_owned())).collect();
    let Some(voulu) = fond_voulu(&noms, mode) else { return false };
    if noms.iter().all(|n| n.as_deref() == Some(voulu)) {
        return false;
    }
    lancer(commande(&["plasma-apply-wallpaperimage", &d.join(voulu).to_string_lossy()]), 20.0).is_ok_and(|s| s.ok)
}

/// Écran de verrouillage assorti au bureau (même paire de fonds) ; un fond choisi par l'utilisateur est laissé.
pub fn verrouillage(mode: &str) -> Option<&'static str> {
    if session_legere() {
        return None; // réglage partagé avec Plasma
    }
    let image = lire_kde(&ecrit::config().join("kscreenlockerrc"), |g| g == "[Greeter][Wallpaper][org.kde.image][General]", "Image")
        .into_iter().next().filter(|i| !i.is_empty());
    let nom = image.map_or_else(|| LIQUIDE[0].to_string(), |i| chemin(&i).rsplit('/').next().unwrap_or_default().to_string());
    let voulu = fond_voulu(&[Some(nom.clone())], mode).filter(|v| *v != nom)?;
    let kwrite = var("SMOKY_KWRITECONFIG").unwrap_or_else(|| "kwriteconfig6".into());
    let image = format!("file://{}/", fonds().join(voulu).display());
    lancer(commande(&[&kwrite, "--file", "kscreenlockerrc", "--group", "Greeter", "--group", "Wallpaper", "--group", "org.kde.image",
        "--group", "General", "--key", "Image", &image]), 10.0).ok().map(|_| voulu)
}

/// Barre et dock en braise en BEAST, chrome sinon ; seulement si un des deux thèmes SMOKY est actif.
pub fn theme(mode: &str) -> Option<&'static str> {
    if session_legere() {
        return None;
    }
    let voulu = if mode == "BEAST" { "smoky-braise" } else { "smoky" };
    let actuel = lire_kde(&ecrit::config().join("plasmarc"), |g| g == "[Theme]", "name").into_iter().next().unwrap_or_else(|| "smoky".into());
    if !["smoky", "smoky-braise"].contains(&actuel.as_str()) || actuel == voulu {
        return None;
    }
    let outil = var("SMOKY_APPLY_THEME").unwrap_or_else(|| "plasma-apply-desktoptheme".into());
    let mut argv: Vec<&str> = outil.split_whitespace().collect();
    argv.push(voulu);
    lancer(de_session(commande(&argv)), 30.0).ok().map(|_| voulu)
}

// ---------------------------------------------------------------- fréquence de l'écran
/// Résultat du dernier réglage : rien (choix de Smoky), l'écran n'a pas répondu, ou le taux posé.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Taux {
    Choix,
    Echec,
    Pose(i64),
}

pub const INTERNES: [&str; 3] = ["eDP", "LVDS", "DSI"];

fn kscreen(arg: &str) -> Result<crate::commande::Sortie, Echec> {
    let c = var("SMOKY_KSCREEN_CMD").unwrap_or_else(|| "kscreen-doctor".into());
    lancer(de_session(commande(&[&c, arg])), 10.0)
}

/// Écrans vus par KWin (kscreen-doctor -j), ou None.
pub fn sorties() -> Option<Vec<Val>> {
    let raison = match kscreen("-j") {
        Ok(s) => match json::lire(&s.texte) {
            Some(v @ Val::Objet(_)) => return Some(v.get("outputs").map(Val::liste).unwrap_or_default().iter().filter(|o| matches!(o, Val::Objet(_))).cloned().collect()),
            _ => "réponse illisible",
        },
        Err(Echec::Absent) => "kscreen-doctor introuvable",
        Err(Echec::Delai) => "pas de réponse",
    };
    dire(&format!("écran illisible ({raison})"));
    None
}

/// Met l'écran interne au mode de même taille le plus proche de `hz`. Le taux obtenu, ou None.
fn poser_taux(hz: i64) -> Option<i64> {
    let ecrans = sorties()?;
    let Some(o) = ecrans.iter().find(|o| ecrit::plein(o.get("connected")) && ecrit::plein(o.get("enabled"))
        && INTERNES.iter().any(|p| ecrit::texte(o.get("name")).starts_with(p))) else {
        dire("écran interne introuvable");
        return None;
    };
    let modes = o.get("modes").map(Val::liste).unwrap_or_default();
    let id = |m: &Val| ecrit::texte(m.get("id"));
    let taux = |m: &Val| m.get("refreshRate").and_then(Val::nombre).unwrap_or(0.0);
    let actuel = modes.iter().find(|m| id(m) == ecrit::texte(o.get("currentModeId")))?;
    let ecart = |m: &Val| (taux(m) - hz as f64).abs();
    let cible = modes.iter().filter(|m| m.get("size") == actuel.get("size")).min_by(|a, b| ecart(a).total_cmp(&ecart(b)))?;
    let obtenu = Some(taux(cible).round_ties_even() as i64);
    if id(cible) == id(actuel) {
        return obtenu;                          // déjà bon
    }
    match kscreen(&format!("output.{}.mode.{}", ecrit::texte(o.get("name")), id(cible))) {
        Ok(s) if s.ok => obtenu,
        Ok(s) => {
            let t = if s.erreur.trim().is_empty() { s.texte } else { s.erreur };
            dire(&format!("kscreen-doctor a refusé ({})", t.trim().chars().take(200).collect::<String>()));
            None
        }
        Err(_) => {
            dire("écran sans réponse");
            None
        }
    }
}

fn reglage_hz() -> PathBuf {
    ecrit::config().join("smoky/hz-auto")
}

/// Taux choisi depuis la tuile Écran (« smokyctl centre hz », effacé avec la session) : (toujours valable ?, taux de Helper à
/// rendre). Fini dès que le chargeur change ou que Helper choisit.
fn provisoire(secteur: bool) -> (bool, Option<i64>) {
    let f = ecrit::session().join("smoky-notify/hz");
    if !f.exists() {
        return (false, None);
    }
    let d = Val::Objet(ecrit::objet(&f));
    let date = ecrit::date(&reglage_hz()).unwrap_or(0).to_string();
    let meme_reglage = d.get("reglage") == Some(&Val::Nombre(date));
    if meme_reglage && d.get("secteur") == Some(&Val::Bool(secteur)) {
        return (true, None);
    }
    let _ = fs::remove_file(&f);
    let avant = d.get("avant").filter(|v| matches!(v, Val::Nombre(_))).and_then(|v| ecrit::texte(Some(v)).parse().ok());
    (false, avant.filter(|_| meme_reglage))
}

/// Réglage « oui / non » d'une ligne ; oui par défaut.
fn active(f: &Path) -> bool {
    fs::read_to_string(f).map_or(true, |t| t.trim().to_lowercase() != "non")
}

/// 60 Hz sur batterie en SILENT, 120 Hz sinon : moins de travail pour l'écran et le GPU intégré. Rien si Smoky a choisi 60 ou
/// 120 Hz dans Helper ; un choix fait depuis la tuile du centre de contrôle tient tant que le chargeur ne change pas.
pub fn frequence(mode: &str, secteur: bool) -> Taux {
    let (garde, rendre) = provisoire(secteur);
    if garde {
        return Taux::Choix;
    }
    if !active(&reglage_hz()) {
        return rendre.filter(|hz| *hz != 0).and_then(poser_taux).map_or(Taux::Choix, Taux::Pose);
    }
    let obtenu = poser_taux(if mode == "SILENT" && !secteur { 60 } else { 120 });
    let t = obtenu.map_or_else(|| "?".into(), |h| h.to_string());
    dire(&format!("écran {t} Hz (mode {mode}, {})", source(secteur)));
    obtenu.map_or(Taux::Echec, Taux::Pose)
}

// ---------------------------------------------------------------- effets de KWin
/// Commande qdbus de Qt 6 selon la distribution (Fedora 44 n'a que « qdbus-qt6 », mesuré sur le Z13 en v0.90).
fn qdbus() -> Option<String> {
    use std::os::unix::fs::PermissionsExt;
    let executable = |p: &PathBuf| fs::metadata(p).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0);
    var("SMOKY_QDBUS_CMD").or_else(|| {
        let dossiers = var("PATH").unwrap_or_else(|| "/usr/bin:/bin".into());
        ["qdbus6", "qdbus-qt6", "qdbus"].iter().find_map(|n| std::env::split_paths(&dossiers).map(|d| d.join(n)).find(executable))
            .map(|p| p.to_string_lossy().into_owned())
    })
}

/// SILENT sur batterie : flou et contraste coupés (KWin redessine moins, le GPU intégré se repose) ; ils reviennent sur secteur
/// et en BEAST. « non » dans ~/.config/smoky/effets-auto le désactive. None : désactivé, ou KWin injoignable.
pub fn effets(mode: &str, secteur: bool) -> Option<&'static str> {
    if !active(&ecrit::config().join("smoky/effets-auto")) {
        return None;
    }
    let leger = mode == "SILENT" && !secteur;
    let Some(q) = qdbus() else {
        dire("effets inchangés (qdbus introuvable : ni qdbus6, ni qdbus-qt6, ni qdbus)");
        return None;
    };
    let methode = if leger { "org.kde.kwin.Effects.unloadEffect" } else { "org.kde.kwin.Effects.loadEffect" };
    let mut ok = true;
    for e in ["blur", "contrast"] {             // flou et contraste derrière les panneaux : le plus coûteux
        ok &= lancer(de_session(commande(&[&q, "org.kde.KWin", "/Effects", methode, e])), 10.0).is_ok_and(|s| s.ok);
    }
    let etat = if leger { "allégés" } else { "complets" };
    dire(&format!("effets {} (mode {mode}, {})", if ok { etat } else { "inchangés (KWin injoignable)" }, source(secteur)));
    ok.then_some(etat)
}

// ---------------------------------------------------------------- indexation des fichiers (Baloo)
fn baloo(action: &str) -> Result<crate::commande::Sortie, Echec> {
    let mut c = de_session(commande(&[&var("SMOKY_BALOOCTL").unwrap_or_else(|| "balooctl6".into()), action]));
    c.env("LC_ALL", "C.UTF-8").env("LANGUAGE", "en");
    lancer(c, 10.0)
}

/// État de Baloo en minuscules (« … suspended … »), ou None s'il est désactivé ou absent.
fn etat_indexation() -> Option<String> {
    let s = baloo("status").ok().filter(|s| s.ok)?;
    let t = (s.texte + &s.erreur).to_lowercase();
    (!["disabled", "désactivé", "not running"].iter().any(|m| t.contains(m))).then_some(t)
}

/// En pause sur batterie, reprise sur secteur ; rien si Baloo est désactivé ou absent.
pub fn indexation(secteur: bool) -> Option<&'static str> {
    etat_indexation()?;
    baloo(if secteur { "resume" } else { "suspend" }).ok().map(|_| if secteur { "reprise" } else { "pause" })
}

/// Jeu sur secteur : indexation en pause. Une pause demandée par Smoky avant le jeu n'est pas à nous, donc pas levée à la fin ;
/// celle de la batterie (`rebranche` : le chargeur revient pendant le jeu) l'aurait été.
pub fn indexation_en_jeu(avis: &mut Avis, rebranche: bool) {
    let Some(etat) = etat_indexation() else { return };
    if rebranche || (!etat.contains("suspend") && indexation(false).is_some()) {
        avis.nouveau("indexation", Val::Bool(true));
    }
}
