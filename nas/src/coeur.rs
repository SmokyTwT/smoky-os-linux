//! Connexion au NAS UGREEN, partages, synchronisations. Aucune interface ici : la fenêtre et le minuteur s'en servent.
//!
//! UGREEN ne publie pas de client pour Linux : on parle au NAS par SMB (le partage de fichiers d'UGOS Pro) avec rclone.
//!   - Le mot de passe va dans le trousseau du système (secret-tool, mêmes attributs qu'avant), jamais dans un fichier, un
//!     argument ou un journal. rclone le reçoit en mémoire seulement (variable d'environnement, sous forme obscurcie).
//!   - Réglages, sans secret : ~/.config/smoky/nas.json ; état des synchros : ~/.local/state/smoky/nas.json.
//!   - « sauvegarde » : copie du PC vers le NAS, ne supprime jamais rien sur le NAS ;
//!     « deux sens » : rclone bisync, les modifications vont dans les deux sens (la première fois : --resync).
//!   - Sur batterie : synchro automatique toutes les 2 h au plus ; « Synchroniser maintenant » n'est jamais retenu.
//!   - Pas de synchro réussie depuis 7 jours : une notification le dit, une fois par jour au plus.

use rustix::fs::{FlockOperation, flock};
use serde_json::{Map, Value, json};
use smoky_socle::fichiers::{config, ecrire_prive};
use smoky_socle::temps::{Jour, decalage_local, maintenant};
use std::fs;
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

pub const SAUVEGARDE: &str = "sauvegarde";
pub const DEUX_SENS: &str = "deux sens";
pub const ALERTE_JOURS: i64 = 7;
const BATTERIE_INTERVALLE: f64 = 2.0 * 3600.0;
/// Messages de « rclone bisync » quand ses listes manquent
const LISTES_PERDUES: [&str; 2] = ["cannot find prior Path1 or Path2 listings", "Must run --resync"];
const JAMAIS: &str = "jamais synchronisé";

/// Erreur ordinaire, à montrer telle quelle.
#[derive(Debug, Clone, PartialEq)]
pub struct Erreur(pub String);
pub type Fait<T> = Result<T, Erreur>;

impl std::fmt::Display for Erreur {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

fn erreur<T>(t: &str) -> Fait<T> {
    Err(Erreur(t.into()))
}

fn dossier(variable: &str, defaut: &str) -> PathBuf {
    let d = std::env::var_os(variable).filter(|v| !v.is_empty());
    d.map(PathBuf::from).unwrap_or_else(|| maison().join(defaut))
}

fn maison() -> PathBuf {
    PathBuf::from(std::env::var_os("HOME").unwrap_or_default())
}

pub fn fichier_reglages() -> PathBuf {
    config().join("nas.json")
}

pub fn fichier_etat() -> PathBuf {
    dossier("XDG_STATE_HOME", ".local/state").join("smoky/nas.json")
}

fn lire(p: &Path) -> Map<String, Value> {
    match fs::read(p).ok().and_then(|t| serde_json::from_slice(&t).ok()) {
        Some(Value::Object(d)) => d,
        _ => Map::new(),
    }
}

fn ecrire(p: &Path, d: &Map<String, Value>) -> Fait<()> {
    let t = serde_json::to_vec_pretty(d).expect("du JSON");
    ecrire_prive(p, &t).map_err(|e| Erreur(format!("échec : {e}")))
}

fn texte<'a>(d: &'a Map<String, Value>, cle: &str) -> &'a str {
    d.get(cle).and_then(Value::as_str).unwrap_or_default()
}

/// Une date de l'état ou des réglages ; 0 et les valeurs absurdes ne disent rien.
fn date(d: &Map<String, Value>, cle: &str) -> Option<f64> {
    d.get(cle).and_then(Value::as_f64).filter(|v| *v != 0.0)
}

// -------------------------------------------------------------------- réglages

#[derive(Clone, Debug, PartialEq)]
pub struct Paire {
    pub id: String,
    pub local: String,
    pub partage: String,
    pub dossier: String,
    pub sens: String,
    pub cree: Option<f64>,
}

impl Paire {
    fn de(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        let t = |c| texte(d, c).to_string();
        let p = Paire { id: t("id"), local: t("local"), partage: t("partage"), dossier: t("dossier"), sens: t("sens"), cree: date(d, "cree") };
        (!p.id.is_empty()).then_some(p)
    }

    pub fn nom(&self) -> &str {
        Path::new(&self.local).file_name().and_then(|n| n.to_str()).unwrap_or(&self.local)
    }
}

/// Les réglages, avec les clés que cette version ne connaît pas : elles restent dans le fichier.
#[derive(Clone, Debug, PartialEq)]
pub struct Reglages(Map<String, Value>);

impl Reglages {
    pub fn charger() -> Self {
        Self::de(lire(&fichier_reglages()))
    }

    pub fn de(mut d: Map<String, Value>) -> Self {
        for c in ["adresse", "utilisateur", "web"] {
            if !d.get(c).is_some_and(Value::is_string) {
                d.insert(c.into(), "".into());
            }
        }
        if !d.get("paires").is_some_and(Value::is_array) {
            d.insert("paires".into(), json!([]));
        }
        for secret in ["mot_de_passe", "password"] {
            d.shift_remove(secret); // jamais de secret dans le fichier, même ancien
        }
        Reglages(d)
    }

    pub fn enregistrer(&self) -> Fait<()> {
        ecrire(&fichier_reglages(), &self.0)
    }

    pub fn json(&self) -> &Map<String, Value> {
        &self.0
    }

    pub fn adresse(&self) -> &str {
        texte(&self.0, "adresse")
    }

    pub fn utilisateur(&self) -> &str {
        texte(&self.0, "utilisateur")
    }

    pub fn connecter(&mut self, adresse: &str, utilisateur: &str) {
        self.0.insert("adresse".into(), adresse.into());
        self.0.insert("utilisateur".into(), utilisateur.into());
    }

    fn liste(&mut self) -> &mut Vec<Value> {
        self.0["paires"].as_array_mut().expect("vérifié à la lecture")
    }

    pub fn paires(&self) -> Vec<Paire> {
        self.0["paires"].as_array().into_iter().flatten().filter_map(Paire::de).collect()
    }

    pub fn ajouter(&mut self, local: &str, partage: &str, sous_dossier: &str, sens: &str) -> Fait<Paire> {
        if ![SAUVEGARDE, DEUX_SENS].contains(&sens) {
            return erreur("sens inconnu");
        }
        if local.is_empty() || !Path::new(local).is_dir() {
            return erreur("dossier du PC introuvable");
        }
        if partage.is_empty() {
            return erreur("choisis un partage du NAS");
        }
        let v = json!({"id": identifiant(), "local": normal(local), "partage": partage, "dossier": sous_dossier.trim_matches('/'),
            "sens": sens, "cree": maintenant()});
        let p = Paire::de(&v).expect("complète");
        self.liste().push(v);
        Ok(p)
    }

    pub fn retirer(&mut self, id: &str) {
        self.liste().retain(|p| p.get("id").and_then(Value::as_str) != Some(id));
    }

    /// Dossiers SMOKY présents et pas encore sauvegardés : (nom, dossier). Documents contient SMOKY Notes.
    pub fn proposition(&self) -> Vec<(&'static str, PathBuf)> {
        let donnees = dossier("XDG_DATA_HOME", ".local/share");
        let deja: Vec<String> = self.paires().iter().map(|p| normal(&p.local)).collect();
        [("Documents", maison().join("Documents")), ("Planner", donnees.join("smoky-planner")), ("Budget", donnees.join("smoky-budget"))]
            .into_iter()
            .filter(|(_, d)| d.is_dir() && !deja.contains(&normal(&d.to_string_lossy())))
            .collect()
    }

    /// Une « sauvegarde » par dossier proposé, rangée dans SMOKY OS/<nom du PC>/<dossier>.
    pub fn sauvegarder_donnees(&mut self, partage: &str) -> Fait<usize> {
        let nom = rustix::system::uname().nodename().to_string_lossy().into_owned();
        let pc = nom.split('.').next().filter(|n| !n.is_empty()).unwrap_or("pc");
        let proposes = self.proposition();
        for (n, d) in &proposes {
            self.ajouter(&d.to_string_lossy(), partage, &format!("SMOKY OS/{pc}/{n}"), SAUVEGARDE)?;
        }
        Ok(proposes.len())
    }

    fn distant(&self, chemin: &str) -> Fait<String> {
        let mut hote = self.adresse().trim();
        for p in ["smb://", "http://", "https://"] {
            hote = hote.strip_prefix(p).unwrap_or(hote);
        }
        let hote = hote.split(['/', ':']).next().unwrap_or_default();
        if hote.is_empty() || self.utilisateur().is_empty() {
            return erreur("adresse ou utilisateur manquant");
        }
        Ok(format!(":smb,host={},user={}:{}", valeur(hote), valeur(self.utilisateur()), chemin.trim_matches('/')))
    }

    pub fn adresse_web(&self) -> String {
        let (web, a) = (texte(&self.0, "web"), self.adresse().trim());
        if !web.is_empty() {
            web.into()
        } else if a.starts_with("http://") || a.starts_with("https://") {
            a.into()
        } else {
            format!("http://{a}")
        }
    }

    pub fn adresse_smb(&self) -> Fait<String> {
        let d = self.distant("")?;
        let hote = d.trim_start_matches(":smb,host=").split(',').next().unwrap_or_default();
        Ok(format!("smb://{}@{hote}/", self.utilisateur()))
    }

    /// Ce que rclone doit faire pour cette paire.
    pub fn commande(&self, p: &Paire, initialisee: bool) -> Fait<Vec<String>> {
        let dest = self.distant(format!("{}/{}", p.partage, p.dossier).trim_end_matches('/'))?;
        let (genre, options): (_, &[&str]) = match p.sens.as_str() {
            SAUVEGARDE => ("copy", &[]),
            // --max-lock : une synchro coupée net (PC éteint, délai dépassé) laisse son verrou ; sans lui, toutes les suivantes
            // échouent (vérifié avec rclone 1.71). 2 min est le minimum ; rclone le renouvelle tant qu'il travaille. --recover
            // repart de l'avant-dernière liste ; s'il n'y en a pas : voir `une`.
            DEUX_SENS => ("bisync", &["--resilient", "--recover", "--max-lock", "2m"]),
            // un sens écrit par une autre version ne doit jamais devenir une synchro qui supprime
            _ => return erreur("sens inconnu : mets SMOKY OS à jour, ou retire cette synchro"),
        };
        let mut c = vec![genre, &p.local, &dest, "--create-empty-src-dirs"];
        c.extend(options);
        c.extend(["--contimeout", "10s", "--exclude", ".~lock.*", "--exclude", "*.tmp"]);
        if genre == "bisync" && !initialisee {
            // état de départ, ou état perdu : la version la plus récente gagne (« --resync » seul : toujours celle du PC)
            c.extend(["--resync", "--resync-mode", "newer"]);
        }
        Ok(c.into_iter().map(String::from).collect())
    }
}

/// Une valeur de « :smb,cle=valeur: » : rclone veut des guillemets autour de « , », « : » et « " ».
fn valeur(v: &str) -> String {
    if v.contains([',', ':', '"', '\'']) { format!("\"{}\"", v.replace('"', "\"\"")) } else { v.into() }
}

fn identifiant() -> String {
    let mut o = [0u8; 4];
    rustix::rand::getrandom(&mut o, rustix::rand::GetRandomFlags::empty()).expect("hasard du noyau");
    o.iter().map(|b| format!("{b:02x}")).collect()
}

/// Le chemin sans « // », « /./ » ni « / » final.
pub fn normal(p: &str) -> String {
    let propre: PathBuf = Path::new(p).components().filter(|c| *c != Component::CurDir).collect();
    propre.to_string_lossy().into_owned()
}

// -------------------------------------------------------------------- programmes

fn outil(variable: &str, defaut: &str) -> String {
    std::env::var(variable).unwrap_or_else(|_| defaut.into())
}

pub struct Reponse {
    pub code: i32,
    pub sortie: String,
    pub plaintes: String,
}

pub enum Panne {
    Absent,
    Delai,
}

/// Lance un programme, lui donne `entree`, et l'arrête s'il dépasse le délai. Ni ses arguments ni sa sortie ne vont au journal.
pub fn lancer(mut c: Command, entree: Option<&str>, delai: Duration) -> Result<Reponse, Panne> {
    let fin = Instant::now() + delai;
    c.stdin(if entree.is_some() { Stdio::piped() } else { Stdio::null() }).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut enfant = c.spawn().map_err(|_| Panne::Absent)?;
    let (tx, rx) = mpsc::channel();
    let suivre = |mut tuyau: Box<dyn Read + Send>, n: usize| {
        let tx = tx.clone();
        std::thread::spawn(move || {
            let mut t = vec![];
            let _ = tuyau.read_to_end(&mut t);
            let _ = tx.send((n, String::from_utf8_lossy(&t).into_owned()));
        });
    };
    suivre(Box::new(enfant.stdout.take().expect("tuyau")), 0);
    suivre(Box::new(enfant.stderr.take().expect("tuyau")), 1);
    if let (Some(t), Some(mut s)) = (entree, enfant.stdin.take()) {
        let _ = s.write_all(t.as_bytes()); // quelques octets : ne bloque pas
    }
    let mut textes = [String::new(), String::new()];
    for _ in 0..2 {
        match rx.recv_timeout(fin.saturating_duration_since(Instant::now())) {
            Ok((n, t)) => textes[n] = t,
            Err(_) => {
                let _ = enfant.kill();
                let _ = enfant.wait();
                return Err(Panne::Delai);
            }
        }
    }
    loop {
        match enfant.try_wait() {
            Ok(Some(s)) => {
                let [sortie, plaintes] = textes;
                return Ok(Reponse { code: s.code().unwrap_or(-1), sortie, plaintes });
            }
            Ok(None) if Instant::now() < fin => std::thread::sleep(Duration::from_millis(5)),
            _ => {
                let _ = enfant.kill();
                let _ = enfant.wait();
                return Err(Panne::Delai);
            }
        }
    }
}

// -------------------------------------------------------------------- trousseau

/// secret-tool. Un trousseau verrouillé (il attend le mot de passe de KWallet) est une erreur ordinaire.
fn trousseau(geste: &str, titre: &str, utilisateur: &str, adresse: &str, secret: Option<&str>) -> Fait<Reponse> {
    let mut c = Command::new(outil("SMOKY_SECRET_TOOL", "secret-tool"));
    c.arg(geste);
    if !titre.is_empty() {
        c.args(["--label", titre]);
    }
    c.args(["service", "smoky-nas", "user", utilisateur, "server", adresse]);
    lancer(c, secret, Duration::from_secs(20)).map_err(|_| Erreur("le trousseau ne répond pas : déverrouille-le puis réessaie".into()))
}

pub fn ranger_secret(utilisateur: &str, adresse: &str, secret: &str) -> Fait<()> {
    let r = trousseau("store", &format!("SMOKY NAS ({utilisateur}@{adresse})"), utilisateur, adresse, Some(secret))?;
    if r.code == 0 { Ok(()) } else { erreur("trousseau indisponible : mot de passe non enregistré") }
}

pub fn lire_secret(utilisateur: &str, adresse: &str) -> Fait<String> {
    let r = trousseau("lookup", "", utilisateur, adresse, None)?;
    if r.code != 0 || r.sortie.is_empty() {
        return erreur("mot de passe introuvable dans le trousseau : reconnecte-toi");
    }
    Ok(r.sortie.trim_end_matches('\n').into())
}

pub fn oublier_secret(utilisateur: &str, adresse: &str) {
    let _ = trousseau("clear", "", utilisateur, adresse, None);
}

// -------------------------------------------------------------------- rclone, sans fichier de réglages

fn panne(p: Panne) -> Erreur {
    Erreur(match p {
        Panne::Absent => "rclone introuvable".into(),
        Panne::Delai => "le NAS ne répond pas".into(),
    })
}

fn rclone(args: &[String], secret: &str, delai: Duration) -> Fait<Reponse> {
    let programme = outil("SMOKY_RCLONE", "rclone");
    let mut c = Command::new(&programme);
    c.args(["obscure", "-"]);
    let r = lancer(c, Some(secret), Duration::from_secs(20)).map_err(panne)?;
    if r.code != 0 {
        return erreur("rclone introuvable");
    }
    let mut c = Command::new(programme);
    c.args(args).env("RCLONE_SMB_PASS", r.sortie.trim()).env("RCLONE_CONFIG", "/dev/null");
    lancer(c, None, delai).map_err(panne)
}

pub fn partages(c: &Reglages, secret: &str) -> Fait<Vec<String>> {
    let args = ["lsd".into(), c.distant("")?, "--contimeout".into(), "8s".into()];
    let r = rclone(&args, secret, Duration::from_secs(60))?;
    if r.code != 0 {
        let m = r.plaintes.to_lowercase();
        return erreur(if ["logon failure", "access denied", "status_logon"].iter().any(|x| m.contains(x)) {
            "identifiant ou mot de passe refusé par le NAS"
        } else {
            "NAS injoignable (même réseau ? SMB activé dans UGOS ?)"
        });
    }
    Ok(r.sortie.lines().filter_map(nom_de_partage).collect())
}

/// « -1 2024-01-01 00:00:00 -1 Nom du partage »
fn nom_de_partage(l: &str) -> Option<String> {
    let mut reste = l;
    for _ in 0..4 {
        reste = reste.trim_start().split_once(char::is_whitespace)?.1;
    }
    Some(reste.trim()).filter(|n| !n.is_empty()).map(String::from)
}

// -------------------------------------------------------------------- synchronisation

/// L'état de chaque synchro, par identifiant ; « _… » : notes du programme.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Etat(Map<String, Value>);

impl Etat {
    pub fn charger() -> Self {
        let mut d = lire(&fichier_etat());
        d.retain(|k, v| k.starts_with('_') || v.is_object());
        Etat(d)
    }

    pub fn de(d: Map<String, Value>) -> Self {
        Etat(d)
    }

    pub fn json(&self) -> &Map<String, Value> {
        &self.0
    }

    pub fn enregistrer(&self) -> Fait<()> {
        ecrire(&fichier_etat(), &self.0)
    }

    fn paire(&self, id: &str) -> Option<&Map<String, Value>> {
        self.0.get(id)?.as_object()
    }

    fn noter(&mut self, id: &str, cle: &str, v: impl Into<Value>) {
        if let Some(d) = self.0.entry(id).or_insert_with(|| json!({})).as_object_mut() {
            d.insert(cle.into(), v.into());
        }
    }

    pub fn reussie(&self, id: &str) -> Option<bool> {
        self.paire(id)?.get("ok")?.as_bool()
    }

    pub fn message(&self, id: &str) -> &str {
        self.paire(id).and_then(|d| d.get("message")?.as_str()).unwrap_or(JAMAIS)
    }

    pub fn quand(&self, id: &str) -> Option<f64> {
        date(self.paire(id)?, "quand")
    }

    fn initialisee(&self, id: &str) -> bool {
        self.paire(id).and_then(|d| d.get("initialise")?.as_bool()).unwrap_or(false)
    }

    /// Jours depuis la dernière synchro réussie (ou depuis la création, si aucune n'a réussi).
    pub fn jours_sans_synchro(&self, p: &Paire, maintenant: f64) -> Option<i64> {
        let st = self.paire(&p.id);
        // « reussi » depuis la v0.57 ; avant, « quand » d'une synchro réussie en tient lieu
        let reussi = st.and_then(|d| date(d, "reussi"));
        let quand = || self.quand(&p.id).filter(|_| self.reussie(&p.id) == Some(true));
        let depuis = reussi.or_else(quand).or(p.cree)?;
        Some(((maintenant - depuis) / 86_400.0).floor() as i64)
    }
}

/// Synchronise toutes les paires et rend l'état à jour ; une paire en échec n'arrête pas les autres. Une seule synchro à la
/// fois : le minuteur et « Synchroniser maintenant » partagent un verrou (le même que l'ancienne version).
pub fn synchroniser(c: &Reglages) -> Fait<Etat> {
    if c.paires().is_empty() {
        return Ok(Etat::charger());
    }
    let f = fichier_etat().with_extension("lock");
    let ouvert = f.parent().map_or(Ok(()), fs::create_dir_all).and_then(|()| fs::File::create(&f));
    let verrou = ouvert.map_err(|e| Erreur(format!("échec : {e}")))?;
    if flock(&verrou, FlockOperation::NonBlockingLockExclusive).is_err() {
        return erreur("une synchronisation est déjà en cours");
    }
    let mut etat = Etat::charger();
    let secret = lire_secret(c.utilisateur(), c.adresse())?;
    for p in c.paires() {
        une(c, &p, &secret, &mut etat);
        etat.enregistrer()?; // après chaque paire : une coupure ne fait pas oublier les synchros finies
    }
    Ok(etat)
}

fn une(c: &Reglages, p: &Paire, secret: &str, etat: &mut Etat) {
    let id = p.id.as_str();
    let passer = |etat: &Etat| c.commande(p, etat.initialisee(id)).and_then(|a| rclone(&a, secret, Duration::from_secs(3600)));
    let r = if p.local.is_empty() || !Path::new(&p.local).is_dir() {
        erreur("dossier du PC introuvable")
    } else {
        match passer(etat) {
            // Sans ses listes, rclone ne repartira qu'avec --resync. Rien n'est supprimé d'un côté ni de l'autre, le plus récent
            // gagne ; un fichier supprimé depuis peut revenir. Une panne de réseau (code 7 aussi) attend.
            Ok(r) if r.code == 7 && etat.initialisee(id) && LISTES_PERDUES.iter().any(|x| r.plaintes.contains(x)) => {
                etat.noter(id, "initialise", false);
                passer(etat)
            }
            r => r,
        }
    };
    let (ok, message) = match r {
        Ok(r) if r.code == 0 => (true, "à jour".into()),
        Ok(r) => (false, r.plaintes.trim().lines().last().unwrap_or("erreur").chars().take(160).collect()),
        Err(e) => (false, e.0),
    };
    // verrou d'une synchro coupée il y a moins de 2 min (conseil de rclone)
    let coupee = message.contains("deletefile");
    let quand = maintenant();
    etat.noter(id, "ok", ok);
    etat.noter(id, "quand", quand);
    etat.noter(id, "message", if coupee { "synchro précédente coupée, reprise au prochain passage" } else { &message });
    if ok {
        etat.noter(id, "reussi", quand);
        if p.sens == DEUX_SENS {
            etat.noter(id, "initialise", true);
        }
    }
}

// -------------------------------------------------------------------- batterie et alerte

/// Vrai si un chargeur est branché, ou si on ne sait pas (PC fixe).
pub fn sur_secteur() -> bool {
    let racine = std::env::var_os("SMOKY_POWER_SUPPLY").map_or_else(|| PathBuf::from("/sys/class/power_supply"), PathBuf::from);
    let lu = |p: PathBuf| fs::read_to_string(p).unwrap_or_default().trim().to_string();
    let mut secteurs = fs::read_dir(racine)
        .into_iter()
        .flatten()
        .flatten()
        .map(|d| d.path())
        .filter(|d| ["Mains", "USB"].contains(&lu(d.join("type")).as_str()))
        .peekable();
    secteurs.peek().is_none() || secteurs.any(|d| lu(d.join("online")) == "1")
}

/// Synchro automatique à sauter : sur batterie, et la dernière tentative a moins de 2 h.
pub fn attendre_sur_batterie(etat: &Etat, maintenant: f64) -> bool {
    if sur_secteur() {
        return false;
    }
    let dates = etat.0.iter().filter(|(k, _)| !k.starts_with('_')).filter_map(|(_, v)| date(v.as_object()?, "quand"));
    let derniere = dates.fold(0.0, f64::max);
    // une date future vient d'une horloge fausse
    derniere != 0.0 && (0.0..BATTERIE_INTERVALLE).contains(&(maintenant - derniere))
}

/// (titre, texte) de « pas de synchro depuis 7 jours ».
pub fn alerte(c: &Reglages, etat: &Etat, maintenant: f64) -> Option<(String, String)> {
    let mut retard: Vec<(i64, Paire)> =
        c.paires().into_iter().filter_map(|p| Some((etat.jours_sans_synchro(&p, maintenant).filter(|j| *j >= ALERTE_JOURS)?, p))).collect();
    retard.sort_by_key(|(j, _)| -j);
    let jours = retard.first()?.0;
    let lignes: Vec<String> =
        retard.iter().take(4).map(|(_, p)| format!("• {} → {} : {}", p.nom(), p.partage, etat.message(&p.id))).collect();
    Some((
        format!("Pas de sauvegarde sur le NAS depuis {jours} jours"),
        lignes.join("\n") + "\nVérifie que le NAS est allumé et sur le même réseau, puis ouvre SMOKY NAS.",
    ))
}

/// Envoie l'alerte au plus une fois par jour. Vrai : elle est partie, l'état est à enregistrer.
pub fn prevenir(c: &Reglages, etat: &mut Etat, maintenant: f64, envoyer: impl FnOnce(&str, &str)) -> bool {
    let Some((titre, message)) = alerte(c, etat, maintenant) else {
        etat.0.shift_remove("_alerte");
        return false;
    };
    let jour = jour_local(maintenant).0.to_string();
    if etat.0.get("_alerte").and_then(Value::as_str) == Some(&jour) {
        return false;
    }
    envoyer(&titre, &message);
    etat.0.insert("_alerte".into(), jour.into());
    true
}

/// Le corps d'une notification est balisé, pas son titre : noms de dossiers et de partages sont échappés.
pub fn notifier(titre: &str, message: &str) {
    let corps = message.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    let mut c = Command::new("notify-send");
    c.args(["-a", "SMOKY NAS", "-i", "smoky-nas", "-u", "critical", titre, &corps]);
    let _ = lancer(c, None, Duration::from_secs(10));
}

/// Le jour et les secondes depuis minuit, à l'heure du PC.
fn jour_local(m: f64) -> (Jour, i64) {
    let s = m as i64 + decalage_local(m as u64).unwrap_or(0);
    (Jour::de_1970(s.div_euclid(86_400)), s.rem_euclid(86_400))
}

/// « 24/12 15:30 »
pub fn date_courte(m: f64) -> String {
    let (j, s) = jour_local(m);
    format!("{:02}/{:02} {:02}:{:02}", j.jour, j.mois, s / 3600, s / 60 % 60)
}

pub fn heure() -> f64 {
    maintenant() as f64
}

/// `smoky-nas sync`, pour le minuteur : code de sortie. Silencieux tant qu'il n'y a rien à faire.
pub fn passage() -> u8 {
    let c = Reglages::charger();
    if c.paires().is_empty() || c.adresse().is_empty() {
        return 0;
    }
    if attendre_sur_batterie(&Etat::charger(), heure()) {
        eprintln!("SMOKY NAS : sur batterie, prochaine synchro dans moins de 2 h");
        return 0;
    }
    let mut etat = match synchroniser(&c) {
        Ok(e) => e,
        Err(e) => {
            eprintln!("SMOKY NAS : {e}");
            return 1;
        }
    };
    if prevenir(&c, &mut etat, heure(), notifier)
        && let Err(e) = etat.enregistrer()
    {
        eprintln!("SMOKY NAS : {e}");
    }
    let mut code = 0;
    for p in c.paires().iter().filter(|p| etat.reussie(&p.id) != Some(true)) {
        eprintln!("SMOKY NAS : échec {} → {}/{} : {}", p.local, p.partage, p.dossier, etat.message(&p.id));
        code = 1;
    }
    code
}
