//! La vraie fenêtre, dessinée sans bureau : chaque écran, aux deux largeurs ; clavier ; horloge arrêtée quand il faut.
//! Une plateforme Slint par processus et par fil : un seul test, qui enchaîne tout.

use slint::platform::{Key, WindowEvent};
use slint::{ComponentHandle, SharedString};
use smoky_musique::appli::Action;
use smoky_musique::demo::{ECRANS, installer, stabiliser};
use smoky_musique::interface::{Page, Pont, fermer};
use smoky_socle::capture::sans_ecran;

#[test]
fn ecrans() {
    let e = sans_ecran(1.25);
    for nom in ECRANS {
        let (i, _b) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for (l, h) in [(500, 760), (1180, 760), (400, 460)] {
            e.taille(l, h);
            stabiliser(&e, &i);
            let image = e.image();
            assert_eq!(image.width(), l * 5 / 4);
            let premier = image.as_slice()[0];
            assert!(image.as_slice().iter().filter(|p| **p != premier).count() > 2000, "{nom} : fenêtre vide");
        }
        drop(i);
        fermer();
    }
    assert!(installer("inconnu").is_none());

    // horloge : seulement en lecture, fenêtre visible
    let (i, _b) = installer("liste").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 760);
    assert!(i.horloge_active());
    (0..3).for_each(|_| i.seconde());
    i.dessinee();
    (0..3).for_each(|_| i.seconde());
    assert!(i.horloge_active());
    i.seconde();
    assert!(!i.horloge_active(), "fenêtre cachée : aucun réveil");
    i.dessinee();
    assert!(i.horloge_active());
    i.agir(Action::Pause);
    i.relever();
    assert!(!i.horloge_active(), "en pause : aucun réveil");

    // clavier
    let touche = |t: SharedString| {
        i.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: t.clone() });
        i.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: t });
        i.relever();
        e.avancer(20);
    };
    let p = i.fenetre.global::<Pont>();
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    // Espace n'est qu'un raccourci : Tab donne le focus, Entrée agit sur l'élément
    let mut vus = 0;
    for _ in 0..40 {
        touche(Key::Tab.into());
        let avant = p.get_page();
        if avant != Page::Bibliotheque {
            break;
        }
        touche(Key::Return.into());
        vus += 1;
    }
    assert!(vus > 0 && p.get_page() != Page::Bibliotheque, "la navigation se fait au clavier");
    drop(i);
    fermer();

    // une liste ouverte au clavier prend le focus : bas, bas, Entrée lit le troisième titre
    let (i, _b) = installer("bibliotheque").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 760);
    e.image();
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let touche = |t: Key| {
        i.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: t.into() });
        i.relever();
        e.image();
    };
    let p = i.fenetre.global::<Pont>();
    (0..5).for_each(|_| touche(Key::Tab));
    for t in [Key::Return, Key::DownArrow, Key::DownArrow, Key::Return] {
        touche(t);
    }
    assert!(p.get_ouverte() && p.get_en_lecture());
    assert_eq!(p.get_titre(), "Verre fumé");
    drop(i);
    fermer();
}
