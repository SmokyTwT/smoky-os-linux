//! L'emploi du temps de SMOKY PLANNER (~/.local/share/smoky-planner/planner.json), en lecture seule ici : la fenêtre et
//! l'actualisation (planner/) l'écrivent, et Campus y ajoute ses échéances. Seules les séances de la semaine à venir restent en
//! mémoire. Une séance illisible est sautée, les autres comptent.

use crate::ecrit::{self, Objet, var};
use crate::temps::{JOUR, MINUTE, Quand, lire_jour, maintenant};
use smokyd::json::{self, Val};
use std::fs;
use std::path::{Path, PathBuf};

const COURS: [&str; 4] = ["CM", "TD", "TP", "Examen"]; // « Autre » (réunion, vacances, portes ouvertes…) ne coupe rien
const FICHIER_MAX: u64 = 20_000_000; // octets : au-delà, ce n'est pas un emploi du temps
/// Jours gardés après aujourd'hui : le compte à rebours des partiels en regarde sept.
const JOURS: i64 = 8;

#[derive(Debug, Clone, PartialEq)]
pub struct Seance {
    pub id: String,
    pub titre: String,
    pub salle: String,
    pub prof: String,
    pub examen: bool,
    pub debut: Quand,
    pub fin: Quand,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Devoir {
    pub titre: String,
    pub cours: String,
    pub pour: Quand,
}

/// Emploi du temps en ligne
#[derive(Debug, Clone, PartialEq)]
pub struct Source {
    pub id: String,
    pub importe: String,
}

#[derive(Debug, Default)]
pub struct Emploi {
    /// (jour, date du fichier) de ce qui est en mémoire
    lu: Option<(i64, Option<i128>)>,
    /// minutes avant un cours où il est rappelé (0 : jamais)
    pub rappel: i64,
    /// (début, fin, un vrai cours ?) d'hier à demain : pour le silence
    pub seances: Vec<(Quand, Quand, bool)>,
    /// d'aujourd'hui à la semaine prochaine, dans l'ordre : pour les rappels
    pub prochaines: Vec<Seance>,
    pub devoirs: Vec<Devoir>,
    pub sources: Vec<Source>,
    pub lectures: u32,
}

pub fn dossier() -> PathBuf {
    var("SMOKY_PLANNER_DIR").map_or_else(|| ecrit::donnees().join("smoky-planner"), PathBuf::from)
}

pub fn fichier() -> PathBuf {
    dossier().join("planner.json")
}

/// Heure des rappels (SMOKY_PLANNER_NOW pour les tests), à la seconde.
pub fn heure() -> Quand {
    let n = var("SMOKY_PLANNER_NOW").and_then(|t| Quand::locale(&t)).unwrap_or_else(maintenant);
    Quand(n.0 - n.0.rem_euclid(1_000_000))
}

/// Une liste d'éléments qui ont tous ces clés ; None si ce n'en est pas une : le fichier entier est alors refusé, comme dans l'appli.
fn elements<'a>(d: &'a Objet, nom: &str, cles: &[&str]) -> Option<Vec<&'a Objet>> {
    match d.get(nom) {
        None => Some(Vec::new()),
        Some(Val::Texte(t)) if t.is_empty() => Some(Vec::new()),
        Some(Val::Objet(o)) if o.is_empty() => Some(Vec::new()),
        Some(Val::Liste(l)) => l.iter().map(|e| match e {
            Val::Objet(o) if cles.iter().all(|c| o.contains_key(*c)) => Some(o),
            _ => None,
        }).collect(),
        Some(_) => None,
    }
}

/// Entier, comme int() de Python
fn entier(v: Option<&Val>) -> Option<i64> {
    match v {
        None => Some(15),
        Some(Val::Bool(b)) => Some(i64::from(*b)),
        Some(n @ Val::Nombre(_)) => n.nombre().map(|x| x as i64),
        Some(Val::Texte(t)) => t.trim().parse().ok(),
        Some(_) => None,
    }
}

fn champ<'a>(o: &'a Objet, cle: &str) -> &'a str {
    o.get(cle).and_then(Val::texte).unwrap_or_default()
}

/// Occurrences (début, fin) d'une séance entre deux jours compris ; None si une date est illisible ou hors du calendrier. Sert
/// aussi à la fenêtre de Planner. `jusqu_a` : dernière semaine d'une séance qui se répète, vide sinon ; `sautee` : jours sans cours.
pub fn occurrences(debut: &str, fin: &str, jusqu_a: &str, sautee: impl Fn(&str) -> bool, du: i64, au: i64) -> Option<Vec<(Quand, Quand)>> {
    let (mut s, mut e) = (Quand::locale(debut)?, Quand::locale(fin)?);
    let repete = !jusqu_a.is_empty();
    let jusqu_a = if repete { lire_jour(jusqu_a)? } else { s.jour() };
    let mut out = Vec::new();
    if s.jour() < du && repete {
        let semaines = (du - s.jour()) / 7 * 7 * JOUR;
        (s, e) = (s.plus(semaines)?, e.plus(semaines)?);
    }
    while s.jour() <= jusqu_a.min(au) {
        if s.jour() >= du && !sautee(&crate::temps::iso_jour(s.jour())) {
            out.push((s, e));
        }
        if !repete {
            break;
        }
        (s, e) = (s.plus(7 * JOUR)?, e.plus(7 * JOUR)?);
    }
    Some(out)
}

fn du_fichier(o: &Objet, du: i64, au: i64) -> Option<Vec<(Quand, Quand)>> {
    let sauf = match o.get("exdates") {
        None => &[],
        Some(Val::Liste(l)) => l.as_slice(),
        Some(_) => return None,
    };
    // « ? » : répétée jusqu'à autre chose qu'une date
    let jusqu_a = if ecrit::plein(o.get("weekly_until")) { o["weekly_until"].texte().unwrap_or("?") } else { "" };
    occurrences(champ(o, "start"), champ(o, "end"), jusqu_a, |j| sauf.iter().any(|x| x.texte() == Some(j)), du, au)
}

impl Emploi {
    /// Relit le fichier s'il a changé, ou si le jour a changé.
    pub fn relire(&mut self, n: Quand) {
        let f = fichier();
        let cle = Some((n.jour(), ecrit::date(&f)));
        if cle == self.lu {
            return;
        }
        let lectures = self.lectures + 1;
        *self = Emploi { lu: cle, lectures, ..Emploi::charger(&f, n.jour()) };
        // SAFETY : rend au système la mémoire du texte et de son analyse, bien plus gros que ce qui est gardé.
        unsafe { libc::malloc_trim(0) };
    }

    /// Le fichier, ou sa copie de secours s'il est absent ou abîmé ; rien si aucun des deux n'est lisible.
    pub fn charger(f: &Path, jour: i64) -> Emploi {
        let secours = f.with_extension("json.bak");
        if [f, &secours].iter().any(|p| fs::metadata(p).is_ok_and(|m| m.len() > FICHIER_MAX)) {
            return Emploi::default();
        }
        [f, &secours].iter().find_map(|p| Emploi::comprendre(&fs::read_to_string(p).ok()?, jour)).unwrap_or_default()
    }

    fn comprendre(texte: &str, jour: i64) -> Option<Emploi> {
        let Val::Objet(d) = json::lire(texte)? else { return None };
        let seances = elements(&d, "sessions", &["id", "title", "kind", "start", "end"])?;
        let devoirs = elements(&d, "homework", &["id", "title"])?;
        let sources = elements(&d, "sources", &["id", "name"])?;
        let mut em = Emploi { rappel: entier(d.get("reminder_minutes"))?.clamp(0, 24 * 60), ..Emploi::default() };
        for o in seances {
            let genre = champ(o, "kind");
            for (debut, fin) in du_fichier(o, jour - 1, jour + JOURS).unwrap_or_default() {
                if debut.jour() <= jour + 1 {
                    em.seances.push((debut, fin, COURS.contains(&genre)));
                }
                if debut.jour() >= jour {
                    let t = |c| champ(o, c).to_string();
                    em.prochaines.push(Seance { id: t("id"), titre: t("title"), salle: t("room"), prof: t("teacher"), examen: genre == "Examen", debut, fin });
                }
            }
        }
        em.prochaines.sort_by(|a, b| (a.debut, &a.titre).cmp(&(b.debut, &b.titre)));
        for o in devoirs {
            let due = champ(o, "due");
            let pour = if due.contains('T') { Quand::locale(due) } else { lire_jour(due).map(|j| Quand(j * JOUR + 23 * 60 * MINUTE + 59 * MINUTE)) };
            if let Some(pour) = pour.filter(|p| (jour..=jour + 2).contains(&p.jour()) && !ecrit::plein(o.get("done"))) {
                em.devoirs.push(Devoir { titre: champ(o, "title").into(), cours: champ(o, "course").into(), pour });
            }
        }
        em.devoirs.sort_by_key(|d| d.pour);
        em.sources = sources.iter().filter(|o| ecrit::plein(o.get("url")))
            .map(|o| Source { id: champ(o, "id").into(), importe: champ(o, "last_import").into() }).collect();
        Some(em)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn em(t: &str) -> Option<Emploi> {
        Emploi::comprendre(t, Quand::locale("2026-12-08").unwrap().jour())
    }

    #[test]
    fn meme_severite_que_l_appli() {
        for t in ["[]", "null", "{\"sessions\": 3}", "{\"sessions\": [\"x\"]}", "{\"sessions\": [{\"id\": 1}]}", "{\"reminder_minutes\": \"x\"}", "{\"homework\": null}"] {
            assert!(em(t).is_none(), "{t}");
        }
        assert_eq!(em("{}").unwrap().rappel, 15);
        assert_eq!(em("{\"reminder_minutes\": \" 30 \"}").unwrap().rappel, 30);
        assert_eq!(em("{\"reminder_minutes\": 99999}").unwrap().rappel, 1440);
    }

    #[test]
    fn repetition_et_exceptions() {
        let e = em("{\"sessions\": [{\"id\": \"a\", \"title\": \"TD\", \"kind\": \"TD\", \"start\": \"2026-09-08T10:15\", \"end\": \"2026-09-08T12:15\",
            \"weekly_until\": \"2027-01-19\", \"exdates\": [\"2026-12-15\"]}]}").unwrap();
        assert_eq!(e.prochaines.iter().map(|s| s.debut.iso()).collect::<Vec<_>>(), ["2026-12-08T10:15:00"]);
        assert_eq!(e.seances.len(), 1);
    }
}
