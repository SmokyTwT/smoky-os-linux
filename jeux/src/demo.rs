//! Écrans de démonstration dessinés sans bureau : tests et `verifier-image.sh`. Titres inventés, rien n'est lancé ni écrit.

use crate::Lieux;
use crate::etat::Etat;
use crate::interface::{Interface, Page, Phase, fermer};
use crate::menu::Appli;
use crate::modele::{Affiches, Genre, Jeu};
use crate::prefs::Prefs;
use smoky_socle::capture::{SansEcran, sans_ecran};
use std::path::Path;
use std::process::ExitCode;
use std::rc::Rc;

pub const ECRANS: [&str; 12] = [
    "accueil", "accueil-vide", "bibliotheque", "recherche", "introuvable", "fiche", "fiche-epic", "fiche-appli", "preparation", "en-cours",
    "erreur", "reglages",
];

const JOUR: u64 = 86_400;

pub fn etat() -> Etat {
    Etat {
        mode: "BEAST".into(),
        carte: "RTX 3080 (XG Mobile)".into(),
        alimentation: "Secteur 60 %".into(),
        temperature: "58 °C".into(),
        jeu: None,
        sans_rtx: false,
        batterie: false,
    }
}

pub fn jeux() -> (Vec<Jeu>, Vec<Appli>) {
    let maintenant = std::time::UNIX_EPOCH.elapsed().map_or(0, |d| d.as_secs());
    // nom, Go, minutes, jours depuis la dernière partie
    let steam = [
        ("Les Marées d'Obsidienne", 84, 3120, 0),
        ("Orbite 9", 12, 640, 1),
        ("Chroniques du Verre Noir : L'Héritage des Sept Royaumes", 142, 5870, 2),
        ("Petit Potager", 1, 95, 5),
        ("Rallye Nocturne", 61, 1240, 9),
        ("Signal Perdu", 23, 0, 0),
        ("Forge & Tempête", 48, 780, 21),
        ("Échecs du Roi", 0, 42, 33),
        ("Hiver Rouge II", 97, 2210, 48),
        ("Metropolis Tycoon", 9, 310, 90),
        ("Sous la Canopée", 35, 0, 0),
        ("Drone Racer", 18, 130, 200),
        ("Le Dernier Phare", 7, 480, 260),
        ("Vecteur", 3, 55, 400),
        ("Nébuleuse Online", 72, 9100, 420),
        ("Karst", 15, 220, 500),
    ];
    let mut v: Vec<Jeu> = steam
        .iter()
        .enumerate()
        .map(|(n, (nom, go, minutes, jours))| Jeu {
            cle: format!("steam:{}", 1000 + n),
            nom: nom.to_string(),
            genre: Genre::Steam {
                id: Some(1000 + n as u32),
                lancement: 1000 + n as u64,
                flatpak: false,
                proton: n % 5 != 3,
                option: Some(smokyd::steam::OPTION.into()),
            },
            taille: go * 1_000_000_000 + 350_000_000,
            temps: Some(*minutes),
            joue: if *minutes == 0 { 0 } else { maintenant - jours * JOUR },
            maj: n == 4,
            incomplet: n == 10,
            affiches: Affiches::default(),
        })
        .collect();
    for (nom, objet) in [("Arène Zéro", "a"), ("Mille Lanternes", "b")] {
        v.push(Jeu {
            cle: format!("epic:demo:{objet}"),
            nom: nom.into(),
            genre: Genre::Epic { lien: crate::epic::lien("demo", objet, objet), dossier: "/nulle-part".into() },
            taille: 0,
            temps: None,
            joue: if objet == "a" { maintenant - 3 * JOUR } else { 0 },
            maj: false,
            incomplet: false,
            affiches: Affiches::default(),
        });
    }
    let appli = |id: &str, nom: &str, de_jeu| Appli {
        jeu: Jeu {
            cle: format!("menu:{id}"),
            nom: nom.into(),
            genre: Genre::Menu { bureau: id.into(), commande: vec!["true".into()], icone: id.into() },
            taille: 0,
            temps: None,
            joue: 0,
            maj: false,
            incomplet: false,
            affiches: Affiches::default(),
        },
        de_jeu,
    };
    (v, vec![appli("horizon", "Horizon", true), appli("ounce2nx", "Ounce2NX", true), appli("calcul", "Calculatrice", false), appli("dessin", "Dessin vectoriel", false)])
}

fn lieux() -> Lieux {
    let mut l = Lieux::sous(Path::new("/nulle-part"));
    l.applications = Lieux::du_compte().applications;
    l
}

/// L'interface dans l'état voulu. `None` : écran inconnu.
pub fn installer(nom: &str) -> Option<Rc<Interface>> {
    if !ECRANS.contains(&nom) {
        return None;
    }
    let mut prefs = Prefs::vides();
    prefs.favoris.extend(["steam:1000".to_string(), "steam:1006".into(), "epic:demo:a".into()]);
    prefs.masques.insert("steam:1013".into());
    prefs.ajoutes.insert("menu:calcul".into());
    let i = Interface::nouvelle(lieux(), prefs, false, true).expect("fenêtre");
    if nom == "accueil-vide" {
        i.poser(vec![], vec![]);
        return Some(i);
    }
    let (jeux, applis) = jeux();
    i.poser(jeux, applis);
    montrer(&i, nom);
    Some(i)
}

/// Même chose avec une bibliothèque déjà posée.
pub fn montrer(i: &Interface, nom: &str) {
    let p = i.pont();
    let lancement = |phase, texte: &str| {
        i.ouvrir_fiche("steam:1000");
        p.set_lance("steam:1000".into());
        i.phase(None, phase, texte);
    };
    match nom {
        "bibliotheque" => p.set_page(Page::Bibliotheque),
        "recherche" | "introuvable" => {
            p.set_cherche(if nom == "recherche" { "or" } else { "zzz" }.into());
            p.invoke_filtrer();
            p.set_page(Page::Bibliotheque);
        }
        "fiche" => {
            i.ouvrir_fiche("steam:1002");
            p.set_reglage(2);
        }
        "fiche-epic" => i.ouvrir_fiche("epic:demo:a"),
        "fiche-appli" => i.ouvrir_fiche("menu:horizon"),
        "preparation" => {
            i.ouvrir_fiche("steam:1000");
            i.jouer("steam:1000");
        }
        "en-cours" => lancement(Phase::EnCours, "Déjà ouvert : reviens à sa fenêtre."),
        "erreur" => lancement(Phase::Erreur, "Le jeu n'a pas démarré. Regarde la fenêtre de Steam : il attend peut-être une réponse."),
        "reglages" => {
            p.set_reglage_commun(2);
            p.set_page(Page::Reglages);
        }
        _ => {}
    }
}

/// Dessine deux fois : la taille connue, les images et les colonnes suivent.
pub fn stabiliser(e: &SansEcran) {
    for _ in 0..3 {
        e.image();
        e.avancer(20);
    }
    e.avancer(200);
}

/// `--capture FICHIER.png [ÉCRAN] [LxH]` ; écran « vrai-… » : les jeux de ce compte.
pub fn capturer(fichier: &str, reste: &[&str]) -> ExitCode {
    let (mut nom, mut taille) = ("accueil", (1180u32, 800u32));
    for m in reste {
        match m.split_once('x').and_then(|(l, h)| Some((l.parse().ok()?, h.parse().ok()?))) {
            Some((l, h)) if (200..=4000).contains(&l) && (200..=4000).contains(&h) => taille = (l, h),
            _ => nom = m,
        }
    }
    let e = sans_ecran(1.25);
    let i = if let Some(ecran) = nom.strip_prefix("vrai-") {
        let l = Lieux::du_compte();
        let prefs = Prefs::lire(&l.config);
        let i = Interface::nouvelle(l, prefs, false, false).expect("fenêtre");
        i.relire();
        montrer(&i, ecran);
        if let Some(cle) = ecran.strip_prefix("fiche=") {
            i.ouvrir_fiche(cle);
        }
        i
    } else {
        let Some(i) = installer(nom) else {
            eprintln!("écrans : {}", ECRANS.join(", "));
            return ExitCode::from(2);
        };
        i
    };
    let _ = slint::ComponentHandle::show(&i.fenetre);
    e.taille(taille.0, taille.1);
    stabiliser(&e);
    let r = e.png(Path::new(fichier));
    fermer();
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(x) => {
            eprintln!("{fichier} : {x}");
            ExitCode::FAILURE
        }
    }
}
