//! Écrans de démonstration dessinés sans bureau : tests, `verifier-image.sh`, `tools/captures.sh`.

use crate::appli::{AIMES, Action};
use crate::interface::{Boite, Interface, Nouvelle, Page};
use crate::modele::{AccesRecherche, Evenement, Identifiants, Raison, Secret};
use crate::moteur::faux::Faux;
use crate::mpris::Retour;
use crate::reglages::Reglages;
use smoky_socle::capture::{SansEcran, sans_ecran};
use std::path::Path;
use std::process::ExitCode;
use std::rc::Rc;

pub const ECRANS: [&str; 14] = [
    "connexion", "navigateur", "gratuit", "bibliotheque", "liste", "liste-refusee", "recherche", "resultats", "file", "file-vide",
    "reglages", "hors-ligne", "refus", "message",
];

const CLIENT: &str = "0123456789abcdef0123456789abcdef";

/// L'interface dans l'état voulu. `None` : écran inconnu.
pub fn installer(nom: &str) -> Option<(Rc<Interface>, Boite)> {
    if !ECRANS.contains(&nom) {
        return None;
    }
    let (boite, rx) = Boite::nouvelle(|| {});
    let moteur = Box::new(Faux::nouveau(boite.moteur()));
    let reglages = Reglages { client_id: CLIENT.into(), ..Default::default() };
    let i = Interface::nouvelle(reglages, None, moteur, rx).expect("fenêtre");
    let dire = |e| {
        boite.deposer(Nouvelle::Moteur(e));
        i.relever();
    };
    let agir = |a| {
        i.agir(a);
        i.relever();
    };
    boite.deposer(Nouvelle::Bus(Retour::Action(Action::IdentifiantsLus(Ok(None)))));
    i.relever();
    match nom {
        "connexion" => return Some((i, boite)),
        "navigateur" => {
            i.agir(Action::SeConnecter);
            i.jeter_la_boite();
            return Some((i, boite));
        }
        "gratuit" => {
            dire(Evenement::CompteGratuit);
            return Some((i, boite));
        }
        _ => {}
    }
    dire(Evenement::Connecte(Identifiants { nom: "camille.demo".into(), donnees: Secret("faux".into()) }));
    match nom {
        "liste" => {
            agir(Action::OuvrirListe(AIMES.into()));
            agir(Action::LireContenu(3));
            agir(Action::Aller(97_000));
        }
        "liste-refusee" => {
            i.agir(Action::OuvrirListe(AIMES.into()));
            i.jeter_la_boite();
            dire(Evenement::EchecContenu { uri: AIMES.into(), raison: Raison::Limite });
        }
        "recherche" => i.page(Page::Recherche),
        "resultats" => {
            agir(Action::AccesRechercheLu(Some(AccesRecherche { client_id: CLIENT.into(), jeton: Secret("faux".into()) })));
            agir(Action::Chercher("nuit".into()));
            agir(Action::LireResultat(1));
            i.page(Page::Recherche);
        }
        "file" => {
            agir(Action::OuvrirListe(AIMES.into()));
            agir(Action::LireContenu(1));
            agir(Action::Pause);
            i.page(Page::File);
        }
        "file-vide" => i.page(Page::File),
        "reglages" => i.page(Page::Reglages),
        "hors-ligne" => {
            agir(Action::OuvrirListe(AIMES.into()));
            agir(Action::LireContenu(5));
            dire(Evenement::EchecConnexion(Raison::Reseau));
        }
        "refus" => {
            agir(Action::OuvrirListe(AIMES.into()));
            dire(Evenement::CleRefusee);
        }
        "message" => {
            agir(Action::OuvrirListe(AIMES.into()));
            agir(Action::LireContenu(2));
            agir(Action::AjouterContenu(3));
        }
        _ => {}
    }
    Some((i, boite))
}

/// Laisse arriver les images demandées par le dessin, puis redessine.
pub fn stabiliser(e: &SansEcran, i: &Interface) {
    for _ in 0..3 {
        e.image();
        e.avancer(60);
        i.relever();
    }
    e.avancer(400);
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("liste");
    let taille = options.get(1).copied().unwrap_or("1180x760").split_once('x').and_then(|(l, h)| Some((l.parse().ok()?, h.parse().ok()?)));
    let Some((l, h)) = taille.filter(|&(l, h): &(u32, u32)| (200..=4000).contains(&l) && (200..=4000).contains(&h)) else {
        eprintln!("taille attendue : 1180x760");
        return ExitCode::from(2);
    };
    let e = sans_ecran(1.25);
    let Some((i, _boite)) = installer(nom) else {
        eprintln!("écrans : {}", ECRANS.join(" "));
        return ExitCode::from(2);
    };
    slint::ComponentHandle::show(&i.fenetre).expect("fenêtre");
    e.taille(l, h);
    stabiliser(&e, &i);
    let r = e.png(Path::new(fichier));
    drop(i);
    crate::interface::fermer();
    match r {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{fichier} : {err}");
            ExitCode::FAILURE
        }
    }
}
