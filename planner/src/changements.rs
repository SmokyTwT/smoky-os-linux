//! Ce qui change dans un emploi du temps en ligne d'un import à l'autre.
//!
//! `poser` remplace les séances d'une source et rend les changements à signaler : salle, horaire, séance retirée. Comme la
//! comparaison porte sur ce qui est enregistré, un changement n'est vu qu'une fois : à l'import suivant, il fait partie de l'état
//! connu. Les séances ajoutées à la main ne sont jamais regardées ni touchées.
//!
//! Heures enregistrées en heure locale : après un changement de fuseau, tout se décale sans que l'université ait rien changé. Le
//! fuseau du dernier import est donc gardé dans semaine.json (fichier à part, 0600, copie .bak) : s'il n'est plus celui du PC,
//! l'emploi du temps est relu sans attendre 12 h, et rien n'est annoncé.

use crate::modele::{Planner, Seance, remplacer};
use smoky_session::actualiser::{fuseau_change, fuseaux};
use smoky_session::ecrit::{faire, json, t};
use smoky_session::emploi;
use smoky_session::temps::{JOUR, Quand, civil, fuseau};
use smokyd::json::Val;

const HORIZON: i64 = 60;
/// Séances à venir ; au-delà ce n'est pas un emploi du temps, et tout serait figé
const COMPARER_MAX: usize = 1500;
pub const JOURS: [&str; 7] = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];
pub const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

fn noter_fuseau(source: &str) {
    let mut d = fuseaux();
    let ici = t(fuseau());
    if d.get(source) == Some(&ici) {
        return;
    }
    d.insert(source.into(), ici);
    let f = emploi::dossier().join("semaine.json");
    let contenu = json(&faire([("version", Val::Nombre("1".into())), ("fuseaux", Val::Objet(d))]));
    // disque plein : au pire, un import de plus
    let _ = std::fs::create_dir_all(emploi::dossier()).and_then(|_| remplacer(&f, contenu.as_bytes()));
}

// ==================================================================== comparaison

#[derive(Clone, Debug, PartialEq)]
pub struct Vue {
    pub uid: String,
    pub titre: String,
    pub debut: Quand,
    pub fin: Quand,
    pub salle: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Genre {
    Salle,
    Horaire,
    Retiree,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Changement {
    pub genre: Genre,
    pub avant: Vue,
    pub apres: Option<Vue>,
}

impl Changement {
    pub fn quand(&self) -> Quand {
        self.apres.as_ref().map_or(self.avant.debut, |a| a.debut.min(self.avant.debut))
    }
}

fn a_venir(p: &Planner, source: &str) -> Vec<Vue> {
    let (n, tag) = (emploi::heure(), format!("ics:{source}"));
    let vues = p.occurrences(n.jour(), n.jour() + HORIZON);
    vues.into_iter()
        .filter(|(b, _, s)| s.source == tag && *b > n)
        .map(|(debut, fin, s)| Vue { uid: s.uid.clone(), titre: s.titre.clone(), debut, fin, salle: s.salle.trim().into() })
        .collect()
}

/// Changements entre deux listes de séances. Des UID refaits à chaque export (certains serveurs) ne comptent pas : une séance au
/// même titre, à la même heure et dans la même salle est la même.
pub fn comparer(avant: Vec<Vue>, mut reste: Vec<Vue>) -> Vec<Changement> {
    if avant.len().max(reste.len()) > COMPARER_MAX {
        return vec![];
    }
    type Critere = fn(&Vue, &Vue) -> bool;
    const TOUT: Critere = |a, x| a.titre == x.titre && a.debut == x.debut && a.fin == x.fin && a.salle == x.salle;
    const UID_ICI: Critere = |a, x| !a.uid.is_empty() && a.uid == x.uid && a.debut == x.debut;
    const TITRE_ICI: Critere = |a, x| a.titre == x.titre && a.debut == x.debut;
    const UID: Critere = |a, x| !a.uid.is_empty() && a.uid == x.uid;
    const PROCHE: Critere = |a, x| a.titre == x.titre && (x.debut.0 - a.debut.0).abs() <= 7 * JOUR;
    // du plus sûr au plus large, toute la liste à chaque étape : une séance déplacée ne prend jamais la place d'une autre restée au
    // même endroit
    let etapes: [&[Critere]; 4] = [&[TOUT], &[UID_ICI, TITRE_ICI], &[UID], &[PROCHE]];
    let (mut out, mut seuls) = (vec![], avant);
    for criteres in etapes {
        let mut encore = vec![];
        for a in seuls {
            let trouve = criteres.iter().find_map(|c| {
                let choix = reste.iter().enumerate().filter(|(_, x)| c(&a, x));
                choix.min_by_key(|(_, x)| (x.debut.0 - a.debut.0).abs()).map(|(i, _)| i)
            });
            let Some(x) = trouve.map(|i| reste.remove(i)) else {
                encore.push(a);
                continue;
            };
            if (a.debut, a.fin) != (x.debut, x.fin) {
                out.push(Changement { genre: Genre::Horaire, avant: a, apres: Some(x) });
            } else if !a.salle.is_empty() && a.salle != x.salle {
                // salle enfin indiquée : le rappel la donnera
                out.push(Changement { genre: Genre::Salle, avant: a, apres: Some(x) });
            }
        }
        seuls = encore;
    }
    out.extend(seuls.into_iter().map(|a| Changement { genre: Genre::Retiree, avant: a, apres: None }));
    out.sort_by_key(Changement::quand);
    out
}

/// Remplace les séances d'une source (sans enregistrer) ; rend les changements à signaler, après l'enregistrement. None : le PC a
/// changé de fuseau depuis le dernier import, toutes les heures bougent, rien n'est à annoncer.
pub fn poser(p: &mut Planner, source: &str, seances: Vec<Seance>) -> Option<Vec<Changement>> {
    let (ailleurs, avant) = (fuseau_change(source), a_venir(p, source));
    p.importer(source, seances);
    noter_fuseau(source);
    (!ailleurs).then(|| comparer(avant, a_venir(p, source)))
}

// ==================================================================== textes

pub fn hm(q: Quand) -> String {
    format!("{:02}:{:02}", q.heure(), q.minute())
}

/// « mar. 8 déc. »
pub fn jour_court(jour: i64) -> String {
    let (_, m, j) = civil(jour);
    format!("{} {j} {}", JOURS[Quand(jour * JOUR).jour_semaine()], MOIS[m as usize - 1])
}

fn date(q: Quand) -> String {
    format!("{} à {}", jour_court(q.jour()), hm(q))
}

fn detail(c: &Changement) -> String {
    let a = &c.avant;
    let Some(x) = &c.apres else { return format!("{} : n'est plus dans ton emploi du temps", date(a.debut)) };
    if c.genre == Genre::Salle {
        let salle = if x.salle.is_empty() { "salle non indiquée" } else { &x.salle };
        return format!("{} : {salle} (avant : {})", date(x.debut), a.salle);
    }
    if a.debut == x.debut {
        return format!("{}, fin à {} (avant : {})", date(x.debut), hm(x.fin), hm(a.fin));
    }
    let quand = format!("{} (avant : {})", date(x.debut), date(a.debut));
    if x.salle.is_empty() { quand } else { format!("{quand} · {}", x.salle) }
}

/// (titre, texte, urgence) : un message par cours et par sorte, un seul message au-delà de trois.
pub fn messages(changements: &[Changement]) -> Vec<(String, String, &'static str)> {
    let mut groupes: Vec<((Genre, &str), Vec<&Changement>)> = vec![];
    for c in changements {
        let cle = (c.genre, c.avant.titre.as_str());
        match groupes.iter_mut().find(|g| g.0 == cle) {
            Some(g) => g.1.push(c),
            None => groupes.push((cle, vec![c])),
        }
    }
    let bientot = Quand(emploi::heure().0 + 2 * JOUR);
    let urgence = if changements.iter().any(|c| c.quand() <= bientot) { "critical" } else { "normal" };
    if groupes.len() > 3 {
        let mut lignes: Vec<String> = groupes.iter().take(5).map(|((_, titre), cs)| format!("• {titre}, {}", detail(cs[0]))).collect();
        if groupes.len() > 5 {
            lignes.push(format!("et {} de plus, dans SMOKY PLANNER", groupes.len() - 5));
        }
        return vec![(format!("{} changements dans ton emploi du temps", changements.len()), lignes.join("\n"), urgence)];
    }
    let message = |((genre, titre), cs): ((Genre, &str), Vec<&Changement>)| {
        let libelle = match genre {
            Genre::Salle => "Changement de salle",
            Genre::Horaire => "Changement d'horaire",
            Genre::Retiree => "Séance retirée",
        };
        let s = if cs.len() > 2 { "s" } else { "" };
        let plus = if cs.len() > 1 { format!("\net {} autre{s} date{s}", cs.len() - 1) } else { String::new() };
        (format!("{libelle} : {titre}"), detail(cs[0]) + &plus, urgence)
    };
    groupes.into_iter().map(message).collect()
}
