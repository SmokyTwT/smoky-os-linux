//! Le rythme de la fenêtre et celle du XG Mobile, sans bureau. Une plateforme Slint par processus : un seul test, qui enchaîne tout.
//! Chaque état, chaque taille et chaque bouton : tests/helper (Python), par « smoky-helper --essais ».

use slint::{ComponentHandle, Rgb8Pixel, SharedPixelBuffer};
use slint::platform::WindowEvent;
use smoky_helper::demo::Banc;
use smoky_helper::essais::passer;
use smoky_helper::interface::{Interface, Lectures};
use smoky_helper::xg;
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, Instant};

static QUITTE: AtomicU32 = AtomicU32::new(0);

fn quitter() {
    QUITTE.fetch_add(1, Ordering::Relaxed);
}

/// Laisse vivre la fenêtre, la dessine quand elle le demande, et compte ses images.
fn images(e: &SansEcran, ms: u64) -> u32 {
    let (t, mut n) = (e.fenetre.size(), 0);
    let mut image = SharedPixelBuffer::<Rgb8Pixel>::new(t.width, t.height);
    for _ in 0..ms / 10 {
        e.avancer(10);
        n += u32::from(e.fenetre.draw_if_needed(|r| drop(r.render(image.make_mut_slice(), t.width as usize))));
    }
    n
}

#[test]
fn rythme_et_xg() {
    let banc = Banc::nouveau("secteur");
    polices_du_depot();
    let e = sans_ecran(1.25);
    let i = Interface::nouvelle(Lectures::lancer()).unwrap();
    i.fenetre.show().unwrap();
    e.taille(460, 860);
    passer(&e, &i, 800);
    e.image();
    images(&e, 300);

    // Rien ne change : rien à redessiner, aucune animation.
    assert_eq!(images(&e, 1000), 0);
    // Cas du Z13 (24 déc., 618 réveils/s) : température, watts, fréquence et batterie changent à chaque relevé. Une image par
    // relevé, et plus rien ensuite : aucune mesure n'est animée.
    let etat = std::fs::read_to_string(banc.dossier.join("run/state.json")).unwrap();
    for n in 0..5 {
        let neuf = etat
            .replace("\"cpu_temp_c\":61", &format!("\"cpu_temp_c\":{}", 70 + n))
            .replace("\"cpu_watts\":23.2", &format!("\"cpu_watts\":{}.4", 12 + n))
            .replace("\"cpu_mhz\":2479", &format!("\"cpu_mhz\":{}", 1500 + 300 * n))
            .replace("\"percent\":59", &format!("\"percent\":{}", 60 - n));
        assert_ne!(neuf, etat);
        banc.ecrire("run/state.json", &neuf);
        i.relire();
        assert!(!i.fenetre.window().has_active_animations(), "aucune mesure animée");
        assert_eq!(images(&e, 2000), 1, "une image par relevé");
        assert!(regard::texte(i.fenetre.window()).contains(&format!("{} °C", 70 + n)));
        i.relire();
        assert_eq!(images(&e, 200), 0, "même état relu : rien à redessiner");
    }

    // cachée : trois relevés sans dessin, puis plus aucun ; elle repart à jour au premier dessin
    i.demarrer();
    for _ in 0..10 {
        i.battement();
        i.dessinee();
    }
    assert!(i.active());
    for _ in 0..4 {
        i.battement();
    }
    assert!(!i.active(), "fenêtre cachée : aucun réveil");
    banc.ecrire("run/state.json", &etat);
    i.dessinee();
    assert!(i.active());
    assert!(regard::texte(i.fenetre.window()).contains("61 °C"), "au retour, rien de périmé");
    i.fenetre.hide().unwrap();
    drop(i);

    // XG Mobile : question, réponses de smokyd, redémarrage
    let toucher = |w: &slint::Window, nom: &str| {
        let g = regard::gestes(w).into_iter().find(|g| g.nom == nom).unwrap_or_else(|| panic!("{nom} : {}", regard::texte(w)));
        assert!(g.place[2] >= 44.0 && g.place[3] >= 44.0);
        g.actionner();
    };
    let essayer = |x: &xg::Xg, etape: &str| {
        let fin = Instant::now() + Duration::from_secs(20);
        while x.fenetre.get_etape() != etape {
            assert!(Instant::now() < fin, "{etape} attendue, {}", x.fenetre.get_etape());
            e.avancer(10);
            x.relever();
        }
    };
    let long = "XG Mobile non branché : branche-le et ferme le verrou du câble. Écriture impossible dans \
                /sys/class/firmware-attributes/asus-armoury/attributes/egpu_enable (No such device, os error 19)";
    let ouvrir = || {
        let x = xg::nouvelle(quitter).unwrap();
        x.fenetre.show().unwrap();
        x
    };
    for classique in [false, true] {
        banc.ecrire("home/.config/smoky/police", if classique { "classique\n" } else { "maquette\n" });
        for (l, h) in [(520, 310), (420, 290)] {
            for etape in ["question", "travail", "pret", "erreur"] {
                let x = ouvrir();
                x.fenetre.set_erreur(long.into());
                x.fenetre.set_etape(etape.into());
                e.taille(l, h);
                e.avancer(400);
                e.image();
                let coupes = regard::coupes(x.fenetre.window());
                assert!(coupes.is_empty(), "{etape} {l}x{h} classique {classique} : {coupes:?}");
                x.fenetre.hide().unwrap();
            }
        }
    }
    let recues = || std::mem::take(&mut *banc.recues.lock().unwrap());
    recues();
    let x = ouvrir();
    toucher(x.fenetre.window(), "Plus tard");
    assert_eq!((x.choix.get(), QUITTE.load(Ordering::Relaxed), recues().len()), ("plus-tard", 1, 0));
    // refusé : dit, jamais « prêt »
    *banc.reponse.lock().unwrap() = "err XG Mobile non branché".into();
    let x = ouvrir();
    toucher(x.fenetre.window(), "Passer en BEAST");
    essayer(&x, "erreur");
    assert_eq!((x.fenetre.get_erreur().as_str(), recues()), ("XG Mobile non branché", vec!["gpu xg".to_string()]));
    // accepté, puis redémarrage refusé par le système, puis fait
    banc.reponse.lock().unwrap().clear();
    for (suite, etape) in [("echo 'Access denied' >&2; exit 1", "erreur"), ("exit 0", "travail")] {
        banc.programme("systemctl", suite);
        let x = ouvrir();
        toucher(x.fenetre.window(), "Passer en BEAST");
        essayer(&x, "pret");
        assert_eq!(x.choix.get(), "beast");
        toucher(x.fenetre.window(), "Redémarrer maintenant");
        if etape == "erreur" {
            essayer(&x, "erreur");
            assert_eq!(x.fenetre.get_erreur(), "redémarrage impossible : Access denied");
        } else {
            let fin = Instant::now() + Duration::from_secs(20);
            while QUITTE.load(Ordering::Relaxed) < 2 {
                assert!(Instant::now() < fin);
                x.relever();
            }
        }
        assert_eq!(x.choix.get(), "reboot");
    }
    assert_eq!(banc.journal().matches("systemctl reboot").count(), 2);
    // Échap ferme
    let x = ouvrir();
    x.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    x.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: slint::platform::Key::Escape.into() });
    assert_eq!(QUITTE.load(Ordering::Relaxed), 3);
}
