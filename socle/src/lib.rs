//! Socle Rust des applis SMOKY. Le thème et les composants Slint sont dans `ui/` (`import { … } from "@smoky"`).
//!
//! - `fichiers` : dossier de réglages, écriture atomique ;
//! - `trousseau` : secrets dans le trousseau du système, jamais ailleurs ;
//! - `fenetre` : moteur d'affichage, police choisie dans Helper, fenêtre cachée ou non ;
//! - `unique`, `ouvrir` : une seule fenêtre par appli, élément à montrer (`--ouvrir`) ;
//! - `temps` : dates du calendrier, heure du PC ;
//! - `assistant`, `regard` : panneau Claude, et ce qu'il voit de la fenêtre ;
//! - `capture` : rendu sans écran, pour les tests et `tools/captures.sh`.

pub mod assistant;
pub mod capture;
pub mod fenetre;
pub mod fichiers;
pub mod ouvrir;
pub mod regard;
pub mod temps;
#[cfg(feature = "trousseau")]
pub mod trousseau;
pub mod unique;
