//! Emplois du temps en ligne (ADE, Google Agenda…) relus.
//!
//! Une passe, puis le programme s'arrête : les agendas vieux de plus de 12 h sont réimportés ; un nouveau partiel apparu, une salle
//! ou un horaire changé, une séance retirée sont signalés une fois. Lancé (smoky-planner-actualiser.service) par le service de
//! session, qui a déjà vérifié le réseau et espace les essais après un échec : `session/src/actualiser.rs`. C'est lui aussi qui
//! envoie les rappels de cours, de partiels et de devoirs.

use crate::changements::{hm, messages, poser};
use crate::ics::{self, Refus};
use crate::modele::{Planner, Seance};
use crate::telecharger::telecharger;
use smoky_session::actualiser::due;
use smoky_session::temps::Quand;
use smoky_session::{emploi, rappels};
use std::collections::{HashMap, HashSet};

/// Télécharge et comprend. `connus` : il a déjà des cours ; un calendrier vide (serveur en maintenance) ne les efface pas.
pub fn recevoir(url: &str, connus: bool) -> Result<Vec<Seance>, Refus> {
    let s = ics::lire(&telecharger(url)?)?;
    if s.is_empty() && connus { Err("calendrier vide".into()) } else { Ok(s) }
}

/// À relire : importé il y a plus de 12 h, avec une horloge fausse ou dans un autre fuseau
pub fn a_relire(p: &Planner) -> Vec<(String, String, String)> {
    let n = emploi::heure();
    let due = |s: &&crate::modele::Source| !s.url.is_empty() && due(&emploi::Source { id: s.id.clone(), importe: s.importe.clone() }, n);
    p.sources.iter().filter(due).map(|s| (s.id.clone(), s.nom.clone(), s.url.clone())).collect()
}

/// Partiels à venir, sous une forme comparable d'un import à l'autre : (début, titre)
fn examens(p: &Planner) -> HashSet<(Quand, String)> {
    let n = emploi::heure();
    let vus = p.occurrences(n.jour(), n.jour() + 60);
    vus.into_iter().filter(|(b, _, s)| s.genre == "Examen" && *b > n).map(|(b, _, s)| (b, s.titre.clone())).collect()
}

fn notifier(titre: String, texte: &str, urgence: &'static str) {
    rappels::message(titre, texte, urgence).envoyer();
}

pub fn annoncer(changements: &[crate::changements::Changement]) {
    for (titre, texte, urgence) in messages(changements) {
        notifier(titre, &texte, urgence);
    }
}

/// Un échec réseau ne change rien : la source reste à relire. Err : disque plein.
pub fn passe(p: &mut Planner) -> std::io::Result<()> {
    let mut recus: HashMap<String, Vec<Seance>> = HashMap::new();
    // hors du verrou : l'appli enregistre pendant ce temps
    for (id, nom, url) in a_relire(p) {
        let tag = format!("ics:{id}");
        match recevoir(&url, p.seances.iter().any(|s| s.source == tag)) {
            Ok(s) => drop(recus.insert(id, s)),
            Err(e) => eprintln!("emploi du temps « {nom} » non actualisé : {e}"),
        }
    }
    if recus.is_empty() {
        return Ok(());
    }
    let pose = p.modifier(|p| {
        // l'appli a pu écrire entre-temps, et retirer la source
        let sources: Vec<String> = p.sources.iter().map(|s| s.id.clone()).filter(|i| recus.contains_key(i)).collect();
        if sources.is_empty() {
            return None;
        }
        let avant = examens(p);
        let poses: Vec<_> = sources.iter().map(|i| poser(p, i, recus.remove(i).unwrap_or_default())).collect();
        let ailleurs = poses.contains(&None);
        let changes: Vec<_> = poses.into_iter().flatten().flatten().collect();
        let deplaces: HashSet<_> = changes.iter().filter_map(|c| c.apres.as_ref()).map(|a| (a.debut, a.titre.clone())).collect();
        let mut nouveaux: Vec<_> = examens(p).into_iter().filter(|x| !ailleurs && !avant.contains(x) && !deplaces.contains(x)).collect();
        nouveaux.sort();
        Some((changes, nouveaux))
    })?;
    let Some((changes, nouveaux)) = pose else { return Ok(()) };
    annoncer(&changes);
    for (debut, titre) in nouveaux.into_iter().take(3) {
        notifier(format!("Nouveau dans ton emploi du temps : {titre}"), &quand(debut), "critical");
    }
    Ok(())
}

fn quand(q: Quand) -> String {
    let jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
    let (_, m, j) = smoky_session::temps::civil(q.jour());
    format!("{} {j} {} à {}", jours[q.jour_semaine()], crate::changements::MOIS[m as usize - 1], hm(q))
}
