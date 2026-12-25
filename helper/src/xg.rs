//! « XG Mobile détecté » : lancée par le service de session quand le XG Mobile est branché sans être activé. Envoie « gpu xg »
//! comme la carte de Helper, puis propose de redémarrer. Le choix fait est écrit sur la sortie : beast, plus-tard ou reboot.

use crate::interface::{FenetreXg, Theme};
use crate::modele::{PAS_DE_REPONSE, envoyer, redemarrer};
use slint::winit_030::WinitWindowAccessor;
use slint::ComponentHandle;
use smoky_socle::fenetre::{animations_reduites, police_classique};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};
use std::sync::mpsc::{Receiver, Sender, channel};

type Suite = Box<dyn FnOnce(&FenetreXg) + Send>;

pub struct Xg {
    pub fenetre: FenetreXg,
    pub choix: Rc<Cell<&'static str>>,
    rx: Receiver<Suite>,
}

thread_local! {
    static ICI: RefCell<Weak<Xg>> = const { RefCell::new(Weak::new()) };
}

impl Xg {
    /// Ce que les autres fils ont fini.
    pub fn relever(&self) {
        while let Ok(suite) = self.rx.try_recv() {
            suite(&self.fenetre);
        }
    }
}

/// Un travail à part ; sa réponse mène à l'étape `apres`, ou à « erreur ».
fn a_part(tx: &Sender<Suite>, travail: impl FnOnce() -> Result<(), String> + Send + 'static, apres: impl FnOnce(&FenetreXg) + Send + 'static) {
    let tx = tx.clone();
    std::thread::spawn(move || {
        let r = travail();
        let _ = tx.send(Box::new(move |f| match r {
            Ok(()) => apres(f),
            Err(e) => {
                f.set_erreur(e.into());
                f.set_etape("erreur".into());
            }
        }));
        let _ = slint::invoke_from_event_loop(|| {
            if let Some(x) = ICI.with_borrow(Weak::upgrade) {
                x.relever();
            }
        });
    });
}

/// `quitter` : ferme la fenêtre et rend la main
pub fn nouvelle(quitter: impl Fn() + Clone + Send + 'static) -> Result<Rc<Xg>, slint::PlatformError> {
    let fenetre = FenetreXg::new()?;
    let theme = fenetre.global::<Theme>();
    theme.set_classique(police_classique());
    theme.set_calme(animations_reduites());
    let choix = Rc::new(Cell::new("plus-tard"));
    let (tx, rx) = channel();
    let (f, c, envoi) = (fenetre.as_weak(), choix.clone(), tx.clone());
    fenetre.on_beast(move || {
        let Some(w) = f.upgrade().filter(|w| w.get_etape() == "question") else { return };
        c.set("beast");
        w.set_etape("travail".into());
        let demander = || envoyer("gpu xg").map(|_| ()).map_err(|e| if e == PAS_DE_REPONSE { "smokyd ne répond pas.".into() } else { e });
        a_part(&envoi, demander, |f| f.set_etape("pret".into()));
    });
    let (f, c, q) = (fenetre.as_weak(), choix.clone(), quitter.clone());
    fenetre.on_redemarrer(move || {
        let Some(w) = f.upgrade().filter(|w| w.get_etape() == "pret") else { return };
        c.set("reboot");
        w.set_etape("travail".into());
        let q = q.clone();
        a_part(&tx, redemarrer("SMOKY_XG_REBOOT"), move |_| q());
    });
    fenetre.on_fermer(quitter);
    let f = fenetre.as_weak();
    fenetre.on_deplacer(move || {
        if let Some(f) = f.upgrade() {
            f.window().with_winit_window(|w| w.drag_window());
        }
    });
    let x = Rc::new(Xg { fenetre, choix, rx });
    ICI.set(Rc::downgrade(&x));
    Ok(x)
}

pub fn ouvrir() -> Result<(), slint::PlatformError> {
    smoky_socle::fenetre::preparer("smoky-helper")?;
    let x = nouvelle(|| drop(slint::quit_event_loop()))?;
    x.fenetre.run()?;
    println!("{}", x.choix.get());
    Ok(())
}
