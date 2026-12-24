//! La vraie fenêtre, dessinée sans bureau : chaque écran, à toutes les tailles ; clavier et manette ; sommeil.

use slint::ComponentHandle;
use slint::platform::{Key, WindowEvent};
use smoky_jeux::demo::{ECRANS, installer, stabiliser};
use smoky_jeux::interface::{Page, fermer};
use smoky_jeux::manette::Geste;
use smoky_socle::capture::sans_ecran;

#[test]
fn ecrans() {
    let e = sans_ecran(1.25);
    for nom in ECRANS {
        let i = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for (l, h) in [(400, 600), (768, 912), (960, 1448), (1536, 912)] {
            e.taille(l, h);
            stabiliser(&e);
            let image = e.image();
            assert_eq!(image.width(), l * 5 / 4);
            let premier = image.as_slice()[0];
            assert!(image.as_slice().iter().filter(|p| **p != premier).count() > 2000, "{nom} : fenêtre vide");
        }
        assert!(i.endormie(), "{nom} : rien ne tourne sans vraie fenêtre");
        drop(i);
        fermer();
    }
    assert!(installer("inconnu").is_none());

    // manette : la grille, une fiche, retour, page suivante
    let i = installer("bibliotheque").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 800);
    stabiliser(&e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let p = i.pont();
    let geste = |g| {
        i.geste(g);
        e.avancer(20);
        e.image();
    };
    for _ in 0..12 {
        if p.get_choix() > 0 {
            break;
        }
        geste(Geste::Bas);
    }
    let bas = p.get_choix();
    assert!(bas > 1, "descendre d'une rangée : {bas}");
    geste(Geste::Droite);
    assert_eq!(p.get_choix(), bas + 1);
    geste(Geste::Gauche);
    geste(Geste::Valider);
    assert_eq!(p.get_page(), Page::Fiche);
    geste(Geste::Retour);
    assert_eq!(p.get_page(), Page::Bibliotheque);
    geste(Geste::PageSuivante);
    assert_eq!(p.get_page(), Page::Reglages);
    geste(Geste::PageSuivante);
    assert_eq!(p.get_page(), Page::Accueil);

    // recherche au clavier
    let taper = |t: slint::SharedString| {
        i.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: t.clone() });
        i.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: t });
        e.image();
    };
    p.set_page(Page::Bibliotheque);
    e.image();
    p.set_cherche("orb".into());
    p.invoke_filtrer();
    assert_eq!(p.get_nombre(), 1);
    p.set_cherche("".into());
    p.set_filtre(3);
    p.invoke_filtrer();
    assert_eq!(p.get_nombre(), 2, "Epic");
    // Tab et Entrée mènent partout
    p.set_filtre(0);
    p.set_page(Page::Accueil);
    e.image();
    let mut change = false;
    for _ in 0..30 {
        taper(Key::Tab.into());
        taper(Key::Return.into());
        change |= p.get_page() != Page::Accueil;
    }
    assert!(change);
    fermer();
}

/// Aucune couleur en dur : tout vient du thème commun.
#[test]
fn couleurs_du_theme() {
    for f in ["app", "composants", "pages", "pont"] {
        let t = std::fs::read_to_string(format!("{}/ui/{f}.slint", env!("CARGO_MANIFEST_DIR"))).unwrap();
        for (n, l) in t.lines().enumerate() {
            let l = l.split("//").next().unwrap();
            assert!(!l.contains("rgb") && !l.split('#').skip(1).any(|r| r.chars().take(3).all(|c| c.is_ascii_hexdigit()) && r.len() >= 3), "{f}.slint:{} : {l}", n + 1);
        }
    }
}
