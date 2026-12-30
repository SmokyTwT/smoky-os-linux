//! Client du service web Moodle (le même que l'appli mobile officielle).
//!
//! Connexion :
//! - identifiant et mot de passe : `/login/token.php` (service « moodle_mobile_app ») ;
//! - page de l'université (CAS, Shibboleth…) : `/admin/tool/mobile/launch.php`, qui renvoie à `smokycampus://token=…`.
//!
//! Dans les deux cas, on ne garde que le jeton ; le mot de passe n'est jamais enregistré. Le jeton n'est envoyé qu'à la Moodle
//! elle-même (même schéma, même hôte, même port, sous son chemin), redirections comprises.

use crate::reseau::{self, Arret, Echec, Reponse, Requete};
use crate::valeurs::{Objet, entier, json, liste, plein, texte};
use base64::Engine;
use md5::{Digest, Md5};
use serde_json::{Value, json as j};
use smoky_session::temps::{civil, locale_de};
use std::fmt;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use url::{Host, Url};

const SERVICE: &str = "moodle_mobile_app";
const SCHEMA: &str = "smokycampus";
/// Une réponse du service web tient en mémoire : jamais sans limite
const REPONSE_MAX: usize = 64 << 20;
const JETON_MAX: usize = 4096;
const SAUTS_MAX: usize = 10;

#[derive(Debug, Clone, PartialEq)]
pub enum Erreur {
    /// Jeton refusé ou expiré, connexion refusée : il faut se reconnecter
    Jeton(String),
    Moodle(String),
}

impl fmt::Display for Erreur {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        let (Erreur::Jeton(t) | Erreur::Moodle(t)) = self;
        f.write_str(t)
    }
}

pub type Fait<T> = Result<T, Erreur>;

fn moodle<T>(t: impl Into<String>) -> Fait<T> {
    Err(Erreur::Moodle(t.into()))
}
fn jeton<T>(t: &str) -> Fait<T> {
    Err(Erreur::Jeton(t.into()))
}

// ==================================================================== adresses

/// « moodle.univ.fr/login/index.php » → « https://moodle.univ.fr ». La même forme que l'ancienne appli : c'est la clé du trousseau.
pub fn normaliser(adresse: &str) -> Fait<String> {
    let t = adresse.trim().trim_end_matches('/');
    if t.is_empty() {
        return moodle("adresse de la Moodle manquante");
    }
    if t.ends_with(':') {
        return moodle("adresse de la Moodle incorrecte"); // « https:// » seul
    }
    let t = if t.contains("://") { t.to_string() } else { format!("https://{t}") };
    let Some((schema, reste)) = t.split_once("://") else { return moodle("adresse de la Moodle incorrecte") };
    let reste = reste.split(['?', '#']).next().unwrap_or_default();
    let (hote, chemin) = reste.find('/').map_or((reste, ""), |i| reste.split_at(i));
    // une page collée avec l'adresse (…/login/index.php, …/my/)
    let page = (0..chemin.len()).filter(|i| chemin.is_char_boundary(*i)).find(|i| {
        ["/login", "/my", "/course"].iter().any(|p| chemin[*i..].strip_prefix(p).is_some_and(|s| s.is_empty() || s.starts_with('/')))
    });
    let site = format!("{}://{hote}{}", schema.to_ascii_lowercase(), &chemin[..page.unwrap_or(chemin.len())]);
    let site = site.trim_end_matches('/').to_string();
    let Ok(u) = Url::parse(&site) else { return moodle("adresse de la Moodle incorrecte") };
    let ici = matches!(u.host(), Some(Host::Ipv4(a)) if a.is_loopback()) || u.host_str() == Some("localhost");
    if u.scheme() != "https" && !(u.scheme() == "http" && ici) {
        return moodle("adresse attendue en https:// (connexion chiffrée)");
    }
    if u.host_str().is_none_or(str::is_empty) || !u.username().is_empty() || u.password().is_some() {
        return moodle("adresse de la Moodle incorrecte");
    }
    Ok(site)
}

/// « %41 » → « A » ; ce qui n'est pas un code reste tel quel.
pub fn decoder(t: &str) -> String {
    let (b, mut out, mut i) = (t.as_bytes(), Vec::with_capacity(t.len()), 0);
    while i < b.len() {
        let code = (b[i] == b'%').then(|| t.get(i + 1..i + 3)).flatten().filter(|h| h.bytes().all(|c| c.is_ascii_hexdigit()));
        match code.and_then(|h| u8::from_str_radix(h, 16).ok()) {
            Some(o) => {
                out.push(o);
                i += 3;
            }
            None => {
                out.push(b[i]);
                i += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Comme quote_plus() de Python
pub fn coder(t: &str) -> String {
    let mut s = String::with_capacity(t.len());
    for o in t.bytes() {
        match o {
            b'0'..=b'9' | b'A'..=b'Z' | b'a'..=b'z' | b'_' | b'.' | b'-' | b'~' => s.push(o as char),
            b' ' => s.push('+'),
            _ => s += &format!("%{o:02X}"),
        }
    }
    s
}

fn formulaire(champs: &[(String, String)]) -> String {
    champs.iter().map(|(k, v)| format!("{}={}", coder(k), coder(v))).collect::<Vec<_>>().join("&")
}

/// Paramètres Moodle : listes et objets deviennent courseids[0]=…, options[0][name]=…
pub fn aplatir(v: &Value, avant: &str, out: &mut Vec<(String, String)>) {
    let cle = |k: &str| if avant.is_empty() { k.to_string() } else { format!("{avant}[{k}]") };
    match v {
        Value::Object(o) => o.iter().for_each(|(k, v)| aplatir(v, &cle(k), out)),
        Value::Array(l) => l.iter().enumerate().for_each(|(i, v)| aplatir(v, &cle(&i.to_string()), out)),
        Value::Bool(b) => out.push((avant.into(), if *b { "1" } else { "0" }.into())),
        Value::Null => {}
        Value::String(t) => out.push((avant.into(), t.clone())),
        v => out.push((avant.into(), v.to_string())),
    }
}

// ==================================================================== le client

pub struct Moodle {
    pub site: String,
    base: Url,
    jeton: String,
    /// Anciens fichiers gardés à côté (voir `garder_ancien`)
    pub gardes: AtomicUsize,
}

/// Le jeton n'apparaît nulle part, même par erreur.
impl fmt::Debug for Moodle {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "Moodle({})", self.site)
    }
}

/// Met le fichier reçu à sa place ; vrai si une version modifiée a été gardée à côté.
pub type Ranger<'a> = &'a dyn Fn(&Path) -> io::Result<bool>;

impl Moodle {
    pub fn nouvelle(site: &str, jeton: &str) -> Fait<Self> {
        let site = normaliser(site)?;
        let base = Url::parse(&site).or_else(|_| moodle("adresse de la Moodle incorrecte"))?;
        Ok(Moodle { site, base, jeton: jeton.into(), gardes: AtomicUsize::new(0) })
    }

    pub fn jeton(&self) -> &str {
        &self.jeton
    }

    fn adresse(&self, chemin: &str) -> Fait<Url> {
        Url::parse(&format!("{}{chemin}", self.site)).or_else(|_| moodle("adresse de la Moodle incorrecte"))
    }

    /// L'adresse est-elle sur la Moodle elle-même ? Même schéma, même hôte, même port, sous son chemin, sans identifiant :
    /// « commence par » laisserait partir le jeton vers moodle.univ.fr.evil.example ou moodle.univ.fr@evil.example.
    fn chez_elle(&self, u: &Url) -> bool {
        let base = self.base.path().trim_end_matches('/');
        u.scheme() == self.base.scheme()
            && u.host_str() == self.base.host_str()
            && u.port_or_known_default() == self.base.port_or_known_default()
            && u.username().is_empty()
            && u.password().is_none()
            && u.path().strip_prefix(base).is_some_and(|r| r.is_empty() || r.starts_with('/'))
    }

    pub fn meme_site(&self, adresse: &str) -> bool {
        Url::parse(adresse).is_ok_and(|u| self.chez_elle(&u))
    }

    /// Où mène une redirection, si elle est permise : jamais hors du chiffrement (https → http), et jamais avec le jeton hors de la
    /// Moodle (il est dans l'adresse d'un fichier, et un serveur recopie souvent l'adresse entière en redirigeant). Sans jeton, un
    /// autre serveur en https est suivi : fichiers rangés chez un hébergeur.
    pub fn suite(&self, ici: &Url, vers: &str) -> Fait<Url> {
        let Ok(u) = ici.join(vers) else { return moodle("redirection illisible : refusée") };
        if u.scheme() != "https" && u.scheme() != self.base.scheme() {
            return moodle("redirection vers une adresse non chiffrée : refusée");
        }
        if !self.jeton.is_empty() && !self.chez_elle(&u) {
            let mut t = u.to_string();
            for _ in 0..4 {
                if t.contains(&self.jeton) {
                    return moodle("redirection hors de la Moodle : refusée");
                }
                t = decoder(&t); // codé, ou codé deux fois
            }
        }
        Ok(u)
    }

    fn ouvrir(&self, mut url: Url, mut corps: Option<(&str, &str)>, entetes: &[String], arret: Option<&Arret>) -> Result<Reponse, Raison> {
        for _ in 0..=SAUTS_MAX {
            let r = reseau::demander(&Requete { url: &url, corps, entetes }, arret)?;
            let vers = r.entete("Location").to_string();
            let suivre = matches!(r.statut, 301..=303) || (matches!(r.statut, 307 | 308) && corps.is_none());
            if !suivre || vers.is_empty() {
                return if (200..300).contains(&r.statut) { Ok(r) } else { Err(Raison::Statut(r.statut)) };
            }
            url = self.suite(&url, &vers)?;
            corps = None; // un formulaire (jeton, mot de passe) n'est jamais renvoyé ailleurs
        }
        Err(Raison::Erreur(Erreur::Moodle("trop de redirections".into())))
    }

    fn poster(&self, chemin: &str, genre: &str, corps: &str) -> Fait<Value> {
        let recu = self.ouvrir(self.adresse(chemin)?, Some((genre, corps)), &[], None).and_then(|r| Ok(r.tout(REPONSE_MAX)?));
        match recu {
            Ok(Some(t)) => serde_json::from_slice(&t).or_else(|_| moodle("réponse inattendue : est-ce bien l'adresse d'une Moodle ?")),
            Ok(None) => moodle("réponse de la Moodle trop grosse"),
            Err(Raison::Erreur(e)) => Err(e),
            Err(Raison::Statut(n)) => moodle(format!("la Moodle a répondu {n}")),
            Err(Raison::Echec(e)) => moodle(format!("Moodle injoignable ({})", pourquoi(&e))),
            Err(Raison::Disque(e)) => moodle(format!("Moodle injoignable ({})", raison(&e))),
        }
    }

    fn formulaire(&self, chemin: &str, champs: &[(String, String)]) -> Fait<Value> {
        self.poster(chemin, "application/x-www-form-urlencoded", &formulaire(champs))
    }

    // ---------------------------------------------------------------- connexion

    /// Type de connexion de la Moodle (1 : appli, 2 : navigateur, 3 : page intégrée) et son nom.
    pub fn accueil(&self) -> Fait<Value> {
        let corps = json(&j!([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}]));
        let chemin = "/lib/ajax/service-nologin.php?info=tool_mobile_get_public_config";
        let r = self.poster(chemin, "application/json", &String::from_utf8_lossy(&corps))?;
        match r.get(0) {
            Some(p) if !plein(p.get("error")) => Ok(p.get("data").cloned().unwrap_or_default()),
            _ => moodle("cette Moodle n'a pas activé l'accès pour l'appli mobile"),
        }
    }

    pub fn connecter(site: &str, identifiant: &str, mot_de_passe: &str) -> Fait<Self> {
        let mut m = Moodle::nouvelle(site, "")?;
        let champs = [("username", identifiant), ("password", mot_de_passe), ("service", SERVICE)].map(|(k, v)| (k.into(), v.into()));
        let r = m.formulaire("/login/token.php", &champs)?;
        if let Some(t) = r.get("token").and_then(Value::as_str) {
            m.jeton = jeton_sain(t)?.into();
            return Ok(m);
        }
        match texte(&r, "errorcode").as_str() {
            "invalidlogin" => jeton("identifiant ou mot de passe incorrect"),
            "enablewsdescription" | "servicenotavailable" => moodle("l'accès appli mobile n'est pas activé sur cette Moodle"),
            _ => moodle(Some(texte(&r, "error")).filter(|t| !t.is_empty()).unwrap_or("connexion refusée".into())),
        }
    }

    pub fn page_universite(&self, passeport: &str) -> String {
        let champs = [("service", SERVICE), ("passport", passeport), ("urlscheme", SCHEMA)].map(|(k, v)| (k.into(), v.into()));
        format!("{}/admin/tool/mobile/launch.php?{}", self.site, formulaire(&champs))
    }

    // ---------------------------------------------------------------- service web

    pub fn appeler(&self, fonction: &str, parametres: Value) -> Fait<Value> {
        if self.jeton.is_empty() {
            return jeton("pas connecté");
        }
        let mut champs = [("wstoken", self.jeton.as_str()), ("wsfunction", fonction), ("moodlewsrestformat", "json")]
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .to_vec();
        aplatir(&parametres, "", &mut champs);
        let r = self.formulaire("/webservice/rest/server.php", &champs)?;
        if plein(r.get("exception")) {
            if matches!(texte(&r, "errorcode").as_str(), "invalidtoken" | "accessexception") {
                return jeton("connexion expirée, reconnecte-toi");
            }
            let dit = [texte(&r, "message"), texte(&r, "errorcode")].into_iter().find(|t| !t.is_empty());
            return moodle(dit.unwrap_or("erreur Moodle".into()));
        }
        Ok(r)
    }

    pub fn infos(&self) -> Fait<Value> {
        self.appeler("core_webservice_get_site_info", j!({}))
    }

    pub fn cours(&self, utilisateur: &Value) -> Fait<Vec<Value>> {
        liste_de(self.appeler("core_enrol_get_users_courses", j!({"userid": utilisateur}))?)
    }

    pub fn contenus(&self, cours: &Value) -> Fait<Vec<Value>> {
        liste_de(self.appeler("core_course_get_contents", j!({"courseid": cours}))?)
    }

    /// Cours, chacun avec ses devoirs
    pub fn devoirs(&self, cours: Vec<Value>) -> Fait<Vec<Value>> {
        let r = self.appeler("mod_assign_get_assignments", j!({"courseids": cours}))?;
        if r.is_object() { Ok(liste(&r, "courses").to_vec()) } else { moodle("réponse inattendue") }
    }

    pub fn notes(&self, cours: &Value, utilisateur: &Value) -> Fait<Vec<Value>> {
        let r = self.appeler("gradereport_user_get_grade_items", j!({"courseid": cours, "userid": utilisateur}))?;
        if r.is_object() { Ok(liste(&r, "usergrades").to_vec()) } else { moodle("réponse inattendue") }
    }

    // ---------------------------------------------------------------- fichiers

    /// Télécharge un fichier de cours (jeton ajouté à l'adresse), écrit à côté (caché) puis mis à sa place par `ranger`.
    ///
    /// Coupé en route (Wi-Fi, veille, fenêtre fermée), ce qui est reçu est gardé et le prochain essai demande la suite (Range). Elle
    /// n'est ajoutée que si le serveur prouve que c'est le même fichier : même ETag (ou même date) et même taille totale. Sinon
    /// tout est recommencé : jamais la moitié de deux versions. Annulé : ce qui est reçu est effacé.
    pub fn telecharger(&self, adresse: &str, dest: &Path, arret: Option<&Arret>, ranger: Option<Ranger>) -> Fait<()> {
        let Some(mut url) = Url::parse(adresse).ok().filter(|u| self.chez_elle(u)) else {
            return moodle("fichier hors de la Moodle : refusé");
        };
        url.set_fragment(None);
        url.query_pairs_mut().append_pair("token", &self.jeton);
        if let Some(d) = dest.parent() {
            fs::create_dir_all(d).or_else(|e| moodle(format!("téléchargement impossible ({})", raison(&e))))?;
        }
        let (part, info) = partiels(dest);
        let effacer = || {
            let _ = fs::remove_file(&info);
            let _ = fs::remove_file(&part);
        };
        match self.recevoir(url, &part, &info, arret) {
            Ok(()) => {}
            Err(Raison::Echec(Echec::Annule)) => {
                effacer();
                return moodle("téléchargement annulé");
            }
            Err(Raison::Disque(e)) if matches!(e.raw_os_error(), Some(PLEIN | QUOTA)) => {
                effacer();
                return moodle("disque plein");
            }
            Err(r) => {
                let reprise = info.exists();
                if !reprise {
                    effacer(); // rien ne prouverait que la suite est celle du même fichier
                }
                return match r {
                    Raison::Erreur(e) => Err(e),
                    Raison::Echec(Echec::Coupe) if reprise => moodle("connexion coupée, le prochain essai reprendra la suite"),
                    Raison::Echec(Echec::Coupe) => moodle("fichier reçu incomplet, réessaie"),
                    Raison::Echec(e) => moodle(format!("téléchargement impossible ({})", pourquoi(&e))),
                    Raison::Statut(n) => moodle(format!("téléchargement impossible (la Moodle a répondu {n})")),
                    Raison::Disque(e) => moodle(format!("téléchargement impossible ({})", raison(&e))),
                };
            }
        }
        let _ = fs::remove_file(&info);
        let garde = match ranger {
            Some(f) => f(&part),
            None => garder_ancien(dest, &part).and_then(|g| fs::rename(&part, dest).map(|()| g)),
        };
        let garde = garde.or_else(|e| moodle(format!("fichier impossible à ranger ({})", raison(&e))))?;
        self.gardes.fetch_add(usize::from(garde), Ordering::Relaxed);
        Ok(())
    }

    fn recevoir(&self, url: Url, part: &Path, info: &Path, arret: Option<&Arret>) -> Result<(), Raison> {
        let (repere, mut debut) = Repere::lire(part, info).unwrap_or_default();
        let mut r = loop {
            let entetes = if debut > 0 {
                let preuve = if repere.etag.is_empty() { &repere.date } else { &repere.etag };
                vec![format!("Range: bytes={debut}-"), format!("If-Range: {preuve}")]
            } else {
                vec![]
            };
            match self.ouvrir(url.clone(), None, &entetes, arret) {
                Err(Raison::Statut(412 | 416)) if debut > 0 => debut = 0,
                Ok(r) if debut > 0 && r.statut == 206 && !repere.est_la_suite(&r, debut) => debut = 0,
                r => break r?,
            }
        };
        if r.statut != 206 {
            debut = 0; // le serveur renvoie tout : Range ignoré, ou fichier changé
        }
        let annonce: Option<u64> = r.entete("Content-Length").parse().ok();
        let total = annonce.map(|n| debut + n);
        // une erreur de Moodle arrive en JSON avec le code 200 : assez d'octets pour la reconnaître avant de rien écrire
        let mut tampon = vec![0; 64 << 10];
        let mut tete = vec![];
        while tete.len() < 4096 {
            match r.lire(&mut tampon, arret) {
                Ok(0) => break,
                Ok(n) => tete.extend_from_slice(&tampon[..n]),
                Err(Echec::Annule) => return Err(Echec::Annule.into()),
                Err(e) if tete.is_empty() => return Err(e.into()),
                Err(_) => break, // ce qui est reçu est gardé, la coupure est dite plus bas
            }
        }
        if debut == 0 && refus(&tete) {
            let reste = REPONSE_MAX;
            while tete.len() < reste {
                match r.lire(&mut tampon, arret)? {
                    0 => break,
                    n => tete.extend_from_slice(&tampon[..n]),
                }
            }
            let dit = serde_json::from_slice::<Value>(&tete).ok().map(|v| texte(&v, "error")).filter(|t| !t.is_empty());
            return Err(Erreur::Moodle(dit.unwrap_or("téléchargement refusé".into())).into());
        }
        let mut f = if debut > 0 {
            File::options().append(true).open(part)?
        } else {
            let _ = fs::remove_file(info);
            let f = File::create(part)?;
            Repere::de(&r, total).ecrire(info)?;
            f
        };
        f.write_all(&tete)?;
        let mut recu = debut + tete.len() as u64;
        loop {
            match r.lire(&mut tampon, arret)? {
                0 => break,
                n => {
                    f.write_all(&tampon[..n])?;
                    recu += n as u64;
                }
            }
        }
        if total.is_some_and(|t| t != recu) {
            return Err(Echec::Coupe.into());
        }
        f.sync_all()?; // sinon une coupure laisse un fichier vide sous le bon nom, « déjà hors ligne »
        Ok(())
    }
}

/// ENOSPC, EDQUOT
const PLEIN: i32 = 28;
const QUOTA: i32 = 122;

enum Raison {
    Erreur(Erreur),
    Statut(u16),
    Echec(Echec),
    Disque(io::Error),
}
impl From<Erreur> for Raison {
    fn from(e: Erreur) -> Self {
        Raison::Erreur(e)
    }
}
impl From<Echec> for Raison {
    fn from(e: Echec) -> Self {
        Raison::Echec(e)
    }
}
impl From<io::Error> for Raison {
    fn from(e: io::Error) -> Self {
        Raison::Disque(e)
    }
}

fn pourquoi(e: &Echec) -> &'static str {
    match e {
        Echec::Panne(t) => t,
        Echec::Coupe => "connexion coupée",
        Echec::Annule => "annulé",
    }
}

/// Une erreur du système, sans « (os error 13) »
pub fn raison(e: &io::Error) -> String {
    match e.kind() {
        io::ErrorKind::PermissionDenied => "accès refusé".into(),
        io::ErrorKind::NotFound => "fichier ou dossier absent".into(),
        io::ErrorKind::StorageFull | io::ErrorKind::QuotaExceeded => "disque plein".into(),
        io::ErrorKind::ReadOnlyFilesystem => "disque en lecture seule".into(),
        io::ErrorKind::InvalidFilename => "nom trop long".into(),
        _ => e.to_string().split(" (os error").next().unwrap_or_default().into(),
    }
}

fn liste_de(v: Value) -> Fait<Vec<Value>> {
    match v {
        Value::Array(l) => Ok(l),
        _ => moodle("réponse inattendue"),
    }
}

/// Un jeton est un mot court : autre chose n'est ni rangé ni renvoyé.
fn jeton_sain(t: &str) -> Fait<&str> {
    let sain = (1..=JETON_MAX).contains(&t.len()) && t.bytes().all(|c| c.is_ascii_graphic());
    if sain { Ok(t) } else { jeton("jeton de connexion illisible") }
}

/// smokycampus://token=<base64(md5(site+passeport):::jeton[:::jeton privé])> → jeton, signature vérifiée.
pub fn lire_retour(adresse: &str, site: &str, passeport: &str) -> Fait<String> {
    let sur = |c: char| c.is_ascii_alphanumeric() || "+/=_-".contains(c);
    let brut = adresse.match_indices("token=").map(|(i, _)| &adresse[i + 6..]).find(|t| t.starts_with(sur));
    let Some(brut) = brut else { return jeton("retour de connexion sans jeton") };
    let code: String = brut.chars().take_while(|c| sur(*c)).map(|c| match c { '-' => '+', '_' => '/', c => c }).filter(|c| *c != '=').collect();
    let moteur = base64::engine::general_purpose::STANDARD_NO_PAD;
    let Some(t) = moteur.decode(code).ok().and_then(|o| String::from_utf8(o).ok()) else { return jeton("jeton de connexion illisible") };
    let parties: Vec<&str> = t.split(":::").collect();
    let [signature, recu, ..] = parties[..] else { return jeton("jeton de connexion incomplet") };
    let site = normaliser(site)?;
    let attendu = |s: String| Md5::digest(s).iter().map(|o| format!("{o:02x}")).collect::<String>();
    if signature != attendu(format!("{site}{passeport}")) && signature != attendu(format!("{site}/{passeport}")) {
        return jeton("signature du retour de connexion invalide (autre site ?)");
    }
    jeton_sain(recu).map(Into::into)
}

/// `{"error": …, "errorcode": …}` à la place du fichier
fn refus(tete: &[u8]) -> bool {
    tete.trim_ascii_start().starts_with(b"{") && tete.windows(9).any(|m| m == b"errorcode")
}

// ==================================================================== reprise

/// Fichier en cours de réception et ce qui permet de le reprendre. Cachés, et en .tmp : SMOKY NAS ne les copie pas.
pub fn partiels(dest: &Path) -> (PathBuf, PathBuf) {
    let a_cote = |suffixe: &str| {
        let mut n = std::ffi::OsString::from(".");
        n.push(dest.file_name().unwrap_or_default());
        n.push(suffixe);
        dest.with_file_name(n)
    };
    (a_cote(".part.tmp"), a_cote(".part.i.tmp"))
}

#[derive(Default)]
struct Repere {
    etag: String,
    date: String,
    total: u64,
}

impl Repere {
    fn de(r: &Reponse, total: Option<u64>) -> Self {
        let etag = r.entete("ETag");
        // « W/ » : ressemblant, pas identique
        let etag = if etag.starts_with("W/") { "" } else { etag };
        Repere { etag: etag.into(), date: r.entete("Last-Modified").into(), total: total.unwrap_or(0) }
    }

    fn ecrire(&self, info: &Path) -> io::Result<()> {
        if self.total == 0 || (self.etag.is_empty() && self.date.is_empty()) {
            return Ok(());
        }
        fs::write(info, json(&j!({"etag": self.etag, "date": self.date, "total": self.total})))
    }

    /// Avec le nombre d'octets déjà reçus ; `None` : tout est à demander.
    fn lire(part: &Path, info: &Path) -> Option<(Self, u64)> {
        let v: Objet = serde_json::from_slice(&fs::read(info).ok()?).ok()?;
        let t = |c: &str| Some(v.get(c)?.as_str()?.to_string());
        let r = Repere { etag: t("etag")?, date: t("date")?, total: v.get("total")?.as_u64()? };
        let n = fs::metadata(part).ok()?.size();
        let propre = !r.etag.chars().chain(r.date.chars()).any(char::is_control);
        ((!r.etag.is_empty() || !r.date.is_empty()) && propre && 0 < n && n < r.total).then_some((r, n))
    }

    fn est_la_suite(&self, r: &Reponse, debut: u64) -> bool {
        // « bytes 100-199/200 »
        let plage = (|| {
            let (bornes, total) = r.entete("Content-Range").strip_prefix("bytes ")?.split_once('/')?;
            let (a, b) = bornes.split_once('-')?;
            Some((a.parse::<u64>().ok()?, b.parse::<u64>().ok()?, total.parse::<u64>().ok()?))
        })();
        let nouveau = Repere::de(r, None);
        let preuve = if self.etag.is_empty() { nouveau.date == self.date } else { nouveau.etag == self.etag };
        preuve && plage.is_some_and(|(a, b, t)| a == debut && b.checked_add(1) == Some(t) && t == self.total)
    }
}

fn identiques(a: &Path, b: &Path) -> io::Result<bool> {
    let (mut a, mut b) = (io::BufReader::new(File::open(a)?), io::BufReader::new(File::open(b)?));
    if a.get_ref().metadata()?.len() != b.get_ref().metadata()?.len() {
        return Ok(false);
    }
    let (mut x, mut y) = (vec![0; 64 << 10], vec![0; 64 << 10]);
    loop {
        let n = a.read(&mut x)?;
        if n == 0 {
            return Ok(true);
        }
        b.read_exact(&mut y[..n])?;
        if x[..n] != y[..n] {
            return Ok(false);
        }
    }
}

/// Un fichier déjà là et différent (sujet annoté, puis « Tout télécharger ») est renommé à côté, jamais remplacé : « td1.pdf »
/// devient « td1 (gardé du 23-12-2026).pdf ».
pub fn garder_ancien(dest: &Path, nouveau: &Path) -> io::Result<bool> {
    let Ok(m) = fs::metadata(dest) else { return Ok(false) };
    if identiques(dest, nouveau)? {
        return Ok(false);
    }
    let (a, mois, j) = civil(locale_de(m.mtime()).jour());
    let jour = format!("{j:02}-{mois:02}-{a:04}");
    let (base, ext) = (dest.file_stem().unwrap_or_default(), dest.extension());
    let libre = (1..)
        .map(|n| {
            let mut nom = base.to_os_string();
            nom.push(format!(" (gardé du {jour}{})", if n > 1 { format!(", {n}") } else { String::new() }));
            if let Some(e) = ext {
                nom.push(".");
                nom.push(e);
            }
            dest.with_file_name(nom)
        })
        .find(|p| !p.exists());
    fs::rename(dest, libre.expect("il y a toujours un numéro libre"))?;
    Ok(true)
}

/// Numéro d'un cours, d'un devoir… tel que la Moodle l'a donné
pub fn numero(v: &Value) -> i64 {
    entier(v.get("id"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adresses() {
        for (t, site) in [
            ("moodle.univ.fr/login/index.php", "https://moodle.univ.fr"),
            ("https://ent.univ.fr/moodle/my/", "https://ent.univ.fr/moodle"),
            (" https://ent.univ.fr/moodle/course/view.php?id=3#x ", "https://ent.univ.fr/moodle"),
            ("https://ent.univ.fr/mycampus", "https://ent.univ.fr/mycampus"),
            ("HTTPS://ent.univ.fr", "https://ent.univ.fr"),
            ("http://127.0.0.1:80/a", "http://127.0.0.1:80/a"),
        ] {
            assert_eq!(normaliser(t).unwrap(), site, "{t}");
        }
        for t in ["", "/", "http://moodle.univ.fr", "ftp://moodle.univ.fr", "https://moi:mdp@moodle.univ.fr", "https://", "https://a b", "file:///etc"] {
            assert!(normaliser(t).is_err(), "{t}");
        }
    }

    #[test]
    fn parametres() {
        let mut l = vec![];
        aplatir(&j!({"courseids": [7, 9], "x": true, "o": [{"name": "a"}], "n": null}), "", &mut l);
        let l: Vec<_> = l.iter().map(|(k, v)| (k.as_str(), v.as_str())).collect();
        assert_eq!(l, [("courseids[0]", "7"), ("courseids[1]", "9"), ("x", "1"), ("o[0][name]", "a")]);
        assert_eq!(formulaire(&[("é[0]".into(), "a b&=".into())]), "%C3%A9%5B0%5D=a+b%26%3D");
    }

    #[test]
    fn meme_moodle() {
        let m = Moodle::nouvelle("https://moodle.univ.fr", "JETON").unwrap();
        for piege in [
            "https://moodle.univ.fr.evil.example/pluginfile.php/1/x.pdf",
            "https://moodle.univ.fr@evil.example/pluginfile.php/1/x.pdf",
            "https://a@moodle.univ.fr/pluginfile.php/1/x.pdf",
            "https://moodle.univ.fr:8443/pluginfile.php/1/x.pdf",
            "https://evil.example\\@moodle.univ.fr/x.pdf",
            "http://moodle.univ.fr/pluginfile.php/1/x.pdf",
            "//evil.example/x.pdf",
            "/x.pdf",
            "file:///etc/passwd",
            "",
        ] {
            assert!(!m.meme_site(piege), "{piege}");
            // refusé avant toute connexion et avant de créer un dossier
            let e = m.telecharger(piege, Path::new("/nulle/part/x.pdf"), None, None).unwrap_err();
            assert_eq!(e.to_string(), "fichier hors de la Moodle : refusé");
        }
        assert!(m.meme_site("https://MOODLE.univ.fr/webservice/pluginfile.php/1/x.pdf"));
        let m = Moodle::nouvelle("https://univ.fr/moodle", "JETON").unwrap();
        assert!(m.meme_site("https://univ.fr/moodle/pluginfile.php/1/x.pdf"));
        for piege in ["https://univ.fr/moodle-pirate/x.pdf", "https://univ.fr/moodle/../autre/x.pdf", "https://univ.fr/moodle/%2e%2e/autre"] {
            assert!(!m.meme_site(piege), "{piege}");
        }
        assert!(!format!("{m:?}").contains("JETON"));
    }

    #[test]
    fn redirections() {
        let m = Moodle::nouvelle("https://moodle.univ.example", "jeton0secret").unwrap();
        let ici = Url::parse("https://moodle.univ.example/pluginfile.php/1/a.pdf?token=jeton0secret").unwrap();
        let refus = |vers: &str| m.suite(&ici, vers).unwrap_err().to_string();
        for vers in ["http://moodle.univ.example/a.pdf", "http://ailleurs.example/", "file:///etc/passwd", "ftp://moodle.univ.example/a"] {
            assert_eq!(refus(vers), "redirection vers une adresse non chiffrée : refusée", "{vers}");
        }
        let code: String = "jeton0secret".bytes().map(|o| format!("%{o:02x}")).collect();
        let deux_fois = code.replace('%', "%25");
        for vers in ["?token=jeton0secret", &format!("?r={code}"), &format!("?r={deux_fois}"), "#jeton0secret"] {
            assert_eq!(refus(&format!("https://ailleurs.example/{vers}")), "redirection hors de la Moodle : refusée", "{vers}");
        }
        assert_eq!(refus("//jeton0secret.example/"), "redirection hors de la Moodle : refusée");
        assert_eq!(m.suite(&ici, "/b?token=jeton0secret").unwrap().as_str(), "https://moodle.univ.example/b?token=jeton0secret");
        assert_eq!(m.suite(&ici, "https://objets.example/x?signature=1").unwrap().host_str(), Some("objets.example"));
    }

    #[test]
    fn retour_signe() {
        let (site, passeport) = ("https://moodle.univ.fr", "abc123");
        let signe = |t: &str| Md5::digest(t).iter().map(|o| format!("{o:02x}")).collect::<String>();
        let coder = |t: String| base64::engine::general_purpose::STANDARD.encode(t);
        for s in ["https://moodle.univ.frabc123", "https://moodle.univ.fr/abc123"] {
            let t = coder(format!("{}:::jetonSSO:::prive", signe(s)));
            for t in [t.clone(), t.replace('=', ""), t.replace('+', "-").replace('/', "_")] {
                assert_eq!(lire_retour(&format!("smokycampus://token={t}"), site, passeport).unwrap(), "jetonSSO");
            }
        }
        for (t, attendu) in [
            (coder("0000:::vole".into()), "signature du retour de connexion invalide (autre site ?)"),
            (coder("rien".into()), "jeton de connexion incomplet"),
            (coder(format!("{}:::a\nurl = \"x\"", signe("https://moodle.univ.frabc123"))), "jeton de connexion illisible"),
            ("é".into(), "retour de connexion sans jeton"),
            ("A".into(), "jeton de connexion illisible"),
        ] {
            assert_eq!(lire_retour(&format!("smokycampus://token={t}"), site, passeport).unwrap_err().to_string(), attendu);
        }
        assert!(Moodle::nouvelle(site, "").unwrap().page_universite(passeport).ends_with("launch.php?service=moodle_mobile_app&passport=abc123&urlscheme=smokycampus"));
    }
}
