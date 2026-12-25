//! Téléchargement d'un agenda en ligne, par `curl` (déjà dans l'image : aucune bibliothèque TLS de plus à tenir à jour).
//!
//! L'adresse d'un agenda privé vaut un mot de passe : elle passe par l'entrée standard, jamais en argument (visible de tous dans
//! /proc), et aucun message n'est repris de curl, qui la cite. Certificat vérifié, taille et durée bornées.

use crate::ics::{Refus, TAILLE_MAX};
use std::io::{Read, Write};
use std::process::{Command, Stdio};

/// s : durée entière, sinon un serveur au compte-goutte retiendrait la passe sans limite
const TOTAL: u32 = 60;
/// s : silence du serveur
const SILENCE: u32 = 20;

/// `webcal://` accepté. None : ce n'est pas une adresse web.
fn adresse(url: &str) -> Option<String> {
    let url = url.strip_prefix("webcal://").map_or(url.into(), |u| format!("https://{u}"));
    let web = url.starts_with("https://") || url.starts_with("http://");
    (web && !url.contains(|c: char| c.is_control() || c.is_whitespace())).then_some(url)
}

pub fn telecharger(url: &str) -> Result<String, Refus> {
    let url = adresse(url).ok_or("adresse attendue en https://")?;
    // une redirection ne fait jamais repasser une adresse privée en clair
    let suite = if url.starts_with("https://") { "=https" } else { "=http,https" };
    let reglages = format!(
        "url = \"{}\"\ngloboff\nsilent\nfail\nlocation\nmax-redirs = 10\nproto = \"=http,https\"\nproto-redir = \"{suite}\"\n\
         connect-timeout = {SILENCE}\nmax-time = {TOTAL}\nspeed-limit = 1\nspeed-time = {SILENCE}\nmax-filesize = {TAILLE_MAX}\n\
         user-agent = \"SMOKY-PLANNER/0.6\"\nwrite-out = \"%{{stderr}}%{{http_code}}\"\n",
        url.replace('\\', "\\\\").replace('"', "\\\"")
    );
    // « -q » : jamais les réglages personnels de curl (.curlrc)
    let mut c = Command::new("curl");
    c.args(["-q", "--config", "-"]).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut curl = c.spawn().map_err(|_| "curl est introuvable")?;
    let envoye = curl.stdin.take().map(|mut s| s.write_all(reglages.as_bytes()));
    let mut recu = vec![];
    let lu = curl.stdout.take().map(|s| s.take(TAILLE_MAX as u64 + 1).read_to_end(&mut recu));
    let mut code = String::new();
    if recu.len() > TAILLE_MAX || !matches!((&envoye, &lu), (Some(Ok(())), Some(Ok(_)))) {
        let _ = curl.kill();
    } else if let Some(s) = curl.stderr.take() {
        let _ = s.take(200).read_to_string(&mut code);
    }
    let fin = curl.wait().ok().and_then(|s| s.code());
    if recu.len() > TAILLE_MAX || fin == Some(63) {
        return Err("calendrier trop gros".into());
    }
    match fin {
        Some(0) => {}
        Some(22) => return Err(format!("le serveur a répondu {}", code.trim())),
        Some(28) => return Err("le serveur répond trop lentement".into()),
        Some(18) => return Err("calendrier reçu incomplet".into()),
        Some(1) => return Err("ce lien renvoie vers une adresse non chiffrée".into()),
        Some(35 | 51 | 53 | 54 | 58 | 59 | 60 | 66 | 77 | 80 | 82 | 83 | 90 | 91) => return Err("certificat du serveur refusé".into()),
        _ => return Err("serveur injoignable".into()),
    }
    let texte = String::from_utf8_lossy(&recu).into_owned();
    if !texte.contains("BEGIN:VCALENDAR") {
        return Err("ce lien ne renvoie pas un calendrier .ics".into());
    }
    if !texte.contains("END:VCALENDAR") {
        // connexion coupée
        return Err("calendrier reçu incomplet".into());
    }
    Ok(texte)
}

#[test]
fn adresses() {
    assert_eq!(adresse("webcal://fac.example/a.ics").as_deref(), Some("https://fac.example/a.ics"));
    for faux in ["", "file:///etc/passwd", "ftp://x", "fac.example/a.ics", "https://a\nurl = \"b\"", "https://a b"] {
        assert_eq!(adresse(faux), None, "{faux}");
    }
}
