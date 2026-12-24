//! Données échangées entre l'interface et le moteur de lecture. Le moteur est un autre processus : une ligne JSON par
//! message (voir `moteur::processus`).

use serde::{Deserialize, Serialize};
use std::fmt;

/// Un secret : jamais écrit dans un journal ni dans un message d'erreur.
#[derive(Clone, PartialEq, Serialize, Deserialize)]
pub struct Secret(pub String);

impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("•••")
    }
}

/// Identifiants réutilisables donnés par Spotify après la connexion dans le navigateur (jamais le mot de passe).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Identifiants {
    pub nom: String,
    pub donnees: Secret,
}

/// Accès à la recherche officielle : identifiant d'application créé par l'utilisateur, et son jeton de renouvellement.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct AccesRecherche {
    pub client_id: String,
    pub jeton: Secret,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Morceau {
    pub uri: String,
    pub titre: String,
    pub artistes: String,
    pub album: String,
    pub duree_ms: u32,
    /// Identifiants d'image (hexadécimal) : 64 px pour les listes, 300 px pour le lecteur
    pub vignette: String,
    pub pochette: String,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Liste {
    pub uri: String,
    pub titre: String,
    pub auteur: String,
    pub nombre: u32,
    pub image: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub enum Debit {
    K160,
    K320,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Commande {
    /// Connexion dans le navigateur
    ConnecterNavigateur,
    ConnecterAvec(Identifiants),
    AnnulerConnexion,
    Debit(Debit),
    /// 0 à 65535
    Volume(u16),
    Charger { uri: String, position_ms: u32, lecture: bool },
    Precharger(String),
    Lire,
    Pause,
    Aller(u32),
    Arreter,
    Bibliotheque,
    /// Titres d'une liste, d'un album, d'un artiste, d'un morceau, ou « Titres aimés »
    Contenu(String),
    /// Autorise la recherche officielle avec l'identifiant d'application de l'utilisateur (navigateur)
    AutoriserRecherche { client_id: String },
    Rechercher { texte: String, depuis: u32, acces: AccesRecherche },
    Image(String),
}

#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub enum Raison {
    Reseau,
    /// Identifiants refusés : il faut se reconnecter dans le navigateur
    Expiree,
    Refusee,
    /// Spotify exige un compte Premium
    Premium,
    /// Personne n'a répondu dans le navigateur
    Delai,
    /// Adresse de retour déjà prise sur ce PC
    Port,
    /// Trop de demandes : Spotify demande d'attendre
    Limite,
    Autre,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Evenement {
    OuvrirNavigateur(String),
    Connecte(Identifiants),
    EchecConnexion(Raison),
    /// librespot arrête son processus juste après : le moteur est isolé pour cette raison
    CompteGratuit,
    /// Session coupée par Spotify ou par le réseau
    SessionPerdue,
    Chargement(String),
    Lecture { uri: String, position_ms: u32 },
    EnPause { uri: String, position_ms: u32 },
    PrechargerSuivant(String),
    Fini(String),
    Indisponible(String),
    /// Spotify refuse la clé audio à ce client (comptes récents, voir README de librespot, nov. 2026)
    CleRefusee,
    SortieAudio,
    Listes(Vec<Liste>),
    EchecListes(Raison),
    /// `depuis` : rang du premier de ces titres dans la liste
    Contenu { uri: String, titre: String, depuis: u32, morceaux: Vec<Morceau>, fini: bool },
    EchecContenu { uri: String, raison: Raison },
    RechercheAutorisee(AccesRecherche),
    EchecAutorisation(Raison),
    /// `reste` : il y a d'autres résultats après ceux-ci
    Resultats { texte: String, depuis: u32, morceaux: Vec<Morceau>, reste: bool },
    EchecRecherche(Raison),
    /// JPEG en base64 ; vide = introuvable
    Image { id: String, jpeg: String },
    /// Ajouté par `moteur::processus` : le processus du moteur s'est terminé
    MoteurArrete,
}

/// Ce que l'utilisateur a tapé ou collé : un lien Spotify, ou des mots.
#[derive(Debug, PartialEq)]
pub enum Saisie {
    Lien(String),
    Texte(String),
    Vide,
}

pub fn comprendre(saisie: &str) -> Saisie {
    let s = saisie.trim();
    if s.is_empty() {
        return Saisie::Vide;
    }
    let morceaux: Vec<&str> = if let Some(reste) = s.strip_prefix("spotify:") {
        reste.split(':').collect()
    } else if let Some(reste) = s.strip_prefix("https://open.spotify.com/").or_else(|| s.strip_prefix("open.spotify.com/")) {
        let chemin = reste.split(['?', '#']).next().unwrap_or("");
        chemin.trim_end_matches('/').split('/').filter(|p| !p.starts_with("intl-")).collect()
    } else {
        return Saisie::Texte(s.to_string());
    };
    match morceaux[..] {
        [genre @ ("track" | "album" | "playlist" | "artist"), id] if identifiant(id) => Saisie::Lien(format!("spotify:{genre}:{id}")),
        _ => Saisie::Texte(s.to_string()),
    }
}

fn identifiant(id: &str) -> bool {
    id.len() == 22 && id.bytes().all(|c| c.is_ascii_alphanumeric())
}

/// Un « Client ID » de Spotify : 32 chiffres hexadécimaux.
pub fn client_id_valide(id: &str) -> bool {
    id.len() == 32 && id.bytes().all(|c| c.is_ascii_hexdigit())
}

pub fn duree(ms: u32) -> String {
    let s = ms / 1000;
    if s >= 3600 { format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60) } else { format!("{}:{:02}", s / 60, s % 60) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn liens_colles() {
        let id = "4uLU6hMCjMI75M1A2tKUQC";
        for lien in [
            format!("https://open.spotify.com/track/{id}?si=abc"),
            format!("https://open.spotify.com/intl-fr/track/{id}"),
            format!("  open.spotify.com/track/{id}/ "),
            format!("spotify:track:{id}"),
        ] {
            assert_eq!(comprendre(&lien), Saisie::Lien(format!("spotify:track:{id}")), "{lien}");
        }
        assert_eq!(comprendre("  daft punk "), Saisie::Texte("daft punk".into()));
        assert_eq!(comprendre("   "), Saisie::Vide);
        // jamais transformé en adresse : ni genre inconnu, ni identifiant piégé
        for s in ["spotify:user:moi", "spotify:track:../../x", "https://open.spotify.com/track/a%2Fb", "https://exemple.fr/track/x"] {
            assert!(matches!(comprendre(s), Saisie::Texte(_)), "{s}");
        }
    }

    #[test]
    fn durees_et_identifiant_d_application() {
        assert_eq!(duree(0), "0:00");
        assert_eq!(duree(61_999), "1:01");
        assert_eq!(duree(3_661_000), "1:01:01");
        assert!(client_id_valide(&"a1".repeat(16)));
        assert!(!client_id_valide("a1") && !client_id_valide(&"g1".repeat(16)));
    }

    #[test]
    fn un_secret_ne_s_affiche_jamais() {
        let i = Identifiants { nom: "camille".into(), donnees: Secret("tres-secret".into()) };
        assert!(!format!("{:?}", Commande::ConnecterAvec(i)).contains("tres-secret"));
    }
}
