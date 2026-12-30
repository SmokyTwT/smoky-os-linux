//! Requêtes HTTP par `curl` (déjà dans l'image : aucune bibliothèque TLS de plus à tenir à jour).
//!
//! L'adresse d'un fichier contient le jeton et une connexion contient le mot de passe : tout passe par l'entrée standard, jamais en
//! argument (visible de tous dans /proc), et aucun message n'est repris de curl, qui cite les adresses. Certificat toujours vérifié.
//! curl ne suit aucune redirection : c'est à `moodle.rs` de contrôler chaque saut.

use smoky_session::commande::attendre;
use smoky_session::ecrit::nombre;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::fd::AsRawFd;
use std::process::{Child, ChildStderr, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use url::Url;

const AGENT: &str = "SMOKY-CAMPUS/0.7 (MoodleMobile compatible)";
const ENTETES_MAX: u64 = 256 << 10;

/// Demande d'annulation, partagée entre la fenêtre et les téléchargements
#[derive(Default)]
pub struct Arret(AtomicBool);

impl Arret {
    pub fn demander(&self) {
        self.0.store(true, Ordering::Relaxed);
    }
    pub fn demande(&self) -> bool {
        self.0.load(Ordering::Relaxed)
    }
}

/// Une requête : avec un corps (type, contenu), c'est un POST.
pub struct Requete<'a> {
    pub url: &'a Url,
    pub corps: Option<(&'a str, &'a str)>,
    pub entetes: &'a [String],
}

#[derive(Debug)]
pub enum Echec {
    /// Pourquoi, sans adresse
    Panne(&'static str),
    /// Moins d'octets que promis
    Coupe,
    Annule,
}

pub struct Reponse {
    pub statut: u16,
    entetes: Vec<(String, String)>,
    corps: ChildStdout,
    plaintes: BufReader<io::Take<ChildStderr>>,
    curl: Child,
}

impl Drop for Reponse {
    fn drop(&mut self) {
        let _ = self.curl.kill();
        let _ = self.curl.wait();
    }
}

/// Entre guillemets dans les réglages de curl
fn cite(t: &str) -> String {
    let mut s = String::from("\"");
    for c in t.chars() {
        match c {
            '"' | '\\' => s.extend(['\\', c]),
            '\n' => s.push_str("\\n"),
            '\r' => s.push_str("\\r"),
            c => s.push(c),
        }
    }
    s + "\""
}

fn raison(code: Option<i32>) -> Echec {
    Echec::Panne(match code {
        Some(5 | 6) => "serveur introuvable",
        Some(7) => "connexion refusée",
        Some(28) => "le serveur ne répond pas",
        Some(18) => return Echec::Coupe,
        Some(52 | 55 | 56 | 92) => "connexion coupée",
        Some(35 | 51 | 53 | 54 | 58 | 59 | 60 | 66 | 77 | 80 | 82 | 83 | 90 | 91) => "certificat du serveur refusé",
        _ => "réponse illisible",
    })
}

pub fn demander(r: &Requete, arret: Option<&Arret>) -> Result<Reponse, Echec> {
    // un serveur muet, comme avec l'ancienne appli ; un essai peut raccourcir l'attente
    let silence = nombre("SMOKY_CAMPUS_DELAI", 25.0).max(1.0) as u32;
    let mut reglages = format!(
        "url = {}\ngloboff\nsilent\ndump-header = \"/dev/stderr\"\nsuppress-connect-headers\nproto = \"={}\"\n\
         connect-timeout = {silence}\nspeed-limit = 1\nspeed-time = {silence}\nuser-agent = {}\n",
        cite(r.url.as_str()),
        r.url.scheme(),
        cite(AGENT)
    );
    for e in r.entetes {
        reglages += &format!("header = {}\n", cite(e));
    }
    if let Some((genre, corps)) = r.corps {
        // une réponse au compte-goutte ne retient pas la fenêtre sans limite
        reglages += &format!("max-time = 300\nheader = {}\ndata-raw = {}\n", cite(&format!("Content-Type: {genre}")), cite(corps));
    }
    // « -q » : jamais les réglages personnels de curl (.curlrc)
    let mut c = Command::new("curl");
    c.args(["-q", "--config", "-"]).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut curl = c.spawn().map_err(|_| Echec::Panne("curl est introuvable"))?;
    let (entree, corps, plaintes) = (curl.stdin.take(), curl.stdout.take().unwrap(), curl.stderr.take().unwrap());
    let mut rep = Reponse { statut: 0, entetes: vec![], corps, plaintes: BufReader::new(plaintes.take(ENTETES_MAX)), curl };
    let _ = entree.map(|mut s| s.write_all(reglages.as_bytes())); // refusé : curl s'arrête, son code le dit
    while rep.statut < 200 {
        // « 100 Continue » d'abord, parfois
        if !rep.lire_entetes(arret)? {
            return Err(raison(rep.curl.wait().ok().and_then(|s| s.code())));
        }
    }
    Ok(rep)
}

impl Reponse {
    /// Un bloc d'en-têtes ; faux : il n'y en a pas (pas de réponse).
    fn lire_entetes(&mut self, arret: Option<&Arret>) -> Result<bool, Echec> {
        (self.statut, self.entetes) = (0, vec![]);
        loop {
            if self.plaintes.buffer().is_empty() {
                patienter(self.plaintes.get_ref().get_ref().as_raw_fd(), arret)?;
            }
            let mut l = vec![];
            match self.plaintes.read_until(b'\n', &mut l) {
                Ok(n) if n > 0 => {}
                _ => return Ok(false),
            }
            let l = String::from_utf8_lossy(&l);
            let l = l.trim_end_matches(['\r', '\n']);
            if l.is_empty() {
                return Ok(self.statut != 0);
            }
            match l.split_once(':') {
                _ if self.statut == 0 => match l.strip_prefix("HTTP/").and_then(|x| x.split(' ').nth(1)?.parse().ok()) {
                    Some(n) => self.statut = n,
                    None => return Ok(false),
                },
                Some((n, v)) => self.entetes.push((n.to_ascii_lowercase(), v.trim().into())),
                None => {}
            }
        }
    }

    pub fn entete(&self, nom: &str) -> &str {
        self.entetes.iter().find(|(n, _)| n.eq_ignore_ascii_case(nom)).map_or("", |(_, v)| v)
    }

    /// La suite du corps ; 0 : fini, et complet.
    pub fn lire(&mut self, tampon: &mut [u8], arret: Option<&Arret>) -> Result<usize, Echec> {
        patienter(self.corps.as_raw_fd(), arret)?;
        match self.corps.read(tampon) {
            Ok(0) => match self.curl.wait().ok().and_then(|s| s.code()) {
                Some(0) => Ok(0),
                code => Err(raison(code)),
            },
            Ok(n) => Ok(n),
            Err(_) => Err(Echec::Coupe),
        }
    }

    /// Tout le corps, `max` octets au plus ; `None` : plus gros.
    pub fn tout(mut self, max: usize) -> Result<Option<Vec<u8>>, Echec> {
        let (mut recu, mut tampon) = (vec![], vec![0; 64 << 10]);
        loop {
            match self.lire(&mut tampon, None)? {
                0 => return Ok(Some(recu)),
                n => recu.extend_from_slice(&tampon[..n]),
            }
            if recu.len() > max {
                return Ok(None);
            }
        }
    }
}

/// Jusqu'au prochain octet. Avec un `arret`, un serveur devenu muet ne retient pas l'annulation.
fn patienter(fd: i32, arret: Option<&Arret>) -> Result<(), Echec> {
    let Some(a) = arret else { return Ok(()) };
    loop {
        if a.demande() {
            return Err(Echec::Annule);
        }
        if attendre(&[fd], 0.5) {
            return Ok(());
        }
    }
}
