//! Recherche officielle (API Web de Spotify). Elle exige un identifiant d'application : celui que l'utilisateur crée avec
//! son compte Premium. Celui de librespot n'est jamais utilisé ici. Ce module ne fait que lire et écrire les messages.

use crate::modele::{Morceau, Raison};
use serde::Deserialize;

/// Maximum accepté par `GET /search` depuis février 2026 pour une application personnelle.
pub const PAR_PAGE: u32 = 10;

pub fn adresse(texte: &str, depuis: u32) -> String {
    let debut = "https://api.spotify.com/v1/search?".to_string();
    let n = debut.len();
    form_urlencoded::Serializer::for_suffix(debut, n)
        .append_pair("type", "track")
        .append_pair("limit", &PAR_PAGE.to_string())
        .append_pair("offset", &depuis.to_string())
        .append_pair("q", texte)
        .finish()
}

pub fn raison(code: u16) -> Raison {
    match code {
        400 | 401 => Raison::Expiree,
        403 => Raison::Refusee,
        429 => Raison::Limite,
        _ => Raison::Autre,
    }
}

#[derive(Deserialize)]
pub struct Jetons {
    pub access_token: String,
    #[serde(default)]
    pub refresh_token: Option<String>,
    #[serde(default)]
    pub expires_in: u64,
}

#[derive(Deserialize)]
struct Reponse {
    tracks: Page,
}
#[derive(Deserialize)]
struct Page {
    #[serde(default)]
    items: Vec<Option<Titre>>,
    #[serde(default)]
    next: Option<String>,
}
#[derive(Deserialize)]
struct Titre {
    uri: String,
    name: String,
    #[serde(default)]
    duration_ms: u32,
    #[serde(default)]
    artists: Vec<Nom>,
    album: Option<Album>,
}
#[derive(Deserialize)]
struct Nom {
    name: String,
}
#[derive(Deserialize)]
struct Album {
    name: String,
    #[serde(default)]
    images: Vec<Image>,
}
#[derive(Deserialize)]
struct Image {
    url: String,
    #[serde(default)]
    height: Option<u32>,
}

/// L'identifiant d'image en bout d'adresse, seulement si c'en est un (40 chiffres hexadécimaux).
fn identifiant(url: &str) -> String {
    let id = url.rsplit('/').next().unwrap_or("");
    if id.len() == 40 && id.bytes().all(|c| c.is_ascii_hexdigit()) { id.into() } else { String::new() }
}

pub fn lire(json: &[u8]) -> Result<(Vec<Morceau>, bool), Raison> {
    let r: Reponse = serde_json::from_slice(json).map_err(|_| Raison::Autre)?;
    let morceaux = r.tracks.items.into_iter().flatten().filter(|t| t.uri.starts_with("spotify:track:")).map(|t| {
        let (album, mut images) = t.album.map_or((String::new(), vec![]), |a| (a.name, a.images));
        images.sort_by_key(|i| i.height.unwrap_or(0));
        let choisir = |min: u32| images.iter().find(|i| i.height.unwrap_or(0) >= min).or(images.last()).map(|i| identifiant(&i.url)).unwrap_or_default();
        Morceau {
            uri: t.uri,
            titre: t.name,
            artistes: t.artists.into_iter().map(|a| a.name).collect::<Vec<_>>().join(", "),
            album,
            duree_ms: t.duration_ms,
            vignette: choisir(60),
            pochette: choisir(200),
        }
    });
    Ok((morceaux.collect(), r.tracks.next.is_some()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reponse_de_la_recherche() {
        let (p, g) = ("a".repeat(40), "b".repeat(40));
        let json = format!(r#"{{"tracks":{{"next":"https://x","items":[null,
            {{"uri":"spotify:track:x","name":"Titre","duration_ms":1000,"artists":[{{"name":"A"}},{{"name":"B"}}],
              "album":{{"name":"Alb","images":[{{"url":"https://i.scdn.co/image/{g}","height":300}},{{"url":"https://i.scdn.co/image/{p}","height":64}}]}}}},
            {{"uri":"file:///etc/passwd","name":"piège","album":null}}]}}}}"#);
        let (m, reste) = lire(json.as_bytes()).unwrap();
        assert!(reste);
        assert_eq!(m.len(), 1);
        assert_eq!((m[0].artistes.as_str(), &m[0].vignette, &m[0].pochette), ("A, B", &p, &g));
        assert_eq!(lire(b"<html>"), Err(Raison::Autre));
        assert_eq!(identifiant("https://i.scdn.co/image/../../x"), "");
    }

    #[test]
    fn adresse_encodee() {
        assert_eq!(adresse("été & co", 10), "https://api.spotify.com/v1/search?type=track&limit=10&offset=10&q=%C3%A9t%C3%A9+%26+co");
    }
}
