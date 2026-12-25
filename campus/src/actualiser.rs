//! Mise à jour des échéances sans fenêtre : `smoky-campus --actualiser`.
//!
//! Lancée (smoky-campus-echeances.service) au plus toutes les 12 h par le service de session, qui a déjà vérifié le réseau. Lit
//! seulement les devoirs, leur état et les activités datées (ni contenus, ni notes, ni fichiers), puis les reporte dans Planner. Ne
//! déverrouille jamais le trousseau : fermé, il ferait surgir une demande de mot de passe sans raison visible.
//!
//! Hors ligne, rien ne change. Aucun message ne contient l'adresse de la Moodle, le jeton ni une réponse.

use crate::depot::{self, Cache, Lieux};
use crate::echeances::{self, Echeances};
use crate::moodle::{Erreur, Moodle};
use crate::trousseau::{self, Trousseau};
use crate::versplanner;
use serde_json::Value;
use std::collections::HashSet;

/// Codes rendus : le service de session et systemd (`SuccessExitStatus`) les connaissent.
pub const FAIT: u8 = 0;
pub const PANNE: u8 = 1;
/// Pas connecté, ou jeton refusé : la fenêtre de Campus proposera de se reconnecter.
pub const DECONNECTE: u8 = 3;
pub const TROUSSEAU_FERME: u8 = 4;

enum Raison {
    Jeton,
    Moodle,
    Disque,
}
impl From<Erreur> for Raison {
    fn from(e: Erreur) -> Self {
        if matches!(e, Erreur::Jeton(_)) { Raison::Jeton } else { Raison::Moodle }
    }
}
impl From<std::io::Error> for Raison {
    fn from(_: std::io::Error) -> Self {
        Raison::Disque
    }
}

pub fn actualiser() -> u8 {
    match passe() {
        Ok(code) => code,
        Err(Raison::Jeton) => DECONNECTE,
        Err(r) => {
            // le genre de panne seulement, jamais son texte
            let genre = if matches!(r, Raison::Moodle) { "réseau ou Moodle" } else { "disque" };
            eprintln!("échéances de Campus non actualisées : {genre}");
            PANNE
        }
    }
}

fn passe() -> Result<u8, Raison> {
    let lieux = Lieux::habituels();
    let cache = Cache::ouvrir(&lieux);
    let site = cache.site();
    if site.is_empty() {
        return Ok(DECONNECTE);
    }
    if !trousseau::ouvert(&site) {
        return Ok(TROUSSEAU_FERME);
    }
    let Some(jeton) = Trousseau::nouveau().lire(&site) else { return Ok(DECONNECTE) };
    let m = Moodle::nouvelle(&site, &jeton)?;
    let cours = m.cours(cache.d.get("userid").unwrap_or(&Value::Null))?;
    if cours.is_empty() && !cache.cours().is_empty() {
        return Err(Raison::Moodle); // liste de cours vide : une panne plus sûrement qu'un départ
    }
    let devoirs = depot::devoirs(&m, &cours)?;
    // la fenêtre a pu écrire, ou Smoky se déconnecter, entre-temps
    let mut cache = Cache::ouvrir(&lieux);
    if cache.site() != site {
        return Ok(DECONNECTE);
    }
    cache.d.insert("assignments".into(), Value::Array(devoirs));
    cache.enregistrer()?;
    let mut ech = Echeances::ouvrir(&lieux);
    let now = echeances::instant();
    echeances::synchroniser(&m, &cache, &mut ech, now as i64);
    ech.enregistrer()?;
    if Cache::ouvrir(&lieux).site() != site {
        ech.effacer();
        return Ok(DECONNECTE);
    }
    versplanner::reporter(&lieux, &site, &echeances::liste(cache.devoirs(), &ech.pour(&site), &site, &HashSet::new(), now), now)?;
    Ok(FAIT)
}
