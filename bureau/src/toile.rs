//! Slint sans gestionnaire de fenêtres : chaque fenêtre Slint devient une surface posée par `wayland.rs`.

use slint::platform::software_renderer::{MinimalSoftwareWindow, PremultipliedRgbaColor, RepaintBufferType, TargetPixel};
use slint::platform::{Platform, WindowAdapter};
use std::cell::RefCell;
use std::rc::Rc;
use std::time::{Duration, Instant};

pub type Toile = Rc<MinimalSoftwareWindow>;

thread_local!(static DERNIERE: RefCell<Option<Toile>> = const { RefCell::new(None) });

struct Plateforme(Instant);

impl Platform for Plateforme {
    fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, slint::PlatformError> {
        let t = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
        DERNIERE.with(|d| *d.borrow_mut() = Some(t.clone()));
        Ok(t)
    }
    fn clipboard_text(&self, c: slint::platform::Clipboard) -> Option<String> {
        matches!(c, slint::platform::Clipboard::DefaultClipboard).then(crate::copies::dernier)?
    }
    fn duration_since_start(&self) -> Duration {
        self.0.elapsed()
    }
}

/// À appeler avant de créer la première fenêtre.
pub fn preparer() {
    let _ = slint::platform::set_platform(Box::new(Plateforme(Instant::now())));
}

/// La toile de la fenêtre créée par `f`.
pub fn avec_toile<T>(f: impl FnOnce() -> Result<T, slint::PlatformError>) -> Result<(T, Toile), slint::PlatformError> {
    let v = f()?;
    let t = DERNIERE.with(|d| d.borrow_mut().take()).ok_or(slint::PlatformError::NoPlatform)?;
    Ok((v, t))
}

/// Un point de `wl_shm` ARGB8888 : bleu, vert, rouge, opacité en mémoire, couleurs déjà multipliées par l'opacité.
#[derive(Clone, Copy)]
#[repr(transparent)]
pub struct Point([u8; 4]);

impl Point {
    /// Vue d'un tampon partagé ; sa taille est toujours un multiple de 4.
    pub fn vue(t: &mut [u8]) -> &mut [Point] {
        // SAFETY : Point est fait de quatre octets, sans alignement ni valeur interdite ; la longueur est arrondie en dessous.
        unsafe { std::slice::from_raw_parts_mut(t.as_mut_ptr().cast(), t.len() / 4) }
    }
}

impl TargetPixel for Point {
    fn blend(&mut self, c: PremultipliedRgbaColor) {
        let a = (u8::MAX - c.alpha) as u16;
        for (v, n) in self.0.iter_mut().zip([c.blue, c.green, c.red, c.alpha]) {
            *v = ((*v as u16 * a) / 255) as u8 + n;
        }
    }
    fn from_rgb(r: u8, g: u8, b: u8) -> Self {
        Point([b, g, r, 255])
    }
    fn background() -> Self {
        Point([0; 4])
    }
}
