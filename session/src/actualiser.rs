//! Ce qui se relit sur le réseau, deux fois par jour au plus : emplois du temps en ligne de Planner et échéances de Campus. Ce
//! service décide seulement quand ; le travail est fait par deux petits programmes séparés, confinés par leur propre unité
//! systemd, qui s'arrêtent aussitôt. Ils ne sont jamais attendus : les rappels passent pendant ce temps.

use crate::commande::{commande, sortie};
use crate::ecrit::{self, var};
use crate::emploi::{self, Emploi, Source};
use crate::temps::{HEURE, Quand, fuseau, unix};
use smokyd::json::Val;
use std::collections::HashMap;
use std::path::PathBuf;
use std::process::Child;

const PLANNER: &str = "smoky-planner-actualiser.service";
const CAMPUS: &str = "smoky-campus-echeances.service";
const AGE: i64 = 12; // heures

/// Une unité systemd démarrée, dont on relève la fin aux réveils suivants.
struct Unite {
    nom: &'static str,
    /// « restart » pour une unité qui garde son résultat (RemainAfterExit) : « start » ne la relancerait pas
    verbe: &'static str,
    enfant: Option<Child>,
}

impl Unite {
    fn demarrer(&mut self) -> bool {
        self.enfant = commande(&["systemctl", "--user", self.verbe, self.nom]).stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null()).spawn().ok();
        self.enfant.is_some()
    }

    /// Pour les essais : attend la fin, que `finie` relèvera.
    fn attendre(&mut self) {
        if let Some(e) = &mut self.enfant {
            let _ = e.wait();
        }
    }

    /// None : rien de nouveau. Some(réussi ?) une fois, à la fin.
    fn finie(&mut self) -> Option<bool> {
        let fin = self.enfant.as_mut()?.try_wait();
        if matches!(fin, Ok(None)) {
            return None;
        }
        self.enfant = None;
        Some(fin.ok().flatten().is_some_and(|s| s.success()))
    }
}

// ---------------------------------------------------------------- Planner
/// Fuseau du PC au dernier import de chaque source (semaine.json, écrit par planner/src/changements.rs).
pub fn fuseaux() -> ecrit::Objet {
    let f = emploi::dossier().join("semaine.json");
    [f.clone(), f.with_extension("json.bak")].iter().find_map(|f| match ecrit::objet(f).remove("fuseaux") {
        Some(Val::Objet(o)) => Some(o),
        _ => None,
    }).unwrap_or_default()
}

/// Dernier import de plus de 12 h, illisible, ou fait avec une horloge fausse ou dans un autre fuseau. Appliquée aussi par
/// `smoky-planner --actualiser`, source par source.
pub fn due(s: &Source, n: Quand) -> bool {
    let age = match Quand::locale(&s.importe) {
        Some(q) => n.0 - q.0,
        None => return true,
    };
    !(0..AGE * HEURE).contains(&age) || fuseau_change(&s.id)
}

/// Dernier import fait dans un autre fuseau. Inconnu (import d'une version plus ancienne) : non.
pub fn fuseau_change(source: &str) -> bool {
    fuseaux().get(source).is_some_and(|f| f.texte() != Some(&fuseau()))
}

pub struct Planner {
    unite: Unite,
    /// source → échecs, heure (monotone) du prochain essai : 1, 2, 4… 60 min
    essais: HashMap<String, (u32, f64)>,
    demandee: bool,
}

impl Default for Planner {
    fn default() -> Self {
        Planner { unite: Unite { nom: PLANNER, verbe: "start", enfant: None }, essais: HashMap::new(), demandee: false }
    }
}

impl Planner {
    pub fn attendre(&mut self) {
        self.unite.attendre();
    }

    /// `reseau` n'est demandé que si une actualisation est due ; sans réseau, ce n'est pas un échec : elle part dès qu'il revient.
    pub fn passer(&mut self, em: &Emploi, n: Quand, t: f64, reseau: impl FnOnce() -> bool) {
        if self.unite.enfant.is_some() && self.unite.finie().is_none() {
            return;
        }
        let dues: Vec<&Source> = em.sources.iter().filter(|s| due(s, n)).collect();
        if self.demandee {
            self.demandee = false;
            self.essais.retain(|id, _| dues.iter().any(|s| s.id == *id)); // relues : leur date a changé dans le fichier
        }
        let pretes: Vec<&Source> = dues.into_iter().filter(|s| t >= self.essais.get(&s.id).map_or(0.0, |e| e.1)).collect();
        if pretes.is_empty() || !reseau() {
            return;
        }
        for s in pretes {
            let e = self.essais.entry(s.id.clone()).or_default();
            *e = (e.0 + 1, t + f64::from(60 * 2u32.pow(e.0.min(6))).min(3600.0));
        }
        self.demandee = self.unite.demarrer();
    }
}

// ---------------------------------------------------------------- Campus
fn dossier_campus() -> PathBuf {
    var("SMOKY_CAMPUS_DIR").map_or_else(|| ecrit::donnees().join("smoky-campus"), PathBuf::from)
}

/// Échéances de plus de 12 h, et seulement si Campus a déjà servi.
pub fn campus_du() -> bool {
    let d = dossier_campus();
    let age = ecrit::date(&d.join("echeances.json")).map(|q| unix() - q as f64 / 1e9);
    d.join("cache.json").exists() && !age.is_some_and(|a| (0.0..(AGE * 3600) as f64).contains(&a))
}

pub struct Campus {
    unite: Unite,
    suivant: f64,
    echecs: u32,
}

impl Default for Campus {
    fn default() -> Self {
        Campus { unite: Unite { nom: CAMPUS, verbe: "restart", enfant: None }, suivant: 0.0, echecs: 0 }
    }
}

impl Campus {
    pub fn attendre(&mut self) {
        self.unite.attendre();
    }

    pub fn passer(&mut self, t: f64, reseau: impl FnOnce() -> bool) {
        if self.unite.enfant.is_some() {
            let Some(demarree) = self.unite.finie() else { return };
            let code = sortie(&["systemctl", "--user", "show", "-p", "ExecMainStatus", "--value", CAMPUS], 5.0).filter(|_| demarree)
                .and_then(|s| s.trim().parse::<i32>().ok());
            self.echecs = if code == Some(0) { 0 } else { self.echecs + 1 };
            self.suivant = t + match code {
                Some(0) => 3600.0,                  // fait
                Some(3) => (AGE * 3600) as f64,     // pas connecté, ou jeton refusé
                Some(4) => 1800.0,                  // trousseau fermé
                _ => f64::from(300 * 2u32.pow(self.echecs.min(5))).min(7200.0),
            };
            return;
        }
        if t < self.suivant || !campus_du() || !reseau() {
            return;
        }
        if !self.unite.demarrer() {
            self.suivant = t + (AGE * 3600) as f64;
        }
    }
}
