//! Les écrans : lequel est externe, et garder celui du PC allumé.

use slint::winit_030::WinitWindowAccessor;
use slint::winit_030::winit::monitor::MonitorHandle;
use slint::winit_030::winit::window::Fullscreen;
use std::cell::RefCell;
use std::sync::mpsc::{Sender, channel};

#[derive(Clone, Debug, PartialEq)]
pub struct Ecran {
    pub nom: String,
    pub x: i32,
    pub y: i32,
    pub l: u32,
    pub h: u32,
}

impl Ecran {
    fn interne(&self) -> bool {
        ["eDP", "LVDS", "DSI"].iter().any(|n| self.nom.starts_with(n))
    }
}

/// L'écran du PC et l'écran externe. En copie d'écran, les deux sont au même endroit : le vidéoprojecteur montrerait la vue du PC,
/// rien n'est proposé.
pub fn externe(e: &[Ecran]) -> Option<(&Ecran, &Ecran)> {
    let pc = e.iter().find(|e| e.interne())?;
    e.iter().find(|e| !e.interne() && (e.x, e.y) != (pc.x, pc.y)).map(|e| (pc, e))
}

fn moniteurs(w: &slint::Window) -> Vec<(Ecran, MonitorHandle)> {
    let lire = |m: MonitorHandle| {
        let (p, t) = (m.position(), m.size());
        (Ecran { nom: m.name().unwrap_or_default(), x: p.x, y: p.y, l: t.width, h: t.height }, m)
    };
    w.with_winit_window(|w| w.available_monitors().map(lire).collect()).unwrap_or_default()
}

pub fn ecrans(w: &slint::Window) -> Vec<Ecran> {
    moniteurs(w).into_iter().map(|m| m.0).collect()
}

/// Plein écran sur celui-ci, et non là où la fenêtre se trouve
pub fn remplir(w: &slint::Window, e: &Ecran) {
    let m = moniteurs(w).into_iter().find(|m| m.0 == *e).map(|m| m.1);
    w.with_winit_window(|w| w.set_fullscreen(Some(Fullscreen::Borderless(m))));
}

thread_local! {
    static PROCHAINE: RefCell<Option<MonitorHandle>> = const { RefCell::new(None) };
}

/// La prochaine fenêtre s'ouvrira en plein écran sur celui-ci (demandé avant qu'elle existe : elle ne passe jamais par le PC).
pub fn pour_la_prochaine(w: &slint::Window, e: &Ecran) {
    PROCHAINE.set(moniteurs(w).into_iter().find(|m| m.0 == *e).map(|m| m.1));
}

/// Comme `smoky_socle::fenetre::preparer`, plus l'écran de la prochaine fenêtre
pub fn preparer() -> Result<(), slint::PlatformError> {
    slint::BackendSelector::new()
        .backend_name("winit".into())
        .renderer_name("software".into())
        .with_winit_window_attributes_hook(|a| match PROCHAINE.take() {
            Some(m) => a.with_fullscreen(Some(Fullscreen::Borderless(Some(m)))),
            None => a,
        })
        .select()?;
    slint::set_xdg_app_id("smoky-visionneuse")
}

/// Empêche l'écran de s'éteindre et de se verrouiller tant qu'il est tenu : org.freedesktop.ScreenSaver.Inhibit (Plasma le relaie à
/// PowerDevil), sur une connexion ouverte exprès. La fermer rend la main, comme le ferait un plantage : rien ne peut rester actif.
#[derive(Default)]
pub struct Eveil(RefCell<Option<Sender<()>>>);

impl Eveil {
    pub fn tenu(&self) -> bool {
        self.0.borrow().is_some()
    }
    pub fn lacher(&self) {
        self.0.take();
    }
    pub fn tenir(&self, raison: &'static str) {
        if self.tenu() {
            return;
        }
        let (fil, fin) = channel::<()>();
        self.0.replace(Some(fil));
        std::thread::spawn(move || {
            let demande = || -> zbus::Result<zbus::blocking::Connection> {
                let c = zbus::blocking::Connection::session()?;
                let s = "org.freedesktop.ScreenSaver";
                c.call_method(Some(s), "/org/freedesktop/ScreenSaver", Some(s), "Inhibit", &("SMOKY VISIONNEUSE", raison))?;
                Ok(c)
            };
            match demande() {
                Ok(_connexion) => _ = fin.recv(),
                Err(e) => eprintln!("smoky-visionneuse : écran non gardé allumé ({e})"),
            }
        });
    }
}

#[test]
fn ecran_externe() {
    let e = |nom: &str, x| Ecran { nom: nom.into(), x, y: 0, l: 1920, h: 1200 };
    let deux = [e("eDP-1", 0), e("HDMI-A-1", 1536)];
    assert_eq!(externe(&deux).map(|e| e.1.nom.as_str()), Some("HDMI-A-1"));
    assert_eq!(externe(&[e("eDP-1", 0), e("HDMI-A-1", 0)]), None); // copie
    assert_eq!(externe(&[e("HDMI-A-1", 0)]), None); // PC éteint
    assert_eq!(externe(&[]), None);
}
