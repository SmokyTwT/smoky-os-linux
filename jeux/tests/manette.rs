//! À la manette : ce qui est choisi reste visible, et la manette répond partout. Une plateforme Slint par processus.

use slint::ComponentHandle;
use slint::platform::WindowEvent;
use smoky_jeux::demo::{installer, stabiliser};
use smoky_jeux::interface::{Interface, Page, Phase, fermer};
use smoky_jeux::manette::Geste;
use smoky_socle::capture::{SansEcran, sans_ecran};
use std::rc::Rc;

/// L'anneau de l'élément choisi est entier à l'écran : deux traits droits de sa couleur, l'un sous l'autre.
fn anneau(e: &SansEcran) -> bool {
    let i = e.image();
    let (l, p) = (i.width() as usize, i.as_slice());
    let traits: Vec<usize> = (0..i.height() as usize)
        .filter(|y| {
            let mut suite = 0;
            p[y * l..(y + 1) * l].iter().any(|p| {
                suite = if p.r == 0xF2 && p.b == 0xF4 { suite + 1 } else { 0 };
                suite >= 12
            })
        })
        .collect();
    traits.last().is_some_and(|b| b - traits[0] >= 40)
}

fn ouvrir(e: &SansEcran, nom: &str) -> Rc<Interface> {
    let i = installer(nom).unwrap();
    i.fenetre.show().unwrap();
    e.taille(400, 600);
    stabiliser(e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    i
}

#[test]
fn manette() {
    let e = sans_ecran(1.25);
    let geste = |i: &Interface, g| {
        i.geste(g);
        e.avancer(20);
        e.image();
        e.avancer(250); // la page glisse jusqu'à l'élément choisi
    };
    // petite fenêtre : la page est bien plus haute que l'écran
    for (nom, page) in [("accueil", Page::Accueil), ("fiche", Page::Fiche), ("reglages", Page::Reglages)] {
        let i = ouvrir(&e, nom);
        for n in 0..18 {
            geste(&i, Geste::Bas);
            assert_eq!(i.pont().get_page(), page);
            assert!(anneau(&e), "{nom}, {n} fois « bas » : l'élément choisi n'est pas entier à l'écran");
        }
        drop(i);
        fermer();
    }
    // changer de page avec les gâchettes, puis continuer : la page quittée emportait l'élément choisi
    for (nom, g) in [("accueil", Geste::PagePrecedente), ("accueil", Geste::PageSuivante), ("reglages", Geste::PageSuivante), ("accueil-vide", Geste::PageSuivante)] {
        for avant in [0, 6] {
            let i = ouvrir(&e, nom);
            for _ in 0..avant {
                geste(&i, Geste::Bas);
            }
            geste(&i, g);
            let page = i.pont().get_page();
            geste(&i, Geste::Bas);
            assert!(anneau(&e) || page == Page::Bibliotheque, "{nom} ({avant}), {g:?}, « bas » : rien n'est choisi");
            geste(&i, Geste::Retour);
            assert_eq!(i.pont().get_page(), Page::Accueil, "{nom} ({avant}), {g:?} : « retour » sans effet sur {page:?}");
            drop(i);
            fermer();
        }
    }
    // « Jouer » disparaît quand le jeu se prépare : la manette répond encore
    let i = ouvrir(&e, "accueil");
    geste(&i, Geste::PageSuivante);
    i.pont().set_au_clavier(true);
    i.ouvrir_fiche("steam:1002");
    e.image();
    geste(&i, Geste::Valider);
    assert_eq!(i.pont().get_phase(), Phase::Preparation);
    geste(&i, Geste::Bas);
    assert!(anneau(&e), "rien n'est choisi");
    geste(&i, Geste::Retour);
    assert_eq!(i.pont().get_page(), Page::Bibliotheque);
    fermer();
}
