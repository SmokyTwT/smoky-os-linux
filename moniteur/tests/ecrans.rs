//! La vraie fenêtre, dessinée sans bureau : chaque écran, à toutes les largeurs du Z13 ; rien de coupé ; aucun travail cachée.
//! Une plateforme Slint par processus : un seul test, qui enchaîne tout.

use slint::ComponentHandle;
use slint::platform::{Key, WindowEvent};
use smoky_moniteur::demo::{ECRANS, installer, stabiliser};
use smoky_moniteur::interface::Theme;
use smoky_socle::capture::{polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::time::{Duration, Instant};

#[test]
fn ecrans() {
    polices_du_depot();
    let e = sans_ecran(1.25);
    for nom in ECRANS {
        let (i, _banc) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            let tailles = [(1180, 760), (768, 900), (400, 420), (1536, 900), (960, 1400), (768, 420), (500, 900)];
            for (l, h) in tailles.into_iter().take(if classique { 3 } else { 7 }) {
                e.taille(l, h);
                stabiliser(&e);
                let image = e.image();
                let premier = image.as_slice()[0];
                assert!(image.as_slice().iter().filter(|p| **p != premier).count() > 2000, "{nom} : fenêtre vide");
                let mut coupes = regard::coupes(i.fenetre.window());
                // un nom de programme, long comme on veut, finit par « … »
                coupes.retain(|c| !c.starts_with("WebKitWebProcess-epic") && !c.starts_with("kworker"));
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
    }
    assert!(installer("inconnu").is_none());

    // ce que Claude lirait
    let (i, banc) = installer("avis").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 900);
    stabiliser(&e);
    let t = regard::texte(i.fenetre.window());
    for attendu in ["PROCESSEUR", "BEAST arrêté sur batterie", "SECTEUR · choisi dans Helper", "firefox", "endormie · 0 W", "12,4 W"] {
        assert!(t.contains(attendu), "{attendu} : {t}");
    }

    // balises venues d'ailleurs : montrées telles quelles
    banc.programme(202, "<b>gras</b>", 900_000);
    let mut t = Instant::now() + Duration::from_secs(300);
    i.relever(true, t);
    banc.programme(202, "<b>gras</b>", 900_100);
    i.relever(true, t + Duration::from_secs(1));
    e.image();
    assert!(regard::texte(i.fenetre.window()).contains("<b>gras</b>"));

    // cachée : trois relevés sans dessin, puis plus aucun ; elle repart à neuf au premier dessin
    i.demarrer();
    let points = || i.pont().get_chiffres();
    let courbe = || slint::Model::row_data(&points(), 0).unwrap().courbe;
    for _ in 0..10 {
        t += Duration::from_secs(1);
        i.seconde(t);
        i.dessinee(t);
    }
    assert!(i.active());
    for _ in 0..4 {
        i.seconde(t);
    }
    assert!(!i.active(), "fenêtre cachée : aucun réveil");
    let avant = courbe();
    assert!(!avant.is_empty());
    i.dessinee(t + Duration::from_secs(600));
    assert!(i.active());
    i.seconde(t + Duration::from_secs(601));
    assert!(courbe().is_empty(), "la courbe repart de maintenant");

    // liste hors de l'écran, puis montrée au clavier
    let touche = |k: Key| {
        i.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: k.into() });
        i.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: k.into() });
        stabiliser(&e);
    };
    e.taille(768, 420);
    stabiliser(&e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    assert!(!i.pont().get_programmes_vus());
    touche(Key::End);
    assert!(i.pont().get_programmes_vus());
    touche(Key::Home);
    assert!(!i.pont().get_programmes_vus());
}
