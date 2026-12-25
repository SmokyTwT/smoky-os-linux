//! Historique du presse-papiers : textes seulement, en mémoire seulement, jamais dans un fichier ni un journal. Protocole standard
//! `ext-data-control` ; sans lui, pas d'historique.
//!
//! Un texte que son appli marque comme mot de passe (`x-kde-passwordManagerHint`) n'est même pas lu. Quand l'appli qui a donné le dernier
//! texte se ferme, il est proposé à sa place : coller marche encore, comme dans Plasma.

use crate::Bureau;
use smithay_client_toolkit::reexports::calloop::generic::Generic;
use smithay_client_toolkit::reexports::calloop::{Interest, LoopHandle, Mode, PostAction, RegistrationToken};
use smithay_client_toolkit::reexports::client::globals::GlobalList;
use smithay_client_toolkit::reexports::client::protocol::wl_seat::WlSeat;
use smithay_client_toolkit::reexports::client::{Connection, Dispatch, Proxy, QueueHandle, event_created_child};
use std::cell::RefCell;
use std::collections::VecDeque;
use std::os::fd::{AsFd, OwnedFd};
use std::rc::Rc;
use std::sync::Mutex;
use wayland_protocols::ext::data_control::v1::client::ext_data_control_device_v1::{self, ExtDataControlDeviceV1};
use wayland_protocols::ext::data_control::v1::client::ext_data_control_manager_v1::{self, ExtDataControlManagerV1};
use wayland_protocols::ext::data_control::v1::client::ext_data_control_offer_v1::{self, ExtDataControlOfferV1};
use wayland_protocols::ext::data_control::v1::client::ext_data_control_source_v1::{self, ExtDataControlSourceV1};

const GARDES: usize = 20;
const TEXTE_MAX: usize = 256 << 10;
const TOTAL_MAX: usize = 1 << 20;
/// Du plus précis au plus vague.
const TYPES: [&str; 4] = ["text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "TEXT"];
const MOT_DE_PASSE: &str = "x-kde-passwordManagerHint";
/// Ce que la barre propose elle-même : à ne pas relire.
const NOTRE: &str = "application/x-smoky-presse-papiers";

thread_local!(static DERNIER: RefCell<Option<Rc<str>>> = const { RefCell::new(None) });

/// Pour « coller » dans les champs de la barre.
pub fn dernier() -> Option<String> {
    DERNIER.with(|d| d.borrow().as_ref().map(|t| t.to_string()))
}

#[derive(Default)]
pub struct Historique(VecDeque<(i32, Rc<str>)>);

impl Historique {
    /// Vrai : gardé, en tête.
    pub fn ajouter(&mut self, t: &str) -> bool {
        if t.trim().is_empty() || t.len() > TEXTE_MAX {
            return false;
        }
        let t = self.0.iter().position(|x| *x.1 == *t).and_then(|i| self.0.remove(i)).unwrap_or_else(|| (crate::bus::numero() as i32, t.into()));
        self.0.push_front(t);
        self.0.truncate(GARDES);
        while self.0.iter().map(|x| x.1.len()).sum::<usize>() > TOTAL_MAX {
            self.0.pop_back();
        }
        self.noter();
        true
    }
    fn noter(&self) {
        DERNIER.with(|d| *d.borrow_mut() = self.0.front().map(|x| x.1.clone()));
    }
    pub fn oublier(&mut self, cle: i32) {
        self.0.retain(|x| x.0 != cle);
        self.noter();
    }
    pub fn vider(&mut self) {
        self.0.clear();
        self.noter();
    }
    pub fn nombre(&self) -> usize {
        self.0.len()
    }
    /// (clé, début du texte sur une ligne)
    pub fn apercus(&self) -> Vec<(i32, String)> {
        self.0.iter().map(|(c, t)| (*c, crate::avis::propre(&t.trim_start().chars().take(400).collect::<String>().split_whitespace().collect::<Vec<_>>().join(" "), 140))).collect()
    }
}

/// Que faire de ce qui vient d'être copié : le type à lire, ou rien.
fn a_lire(types: &[String]) -> Option<&'static str> {
    let a = |t: &str| types.iter().any(|x| x.eq_ignore_ascii_case(t));
    if a(MOT_DE_PASSE) || a(NOTRE) {
        return None;
    }
    TYPES.into_iter().find(|t| a(t))
}

#[derive(Default)]
pub struct Copies {
    gestion: Option<ExtDataControlManagerV1>,
    appareil: Option<ExtDataControlDeviceV1>,
    pub historique: Historique,
    lecture: Option<RegistrationToken>,
    /// le texte proposé en ce moment est le premier de l'historique
    en_tete: bool,
    pub change: bool,
}

impl Copies {
    pub fn new(g: &GlobalList, qh: &QueueHandle<Bureau>) -> Copies {
        Copies { gestion: g.bind(qh, 1..=1, ()).ok(), ..Default::default() }
    }
    pub fn possibles(&self) -> bool {
        self.gestion.is_some()
    }
    pub fn siege(&mut self, s: &WlSeat, qh: &QueueHandle<Bureau>) {
        if self.appareil.is_none() {
            self.appareil = self.gestion.as_ref().map(|g| g.get_data_device(s, qh, ()));
        }
    }
    /// Propose de nouveau un texte de l'historique, qui repasse en tête.
    pub fn reprendre(&mut self, cle: i32, qh: &QueueHandle<Bureau>) {
        let (Some(t), Some(g), Some(a)) = (self.historique.0.iter().find(|x| x.0 == cle).map(|x| x.1.clone()), &self.gestion, &self.appareil) else { return };
        let source = g.create_data_source(qh, Mutex::new(t.to_string()));
        TYPES.iter().chain([&NOTRE]).for_each(|t| source.offer(t.to_string()));
        a.set_selection(Some(&source));
        self.historique.ajouter(&t);
        (self.en_tete, self.change) = (true, true);
    }
    /// Efface aussi ce qui peut être collé, si cela venait de l'historique.
    pub fn oublier(&mut self, cle: Option<i32>) {
        if self.en_tete && cle.is_none_or(|c| self.historique.0.front().is_some_and(|x| x.0 == c)) {
            self.en_tete = false;
            self.appareil.iter().for_each(|a| a.set_selection(None));
        }
        match cle {
            Some(c) => self.historique.oublier(c),
            None => self.historique.vider(),
        }
        self.change = true;
    }
    fn arreter(&mut self, h: &LoopHandle<'static, Bureau>) {
        self.lecture.take().inspect(|l| h.remove(*l));
    }
}

/// Lit sans jamais attendre : une appli qui n'écrit pas ne réveille rien, et la copie suivante la remplace.
fn recevoir(b: &mut Bureau, tube: OwnedFd) {
    let mut lu: Vec<u8> = Vec::new();
    let source = Generic::new(tube, Interest::READ, Mode::Level);
    let l = b.poignee.insert_source(source, move |_, f, b: &mut Bureau| {
        let mut t = [0u8; 16 << 10];
        loop {
            match rustix::io::read(&**f, &mut t) {
                Ok(0) => {
                    if let Ok(t) = std::str::from_utf8(&lu) {
                        b.copies.en_tete = b.copies.historique.ajouter(t.trim_end_matches('\0'));
                        b.copies.change = true;
                    }
                    break;
                }
                Ok(n) if lu.len() + n <= TEXTE_MAX => lu.extend_from_slice(&t[..n]),
                Ok(_) => break, // trop long pour l'historique ; coller marche toujours depuis l'appli
                Err(rustix::io::Errno::AGAIN) => return Ok(PostAction::Continue),
                Err(rustix::io::Errno::INTR) => {}
                Err(_) => break,
            }
        }
        b.copies.lecture = None;
        Ok(PostAction::Remove)
    });
    b.copies.lecture = l.ok();
}

/// Donne le texte à l'appli qui colle, dans un fil à part : elle peut lire lentement, ou jamais (abandon après dix secondes sans lire).
fn donner(texte: String, tube: OwnedFd) {
    let _ = rustix::fs::fcntl_setfl(&tube, rustix::fs::OFlags::NONBLOCK);
    std::thread::spawn(move || {
        let mut reste = texte.as_bytes();
        while !reste.is_empty() {
            match rustix::io::write(&tube, reste) {
                Ok(n) => reste = &reste[n..],
                Err(rustix::io::Errno::AGAIN) => {
                    let mut p = [rustix::event::PollFd::new(&tube, rustix::event::PollFlags::OUT)];
                    let dix = rustix::event::Timespec { tv_sec: 10, tv_nsec: 0 };
                    if !matches!(rustix::event::poll(&mut p, Some(&dix)), Ok(1..)) {
                        return;
                    }
                }
                Err(rustix::io::Errno::INTR) => {}
                Err(_) => return,
            }
        }
    });
}

impl Dispatch<ExtDataControlDeviceV1, ()> for Bureau {
    fn event(b: &mut Self, a: &ExtDataControlDeviceV1, e: ext_data_control_device_v1::Event, _: &(), conn: &Connection, qh: &QueueHandle<Self>) {
        use ext_data_control_device_v1::Event as E;
        match e {
            E::Selection { id: Some(offre) } => {
                let h = b.poignee.clone();
                b.copies.arreter(&h);
                let types = offre.data::<Mutex<Vec<String>>>().map(|t| std::mem::take(&mut *t.lock().unwrap_or_else(|e| e.into_inner()))).unwrap_or_default();
                if !types.iter().any(|t| t == NOTRE) {
                    b.copies.en_tete = false;
                    if let (Some(t), Ok((lire, ecrire))) = (a_lire(&types), rustix::pipe::pipe_with(rustix::pipe::PipeFlags::CLOEXEC | rustix::pipe::PipeFlags::NONBLOCK)) {
                        // le bout d'écriture va à l'appli : il doit attendre, lui
                        let _ = rustix::fs::fcntl_setfl(&ecrire, rustix::fs::OFlags::empty());
                        offre.receive(t.into(), ecrire.as_fd());
                        let _ = conn.flush();
                        drop(ecrire);
                        recevoir(b, lire);
                    }
                }
                offre.destroy();
            }
            // l'appli qui avait donné le texte est partie
            E::Selection { id: None } if b.copies.en_tete => {
                b.copies.en_tete = false;
                if let Some(c) = b.copies.historique.0.front().map(|x| x.0) {
                    b.copies.reprendre(c, qh);
                }
            }
            E::PrimarySelection { id: Some(offre) } => offre.destroy(),
            E::Finished => {
                a.destroy();
                b.copies.appareil = None;
            }
            _ => {}
        }
    }
    event_created_child!(Bureau, ExtDataControlDeviceV1, [
        ext_data_control_device_v1::EVT_DATA_OFFER_OPCODE => (ExtDataControlOfferV1, Mutex::new(Vec::new())),
    ]);
}

impl Dispatch<ExtDataControlOfferV1, Mutex<Vec<String>>> for Bureau {
    fn event(_: &mut Self, _: &ExtDataControlOfferV1, e: ext_data_control_offer_v1::Event, types: &Mutex<Vec<String>>, _: &Connection, _: &QueueHandle<Self>) {
        if let (ext_data_control_offer_v1::Event::Offer { mime_type }, Ok(mut t)) = (e, types.lock()) {
            // le mot de passe signalé compte toujours, même après cent autres types
            if t.len() < 100 || mime_type.eq_ignore_ascii_case(MOT_DE_PASSE) {
                t.push(mime_type);
            }
        }
    }
}

impl Dispatch<ExtDataControlSourceV1, Mutex<String>> for Bureau {
    fn event(_: &mut Self, s: &ExtDataControlSourceV1, e: ext_data_control_source_v1::Event, texte: &Mutex<String>, _: &Connection, _: &QueueHandle<Self>) {
        match e {
            ext_data_control_source_v1::Event::Send { fd, .. } => {
                if let Ok(t) = texte.lock() {
                    donner(t.clone(), fd);
                }
            }
            ext_data_control_source_v1::Event::Cancelled => s.destroy(),
            _ => {}
        }
    }
}

impl Dispatch<ExtDataControlManagerV1, ()> for Bureau {
    fn event(_: &mut Self, _: &ExtDataControlManagerV1, _: ext_data_control_manager_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn historique_borne() {
        let mut h = Historique::default();
        assert!(!h.ajouter("  \n") && !h.ajouter(&"x".repeat(TEXTE_MAX + 1)));
        (0..30).for_each(|i| assert!(h.ajouter(&format!("texte {i}"))));
        assert_eq!((h.nombre(), h.apercus()[0].1.as_str(), dernier().as_deref()), (GARDES, "texte 29", Some("texte 29")));
        h.ajouter("texte 15");
        assert_eq!((h.nombre(), h.apercus()[0].1.as_str(), h.apercus()[1].1.as_str()), (GARDES, "texte 15", "texte 29"), "déjà là : repasse en tête");
        h.oublier(h.apercus()[0].0);
        assert_eq!((h.nombre(), dernier().as_deref()), (GARDES - 1, Some("texte 29")));
        (0..9).for_each(|i| assert!(h.ajouter(&i.to_string().repeat(TEXTE_MAX))));
        assert!(h.0.iter().map(|t| t.1.len()).sum::<usize>() <= TOTAL_MAX);
        assert!(h.apercus().iter().all(|a| a.1.chars().count() <= 140));
        h.vider();
        assert_eq!((h.nombre(), dernier()), (0, None));
        h.ajouter(" fn a() {\n\tb\u{1b}[0m }");
        assert_eq!(h.apercus()[0].1, "fn a() { b [0m }");
    }

    #[test]
    fn mots_de_passe_ignores() {
        let t = |v: &[&str]| a_lire(&v.iter().map(|x| x.to_string()).collect::<Vec<_>>());
        assert_eq!(t(&["text/html", "text/plain", "text/plain;charset=utf-8"]), Some("text/plain;charset=utf-8"));
        assert_eq!(t(&["text/plain", "x-kde-passwordManagerHint"]), None);
        assert_eq!(t(&["text/plain", "X-KDE-PasswordManagerHint"]), None);
        assert_eq!(t(&["text/plain", NOTRE]), None);
        assert_eq!(t(&["image/png"]), None);
    }
}
