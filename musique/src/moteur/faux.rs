//! Faux moteur : titres inventés, aucun son, aucun réseau. Il sert aux tests, aux captures et à `smoky-musique --demo`.

use super::{Moteur, Sortie};
use crate::modele::*;

pub struct Faux {
    sortie: Sortie,
    uri: String,
    position: u32,
    /// Commandes reçues (tests)
    pub recu: Vec<Commande>,
}

/// Musique imaginaire : aucun artiste ni album réel.
const TITRES: [(&str, &str, &str, u32); 14] = [
    ("Marée basse", "Lune Artificielle", "Littoral", 214),
    ("Dernier métro pour nulle part", "Les Passagers", "Correspondances", 187),
    ("Verre fumé", "Obsidienne", "Matières", 243),
    ("Une très longue chanson dont le titre ne tient vraiment pas sur une seule ligne", "Orchestre des Phrases Interminables et ses Nombreux Invités", "Digressions", 402),
    ("Braise", "Nox Avril", "Combustion lente", 198),
    ("Glacier", "Nox Avril", "Combustion lente", 226),
    ("Cartes postales", "Hôtel Miramar", "Pension complète", 175),
    ("Néon", "Lune Artificielle", "Littoral", 251),
    ("Trois heures du matin", "Les Passagers", "Correspondances", 332),
    ("Papier calque", "Atelier 9", "Brouillons", 164),
    ("Le bruit des pages", "Atelier 9", "Brouillons", 209),
    ("Contre-jour", "Obsidienne", "Matières", 278),
    ("Septembre encore", "Hôtel Miramar", "Pension complète", 231),
    ("Retour de nuit", "Nox Avril", "Combustion lente", 295),
];

pub fn morceaux(n: usize) -> Vec<Morceau> {
    (0..n)
        .map(|i| {
            let (titre, artistes, album, s) = TITRES[i % TITRES.len()];
            let image = format!("faux{}", album.len() * 7 % 5);
            Morceau {
                uri: format!("spotify:track:faux{i:018}"),
                titre: titre.into(),
                artistes: artistes.into(),
                album: album.into(),
                duree_ms: s * 1000,
                vignette: image.clone(),
                pochette: image,
            }
        })
        .collect()
}

pub fn listes() -> Vec<Liste> {
    [("Révisions du soir", "toi", 64), ("Bus de 7 h 40", "toi", 38), ("Projet de mécanique, dernière ligne droite avant le rendu", "toi", 112), ("Calme plat", "Camille", 27), ("Sport", "toi", 45), ("Dimanche", "Camille", 19)]
        .into_iter()
        .enumerate()
        .map(|(i, (titre, auteur, nombre))| Liste {
            uri: format!("spotify:playlist:faux{i:018}"),
            titre: titre.into(),
            auteur: if auteur == "toi" { String::new() } else { auteur.into() },
            nombre,
            image: if i % 3 == 2 { String::new() } else { format!("faux{i}") },
        })
        .collect()
}

impl Faux {
    pub fn nouveau(sortie: Sortie) -> Self {
        Faux { sortie, uri: String::new(), position: 0, recu: vec![] }
    }

    fn dire(&self, e: Evenement) {
        (self.sortie)(e)
    }
}

impl Moteur for Faux {
    fn envoyer(&mut self, c: Commande) {
        self.recu.push(c.clone());
        match c {
            Commande::ConnecterNavigateur => {
                self.dire(Evenement::Connecte(Identifiants { nom: "camille.demo".into(), donnees: Secret("faux".into()) }))
            }
            Commande::ConnecterAvec(i) => self.dire(Evenement::Connecte(i)),
            Commande::Charger { uri, position_ms, lecture } => {
                (self.uri, self.position) = (uri.clone(), position_ms);
                self.dire(Evenement::Chargement(uri.clone()));
                self.dire(if lecture { Evenement::Lecture { uri, position_ms } } else { Evenement::EnPause { uri, position_ms } });
            }
            Commande::Lire => self.dire(Evenement::Lecture { uri: self.uri.clone(), position_ms: self.position }),
            Commande::Pause => self.dire(Evenement::EnPause { uri: self.uri.clone(), position_ms: self.position }),
            Commande::Aller(ms) => {
                self.position = ms;
                self.dire(Evenement::Lecture { uri: self.uri.clone(), position_ms: ms })
            }
            Commande::Bibliotheque => self.dire(Evenement::Listes(listes())),
            Commande::Contenu(uri) => {
                self.dire(Evenement::Contenu { uri, titre: "Liste de démonstration".into(), depuis: 0, morceaux: morceaux(64), fini: true })
            }
            Commande::AutoriserRecherche { client_id } => {
                self.dire(Evenement::RechercheAutorisee(AccesRecherche { client_id, jeton: Secret("faux".into()) }))
            }
            Commande::Rechercher { texte, depuis, .. } => {
                self.dire(Evenement::Resultats { texte, depuis, morceaux: morceaux(10), reste: depuis < 20 })
            }
            Commande::Image(id) => self.dire(Evenement::Image { id, jpeg: String::new() }),
            Commande::AnnulerConnexion | Commande::Debit(_) | Commande::Volume(_) | Commande::Precharger(_) | Commande::Arreter => {}
        }
    }

    fn arreter(&mut self) {}
}
