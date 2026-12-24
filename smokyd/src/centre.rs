//! Centre de contrôle de la barre du haut (`smokyctl centre …`) : lecture et réglages, dans la session, sans droits
//! administrateur. Remplace le script Python du même nom, relancé toutes les 3 s panneau ouvert et à chaque
//! toucher ou cran de glissière.
//!
//! Une action répond « ok », ou « err <phrase à montrer telle quelle> » (code 1). Dans l'état, ce qui n'existe pas ou ne
//! répond pas porte « present: false » et sa « raison » en quelques mots. Chaque commande est coupée au bout de quelques
//! secondes et l'état les lance en même temps : un service muet ne retarde ni ne bloque les autres tuiles.

use crate::json::{self, Val};
use crate::top::texte_json;
use std::fs;
use std::io::Read;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant, UNIX_EPOCH};

pub const AIDE: &str = "\
SMOKY OS — centre de contrôle (barre du haut) : lecture et réglages, sans droits administrateur.

    smokyctl centre etat            JSON : Wi-Fi, Bluetooth, luminosité, fréquence d'écran, son
    smokyctl centre wifi on|off     NetworkManager (nmcli)
    smokyctl centre bt on|off       BlueZ (bluetoothctl ; rfkill débloqué si besoin)
    smokyctl centre son <0-100>     volume de la sortie son par défaut (PipeWire, wpctl ; 0 = coupé)
    smokyctl centre muet on|off     coupe / rend le son sans toucher au volume (tuile Son) ; rendu à un volume nul → 30 %
    smokyctl centre lum <0-100>     luminosité de l'écran via logind (autorisé pour l'utilisateur de la session)
    smokyctl centre hz <n>          fréquence d'écran jusqu'au prochain branchement ou débranchement du chargeur, puis
                                    l'automatique (ou le choix fait dans SMOKY Helper) revient seul (smoky-notify)
    smokyctl centre tourner [sens]  tourne l'écran d'un quart de tour (ou vers paysage|portrait|inverse|portrait-inverse) ;
                                    l'écran tactile et le stylet suivent (KWin). Le noyau ne voit pas le mode tablette du
                                    Z13 : la rotation automatique de KDE ne se déclenche jamais.
    smokyctl centre helper          ouvre SMOKY Helper, détaché du widget
";

const ABSENT: i32 = 127; // commande introuvable
const MUET: i32 = 124; // pas de réponse à temps
const REFUS: i32 = 1;
const SORTIE_SON: &str = "@DEFAULT_AUDIO_SINK@";

extern "C" {
    fn getuid() -> u32;
    fn setsid() -> i32;
}

/// Secondes laissées à chaque commande.
fn delai() -> f64 {
    std::env::var("SMOKY_CENTRE_DELAI").ok().and_then(|v| v.parse().ok()).filter(|v| (0.0..=60.0).contains(v)).unwrap_or(4.0)
}

/// Lance une commande (liste d'arguments, jamais de shell) : son code et sa sortie, ABSENT, ou MUET si elle est coupée.
fn run_en(cmd: &[&str], secondes: f64) -> (i32, String) {
    let fin = Instant::now() + Duration::from_secs_f64(secondes);
    let lance = Command::new(cmd[0]).args(&cmd[1..]).env("LC_ALL", "C").stdout(Stdio::piped()).stderr(Stdio::null()).spawn();
    let Ok(mut p) = lance else { return (ABSENT, String::new()) };
    let Some(mut tube) = p.stdout.take() else { return (ABSENT, String::new()) };
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let mut b = Vec::new();
        let _ = tube.read_to_end(&mut b);
        let _ = tx.send(b);
    });
    if let Ok(b) = rx.recv_timeout(secondes_restantes(fin)) {
        if let Some(code) = attendre(&mut p, fin) {
            return (code, String::from_utf8_lossy(&b).into_owned());
        }
    }
    let _ = p.kill(); // pas de wait : bloquée dans un pilote, elle nous bloquerait aussi
    (MUET, String::new())
}

fn secondes_restantes(fin: Instant) -> Duration {
    fin.saturating_duration_since(Instant::now())
}

/// Code de sortie, ou None si la commande tourne encore à l'échéance. -1 : tuée par un signal.
fn attendre(p: &mut std::process::Child, fin: Instant) -> Option<i32> {
    let mut pause = Duration::from_micros(200);
    loop {
        match p.try_wait() {
            Ok(Some(s)) => return Some(s.code().unwrap_or(-1)),
            Err(_) => return Some(-1),
            Ok(None) if Instant::now() >= fin => return None,
            Ok(None) => thread::sleep(pause),
        }
        pause = (pause * 2).min(Duration::from_millis(20));
    }
}

fn run(cmd: &[&str]) -> (i32, String) {
    run_en(cmd, delai())
}

/// Pourquoi une tuile n'a rien à régler, en 20 caractères au plus (elle ne coupe pas son texte). Sans accolade finale.
fn absent(rc: i32, sinon: &str) -> String {
    let raison = match rc {
        ABSENT => "non installé",
        MUET => "pas de réponse",
        _ => sinon,
    };
    format!("{{\"present\": false, \"raison\": \"{}\"", raison)
}

/// Le nom d'un réseau dans la liste de nmcli, où « : » et « \ » sont précédés de « \ ».
fn sans_echappement(s: &str) -> String {
    let mut o = String::new();
    let mut c = s.chars();
    while let Some(x) = c.next() {
        o.push(if x == '\\' { c.next().unwrap_or(x) } else { x });
    }
    o
}

fn wifi() -> String {
    let (rc, out) = run(&["nmcli", "-t", "-f", "WIFI-HW,WIFI", "general"]);
    if rc != 0 {
        return absent(rc, "indisponible") + "}";
    }
    let (materiel, radio) = out.trim().rsplit_once(':').unwrap_or(("", out.trim()));
    if materiel == "missing" {
        return absent(0, "aucune carte Wi-Fi") + "}";
    }
    let on = radio == "enabled" && materiel != "disabled"; // « disabled » : interrupteur matériel
    let mut ssid = String::new();
    if on {
        // --rescan no : sans lui, nmcli relance une recherche des réseaux et attend sa fin (plusieurs secondes, radio
        // occupée) dès que la liste a plus de 30 s ; le réseau utilisé est toujours dans la liste en mémoire
        let (_, liste) = run(&["nmcli", "-t", "-f", "ACTIVE,SSID", "device", "wifi", "list", "--rescan", "no"]);
        ssid = liste.lines().find_map(|l| l.strip_prefix("yes:")).map(sans_echappement).unwrap_or_default();
    }
    format!("{{\"present\": true, \"on\": {}, \"ssid\": {}}}", on, texte_json(&ssid))
}

fn bluetooth() -> String {
    let (rc, out) = run(&["bluetoothctl", "show"]);
    if rc == ABSENT || rc == MUET || !out.contains("Controller") {
        return absent(rc, "aucun adaptateur") + "}";
    }
    let on = out.contains("Powered: yes");
    let mut appareil = String::new();
    if on {
        let (_, liste) = run(&["bluetoothctl", "devices", "Connected"]);
        // « Device AA:BB:CC:DD:EE:FF Nom de l'appareil »
        let noms: Vec<&str> = liste.lines().filter_map(|l| l.strip_prefix("Device ")?.split_once(' ')).map(|(_, n)| n).collect();
        if let Some(n) = noms.first() {
            appareil = n.to_string();
            if noms.len() > 1 {
                appareil += &format!(" +{}", noms.len() - 1);
            }
        }
    }
    format!("{{\"present\": true, \"on\": {}, \"device\": {}}}", on, texte_json(&appareil))
}

/// (nom, valeur, maximum) du premier rétroéclairage d'écran lisible.
fn retroeclairage() -> Option<(String, i64, i64)> {
    let base = std::env::var("SMOKY_SYSFS_ROOT").unwrap_or_default() + "/sys/class/backlight";
    let mut d: Vec<PathBuf> = fs::read_dir(base).ok()?.flatten().map(|e| e.path()).collect();
    d.sort();
    d.iter().find_map(|d| {
        let lit = |f: &str| fs::read_to_string(d.join(f)).ok()?.trim().parse::<i64>().ok();
        let (val, max) = (lit("brightness")?, lit("max_brightness")?);
        (max > 0).then_some((d.file_name()?.to_str()?.to_string(), val, max))
    })
}

fn luminosite() -> String {
    let l = retroeclairage();
    let pct = l.as_ref().map_or(0.0, |(_, val, max)| ((val * 100) as f64 / *max as f64).round_ties_even());
    format!("{{\"present\": {}, \"pct\": {}}}", l.is_some(), pct)
}

// ---- écran

struct Mode {
    id: String,
    hz: f64,
    taille: Option<Val>,
}

struct Ecran {
    nom: String,
    rotation: i64,
    modes: Vec<Mode>,
    actuel: usize,
}

impl Ecran {
    /// L'écran du Z13 : le seul que smoky-notify remet à l'automatique.
    fn interne(&self) -> bool {
        est_interne(&self.nom)
    }
    fn hz(&self) -> f64 {
        self.modes[self.actuel].hz
    }
    /// Modes de même définition que l'actuel.
    fn memes(&self) -> impl Iterator<Item = &Mode> {
        self.modes.iter().filter(|m| m.taille == self.modes[self.actuel].taille)
    }
}

fn est_interne(nom: &str) -> bool {
    ["eDP", "LVDS", "DSI"].iter().any(|p| nom.starts_with(p))
}

/// Un écran allumé dont le mode actuel est connu, dans la réponse de kscreen-doctor.
fn ecran(o: &Val) -> Option<Ecran> {
    if !o.get("enabled")?.vrai() {
        return None;
    }
    let id = |v: &Val| match v {
        Val::Texte(t) | Val::Nombre(t) => Some(t.clone()),
        _ => None,
    };
    let modes: Vec<Mode> = o.get("modes")?.liste().iter()
        .filter_map(|m| Some(Mode { id: id(m.get("id")?)?, hz: m.get("refreshRate")?.nombre()?, taille: m.get("size").cloned() }))
        .collect();
    let courant = id(o.get("currentModeId")?)?;
    Some(Ecran {
        nom: o.get("name")?.texte()?.to_string(),
        rotation: o.get("rotation").and_then(Val::nombre).unwrap_or(1.0) as i64,
        actuel: modes.iter().position(|m| m.id == courant)?,
        modes,
    })
}

/// L'écran à régler dans « kscreen-doctor -j ». Celui du Z13 d'abord (eDP) : avec un écran externe branché, la tuile
/// Rotation tournait l'externe (rapport du 16 déc. : DP-1 en rotation 8) et la tuile Écran affichait sa fréquence.
fn choisir_ecran(texte: &str) -> Option<Ecran> {
    let lu = json::lire(texte)?;
    let mut ecrans: Vec<Ecran> = lu.get("outputs")?.liste().iter().filter_map(ecran).collect();
    ecrans.sort_by_key(|e| !e.interne());
    ecrans.into_iter().next()
}

/// L'écran à régler, ou le code de kscreen-doctor s'il n'y en a pas.
fn ecran_actif() -> Result<Ecran, i32> {
    let (rc, out) = run_en(&["kscreen-doctor", "-j"], delai() * 1.5);
    if rc != 0 {
        return Err(rc);
    }
    choisir_ecran(&out).ok_or(0)
}

/// kscreen-doctor -j : rotation 1 = normale, 2 = gauche, 4 = inversée, 8 = droite. (code, nom kscreen, nom montré, sens)
const ROTATIONS: [(i64, &str, &str, &str); 4] = [
    (1, "none", "paysage", "paysage"),
    (2, "left", "portrait", "portrait"),
    (4, "inverted", "paysage inversé", "inverse"),
    (8, "right", "portrait inversé", "portrait-inverse"),
];

fn rotation_suivante(actuelle: i64) -> &'static str {
    let i = ROTATIONS.iter().position(|r| r.0 == actuelle).unwrap_or(0);
    ROTATIONS[(i + 1) % ROTATIONS.len()].1
}

fn tuile_ecran() -> String {
    let e = match ecran_actif() {
        Ok(e) => e,
        Err(rc) => return absent(rc, "indisponible") + "}",
    };
    let mut taux: Vec<i64> = e.memes().map(|m| m.hz.round_ties_even() as i64).collect();
    taux.sort();
    taux.dedup();
    let taux: Vec<String> = taux.iter().map(i64::to_string).collect();
    let orientation = ROTATIONS.iter().find(|r| r.0 == e.rotation).map_or("paysage", |r| r.2);
    let (st, reglage) = (smokyd(), hz_reglage());
    format!(
        "{{\"present\": true, \"output\": {}, \"hz\": {}, \"rates\": [{}], \"rotation\": {}, \"orientation\": \"{}\", \
         \"provisoire\": {}, \"secteur\": {}, \"auto\": {}}}",
        texte_json(&e.nom), e.hz().round_ties_even(), taux.join(", "), e.rotation, orientation,
        hz_provisoire(&st, reglage.1).is_some(), st.get("on_ac").is_some_and(Val::vrai), reglage.0)
}

// ---- fréquence choisie depuis la tuile : dans le dossier d'exécution de smoky-notify (effacé à la fin de la session),
// jamais dans le réglage permanent de Helper (~/.config/smoky/hz-auto). Même format dans session/src/bureau.rs (provisoire).

fn variable(nom: &str) -> Option<PathBuf> {
    std::env::var_os(nom).filter(|v| !v.is_empty()).map(PathBuf::from)
}

fn hz_choisi() -> PathBuf {
    variable("XDG_RUNTIME_DIR").unwrap_or_else(|| format!("/run/user/{}", unsafe { getuid() }).into()).join("smoky-notify/hz")
}

fn lire_json(f: &Path) -> Val {
    fs::read_to_string(f).ok().and_then(|t| json::lire(&t)).unwrap_or(Val::Nul)
}

fn smokyd() -> Val {
    lire_json(&std::env::var_os("SMOKY_RUN_DIR").map_or_else(|| PathBuf::from(crate::RUN_DIR), PathBuf::from).join("state.json"))
}

/// Réglage permanent de Helper : (automatique ?, date d'écriture en ns : elle change dès que Helper y touche).
fn hz_reglage() -> (bool, u128) {
    let config = variable("XDG_CONFIG_HOME").or_else(|| Some(variable("HOME")?.join(".config"))).unwrap_or_default();
    let f = config.join("smoky/hz-auto");
    let date = || fs::metadata(&f).ok()?.modified().ok()?.duration_since(UNIX_EPOCH).ok();
    match (fs::read_to_string(&f), date()) {
        (Ok(t), Some(d)) => (t.trim().to_lowercase() != "non", d.as_nanos()),
        _ => (true, 0),
    }
}

/// Choix de la tuile encore valable : chargeur dans le même état et rien de choisi depuis dans Helper.
fn hz_provisoire(st: &Val, date: u128) -> Option<Val> {
    let d = lire_json(&hz_choisi());
    let valable = matches!(&d, Val::Objet(o) if !o.is_empty())
        && d.get("secteur") == st.get("on_ac")
        && d.get("reglage") == Some(&Val::Nombre(date.to_string()));
    valable.then_some(d)
}

fn choisir_hz(hz: f64) -> i32 {
    let e = match ecran_actif() {
        Ok(e) => e,
        Err(rc) => return if rc == 0 { REFUS } else { rc },
    };
    // le premier des plus proches, comme min() de Python (min_by garde aussi le premier)
    let Some(cible) = e.memes().min_by(|a, b| (a.hz - hz).abs().total_cmp(&(b.hz - hz).abs())) else { return REFUS };
    let (st, (auto, date)) = (smokyd(), hz_reglage());
    let ancien = hz_provisoire(&st, date);
    let (rc, _) = run_en(&["kscreen-doctor", &format!("output.{}.mode.{}", e.nom, cible.id)], delai() * 2.0);
    if rc != 0 {
        return rc;
    }
    // ce qui reviendra au prochain branchement : le choix de Helper, sinon l'automatique
    let avant = ancien.and_then(|a| a.get("avant")?.nombre()).filter(|v| *v != 0.0).unwrap_or(e.hz().round_ties_even());
    let secteur = st.get("on_ac");
    let silent = st.get("mode").and_then(Val::texte) == Some("SILENT") && !secteur.is_some_and(Val::vrai);
    let habituel = if !auto { avant } else if silent { 60.0 } else { 120.0 };
    let f = hz_choisi();
    if !e.interne() || (cible.hz - habituel).abs() < 1.0 {
        let _ = fs::remove_file(&f); // taux habituel : plus rien de provisoire
    } else if let Some(d) = f.parent() {
        // pas de dossier de session : l'automatique reprendra au prochain branchement de toute façon
        let _ = std::os::unix::fs::DirBuilderExt::mode(&mut fs::DirBuilder::new(), 0o700).recursive(true).create(d);
        let secteur = match secteur {
            Some(Val::Bool(b)) => b.to_string(),
            _ => "null".into(),
        };
        let avant = if auto { "null".to_string() } else { avant.to_string() };
        let _ = crate::write_atomic(&f, &format!("{{\"hz\": {}, \"secteur\": {}, \"reglage\": {}, \"avant\": {}}}",
                                                 cible.hz.round_ties_even(), secteur, date, avant));
    }
    0
}

/// `arg` vide : un quart de tour. Err : phrase à montrer.
fn tourner(arg: &str) -> Result<i32, &'static str> {
    let e = ecran_actif().map_err(|_| "Rotation : écran introuvable")?;
    let cible = ROTATIONS.iter().find(|r| r.3 == arg).map_or_else(|| rotation_suivante(e.rotation), |r| r.1);
    Ok(run_en(&["kscreen-doctor", &format!("output.{}.rotation.{}", e.nom, cible)], delai() * 2.0).0)
}

// ---- son

/// « Volume: 0.45 [MUTED] » → (%, coupé) ; sinon le code de wpctl.
fn lire_son() -> Result<(i64, bool), i32> {
    let (rc, out) = run(&["wpctl", "get-volume", SORTIE_SON]);
    if rc != 0 {
        return Err(rc);
    }
    let volume = || {
        let r = out.split_once("Volume:")?.1.trim_start();
        r[..r.find(|c: char| !c.is_ascii_digit() && c != '.').unwrap_or(r.len())].parse::<f64>().ok()
    };
    volume().map(|v| ((v * 100.0).round_ties_even() as i64, out.contains("MUTED"))).ok_or(0)
}

fn son() -> String {
    match lire_son() {
        Ok((pct, coupe)) => format!("{{\"present\": true, \"pct\": {}, \"muted\": {}}}", pct, coupe),
        Err(rc) => absent(rc, "aucune sortie son") + ", \"pct\": 0, \"muted\": false}",
    }
}

fn regler_volume(v: &str) -> i32 {
    run(&["wpctl", "set-volume", "-l", "1.0", SORTIE_SON, v]).0
}

fn couper_son(oui: bool) -> i32 {
    run(&["wpctl", "set-mute", SORTIE_SON, if oui { "1" } else { "0" }]).0
}

/// Toutes les lectures en même temps : la plus lente décide de la durée, pas leur somme.
pub fn etat() -> String {
    let lectures: [(&str, fn() -> String); 5] =
        [("wifi", wifi), ("bt", bluetooth), ("screen", tuile_ecran), ("sound", son), ("brightness", luminosite)];
    let fils = lectures.map(|(cle, f)| (cle, thread::spawn(f)));
    let lu = fils.map(|(cle, f)| format!("\"{}\": {}", cle, f.join().unwrap_or_else(|_| absent(0, "indisponible") + "}")));
    format!("{{{}}}", lu.join(", "))
}

/// bluetoothctl peut écrire « Failed » ; juste après le déblocage (rfkill), l'adaptateur refuse parfois une fois.
fn regler_bluetooth(arg: &str) -> i32 {
    if arg == "on" {
        run(&["rfkill", "unblock", "bluetooth"]);
    }
    let essai = || match run(&["bluetoothctl", "power", arg]) {
        (0, out) if out.contains("Failed") => REFUS,
        (rc, _) => rc,
    };
    let rc = essai();
    if arg == "off" || matches!(rc, 0 | ABSENT | MUET) {
        return rc;
    }
    thread::sleep(Duration::from_millis(500));
    essai()
}

fn regler_luminosite(pct: f64) -> Result<i32, &'static str> {
    let (nom, _, max) = retroeclairage().ok_or("Luminosité : aucun réglage sur cet écran")?;
    let valeur = (pct.min(100.0) * max as f64 / 100.0).round_ties_even().max(1.0); // jamais 0 : écran noir
    Ok(run(&["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
             "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", &nom, &valeur.to_string()]).0)
}

/// SMOKY Helper détaché : la commande rend la main tout de suite, un nouveau toucher peut le ramener devant.
fn ouvrir_helper() -> i32 {
    let mut c = Command::new("smoky-helper");
    c.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY : setsid est permis entre fork et exec, et ne touche à aucune mémoire partagée
    unsafe {
        c.pre_exec(|| {
            setsid();
            Ok(())
        });
    }
    match c.spawn() {
        Ok(mut p) => attendre(&mut p, Instant::now() + Duration::from_millis(300)).unwrap_or(0), // déjà ouvert : il sort avec 0
        Err(_) => ABSENT,
    }
}

/// Un entier positif écrit en chiffres, sinon None.
fn entier(arg: &str) -> Option<f64> {
    (!arg.is_empty() && arg.bytes().all(|c| c.is_ascii_digit())).then(|| arg.parse().ok())?
}

/// `smokyctl centre <args>` : ce qu'il faut afficher et le code de sortie.
pub fn commande(args: &[String]) -> (String, i32) {
    let cmd = args.first().map_or("etat", |s| s);
    let arg = args.get(1).map_or("", |s| s);
    let marche = matches!(arg, "on" | "off");
    let (nom, fait) = match (cmd, entier(arg)) {
        ("etat", _) => return (etat() + "\n", 0),
        ("wifi", _) if marche => ("Wi-Fi", Ok(run(&["nmcli", "radio", "wifi", arg]).0)),
        ("bt", _) if marche => ("Bluetooth", Ok(regler_bluetooth(arg))),
        ("son", Some(v)) => {
            let v = v.min(100.0);
            let rc = regler_volume(&format!("{:.2}", v / 100.0));
            ("Volume", Ok(if rc == 0 { couper_son(v == 0.0) } else { rc }))
        }
        ("muet", _) if marche => {
            let rc = couper_son(arg == "on");
            // coupé par la glissière à 0 : rendre le son seul ne ferait toujours rien entendre
            let inaudible = rc == 0 && arg == "off" && lire_son().map_or(0, |(pct, _)| pct) < 5;
            ("Son", Ok(if inaudible { regler_volume("0.30") } else { rc }))
        }
        ("lum", Some(v)) => ("Luminosité", regler_luminosite(v)),
        ("hz", Some(v)) => ("Écran", Ok(choisir_hz(v))),
        ("tourner", _) if arg.is_empty() || ROTATIONS.iter().any(|r| r.3 == arg) => ("Rotation", tourner(arg)),
        ("helper", _) => ("SMOKY Helper", Ok(ouvrir_helper())),
        _ => return (AIDE.to_string(), 64),
    };
    let raison = match fait {
        Ok(0) => return ("ok\n".into(), 0),
        Ok(ABSENT) => "programme introuvable",
        Ok(MUET) => "pas de réponse, réessaie",
        Ok(_) => "le système a refusé",
        Err(phrase) => return (format!("err {}\n", phrase), 1),
    };
    (format!("err {} : {}\n", nom, raison), 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    const DEUX: &str = r#"{"outputs":[
        {"name":"DP-1","enabled":true,"currentModeId":"7","modes":[{"id":"7","refreshRate":119.98,"size":{"width":1920,"height":1080}}]},
        {"name":"DP-2","enabled":false,"currentModeId":"","modes":[]},
        {"name":"eDP-1","enabled":true,"currentModeId":"1","rotation":8,"modes":[
            {"id":"1","refreshRate":119.6,"size":{"width":1920,"height":1200}},
            {"id":"2","refreshRate":60.0,"size":{"height":1200,"width":1920}},
            {"id":"3","refreshRate":75.0,"size":{"width":1280,"height":800}}]}]}"#;

    #[test]
    fn ecran_du_z13_d_abord() {
        let e = choisir_ecran(DEUX).unwrap();
        assert_eq!((e.nom.as_str(), e.rotation, e.hz(), e.memes().count()), ("eDP-1", 8, 119.6, 2));
        let seul = choisir_ecran(&DEUX.replace("eDP-1\",\"enabled\":true", "eDP-1\",\"enabled\":false")).unwrap();
        assert_eq!((seul.nom.as_str(), seul.interne(), seul.rotation), ("DP-1", false, 1));
        for vide in ["", "[]", "{}", "{\"outputs\":[]}", "{\"outputs\":[{\"enabled\":true}]}", "{\"outputs\":3}"] {
            assert!(choisir_ecran(vide).is_none(), "{vide}");
        }
    }

    #[test]
    fn petits_outils() {
        assert_eq!(sans_echappement("Chez\\:moi\\\\x\\"), "Chez:moi\\x\\");
        assert_eq!((entier("40"), entier(""), entier("-1"), entier("4.5"), entier("1e3")), (Some(40.0), None, None, None, None));
        assert_eq!([1, 2, 4, 8, 3].map(rotation_suivante), ["left", "inverted", "right", "none", "left"]);
    }

    #[test]
    fn commandes_bornees() {
        assert_eq!(run_en(&["/nulle/part"], 1.0), (ABSENT, String::new()));
        assert_eq!(run_en(&["sh", "-c", "echo $LC_ALL; exit 3"], 5.0), (3, "C\n".into()));
        let t = Instant::now();
        assert_eq!(run_en(&["sleep", "30"], 0.2).0, MUET);
        assert_eq!(run_en(&["sh", "-c", "exec >&-; exec sleep 30"], 0.2).0, MUET); // sortie fermée mais toujours là
        assert!(t.elapsed() < Duration::from_secs(5));
    }
}
