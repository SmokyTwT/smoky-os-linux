//! Fond d'écran : une image décodée une fois, mise à l'échelle par le compositeur, puis rendue à la mémoire dès qu'il l'a copiée.

use crate::Bureau;
use smithay_client_toolkit as sctk;
use sctk::globals::GlobalData;
use sctk::reexports::client::QueueHandle;
use sctk::reexports::client::protocol::{wl_output::WlOutput, wl_shm, wl_surface::WlSurface};
use sctk::shell::WaylandSurface;
use sctk::shell::wlr_layer::{Anchor, KeyboardInteractivity, Layer, LayerSurface};
use sctk::shm::slot::{Buffer, SlotPool};
use std::path::PathBuf;
use wayland_protocols::wp::viewporter::client::wp_viewport::WpViewport;
use zune_jpeg::zune_core::{bytestream::ZCursor, colorspace::ColorSpace, options::DecoderOptions};

pub struct Fond {
    pub sortie: WlOutput,
    couche: LayerSurface,
    vue: WpViewport,
    /// en points ; 0 : pas encore donnée
    taille: (u32, u32),
    peint: Option<(bool, (u32, u32))>,
    tampon: Option<(SlotPool, Buffer)>,
}

impl Drop for Fond {
    fn drop(&mut self) {
        self.vue.destroy();
    }
}

fn image(beast: bool, large: bool) -> Option<(usize, usize, Vec<u8>)> {
    let base = std::env::var_os("SMOKY_WALLPAPERS").map_or_else(|| PathBuf::from("/usr/share/wallpapers"), PathBuf::from);
    let f = base.join(if beast { "SmokyLiquideBeast" } else { "SmokyLiquide" }).join("contents/images").join(if large { "2560x1600.jpg" } else { "1920x1200.jpg" });
    let octets = std::fs::read(f).ok()?;
    let mut d = zune_jpeg::JpegDecoder::new_with_options(ZCursor::new(octets), DecoderOptions::default().jpeg_set_out_colorspace(ColorSpace::BGRA));
    let points = d.decode().ok()?;
    let (l, h) = d.dimensions()?;
    (points.len() == l * h * 4 && l > 0 && h > 0).then_some((l, h, points))
}

/// Partie de l'image à montrer pour remplir l'écran sans déformer : (x, y, largeur, hauteur).
fn cadre(image: (f64, f64), ecran: (f64, f64)) -> [usize; 4] {
    let r = (image.0 / ecran.0).min(image.1 / ecran.1);
    let (l, h) = (ecran.0 * r, ecran.1 * r);
    [(image.0 - l) / 2.0, (image.1 - h) / 2.0, l, h].map(|v| v as usize)
}

impl Fond {
    /// None sans viewporter : le fond reste noir.
    pub fn new(e: &crate::wayland::Etats, qh: &QueueHandle<Bureau>, sortie: &WlOutput) -> Option<Fond> {
        let vues = e.vues.as_ref()?;
        let s = e.compositeur.create_surface(qh);
        let vue = vues.get_viewport(&s, qh, GlobalData);
        let couche = e.couches.create_layer_surface(qh, s, Layer::Background, Some("smoky-fond"), Some(sortie));
        couche.set_anchor(Anchor::all());
        couche.set_exclusive_zone(-1);
        couche.set_keyboard_interactivity(KeyboardInteractivity::None);
        couche.commit();
        Some(Fond { sortie: sortie.clone(), couche, vue, taille: (0, 0), peint: None, tampon: None })
    }

    pub fn est(&self, s: &WlSurface) -> bool {
        self.couche.wl_surface() == s
    }

    pub fn configurer(&mut self, t: (u32, u32)) {
        self.taille = t;
        if self.peint.is_some_and(|p| p.1 == t) {
            self.couche.commit(); // rien à redessiner : la réponse seule
        }
    }

    pub fn peindre(&mut self, shm: &sctk::shm::Shm, beast: bool) {
        if self.taille.0 == 0 || self.taille.1 == 0 || self.peint == Some((beast, self.taille)) {
            return;
        }
        self.peint = Some((beast, self.taille));
        // écran tourné : image redonnée entière, tous les compositeurs redessinent alors tout le fond
        let Some((l, h, points)) = image(beast, self.taille.0.max(self.taille.1) > 1920) else { return };
        // recadrée ici : wlroots place mal une partie d'image sur un écran tourné
        let [x, y, lc, hc] = cadre((l as f64, h as f64), (self.taille.0 as f64, self.taille.1 as f64));
        let octets = lc * hc * 4;
        if octets == 0 {
            return;
        }
        let Ok(mut reserve) = SlotPool::new(octets, shm) else { return };
        let Ok((tampon, toile)) = reserve.create_buffer(lc as i32, hc as i32, lc as i32 * 4, wl_shm::Format::Xrgb8888) else { return };
        for (vers, de) in toile[..octets].chunks_exact_mut(lc * 4).zip(points.chunks_exact(l * 4).skip(y)) {
            vers.copy_from_slice(&de[x * 4..(x + lc) * 4]);
        }
        self.vue.set_destination(self.taille.0 as i32, self.taille.1 as i32);
        let s = self.couche.wl_surface();
        if tampon.attach_to(s).is_ok() {
            s.damage_buffer(0, 0, lc as i32, hc as i32);
            self.couche.commit();
            self.tampon = Some((reserve, tampon));
        }
    }

    /// Le compositeur a fini de copier l'image : 9 à 16 Mo rendus.
    pub fn alleger(&mut self) {
        if self.tampon.as_mut().is_some_and(|(r, t)| t.canvas(r).is_some()) {
            self.tampon = None;
        }
    }
}

#[test]
fn remplit_sans_deformer() {
    assert_eq!(cadre((1920.0, 1200.0), (1536.0, 960.0)), [0, 0, 1920, 1200]);
    assert_eq!(cadre((1920.0, 1200.0), (960.0, 1536.0)), [585, 0, 750, 1200]);
    assert_eq!(cadre((2560.0, 1600.0), (2560.0, 1440.0)), [0, 80, 2560, 1440]);
}
