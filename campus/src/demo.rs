//! Une Moodle inventée et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures. Rien n'est demandé au réseau.

use crate::depot::{Lieux, nom_sur};
use crate::echeances;
use crate::interface::Interface;
use crate::trousseau::Trousseau;
use crate::valeurs::json;
use serde_json::{Value, json as j};
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;

pub const ECRANS: [&str; 9] = ["cours", "a-rendre", "connexion", "universite", "longs", "vide", "ancienne", "nouvelle", "hors-ligne"];

/// Mercredi 9 déc. 2026, 10 h 20 : captures et tests identiques d'un jour à l'autre
pub const HEURE: i64 = 1_796_808_000;
const LONG: &str = "Mathématiques pour l'ingénieur : analyse, algèbre linéaire et probabilités (L2 S3)";
const POLY: &str = "Polycopie_Analyse_Chapitre1_Suites_et_series_version_definitive.pdf";
const SITE: &str = "https://moodle.universite-exemple.fr";

/// Dossier provisoire, effacé avec lui.
pub struct Banc {
    d: PathBuf,
    pub lieux: Lieux,
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.d);
    }
}

impl Banc {
    pub fn vide() -> Self {
        static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let d = std::env::temp_dir().join(format!("smoky-campus-{}-{n}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let lieux = Lieux { donnees: d.join("campus"), fichiers: d.join("cours"), planner: d.join("planner/planner.json") };
        for d in [&lieux.donnees, &lieux.fichiers, &d.join("planner")] {
            fs::create_dir_all(d).expect("dossier provisoire");
        }
        Banc { d, lieux }
    }

    fn ecrire(&self, nom: &str, v: &Value) {
        fs::write(self.lieux.donnees.join(nom), json(v)).expect("dossier provisoire");
    }
}

fn module(i: i64, nom: &str, genre: &str, fichiers: &[&str]) -> Value {
    let f = |n: &&str| j!({"type": "file", "filename": n, "filesize": 2_345_678, "timemodified": 1000, "fileurl": format!("{SITE}/pluginfile.php/{i}/mod_{genre}/content/1/{n}")});
    j!({"id": i, "name": nom, "modname": genre, "url": format!("{SITE}/mod/{genre}/view.php?id={i}"), "contents": fichiers.iter().map(f).collect::<Vec<_>>()})
}

/// La copie hors ligne d'une connexion d'il y a dix minutes
pub fn remplir(b: &Banc, ecran: &str) {
    if matches!(ecran, "connexion" | "universite") {
        return;
    }
    let now = echeances::instant() as i64;
    let jour = 86_400;
    let (poo, anglais) = ("Programmation orientée objet et conception logicielle", "Anglais scientifique et technique – groupe 4");
    let mut cours = vec![
        j!({"id": 11, "fullname": LONG, "shortname": "MATH-L2-S3"}),
        j!({"id": 12, "fullname": poo, "shortname": "INFO-POO"}),
        j!({"id": 13, "fullname": anglais, "shortname": "ANG-4"}),
        j!({"id": 15, "fullname": "Systèmes d'exploitation", "shortname": "SYS"}),
    ];
    let mut sections = vec![
        j!({"id": 1, "name": "Chapitre 1 – Suites et séries numériques, convergence et critères", "summary": "", "modules": [
            module(1, "Polycopié du cours complet (version du 2 décembre)", "resource", &[POLY]),
            module(2, "Feuille de TD n°1 : exercices corrigés et compléments", "resource", &["TD1_corrige.pdf"]),
            module(3, "Devoir maison n°2 à rendre avant les vacances", "assign", &[]),
            module(4, "Quiz d'entraînement sur les séries entières", "quiz", &[])]}),
        j!({"id": 2, "name": "Chapitre 2 – Algèbre linéaire", "summary": "x", "modules": [
            module(6, "Vidéos du cours (lien externe vers la plateforme de l'université)", "url", &[]),
            module(7, "Annales des partiels 2019 à 2025", "folder", &["Partiel_2025_avec_corrige_detaille.pdf", "Partiel_2024.pdf"])]}),
    ];
    if ecran == "longs" {
        cours.extend((0..30).map(|i| j!({"id": 200 + i, "fullname": format!("Cours {i} : {LONG}"), "shortname": format!("C-{i}")})));
        sections.extend((0..12).map(|s| {
            let noms: Vec<String> = (0..3).map(|k| format!("cours-{s}-{k}.pdf")).collect();
            let noms: Vec<&str> = noms.iter().map(String::as_str).collect();
            j!({"id": 1000 + s, "name": format!("Semaine {s} {}", LONG.repeat(3)), "modules": [module(1000 + s, &format!("Chapitre {s} {LONG}"), "resource", &noms)]})
        }));
    }
    let devoir = |i: i64, c: &str, n: &str, due: i64, cmid: i64| j!({"id": i, "course": c, "courseid": 11, "name": n, "due": due, "cmid": cmid});
    let mut devoirs = vec![
        devoir(1, LONG, "Devoir maison n°2 à rendre avant les vacances", now + 90_000, 3),
        devoir(2, poo, "Projet : gestionnaire de bibliothèque en Java avec interface graphique", now + 5 * jour, 31),
        devoir(3, anglais, "Essay", now - jour, 32),
        devoir(4, LONG, "Devoir maison n°1 : suites et séries", now - 2 * jour, 33),
        devoir(5, "Systèmes d'exploitation", "Compte rendu de TP rendu sur papier", now + 20 * jour, 34),
        devoir(6, "Systèmes d'exploitation", "Rapport de stage (facultatif)", 0, 35),
    ];
    if ecran == "vide" {
        (sections, devoirs) = (vec![], vec![]);
    }
    let mut notes = vec![
        j!({"itemname": "Devoir maison n°1 : suites et séries", "gradeformatted": "15,50", "grademax": 20, "itemtype": "mod"}),
        j!({"itemname": "Contrôle continu n°1 (en amphithéâtre)", "gradeformatted": "12,25", "grademax": 20, "itemtype": "mod"}),
        j!({"itemname": null, "gradeformatted": "13,92", "grademax": 20, "itemtype": "course"}),
    ];
    if ecran == "longs" {
        notes.extend((0..15).map(|i| j!({"itemname": format!("Test {i} {LONG}"), "gradeformatted": "<b>9,00</b>", "grademax": 12.5, "itemtype": "mod"})));
    }
    let vide = ecran == "vide";
    b.ecrire("cache.json", &j!({"site": SITE, "fetched": now - 600, "user": "Camille Exemple", "userid": 7, "sitename": "Moodle", "courses": cours,
        "contents": {"11": sections, "12": [], "13": [], "15": []}, "grades": {"11": [{"gradeitems": if vide { vec![] } else { notes }}]}, "assignments": devoirs}));
    let etat = |e: &str, note: &str| j!({"etat": e, "note": note, "prolongation": 0, "modifiable": e != "rendu", "quand": now - 3 * jour});
    if !matches!(ecran, "vide" | "ancienne") {
        b.ecrire("echeances.json", &j!({"version": 1, "site": SITE, "fetched": now - 600, "etats": {"1": etat("brouillon", ""), "2": etat("a_rendre", ""),
            "3": etat("a_rendre", ""), "4": etat("rendu", "15,50 / 20,00"), "5": etat("sans_depot", ""), "6": etat("a_rendre", "")},
            "autres": [{"id": 900, "nom": "Quiz d'entraînement sur les séries entières", "module": "quiz", "cours": LONG, "coursid": 11, "date": now + 3 * jour,
                "url": format!("{SITE}/mod/quiz/view.php?id=4")}]}));
        let titre = "Projet : gestionnaire de bibliothèque en Java avec interface graphique";
        fs::write(&b.lieux.planner, json(&j!({"sessions": [], "homework": [{"id": "h1", "title": titre, "course": poo, "due": "", "done": false}]}))).expect("dossier provisoire");
    }
    // le polycopié est sur le PC, l'enseignant l'a remplacé depuis
    if matches!(ecran, "nouvelle" | "cours") {
        let dossier = nom_sur(LONG);
        let d = b.lieux.fichiers.join(&dossier);
        fs::create_dir_all(&d).and_then(|()| fs::write(d.join(POLY), "ancien")).expect("dossier provisoire");
        b.ecrire("telechargements.json", &j!({"version": 1, "dossiers": {dossier: {format!("1/mod_resource/content/{POLY}"): {"nom": POLY, "taille": 6, "modifie": 1}}}}));
    }
}

/// Un trousseau de démonstration ne garde rien : la fenêtre est « Hors ligne », sauf `en_ligne`.
pub fn installer(ecran: &str) -> Option<(Rc<Interface>, Banc)> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    let banc = Banc::vide();
    remplir(&banc, ecran);
    let i = Interface::nouvelle(banc.lieux.clone(), Trousseau::absent()).expect("fenêtre");
    let p = i.pont();
    p.set_en_ligne(ecran != "hors-ligne");
    p.set_a_rendre_ouvert(ecran == "a-rendre");
    p.set_par_universite(ecran == "universite");
    Some((i, banc))
}

pub fn stabiliser(e: &SansEcran) {
    for _ in 0..3 {
        e.image();
        e.avancer(20);
    }
}

/// À appeler avant tout le reste : l'heure des captures
pub fn figer_l_heure() {
    // SAFETY : premier geste du programme, aucun autre fil
    unsafe {
        if std::env::var_os("SMOKY_CAMPUS_NOW").is_none() {
            std::env::set_var("SMOKY_CAMPUS_NOW", HEURE.to_string());
        }
        std::env::set_var("SMOKY_CAMPUS_NO_SYNC", "1");
        std::env::set_var("SMOKY_CAMPUS_NO_OPEN", "1");
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("cours");
    let Some((l, h)) = lire_taille(options.get(1).copied().unwrap_or("1180x820")) else {
        eprintln!("taille attendue : 1180x820");
        return ExitCode::from(2);
    };
    figer_l_heure();
    polices_du_depot();
    let e = sans_ecran(1.25);
    let Some((i, _banc)) = installer(nom) else {
        eprintln!("écrans : {}", ECRANS.join(" "));
        return ExitCode::from(2);
    };
    slint::ComponentHandle::show(&i.fenetre).expect("fenêtre");
    e.taille(l, h);
    stabiliser(&e);
    e.avancer(300);
    match e.png(Path::new(fichier)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{fichier} : {err}");
            ExitCode::FAILURE
        }
    }
}
