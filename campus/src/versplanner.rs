//! Les échéances de la Moodle dans les devoirs de SMOKY Planner.
//!
//! Chaque échéance datée devient un devoir ORDINAIRE de planner.json : Planner, le widget « Aujourd'hui » et le rappel du soir la
//! montrent sans rien savoir de Campus. Le lien (échéance ↔ devoir, ce qui a été écrit) est à part, dans liens-planner.json.
//!
//! Règles, dans l'ordre :
//! - un devoir déjà noté (même titre, même cours ou sans cours) est repris, jamais doublé ;
//! - ce que Smoky change à la main (titre, date, fait, supprimé) gagne toujours ;
//! - rendu dans la Moodle : coché ; rouvert par l'enseignant : décoché, seulement si c'est nous qui l'avions coché ;
//! - disparu de la Moodle : le devoir que nous avions créé est retiré, celui noté ou changé à la main reste ; liste entièrement
//!   vide : une panne plus sûrement qu'un départ, rien n'est touché.

use crate::depot::{Lieux, ecrire_sur, lire_sur};
use crate::echeances::{Element, RENDUS};
use crate::valeurs::{Objet, plein, texte};
use serde_json::{Value, json as j};
use smoky_planner::modele::{Devoir, Planner};
use smoky_session::temps::locale_de;
use std::collections::{HashMap, HashSet};
use std::io;

/// Échéances suivies en même temps : une Moodle déréglée ne remplit pas Planner.
const SUIVIS_MAX: usize = 300;

fn valide(d: &Objet) -> bool {
    d.get("liens").and_then(Value::as_object).is_some_and(|l| l.values().all(|v| v.get("id").is_some_and(Value::is_string)))
}

/// Une ligne, 300 caractères au plus
fn propre(t: &str) -> String {
    let t = t.replace(|c: char| c < ' ' || c == '\x7f', " ");
    t.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(300).collect()
}

/// Sans tenir compte des majuscules (« ß » vaut « ss »)
fn plie(t: &str) -> String {
    propre(t).to_uppercase().to_lowercase()
}

fn cle(e: &Element) -> String {
    format!("{}-{}", e.genre, e.id)
}

/// Toujours le même pour une échéance : liens perdus, le devoir est retrouvé. Sûr dans une commande (le widget lance
/// « smoky-planner fait <id> ») : lettres, chiffres et tirets, quoi que réponde la Moodle.
fn identifiant(site: &str, cle: &str) -> String {
    format!("campus-{:08x}-{cle}", crc32fast::hash(site.as_bytes()))
}

fn due(e: &Element) -> String {
    if e.ts == 0 { String::new() } else { locale_de(e.ts).iso()[..16].into() }
}

fn lie<'a>(p: &'a mut Planner, lien: &Value) -> Option<&'a mut Devoir> {
    let id = texte(lien, "id");
    p.devoirs.iter_mut().find(|d| d.id == id)
}

fn lier(p: &mut Planner, liens: &mut Objet, site: &str, e: &Element) {
    let (cle, titre, cours, due) = (cle(e), propre(&e.nom), propre(&e.cours), due(e));
    let ident = identifiant(site, &cle);
    // déjà là pour cette échéance, et pas encore lié à une autre
    let pris: HashSet<String> = liens.values().map(|v| texte(v, "id")).collect();
    let libre = |d: &&Devoir| !pris.contains(&d.id);
    let meme = |d: &&Devoir| plie(&d.titre) == plie(&titre) && (propre(&d.cours).is_empty() || plie(&d.cours) == plie(&cours));
    let deja = p.devoirs.iter().filter(libre).find(|d| d.id == ident).or_else(|| p.devoirs.iter().filter(libre).find(meme));
    let id = deja.map(|d| d.id.clone()).unwrap_or_else(|| {
        p.devoirs.push(Devoir { id: ident.clone(), titre: titre.clone(), cours, pour: due.clone(), ..Default::default() });
        ident.clone()
    });
    let cree = id == ident;
    liens.insert(cle, j!({"id": id, "titre": titre, "due": due, "cree": cree}));
}

fn accorder(p: &mut Planner, liens: &mut Objet, site: &str, elements: &[Element], now: f64) {
    if elements.is_empty() {
        return; // Moodle en maintenance, droits retirés un moment : ne pas vider Planner
    }
    let elements = || elements.iter().filter(|e| e.id.is_i64() || e.id.is_u64());
    // le dernier gagne, à la place du premier
    let mut a_faire: Vec<(String, &Element)> = vec![];
    let mut rangs: HashMap<String, usize> = HashMap::new();
    for e in elements().filter(|e| e.ts != 0 && e.groupe != RENDUS) {
        match rangs.get(&cle(e)) {
            Some(i) => a_faire[*i].1 = e,
            None => {
                rangs.insert(cle(e), a_faire.len());
                a_faire.push((cle(e), e));
            }
        }
    }
    let rendus: HashSet<String> = elements().filter(|e| e.groupe == RENDUS).map(cle).collect();
    for (cle, e) in &a_faire {
        if !liens.contains_key(cle) {
            // déjà en retard quand on la découvre : reste dans Campus
            if e.ts as f64 >= now && liens.len() < SUIVIS_MAX {
                lier(p, liens, site, e);
            }
            continue;
        }
        let lien = &mut liens[cle];
        let Some(d) = lie(p, lien) else { continue }; // supprimé par Smoky dans Planner
        if let Some(o) = lien.as_object_mut()
            && plein(o.shift_remove("clos").as_ref())
        {
            d.fait = false;
        }
        for (champ, valeur) in [("titre", propre(&e.nom)), ("due", due(e))] {
            let actuel = if champ == "titre" { &mut d.titre } else { &mut d.pour };
            if lien.get(champ).and_then(Value::as_str) == Some(actuel) {
                actuel.clone_from(&valeur);
            }
            lien[champ] = j!(valeur);
        }
    }
    let partis: Vec<String> = liens.keys().filter(|c| !rangs.contains_key(*c)).cloned().collect();
    for cle in partis {
        let lien = &mut liens[&cle];
        if let Some(d) = lie(p, lien) {
            if rendus.contains(&cle) {
                if !d.fait {
                    d.fait = true;
                    lien["clos"] = j!(true);
                }
                continue;
            }
            let intact = Some(d.titre.as_str()) == lien["titre"].as_str() && Some(d.pour.as_str()) == lien["due"].as_str();
            if !d.fait && plein(lien.get("cree")) && intact {
                let id = d.id.clone();
                let i = p.devoirs.iter().position(|d| d.id == id);
                i.map(|i| p.devoirs.remove(i));
            }
        }
        liens.shift_remove(&cle);
    }
}

/// Exécute `action` sous le verrou de Planner ; n'écrit que ce qui a changé.
fn modifier(lieux: &Lieux, site: &str, action: impl FnOnce(&mut Planner, &mut Objet)) -> io::Result<()> {
    let mut p = Planner::ouvrir(lieux.planner.clone());
    let _verrou = p.verrouiller()?;
    p.charger();
    if p.perdu {
        return Ok(()); // planner.json illisible : Planner le dira, rien n'est écrit par-dessus
    }
    let fichier = lieux.donnees.join("liens-planner.json");
    let mut d = lire_sur(&fichier, valide).unwrap_or_default();
    let meme = d.get("site").and_then(Value::as_str) == Some(site);
    let mut liens = d.get("liens").and_then(Value::as_object).filter(|_| meme).cloned().unwrap_or_default();
    let avant = (p.devoirs.clone(), liens.clone());
    action(&mut p, &mut liens);
    if p.devoirs != avant.0 {
        p.enregistrer()?;
    }
    if liens != avant.1 {
        for (k, v) in [("version", j!(1)), ("site", j!(site)), ("liens", Value::Object(liens))] {
            d.insert(k.into(), v);
        }
        ecrire_sur(&fichier, &d, valide)?;
    }
    Ok(())
}

/// Met les devoirs de Planner d'accord avec la liste d'échéances de Campus.
pub fn reporter(lieux: &Lieux, site: &str, elements: &[Element], now: f64) -> io::Result<()> {
    modifier(lieux, site, |p, liens| accorder(p, liens, site, elements, now))
}

/// Bouton « → Planner » : aussi pour une échéance sans date, ou supprimée de Planner puis voulue de nouveau.
pub fn ajouter(lieux: &Lieux, site: &str, e: &Element) -> io::Result<()> {
    modifier(lieux, site, |p, liens| {
        if liens.get(&cle(e)).is_none_or(|l| lie(p, l).is_none()) {
            liens.shift_remove(&cle(e));
            lier(p, liens, site, e);
        }
    })
}
