//! Réglages de l'appli : `~/.config/smoky/musique.json`. Aucun secret ici (ils sont dans le trousseau).

use crate::modele::Debit;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
pub enum Qualite {
    /// 320 kbit/s sur secteur, 160 sur batterie
    #[default]
    Auto,
    Haute,
    Economie,
}

impl Qualite {
    pub fn debit(self, secteur: bool) -> Debit {
        match self {
            Qualite::Haute => Debit::K320,
            Qualite::Economie => Debit::K160,
            Qualite::Auto if secteur => Debit::K320,
            Qualite::Auto => Debit::K160,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Reglages {
    pub qualite: Qualite,
    /// 0 à 100
    pub volume: u8,
    pub aleatoire: bool,
    /// Identifiant d'application Spotify créé par l'utilisateur, pour la recherche officielle (ce n'est pas un secret)
    pub client_id: String,
}

impl Default for Reglages {
    fn default() -> Self {
        Reglages { qualite: Qualite::Auto, volume: 80, aleatoire: false, client_id: String::new() }
    }
}

pub fn chemin() -> PathBuf {
    smoky_socle::fichiers::config().join("musique.json")
}

impl Reglages {
    pub fn lire(p: &Path) -> Self {
        let mut r: Reglages = std::fs::read_to_string(p).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
        r.volume = r.volume.min(100);
        r
    }

    pub fn ecrire(&self, p: &Path) -> std::io::Result<()> {
        smoky_socle::fichiers::ecrire(p, serde_json::to_string_pretty(self).unwrap().as_bytes())
    }
}

/// Sur secteur ? Lu dans /sys au moment de lancer un titre, jamais surveillé. Sans bloc d'alimentation visible : oui.
pub fn sur_secteur(racine: &Path) -> bool {
    let mut vu = false;
    for e in std::fs::read_dir(racine).into_iter().flatten().flatten() {
        let lit = |n: &str| std::fs::read_to_string(e.path().join(n)).unwrap_or_default().trim().to_string();
        if lit("type") == "Mains" {
            vu = true;
            if lit("online") == "1" {
                return true;
            }
        }
    }
    !vu
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fichier_abime_ou_ancien() {
        let d = std::env::temp_dir().join(format!("musique-reglages-{}", std::process::id()));
        let p = d.join("a/musique.json");
        assert_eq!(Reglages::lire(&p), Reglages::default());
        let r = Reglages { volume: 30, qualite: Qualite::Haute, ..Default::default() };
        r.ecrire(&p).unwrap();
        assert_eq!(Reglages::lire(&p), r);
        std::fs::write(&p, r#"{"volume": 250, "inconnu": 1}"#).unwrap();
        assert_eq!(Reglages::lire(&p).volume, 100);
        std::fs::write(&p, "{").unwrap();
        assert_eq!(Reglages::lire(&p), Reglages::default());
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn debit_selon_l_alimentation() {
        assert_eq!(Qualite::Auto.debit(true), Debit::K320);
        assert_eq!(Qualite::Auto.debit(false), Debit::K160);
        assert_eq!(Qualite::Haute.debit(false), Debit::K320);
        let d = std::env::temp_dir().join(format!("musique-ac-{}", std::process::id()));
        std::fs::create_dir_all(d.join("AC0")).unwrap();
        assert!(sur_secteur(&d), "aucun bloc connu");
        std::fs::write(d.join("AC0/type"), "Mains\n").unwrap();
        std::fs::write(d.join("AC0/online"), "0\n").unwrap();
        assert!(!sur_secteur(&d));
        std::fs::write(d.join("AC0/online"), "1\n").unwrap();
        assert!(sur_secteur(&d));
        std::fs::remove_dir_all(d).unwrap();
    }
}
