//! Jeux du lanceur officiel d'Epic pour Linux (« Epic Games Launcher », dossier `com.epicgames.eglv2`).
//!
//! Epic ne documente pas ces fichiers. Ce qui suit vient de ce qu'en décrivent plusieurs projets libres qui les lisent
//! depuis octobre 2026, et n'a pas encore été vu sur le Z13 :
//!   - `installations.jsonl` : un journal, une ligne JSON par changement ; la dernière ligne d'une installation compte ;
//!   - `cache/<nom>/catalog-cache.json` : le titre, le nom de lancement et les images de chaque jeu ;
//!   - lancement : `com.epicgames.launcher://apps/<espace>:<objet>:<nom>?action=launch`, ouvert par le lanceur.
//!
//! Si Epic change ces fichiers, les jeux disparaissent d'ici mais restent dans son lanceur : rien n'est jamais écrit chez lui.

use crate::modele::{Affiches, Genre, Jeu, propre};
use crate::{Lieux, lire_texte};
use smokyd::json::{self, Val};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};

const JOURNAL_MAX: u64 = 32 * 1024 * 1024;
const CATALOGUE_MAX: u64 = 64 * 1024 * 1024;
const APPLI: &str = "com.epicgames.eglv2";

/// Numéros et noms donnés par Epic : courts, sans rien qui puisse sortir de l'adresse.
fn texte<'a>(v: &'a Val, cle: &str) -> Option<&'a str> {
    v.get(cle).and_then(Val::texte).filter(|t| !t.is_empty() && t.len() <= 200)
}

fn vrai(v: &Val, cle: &str) -> bool {
    v.get(cle).is_some_and(Val::vrai)
}

/// Encodage d'un morceau d'adresse (RFC 3986).
fn encoder(s: &str) -> String {
    s.bytes()
        .map(|b| if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") })
        .collect()
}

pub fn lien(espace: &str, objet: &str, nom: &str) -> String {
    format!("com.epicgames.launcher://apps/{}%3A{}%3A{}?action=launch&silent=true", encoder(espace), encoder(objet), encoder(nom))
}

fn catalogue(donnees: &Path) -> HashMap<String, Val> {
    let mut m = HashMap::new();
    for e in std::fs::read_dir(donnees.join("cache")).into_iter().flatten().flatten().take(20) {
        let Some(t) = lire_texte(&e.path().join("catalog-cache.json"), CATALOGUE_MAX) else { continue };
        if let Some(Val::Objet(o)) = json::lire(&t)
            && let Some(Val::Objet(objets)) = o.into_iter().find(|(k, _)| k == "items").map(|(_, v)| v)
        {
            m.extend(objets.into_iter().filter_map(|(k, v)| Some((k, v.get("item")?.clone()))));
        }
    }
    m
}

/// Images que le lanceur a déjà gardées, rangées par empreinte.
fn images(l: &Lieux) -> HashMap<String, PathBuf> {
    let d = l.donnees.join(APPLI);
    let mut dossiers = vec![l.cache.join(APPLI).join("images"), d.join("images"), d.join("cache/images")];
    dossiers.extend(std::fs::read_dir(d.join("cache")).into_iter().flatten().flatten().take(20).map(|e| e.path().join("images")));
    let mut m = HashMap::new();
    for e in dossiers.iter().filter_map(|d| std::fs::read_dir(d).ok()).flatten().flatten().take(20_000) {
        let p = e.path();
        let lisible = p.extension().is_some_and(|e| ["jpg", "jpeg", "png"].iter().any(|f| e.eq_ignore_ascii_case(f)));
        if let Some(n) = p.file_stem().and_then(|n| n.to_str()).filter(|_| lisible) {
            m.insert(n.to_ascii_lowercase(), p);
        }
    }
    m
}

fn affiche(objet: Option<&Val>, images: &HashMap<String, PathBuf>, genres: &[&str]) -> Option<PathBuf> {
    let liste = objet?.get("keyImages")?.liste();
    genres.iter().find_map(|g| {
        let i = liste.iter().filter(|i| texte(i, "type") == Some(g));
        i.filter_map(|i| images.get(&texte(i, "md5")?.to_ascii_lowercase())).next().cloned()
    })
}

/// Nom de lancement de la version installée ; à défaut, le numéro de l'installation.
fn nom_de_lancement(objet: Option<&Val>, plateforme: &str, defaut: &str) -> String {
    let versions = objet.and_then(|o| o.get("releaseInfo")).map(Val::liste).unwrap_or_default();
    let de_la_plateforme = |v: &&Val| {
        v.get("platform").is_some_and(|p| p.liste().iter().filter_map(Val::texte).any(|p| p.eq_ignore_ascii_case(plateforme)))
    };
    let nom = |v: &Val| texte(v, "appId").map(String::from);
    versions.iter().filter(de_la_plateforme).find_map(nom).or_else(|| versions.iter().find_map(nom)).unwrap_or_else(|| defaut.into())
}

pub fn jeux(l: &Lieux) -> Vec<Jeu> {
    let donnees = l.donnees.join(APPLI);
    let Some(journal) = lire_texte(&donnees.join("installations.jsonl"), JOURNAL_MAX) else { return vec![] };
    // dernière ligne de chaque installation, dans l'ordre d'écriture ; une ligne abîmée ne cache que son changement
    let mut dernieres: HashMap<String, (usize, Val)> = HashMap::new();
    for (n, v) in journal.lines().filter_map(json::lire).enumerate() {
        if let Some(id) = texte(&v, "installationId").map(String::from) {
            dernieres.insert(id, (n, v));
        }
    }
    let mut lignes: Vec<(usize, Val)> = dernieres.into_values().collect();
    lignes.sort_by_key(|(n, _)| std::cmp::Reverse(*n)); // la plus récente d'abord
    let catalogue = catalogue(&donnees);
    let images = images(l);
    let mut vus = HashSet::new();
    let mut v = Vec::new();
    for (_, i) in lignes {
        if vrai(&i, "deleted") || !vrai(&i, "complete") || vrai(&i, "isFab") || i.get("parentInstallationId").is_some() {
            continue; // retiré, pas fini, contenu pour créateurs, extension d'un autre jeu
        }
        let (Some(espace), Some(objet), Some(installe)) = (texte(&i, "namespace"), texte(&i, "itemId"), texte(&i, "artifactId")) else {
            continue;
        };
        let Some(dossier) = i.get("dir").and_then(Val::texte).map(PathBuf::from).filter(|d| d.is_absolute() && d.is_dir()) else {
            continue;
        };
        let fiche = catalogue.get(objet);
        if fiche.is_some_and(|f| f.get("mainGameItem").is_some()) || !vus.insert((espace.to_string(), objet.to_string())) {
            continue;
        }
        let du_dossier = || dossier.file_name().map(|n| propre(&n.to_string_lossy())).unwrap_or_default();
        let nom = Some(propre(fiche.and_then(|f| f.get("title")).and_then(Val::texte).unwrap_or_default()));
        let nom = nom.filter(|n| !n.is_empty()).unwrap_or_else(du_dossier);
        let lancement = nom_de_lancement(fiche, texte(&i, "platform").unwrap_or("Windows"), installe);
        v.push(Jeu {
            cle: format!("epic:{espace}:{objet}"),
            nom,
            genre: Genre::Epic { lien: lien(espace, objet, &lancement), dossier },
            taille: 0,
            temps: None,
            joue: 0,
            maj: false,
            incomplet: false,
            affiches: Affiches {
                jaquette: affiche(fiche, &images, &["DieselGameBoxTall", "OfferImageTall"]),
                bandeau: affiche(fiche, &images, &["DieselGameBox", "OfferImageWide"]),
            },
        });
        if v.len() >= 2000 {
            break;
        }
    }
    v
}
