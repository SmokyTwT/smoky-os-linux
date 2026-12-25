//! Rappels de SMOKY PLANNER.
//!
//! - Avant chaque cours : « Dans 15 min : TD Allemand · 10:15 · Salle B204 ». Le délai se choisit dans l'appli (0 = aucun).
//! - Partiels (séances de type « Examen ») : compte à rebours J-7 et J-3 (à partir de 9 h), J-1 (à partir de 18 h, pour réviser la
//!   veille) et le matin même (à partir de 7 h).
//! - Devoirs : ceux du lendemain à partir de 18 h ; ceux du jour à partir de 7 h si ce rappel n'est pas parti (PC en veille).
//!
//! Déjà envoyés : ~/.local/state/smoky-planner/rappels.json, pas de doublon même si le service redémarre.

use crate::avis::Message;
use crate::ecrit::{self, t as texte, var};
use crate::emploi::{Emploi, Seance};
use crate::temps::{JOUR, MINUTE, Quand, civil, iso_jour};
use smokyd::json::Val;
use std::collections::BTreeMap;
use std::path::PathBuf;

const JOURS: [&str; 7] = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
/// (jours avant le partiel, heure à partir de laquelle on prévient ce jour-là)
const COMPTE_A_REBOURS: [(i64, i64); 4] = [(7, 9), (3, 9), (1, 18), (0, 7)];
/// (jours avant l'échéance d'un devoir, heure, mot)
const DEVOIRS: [(i64, i64, &str); 2] = [(0, 7, "aujourd'hui"), (1, 18, "demain")];

/// Rappel envoyé → quand
pub type Envoyes = BTreeMap<String, String>;

pub fn fichier() -> PathBuf {
    var("SMOKY_PLANNER_DIR").map_or_else(|| ecrit::etat().with_file_name("smoky-planner"), PathBuf::from).join("rappels.json")
}

pub fn lire() -> Envoyes {
    ecrit::objet(&fichier()).into_iter().map(|(c, v)| v.texte().filter(|q| Quand::locale(q).is_some()).map(|q| (c, q.to_string())))
        .collect::<Option<_>>().unwrap_or_default()
}

/// Disque plein : les rappels restent en mémoire, sans se répéter.
pub fn garder(e: &Envoyes) {
    let o = Val::Objet(e.iter().map(|(c, q)| (c.clone(), texte(q))).collect());
    if let Err(e) = ecrit::remplacer(&fichier(), &ecrit::json(&o)) {
        eprintln!("rappels envoyés non enregistrés : {e}");
    }
}

fn hm(q: Quand) -> String {
    format!("{:02}:{:02}", q.heure(), q.minute())
}

/// Le corps d'une notification est balisé (norme freedesktop) : titres et salles viennent de l'emploi du temps en ligne.
pub fn message(titre: String, corps: &str, urgence: &'static str) -> Message {
    let corps = corps.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    Message { planner: true, ..Message::new(titre, corps) }.urgence(urgence)
}

fn joindre(l: &[&str]) -> String {
    l.iter().filter(|x| !x.is_empty()).copied().collect::<Vec<_>>().join(" · ")
}

fn cle_cours(s: &Seance) -> String {
    format!("cours:{}:{}", s.id, s.debut.iso())
}

fn cle_examen(s: &Seance, jours: i64) -> String {
    format!("examen:{}:{}:J-{jours}", s.id, iso_jour(s.debut.jour()))
}

/// Les rappels dus maintenant : (clé, message). Ils sont notés dans `envoyes`.
pub fn dus(em: &Emploi, envoyes: &mut Envoyes, n: Quand) -> Vec<(String, Message)> {
    let mut out: Vec<(String, Message)> = Vec::new();
    let delai = em.rappel * MINUTE;
    for s in em.prochaines.iter().filter(|s| n < s.debut && s.debut.0 <= n.0 + delai) {
        let cle = cle_cours(s);
        // Déjà rappelé dans le délai choisi. Un rappel envoyé avec un délai plus long (60 min) ne remplace pas celui de 5 min choisi
        // entre-temps.
        if envoyes.get(&cle).and_then(|q| Quand::locale(q)).is_some_and(|q| s.debut.0 - q.0 <= delai) {
            continue;
        }
        let minutes = (((s.debut.0 - n.0) as f64 / MINUTE as f64).round_ties_even() as i64).max(1);
        let m = message(format!("Dans {minutes} min : {}", s.titre), &joindre(&[&hm(s.debut), &s.salle, &s.prof]), "normal");
        envoyes.insert(cle.clone(), n.iso());
        out.push((cle, m));
    }
    for s in em.prochaines.iter().filter(|s| s.examen && s.debut > n) {
        let j = s.debut.jour() - n.jour();
        for (jours, heure) in COMPTE_A_REBOURS {
            let cle = cle_examen(s, jours);
            if j != jours || n.heure() < heure || envoyes.contains_key(&cle) {
                continue;
            }
            let (_, mois, jour) = civil(s.debut.jour());
            let quand = format!("{} {jour} {} à {}", JOURS[s.debut.jour_semaine()], MOIS[mois as usize - 1], hm(s.debut));
            let titre = match j {
                0 => format!("Aujourd'hui : {}", s.titre),
                1 => format!("Demain : {}", s.titre),
                _ => format!("Dans {j} jours : {}", s.titre),
            };
            let m = message(titre, &joindre(&[&quand, &s.salle]), if j <= 1 { "critical" } else { "normal" });
            envoyes.insert(cle.clone(), n.iso());
            out.push((cle, m));
        }
    }
    for (avant, heure, mot) in DEVOIRS {
        let jour = n.jour() + avant;
        let cle = format!("devoirs:{}", iso_jour(jour));
        if n.heure() < heure || envoyes.contains_key(&cle) {
            continue;
        }
        let l: Vec<_> = em.devoirs.iter().filter(|d| d.pour.jour() == jour && d.pour > n).collect();
        if !l.is_empty() {
            let corps: Vec<String> = l.iter().take(6)
                .map(|d| format!("• {}{}", d.titre, if d.cours.is_empty() { String::new() } else { format!(" ({})", d.cours) })).collect();
            let m = message(format!("Pour {mot} : {} devoir{}", l.len(), if l.len() > 1 { "s" } else { "" }), &corps.join("\n"), "normal");
            envoyes.insert(cle.clone(), n.iso());
            out.push((cle, m));
        }
    }
    // Oubli des rappels de plus de 10 jours (le compte à rebours des partiels couvre 7 jours)
    if let Some(limite) = n.plus(-10 * JOUR).map(Quand::iso) {
        envoyes.retain(|_, q| *q >= limite);
    }
    out
}

/// L'heure du prochain rappel : le service dort jusque-là. Il relit de toute façon l'emploi du temps quand il change, et quand le
/// jour change (smokyd le réveille).
pub fn prochain(em: &Emploi, n: Quand) -> Option<Quand> {
    let cours = em.prochaines.iter().filter(|_| em.rappel > 0).map(|s| Quand(s.debut.0 - em.rappel * MINUTE));
    let examens = em.prochaines.iter().filter(|s| s.examen).flat_map(|s| COMPTE_A_REBOURS.map(|(j, h)| Quand::du_jour(s.debut.jour() - j, h)));
    let devoirs = em.devoirs.iter().flat_map(|d| DEVOIRS.map(|(j, h, _)| Quand::du_jour(d.pour.jour() - j, h)));
    cours.chain(examens).chain(devoirs).filter(|q| *q > n).min()
}
