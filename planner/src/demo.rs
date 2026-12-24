//! Un emploi du temps inventé et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures.

use crate::interface::Interface;
use crate::modele::*;
use smoky_session::emploi;
use smoky_session::temps::iso_jour;
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;

/// La grille, les fiches et les cas limites
pub const ECRANS: [&str; 14] = [
    "semaine", "jour", "devoirs", "chargee", "vide", "longs", "fiche", "fiche-longue", "cours", "devoir", "rappel", "import", "choix",
    "calme",
];

/// Mercredi 9 déc. 2026, 10 h 20 : captures et tests identiques d'un jour à l'autre
pub const HEURE: &str = "2026-12-09T10:20:00";

/// Dossier provisoire, effacé avec lui.
pub struct Banc(pub PathBuf);

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

impl Banc {
    pub fn vide() -> Self {
        static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let d = std::env::temp_dir().join(format!("smoky-planner-{}-{n}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).expect("dossier provisoire");
        Banc(d)
    }

    pub fn fichier(&self) -> PathBuf {
        self.0.join("planner.json")
    }

    pub fn planner(&self) -> Planner {
        Planner::ouvrir(self.fichier())
    }
}

const LONG: &str = "TD Introduction aux mathématiques appliquées à l'économie internationale et au développement durable";

pub fn remplir(p: &mut Planner, ecran: &str) {
    if ecran == "vide" {
        return;
    }
    let lundi = lundi(emploi::heure().jour());
    let source = p.nouvelle_source("Emploi du temps L1", "https://ade.exemple.fr/agenda.ics");
    p.nouvelle_source("Sport universitaire, inscriptions et créneaux du gymnase", "");
    let tag = format!("ics:{source}");
    let longs = matches!(ecran, "longs" | "fiche-longue");
    let mut pose = |titre: &str, genre: &str, jour: i64, debut: &str, fin: &str, salle: &str, prof: &str, semaines: i64| {
        let j = iso_jour(lundi + jour);
        p.ajouter_seance(Seance {
            titre: if longs { format!("{titre} — {LONG}") } else { titre.into() },
            genre: genre.into(),
            debut: format!("{j}T{debut}"),
            fin: format!("{j}T{fin}"),
            salle: if longs { "Amphithéâtre Simone-Veil, bâtiment des sciences humaines".into() } else { salle.into() },
            prof: if longs { "LE GOFF-DELACROIX Anne-Claire-Marie".into() } else { prof.into() },
            notes: if ecran == "fiche-longue" { "<b>Apporter</b> la calculatrice.\nhttps://moodle.exemple.fr/cours\n".repeat(12) } else { String::new() },
            jusqu_a: if semaines > 0 { iso_jour(lundi + jour + 7 * semaines) } else { String::new() },
            source: if semaines > 0 { MANUEL.into() } else { tag.clone() },
            ..Default::default()
        });
    };
    pose("CM Microéconomie", "CM", 0, "08:00", "10:00", "Amphi A", "Mme Laurent", 0);
    pose("TD Statistiques", "TD", 0, "10:15", "11:45", "B204", "M. Petit", 0);
    pose("TP Informatique", "TP", 1, "13:30", "16:30", "Salle info 3", "M. Haddad", 0);
    pose("CM Droit des affaires", "CM", 2, "09:00", "11:00", "Amphi B", "Mme Roux", 0);
    pose("Anglais", "TD", 2, "14:00", "15:30", "C112", "Ms Clarke", 8);
    pose("TD Microéconomie", "TD", 3, "08:30", "10:00", "B101", "M. Petit", 0);
    pose("Sport", "Autre", 3, "16:00", "17:30", "Gymnase", "", 8);
    pose("Partiel Statistiques", "Examen", 4, "09:00", "11:00", "Amphi A", "", 0);
    if ecran == "calme" {
        return;
    }
    // en même temps
    pose("CM Sociologie", "CM", 2, "10:00", "12:00", "Amphi C", "M. Morel", 0);
    if matches!(ecran, "chargee" | "longs") {
        for (i, t) in ["TD Groupe 1", "TD Groupe 2", "TD Groupe 3", "TP Groupe 4"].iter().enumerate() {
            pose(t, &t[..2], 1, "08:00", ["09:00", "10:00", "11:00", "10:30"][i], &format!("B{i}"), "M. Petit", 0);
        }
        for j in 0..6 {
            pose("CM Histoire", "CM", j, "12:00", "13:00", "Amphi D", "Mme Blanc", 0);
            pose("TD Espagnol", "TD", j, "17:30", "19:00", "C2", "", 0);
        }
        pose("Conférence du soir", "Autre", 4, "20:00", "21:30", "Amphi A", "", 0);
        pose("Point rapide", "Autre", 0, "07:00", "07:15", "", "", 0);
    }
    let auj = emploi::heure().jour();
    let suite = if longs { format!(" — {LONG}") } else { String::new() };
    for (t, c, dans) in [
        ("Exercices 4 à 9", "TD Statistiques", 1),
        ("Fiche de lecture", "CM Sociologie", -1),
        ("Exposé d'anglais", "Anglais", 6),
        ("Compte rendu du TP", "TP Informatique", 12),
        ("Rendre le livre à la BU", "", 0),
    ] {
        let c = if c.is_empty() { String::new() } else { format!("{c}{suite}") };
        p.ajouter_devoir(&format!("{t}{suite}"), &c, &iso_jour(auj + dans));
    }
    if let Some(d) = p.devoirs.last_mut() {
        d.fait = true;
    }
}

/// `None` : écran inconnu.
pub fn installer(ecran: &str) -> Option<(Rc<Interface>, Banc)> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    let banc = Banc::vide();
    let mut p = banc.planner();
    remplir(&mut p, ecran);
    p.enregistrer().expect("dossier provisoire");
    let i = Interface::nouvelle(p).expect("fenêtre");
    let jour = iso_jour(emploi::heure().jour());
    let cette = |t: &str| i.planner.borrow().seances.iter().find(|s| s.titre.starts_with(t)).map(|s| s.id.clone()).unwrap_or_default();
    match ecran {
        "jour" => i.aller(&jour),
        "devoirs" => i.pont().set_devoirs_montres(true),
        "fiche" | "fiche-longue" => i.ouvrir_seance(&cette("CM Droit"), &jour),
        "cours" => {
            i.ouvrir_seance(&cette("Anglais"), &jour);
            i.pont().invoke_modifier();
        }
        "devoir" | "choix" => {
            let id = i.planner.borrow().devoirs[0].id.clone();
            i.ouvrir_devoir(&id);
            i.pont().set_choix_cours(ecran == "choix");
        }
        "rappel" | "import" => i.pont().set_fiche(ecran.into()),
        _ => {}
    }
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
    if std::env::var_os("SMOKY_PLANNER_NOW").is_none() {
        // SAFETY : premier geste du programme, aucun autre fil
        unsafe { std::env::set_var("SMOKY_PLANNER_NOW", HEURE) };
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("semaine");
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
