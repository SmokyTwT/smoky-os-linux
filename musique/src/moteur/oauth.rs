//! Connexion dans le navigateur (OAuth 2, code + preuve PKCE) : l'appli ne voit jamais le mot de passe. Le navigateur
//! revient sur une adresse locale, écoutée le temps de la connexion seulement.

use crate::modele::Raison;
use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use form_urlencoded::Serializer;
use sha2::{Digest, Sha256};
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::TcpListener;

pub const AUTORISER: &str = "https://accounts.spotify.com/authorize";
pub const JETONS: &str = "https://accounts.spotify.com/api/token";
/// Adresse de retour : celle de librespot. Elle est aussi à recopier dans l'application Spotify de l'utilisateur.
pub const PORT: u16 = 8898;
pub const RETOUR: &str = "http://127.0.0.1:8898/login";
const DELAI: Duration = Duration::from_secs(300);
const PAGE: &str = "<!doctype html><html lang=fr><meta charset=utf-8><title>SMOKY Musique</title>\
<body style='background:#070709;color:#F2F2F4;font:18px Inter,sans-serif;display:grid;place-items:center;height:90vh'><p>";

fn hasard() -> String {
    let mut o = [0u8; 32];
    getrandom::fill(&mut o).expect("le noyau donne toujours du hasard");
    URL_SAFE_NO_PAD.encode(o)
}

pub struct Demande {
    pub client_id: String,
    preuve: String,
    etat: String,
}

impl Demande {
    pub fn nouvelle(client_id: &str) -> Self {
        Demande { client_id: client_id.into(), preuve: hasard(), etat: hasard() }
    }

    pub fn adresse(&self, droits: &str) -> String {
        let mut s = Serializer::for_suffix(format!("{AUTORISER}?"), AUTORISER.len() + 1);
        s.append_pair("response_type", "code")
            .append_pair("client_id", &self.client_id)
            .append_pair("redirect_uri", RETOUR)
            .append_pair("code_challenge_method", "S256")
            .append_pair("code_challenge", &defi(&self.preuve))
            .append_pair("state", &self.etat);
        if !droits.is_empty() {
            s.append_pair("scope", droits);
        }
        s.finish()
    }

    /// Corps de l'échange du code contre les jetons.
    pub fn echange(&self, code: &str) -> String {
        Serializer::new(String::new())
            .append_pair("grant_type", "authorization_code")
            .append_pair("code", code)
            .append_pair("redirect_uri", RETOUR)
            .append_pair("client_id", &self.client_id)
            .append_pair("code_verifier", &self.preuve)
            .finish()
    }

    /// Réponse du navigateur : `None` = pas pour nous (favicon, autre page, état inconnu), on continue d'attendre.
    fn lire(&self, premiere_ligne: &str) -> Option<Result<String, Raison>> {
        let chemin = premiere_ligne.strip_prefix("GET ")?.split(' ').next()?;
        let (page, question) = chemin.split_once('?')?;
        if page != "/login" {
            return None;
        }
        let lit = |nom: &str| form_urlencoded::parse(question.as_bytes()).find(|(n, _)| n == nom).map(|(_, v)| v.into_owned());
        if lit("state")? != self.etat {
            return None;
        }
        Some(lit("code").filter(|c| !c.is_empty()).ok_or(Raison::Refusee))
    }

    pub async fn attendre(&self, ecoute: TcpListener) -> Result<String, Raison> {
        tokio::time::timeout(DELAI, async {
            loop {
                let Ok((flux, _)) = ecoute.accept().await else { continue };
                let mut flux = BufReader::new(flux.take(8192));
                let mut ligne = String::new();
                // un navigateur qui ouvre une connexion sans rien demander ne bloque pas les suivantes
                let lue = tokio::time::timeout(Duration::from_secs(2), async {
                    flux.read_line(&mut ligne).await?;
                    // tout l'en-tête : fermer avant couperait la réponse
                    let mut suite = String::new();
                    while flux.read_line(&mut suite).await? > 2 {
                        suite.clear();
                    }
                    std::io::Result::Ok(())
                });
                if !matches!(lue.await, Ok(Ok(()))) {
                    continue;
                }
                let reponse = self.lire(&ligne);
                let (code, texte) = match &reponse {
                    Some(Ok(_)) => ("200 OK", "C'est bon, tu peux fermer cet onglet et revenir à SMOKY Musique."),
                    Some(Err(_)) => ("200 OK", "Connexion refusée. Tu peux fermer cet onglet."),
                    None => ("404 Not Found", "Rien ici."),
                };
                let corps = format!("{PAGE}{texte}");
                let tout = format!("HTTP/1.1 {code}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{corps}", corps.len());
                let flux = flux.get_mut().get_mut();
                let _ = flux.write_all(tout.as_bytes()).await;
                let _ = flux.shutdown().await;
                if let Some(r) = reponse {
                    return r;
                }
            }
        })
        .await
        .unwrap_or(Err(Raison::Delai))
    }
}

pub async fn ecouter() -> Result<TcpListener, Raison> {
    TcpListener::bind(("127.0.0.1", PORT)).await.map_err(|_| Raison::Port)
}

pub fn renouvellement(client_id: &str, jeton: &str) -> String {
    Serializer::new(String::new())
        .append_pair("grant_type", "refresh_token")
        .append_pair("refresh_token", jeton)
        .append_pair("client_id", client_id)
        .finish()
}

fn defi(preuve: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(preuve))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};

    #[test]
    fn preuve_de_la_norme() {
        // RFC 7636, annexe B
        assert_eq!(defi("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"), "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
        assert_eq!(hasard().len(), 43);
        assert_ne!(hasard(), hasard());
    }

    #[test]
    fn adresse_sans_secret() {
        let d = Demande::nouvelle("abc");
        let a = d.adresse("streaming");
        assert!(a.contains("redirect_uri=http%3A%2F%2F127.0.0.1%3A8898%2Flogin") && a.ends_with("&scope=streaming"));
        assert!(!a.contains(&d.preuve), "la preuve ne part qu'avec l'échange");
        assert!(d.echange("c").contains(&d.preuve));
    }

    #[test]
    fn seule_la_reponse_attendue_compte() {
        let d = Demande::nouvelle("abc");
        let ok = format!("GET /login?code=le%2Bcode&state={} HTTP/1.1", d.etat);
        assert_eq!(d.lire(&ok), Some(Ok("le+code".into())));
        assert_eq!(d.lire(&format!("GET /login?error=access_denied&state={} HTTP/1.1", d.etat)), Some(Err(Raison::Refusee)));
        for l in ["GET /favicon.ico HTTP/1.1", "GET /login?code=x&state=autre HTTP/1.1", "GET /login?code=x HTTP/1.1", "POST /login", ""] {
            assert_eq!(d.lire(l), None, "{l}");
        }
    }

    #[test]
    fn retour_du_navigateur() {
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(async {
            let ecoute = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let port = ecoute.local_addr().unwrap().port();
            let d = Demande::nouvelle("abc");
            let etat = d.etat.clone();
            let navigateur = std::thread::spawn(move || {
                let demander = |q: &str| {
                    let mut s = std::net::TcpStream::connect(("127.0.0.1", port)).unwrap();
                    write!(s, "GET {q} HTTP/1.1\r\nHost: x\r\n\r\n").unwrap();
                    let mut r = String::new();
                    let _ = s.read_to_string(&mut r);
                    r
                };
                assert!(demander("/favicon.ico").starts_with("HTTP/1.1 404"));
                demander(&format!("/login?code=secret&state={etat}"))
            });
            assert_eq!(d.attendre(ecoute).await, Ok("secret".into()));
            assert!(navigateur.join().unwrap().contains("fermer cet onglet"));
        });
    }
}
