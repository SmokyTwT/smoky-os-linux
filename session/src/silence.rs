//! « Ne pas déranger » demandé à Plasma (org.freedesktop.Notifications.Inhibit) sur une connexion D-Bus gardée ouverte : Plasma
//! l'annule tout seul quand elle se ferme, même si le service meurt. C'est à part du « Ne pas déranger » choisi par Smoky, qui
//! n'est donc ni modifié ni rendu.
//!
//! La connexion passe par libsystemd, déjà sur le système et chargée au premier silence seulement : c'est exactement le chemin
//! qu'utilisait la version Python, vu sur le Z13 en v1.18, et il ne demande aucun fil ni réveil de plus.

use crate::ecrit::nombre;
use crate::temps::monotone;
use std::ffi::{CStr, CString, c_char, c_int, c_void};
use std::ptr::null_mut;

pub trait Silence {
    fn prendre(&mut self, raison: &str) -> bool;
    fn rendre(&mut self);
    fn pris(&self) -> bool;
    /// Plasma relancé : le nouveau ne connaît pas notre demande.
    fn perdu(&mut self) -> bool;
    /// Le Plasma qui affiche les notifications est encore celui à qui on l'a demandé.
    fn meme_plasma(&mut self) -> bool;
}

type Bus = *mut c_void;

struct Lib {
    ouvrir: unsafe extern "C" fn(*mut Bus) -> c_int,
    delai: unsafe extern "C" fn(Bus, u64) -> c_int,
    appeler: unsafe extern "C" fn(Bus, *const c_char, *const c_char, *const c_char, *const c_char, *mut c_void, *mut Bus, *const c_char, ...) -> c_int,
    lire: unsafe extern "C" fn(Bus, *const c_char, ...) -> c_int,
    liberer: unsafe extern "C" fn(Bus) -> Bus,
    fermer: unsafe extern "C" fn(Bus) -> Bus,
}

fn charger() -> Option<Lib> {
    // SAFETY : les types sont ceux de <systemd/sd-bus.h>, une interface stable ; un symbole absent rend None. La bibliothèque
    // reste chargée jusqu'à la fin du programme.
    unsafe {
        let l = libc::dlopen(c"libsystemd.so.0".as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL);
        if l.is_null() {
            return None;
        }
        let s = |nom: &CStr| Some(libc::dlsym(l, nom.as_ptr())).filter(|p| !p.is_null());
        Some(Lib {
            ouvrir: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(*mut Bus) -> c_int>(s(c"sd_bus_open_user")?),
            delai: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(Bus, u64) -> c_int>(s(c"sd_bus_set_method_call_timeout")?),
            appeler: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(Bus, *const c_char, *const c_char, *const c_char, *const c_char,
                *mut c_void, *mut Bus, *const c_char, ...) -> c_int>(s(c"sd_bus_call_method")?),
            lire: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(Bus, *const c_char, ...) -> c_int>(s(c"sd_bus_message_read")?),
            liberer: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(Bus) -> Bus>(s(c"sd_bus_message_unref")?),
            fermer: std::mem::transmute::<*mut c_void, unsafe extern "C" fn(Bus) -> Bus>(s(c"sd_bus_flush_close_unref")?),
        })
    }
}

#[derive(Default)]
pub struct Plasma {
    lib: Option<Lib>,
    bus: Option<Bus>,
    /// adresse D-Bus de celui qui affichait les notifications au moment de la demande
    plasma: Option<String>,
    verifie: f64,
}

const NOTIFICATIONS: &CStr = c"org.freedesktop.Notifications";

impl Plasma {
    fn proprietaire(&self) -> Option<String> {
        let (lib, bus) = (self.lib.as_ref()?, self.bus?);
        let mut reponse: Bus = null_mut();
        let mut nom: *const c_char = std::ptr::null();
        // SAFETY : bus est ouvert ; les arguments suivent la signature « s » ; la réponse est libérée après la copie du nom.
        unsafe {
            if (lib.appeler)(bus, c"org.freedesktop.DBus".as_ptr(), c"/org/freedesktop/DBus".as_ptr(), c"org.freedesktop.DBus".as_ptr(),
                c"GetNameOwner".as_ptr(), null_mut(), &mut reponse, c"s".as_ptr(), NOTIFICATIONS.as_ptr()) < 0 {
                return None;
            }
            let lu = (lib.lire)(reponse, c"s".as_ptr(), &mut nom as *mut *const c_char) > 0 && !nom.is_null();
            let adresse = lu.then(|| CStr::from_ptr(nom).to_string_lossy().into_owned());
            (lib.liberer)(reponse);
            adresse
        }
    }
}

impl Silence for Plasma {
    fn prendre(&mut self, raison: &str) -> bool {
        self.rendre();
        if self.lib.is_none() {
            self.lib = charger();
        }
        let (Some(lib), Ok(raison)) = (&self.lib, CString::new(raison)) else { return false };
        let mut bus: Bus = null_mut();
        // SAFETY : bus reçoit une nouvelle connexion ; les arguments suivent la signature « ssa{sv} » (dictionnaire vide : 0).
        let r = unsafe {
            if (lib.ouvrir)(&mut bus) < 0 {
                return false;
            }
            (lib.delai)(bus, 3_000_000);
            (lib.appeler)(bus, NOTIFICATIONS.as_ptr(), c"/org/freedesktop/Notifications".as_ptr(), NOTIFICATIONS.as_ptr(), c"Inhibit".as_ptr(),
                null_mut(), null_mut(), c"ssa{sv}".as_ptr(), c"smoky-helper".as_ptr(), raison.as_ptr(), 0 as c_int)
        };
        self.bus = Some(bus);
        if r < 0 {
            self.rendre();
            return false;
        }
        (self.plasma, self.verifie) = (self.proprietaire(), monotone());
        true
    }

    fn rendre(&mut self) {
        if let (Some(lib), Some(bus)) = (&self.lib, self.bus.take()) {
            // SAFETY : la connexion est à nous et ne sert plus après.
            unsafe { (lib.fermer)(bus) };
        }
    }

    fn pris(&self) -> bool {
        self.bus.is_some()
    }

    /// Un appel local, au plus toutes les 25 s, quand le service est déjà réveillé.
    fn perdu(&mut self) -> bool {
        let t = monotone();
        if self.bus.is_none() || t - self.verifie < nombre("SMOKY_AUTO_VERIFIER", 25.0) {
            return false;
        }
        self.verifie = t;
        !self.meme_plasma()
    }

    fn meme_plasma(&mut self) -> bool {
        self.proprietaire() == self.plasma
    }
}
