//! « XG Mobile détecté » : lancée par le service de session quand le XG Mobile est branché sans être activé. Envoie « gpu xg »
//! comme la carte de Helper, puis propose de redémarrer. Le choix fait est écrit sur la sortie : beast, plus-tard ou reboot.

use crate::interface::{FenetreXg, Theme};
use crate::modele::{PAS_DE_REPONSE, envoyer, redemarrer};
use slint::winit_030::WinitWindowAccessor;
use slint::{ComponentHandle, Weak};
use smoky_socle::fenetre::{animations_reduites, police_classique};
use std::cell::Cell;
use std::rc::Rc;

pub struct Xg {
    pub fenetre: FenetreXg,
    pub choix: Rc<Cell<&'static str>>,
}

fn suite(f: &Weak<FenetreXg>, r: Result<(), String>, etape: &'static str) {
    let _ = f.upgrade_in_event_loop(move |f| match r {
        Ok(()) => f.set_etape(etape.into()),
        Err(e) => {
            f.set_erreur(e.into());
            f.set_etape("erreur".into());
        }
    });
}

/// `quitter` : ferme la fenêtre et rend la main
pub fn nouvelle(quitter: impl Fn() + Clone + Send + 'static) -> Result<Xg, slint::PlatformError> {
    let fenetre = FenetreXg::new()?;
    let theme = fenetre.global::<Theme>();
    theme.set_classique(police_classique());
    theme.set_calme(animations_reduites());
    let choix = Rc::new(Cell::new("plus-tard"));
    let (f, c) = (fenetre.as_weak(), choix.clone());
    fenetre.on_beast(move || {
        let Some(w) = f.upgrade().filter(|w| w.get_etape() == "question") else { return };
        c.set("beast");
        w.set_etape("travail".into());
        let f = f.clone();
        std::thread::spawn(move || {
            let r = envoyer("gpu xg").map(|_| ()).map_err(|e| if e == "pas de réponse" { PAS_DE_REPONSE.into() } else { e });
            suite(&f, r, "pret");
        });
    });
    let (f, c, q) = (fenetre.as_weak(), choix.clone(), quitter.clone());
    fenetre.on_redemarrer(move || {
        let Some(w) = f.upgrade().filter(|w| w.get_etape() == "pret") else { return };
        c.set("reboot");
        w.set_etape("travail".into());
        let (attendre, f, q) = (redemarrer("SMOKY_XG_REBOOT"), f.clone(), q.clone());
        std::thread::spawn(move || match attendre() {
            Ok(()) => drop(slint::invoke_from_event_loop(q)),
            Err(e) => suite(&f, Err(e), ""),
        });
    });
    fenetre.on_fermer(quitter);
    let f = fenetre.as_weak();
    fenetre.on_deplacer(move || {
        if let Some(f) = f.upgrade() {
            f.window().with_winit_window(|w| w.drag_window());
        }
    });
    Ok(Xg { fenetre, choix })
}

pub fn ouvrir() -> Result<(), slint::PlatformError> {
    smoky_socle::fenetre::preparer("smoky-helper")?;
    let x = nouvelle(|| drop(slint::quit_event_loop()))?;
    x.fenetre.run()?;
    println!("{}", x.choix.get());
    Ok(())
}
