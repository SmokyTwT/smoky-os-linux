//! Un budget inventé et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures.

use crate::interface::{Interface, PAGES};
use crate::modele::*;
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use smoky_socle::temps::Jour;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;

/// Les six pages, puis les fiches et les cas limites
pub const ECRANS: [&str; 12] = [
    "mois", "comptes", "fixes", "budgets", "epargne", "graphiques", "fiche", "fiche-virement", "export", "vide", "depasse", "un-compte",
];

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
        let d = std::env::temp_dir().join(format!("smoky-budget-{}-{n}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        Banc(d)
    }

    pub fn budget(&self) -> Budget {
        let mut b = Budget::charger(self.0.clone());
        b.jour = Jour::lire("2026-12-08");
        b
    }
}

pub fn remplir(b: &mut Budget, ecran: &str) -> Result<(), Refus> {
    if ecran == "vide" {
        return Ok(());
    }
    let livret = if ecran == "un-compte" { PRINCIPAL.into() } else { b.ajouter_compte("Livret A", 120_000)? };
    if livret != PRINCIPAL {
        b.ajouter_compte("Espèces", 4_000)?;
        b.ajouter_compte("Compte joint de la colocation, rue des Acacias", -2_550)?;
        b.corriger_compte(PRINCIPAL, "Compte courant", 32_000)?;
        b.virer(PRINCIPAL, &livret, 15_000, "Épargne de décembre")?;
    }
    for (i, m) in (0..12).map(|i| (i, decaler("2026-12", i - 11))) {
        let v = i as i64 * 731 % 4_000;
        b.ajouter(REVENU, 48_210, "Bourse", "Bourse CROUS", &format!("{m}-05"), PRINCIPAL)?;
        b.ajouter(REVENU, 21_400 + v * 5, "APL / CAF", "", &format!("{m}-06"), PRINCIPAL)?;
        b.ajouter(DEPENSE, 41_000, "Loyer", "Loyer", &format!("{m}-01"), PRINCIPAL)?;
        b.ajouter(DEPENSE, 9_000 + v * 2, "Courses", "Leclerc", &format!("{m}-03"), PRINCIPAL)?;
        b.ajouter(DEPENSE, 2_000 + v, "Sorties", "Ciné", &format!("{m}-07"), &livret)?;
    }
    for (montant, c, t, j) in [
        (1_250, "Resto & CROUS", "Resto U avec Sami et tout le groupe de TD du mardi", 8),
        (330, "Resto & CROUS", "", 8),
        (2_490, "Transport", "Carte de bus", 4),
        (3_199, "Études", "<b>Livre</b> d'analyse", 2),
        (1_899, "Santé", "Pharmacie", 2),
    ] {
        b.ajouter(DEPENSE, montant, c, t, &format!("2026-12-{j:02}"), PRINCIPAL)?;
    }
    for (t, montant, g, c, j) in
        [("Forfait mobile", 999, DEPENSE, "Abonnements", 12), ("Spotify", 607, DEPENSE, "Abonnements", 5), ("Aide des parents", 10_000, REVENU, "Parents", 2)]
    {
        b.ajouter_fixe(t, montant, g, c, j, PRINCIPAL)?;
    }
    for (c, v) in [("Loyer", 41_000), ("Courses", 16_000), ("Sorties", 4_000), ("Resto & CROUS", 6_000), ("Abonnements", 2_000)] {
        b.budgets.insert(c.into(), if ecran == "depasse" { v / 2 } else { v }.into());
    }
    if ecran == "depasse" {
        // de très gros montants : jamais coupés
        b.ajouter(REVENU, 123_456_789, "Job", "Vente", "2026-12-07", PRINCIPAL)?;
        b.ajouter(DEPENSE, 234_567_891, "Shopping", "Achat", "2026-12-08", PRINCIPAL)?;
        b.ajouter_objectif("Appartement", 345_678_912, "2028-06", 123_456_789)?;
    }
    b.ajouter_objectif("Vacances d'été en Grèce", 80_000, "2027-06", 23_000)?;
    b.ajouter_objectif("Permis de conduire", 120_000, "2026-11", 64_050)?;
    b.ajouter_objectif("Ordinateur", 90_000, "", 95_000)?;
    b.appliquer_fixes();
    Ok(())
}

/// `None` : écran inconnu.
pub fn installer(ecran: &str) -> Option<(Rc<Interface>, Banc)> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    let banc = Banc::vide();
    let mut b = banc.budget();
    remplir(&mut b, ecran).expect("données de démonstration");
    b.enregistrer().expect("dossier provisoire");
    let i = Interface::nouvelle(b).expect("fenêtre");
    let premier = {
        let b = i.budget.borrow();
        if ecran == "fiche-virement" { b.virements.first().map(|t| t.id.clone()) } else { b.operations.last().map(|o| o.id.clone()) }
    };
    match ecran {
        "fiche" | "fiche-virement" => i.ouvrir(&premier.unwrap_or_default()),
        "export" => i.ouvrir("export"),
        p if PAGES.contains(&p) => i.aller(p),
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

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("mois");
    let Some((l, h)) = lire_taille(options.get(1).copied().unwrap_or("1180x820")) else {
        eprintln!("taille attendue : 1180x820");
        return ExitCode::from(2);
    };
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
