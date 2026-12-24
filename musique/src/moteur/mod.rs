//! Lecture de la musique, derrière un trait : le vrai moteur (un processus à part), ou un faux pour les tests et la démo.

pub mod api;
pub mod faux;
pub mod oauth;
pub mod processus;
pub mod spotify;

use crate::modele::{Commande, Evenement};

pub trait Moteur {
    fn envoyer(&mut self, c: Commande);
    /// Arrête la lecture et oublie la session. Le moteur repart à la commande suivante.
    fn arreter(&mut self);
}

/// Où vont les nouvelles du moteur (appelé depuis un autre fil).
pub type Sortie = std::sync::Arc<dyn Fn(Evenement) + Send + Sync>;
