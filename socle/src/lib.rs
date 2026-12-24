//! Socle Rust des applis SMOKY. Le thème et les composants Slint sont dans `ui/` (`import { … } from "@smoky"`).
//!
//! - `fichiers` : dossier de réglages, écriture atomique ;
//! - `trousseau` : secrets dans le trousseau du système, jamais ailleurs ;
//! - `fenetre` : moteur d'affichage, police choisie dans Helper, fenêtre cachée ou non ;
//! - `capture` : rendu sans écran, pour les tests et `tools/captures.sh`.

pub mod capture;
pub mod fenetre;
pub mod fichiers;
#[cfg(feature = "trousseau")]
pub mod trousseau;
