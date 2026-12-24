//! Le réseau est-il là, et peut-on s'en servir sans rien coûter ? Demandé seulement quand une actualisation est due (toutes les
//! 12 h). Mêmes règles que smoky_planner/reseau.py, dont se sert la fenêtre de Planner (test d'équivalence : tests/session).
//! 1. pause posée par ce service (en jeu, en cours sur batterie) : on attend, comme la sauvegarde et la synchro NAS ;
//! 2. aucune route par défaut (/proc/net) : hors ligne, aucun programme lancé ;
//! 3. NetworkManager : portail de connexion pas encore passé, ou connexion limitée (partage du téléphone) : on attend.
//!
//! Sans NetworkManager, une route suffit : l'essai se fait, et un échec espace les suivants.

use crate::commande::{commande, lancer};
use crate::ecrit::{self, var};
use std::fs;
use std::path::PathBuf;

/// s avant de redemander à NetworkManager après un refus
const REVOIR: f64 = 600.0;

fn route() -> bool {
    let lire = |f: &str| {
        let p = PathBuf::from(var("SMOKY_PROC").unwrap_or_else(|| "/proc".into())).join("net").join(f);
        fs::read_to_string(p).unwrap_or_default()
    };
    let v4 = lire("route").lines().skip(1).any(|l| {
        let c: Vec<&str> = l.split_whitespace().collect();
        c.len() > 3 && c[1] == "00000000" && u32::from_str_radix(c[3], 16).is_ok_and(|d| d & 1 == 1)
    });
    v4 || lire("ipv6_route").lines().any(|l| {
        let c: Vec<&str> = l.split_whitespace().collect();
        c.len() > 9 && c[0].len() == 32 && c[0].bytes().all(|o| o == b'0') && c[1] == "00" && c[9] != "lo"
    })
}

/// Réponse de NetworkManager : ni portail (2), ni hors ligne (1), ni connexion limitée (1 : oui, 3 : sans doute).
fn utilisable() -> bool {
    let outil = var("SMOKY_BUSCTL").unwrap_or_else(|| "busctl".into());
    let argv = [&outil, "--system", "--timeout=3", "get-property", "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
        "org.freedesktop.NetworkManager", "Connectivity", "Metered"];
    let Ok(s) = lancer(commande(&argv), 6.0) else { return true };
    let v: Option<Vec<i64>> = s.texte.lines().take(2).map(|l| l.split_whitespace().nth(1)?.parse().ok()).collect();
    match v.as_deref() {
        Some([connexion, limite]) => ![1, 2].contains(connexion) && ![1, 3].contains(limite),
        _ => true,
    }
}

/// Réponse gardée après un refus de NetworkManager : jamais un programme lancé à chaque réveil.
#[derive(Default)]
pub struct Reseau {
    revoir: f64,
}

impl Reseau {
    pub fn la(&mut self, t: f64) -> bool {
        let en_pause = ecrit::session().join("smoky-notify/pause").exists();
        if en_pause || !route() || t < self.revoir {
            return false;
        }
        let oui = utilisable();
        if !oui {
            self.revoir = t + REVOIR;
        }
        oui
    }
}
