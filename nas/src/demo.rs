//! Un NAS inventé et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures. Rien n'est lu ni envoyé.

use crate::coeur::{Etat, Reglages, heure};
use crate::interface::Interface;
use serde_json::{Map, Value, json};
use slint::Model;
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use std::path::Path;
use std::process::ExitCode;
use std::rc::Rc;

pub const ECRANS: [&str; 5] = ["synchros", "connexion", "refus", "proposition", "deux-sens"];

fn objet(v: Value) -> Map<String, Value> {
    match v {
        Value::Object(d) => d,
        _ => Map::new(),
    }
}

/// `None` : écran inconnu.
pub fn installer(ecran: &str) -> Option<Rc<Interface>> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    let m = heure();
    let il_y_a = |jours: f64| m - jours * 86_400.0;
    let deconnecte = ["connexion", "refus"].contains(&ecran);
    let paires = json!([
        {"id": "a1", "local": "/home/smoky/Documents", "partage": "Sauvegardes", "dossier": "SMOKY OS/z13/Documents", "sens": "sauvegarde", "cree": il_y_a(30.0)},
        {"id": "b2", "local": "/home/smoky/Images/Photos du téléphone et captures d'écran", "partage": "Photos et vidéos de famille",
         "dossier": "Téléphone/2026/Décembre", "sens": "deux sens", "cree": il_y_a(30.0)},
        {"id": "c3", "local": "/home/smoky/Cours", "partage": "Études", "dossier": "", "sens": "deux sens", "cree": il_y_a(0.1)},
    ]);
    let reglages = Reglages::de(if deconnecte {
        Map::new()
    } else {
        objet(json!({"adresse": "nas-ugreen-dxp2800.local", "utilisateur": "smoky", "web": "",
            "paires": if ecran == "proposition" { json!([]) } else { paires }}))
    });
    let etat = Etat::de(objet(json!({
        "a1": {"ok": true, "quand": il_y_a(0.04), "message": "à jour", "reussi": il_y_a(0.04)},
        "b2": {"ok": false, "quand": il_y_a(0.04), "message": "ERROR : connexion perdue pendant la copie (NT_STATUS_IO_TIMEOUT)"},
    })));
    let i = Interface::nouvelle(reglages, etat, true).expect("fenêtre");
    let p = i.pont();
    // le vrai dossier personnel n'a rien à faire ici
    p.set_proposition(if deconnecte { "" } else if ecran == "proposition" { "Documents, Planner, Budget" } else { "" }.into());
    if !deconnecte {
        let noms = ["Sauvegardes", "Photos et vidéos de famille", "Études", "Films"];
        p.get_partages().as_any().downcast_ref::<slint::VecModel<slint::SharedString>>().expect("liste").extend(noms.map(Into::into));
        p.set_partage(if ecran == "proposition" { "" } else { "Études" }.into());
    }
    match ecran {
        "refus" => {
            p.set_adresse("192.168.1.50".into());
            p.set_utilisateur("smoky".into());
            p.set_erreur("NAS injoignable (même réseau ? SMB activé dans UGOS ?)".into());
        }
        "deux-sens" => {
            p.set_deux_sens(true);
            p.set_local("/home/smoky/Projets/SolidWorks/Maquette du deuxième semestre".into());
            i.dire("Synchro retirée (rien n'est supprimé, ni sur le PC ni sur le NAS)");
        }
        _ => {}
    }
    Some(i)
}

pub fn stabiliser(e: &SansEcran) {
    for _ in 0..3 {
        e.image();
        e.avancer(20);
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("synchros");
    let Some((l, h)) = lire_taille(options.get(1).copied().unwrap_or("1100x720")) else {
        eprintln!("taille attendue : 1100x720");
        return ExitCode::from(2);
    };
    polices_du_depot();
    let e = sans_ecran(1.25);
    let Some(i) = installer(nom) else {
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
