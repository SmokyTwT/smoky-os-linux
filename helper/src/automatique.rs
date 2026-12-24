//! Carte « Automatique » : les interrupteurs que suit le service de session (session/src/auto.rs) et ce qui se passe en ce moment.

use smoky_session::auto::{self, Reglages};
use smoky_session::ecrit::{run, texte};
use smoky_session::emploi::Emploi;
use smoky_session::temps::{Quand, maintenant};
use smokyd::json::Val;

/// Cours d'hier à demain, réunis quand ils se suivent, comme les voit le service. Peut lire un gros fichier : hors du fil de la fenêtre.
pub fn cours() -> Vec<(Quand, Quand)> {
    let mut e = Emploi::default();
    e.relire(maintenant());
    auto::periodes(&e.seances)
}

/// smokyd a-t-il vraiment passé le matériel en réglage « jeu » ? (seulement dans state.env)
fn pousse() -> bool {
    std::fs::read_to_string(run().join("state.env")).is_ok_and(|t| t.lines().any(|l| l == "GAME_BOOST=1"))
}

fn jeu(e: &Val) -> bool {
    e.get("game").and_then(|j| j.get("active")).is_some_and(Val::vrai)
}

/// (ce qui se passe, ce que ça change). Le nom du jeu vient d'un programme.
pub fn presenter(e: &Val, r: Reglages, periodes: &[(Quand, Quand)], n: Quand, boost: bool) -> (String, String) {
    let (mut titres, mut details) = (vec![], vec![]);
    let en_jeu = jeu(e);
    if en_jeu {
        let nom: String = e.get("game").and_then(|j| j.get("name")).and_then(Val::texte).unwrap_or_default().chars().take(80).collect();
        titres.push(if nom.is_empty() { "Jeu en cours".into() } else { format!("Jeu en cours : {nom}") });
        details.push(if boost {
            let ventilos = e.get("helper").and_then(|h| h.get("fans")).and_then(Val::texte) == Some("auto");
            format!("Processeur en profil performances{}.", if ventilos { ", ventilateurs renforcés" } else { "" })
        } else if !e.get("on_ac").is_some_and(Val::vrai) {
            "Sur batterie : la puissance n'est pas augmentée.".into()
        } else {
            let mode = Some(texte(e.get("mode"))).filter(|m| !m.is_empty());
            format!("Le matériel reste en {}.", mode.as_deref().unwrap_or("mode choisi"))
        });
    }
    let fin = periodes.iter().find(|(b, f)| *b <= n && n < *f).map(|(_, f)| *f);
    if let Some(f) = fin {
        titres.push(format!("Cours jusqu'à {} h {:02}", f.heure(), f.minute()));
    }
    if !titres.is_empty() && !(en_jeu && r.jeu || fin.is_some() && r.cours) {
        details.push("Interrupteur coupé : SMOKY ne touche pas aux notifications.".into());
    }
    (if titres.is_empty() { "Rien en ce moment".into() } else { titres.join("\n") }, details.join("\n"))
}

pub struct Automatique {
    pub reglages: Reglages,
    pub periodes: Vec<(Quand, Quand)>,
    pub situation: (String, String),
    pub erreur: &'static str,
    /// lecture des cours en route
    pub lecture: bool,
    cle: Option<[Option<Val>; 4]>,
    boost: bool,
    relectures: u8,
}

impl Default for Automatique {
    fn default() -> Self {
        Automatique {
            reglages: auto::reglages(),
            periodes: vec![],
            situation: ("Rien en ce moment".into(), String::new()),
            erreur: "",
            lecture: false,
            cle: None,
            boost: false,
            relectures: 0,
        }
    }
}

impl Automatique {
    /// À chaque relecture de l'état de smokyd. state.env est écrit juste après state.json : relu deux fois après un changement.
    pub fn suivre(&mut self, e: &Val) {
        let helper = e.get("helper");
        let cle = [e.get("game"), e.get("mode"), e.get("on_ac"), helper.and_then(|h| h.get("profile"))].map(|v| v.cloned());
        if self.cle.as_ref() != Some(&cle) {
            (self.cle, self.relectures, self.boost) = (Some(cle), 2, false);
        }
        if self.relectures > 0 && jeu(e) {
            self.relectures -= 1;
            self.boost = pousse();
        }
        self.situation = presenter(e, self.reglages, &self.periodes, maintenant(), self.boost);
    }

    pub fn regler(&mut self, cle: &str, oui: bool) {
        match auto::regler(cle, oui) {
            Ok(()) => (self.reglages, self.erreur) = (auto::reglages(), ""),
            Err(_) => self.erreur = "Le réglage n'a pas pu être enregistré.",
        }
    }
}
