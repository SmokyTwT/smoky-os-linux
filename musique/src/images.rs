//! Pochettes : réduites à l'arrivée, gardées en mémoire seulement, nombre borné.

use base64::Engine;
use slint::{Image, Rgb8Pixel, SharedPixelBuffer};
use std::collections::{HashMap, HashSet};
use zune_jpeg::JpegDecoder;
use zune_jpeg::zune_core::bytestream::ZCursor;
use zune_jpeg::zune_core::colorspace::ColorSpace;
use zune_jpeg::zune_core::options::DecoderOptions;

/// Côté en pixels : la plus grande vignette fait 56 points, 70 pixels à 125 %.
const COTE: u32 = 80;
/// 19 ko chacune : au plus 2,4 Mo
const MAX: usize = 128;

#[derive(Default)]
pub struct Images {
    gardees: HashMap<String, (Image, u64)>,
    attendues: HashSet<String>,
    /// À demander au moteur
    pub a_demander: Vec<String>,
    horloge: u64,
}

impl Images {
    /// L'image, ou une image vide en attendant qu'elle arrive.
    pub fn voir(&mut self, id: &str) -> Image {
        if id.is_empty() {
            return Image::default();
        }
        self.horloge += 1;
        if let Some((i, vue)) = self.gardees.get_mut(id) {
            *vue = self.horloge;
            return i.clone();
        }
        if self.attendues.insert(id.to_string()) {
            self.a_demander.push(id.to_string());
        }
        Image::default()
    }

    /// `jpeg` vide : introuvable, on ne la redemandera pas.
    pub fn recevoir(&mut self, id: String, jpeg: &str) {
        self.attendues.remove(&id);
        let octets = base64::engine::general_purpose::STANDARD.decode(jpeg).unwrap_or_default();
        let image = if id.starts_with("faux") { Some(factice(&id)) } else { reduire(&octets) };
        if self.gardees.len() >= MAX
            && let Some(vieille) = self.gardees.iter().min_by_key(|(_, (_, vue))| *vue).map(|(id, _)| id.clone())
        {
            self.gardees.remove(&vieille);
        }
        self.horloge += 1;
        self.gardees.insert(id, (image.map(Image::from_rgb8).unwrap_or_default(), self.horloge));
    }

    /// Nouvelle session : ce qui était attendu ne viendra plus, et ce qui a manqué hors ligne mérite un nouvel essai.
    pub fn oublier_attentes(&mut self) {
        self.attendues.clear();
        self.gardees.retain(|_, (i, _)| i.size().width > 0);
    }
}

fn reduire(jpeg: &[u8]) -> Option<SharedPixelBuffer<Rgb8Pixel>> {
    let options = DecoderOptions::default().set_max_width(2000).set_max_height(2000).jpeg_set_out_colorspace(ColorSpace::RGB);
    let mut d = JpegDecoder::new_with_options(ZCursor::new(jpeg), options);
    let pixels = d.decode().ok()?;
    let (l, h) = d.dimensions()?;
    if l == 0 || h == 0 || pixels.len() < l * h * 3 {
        return None;
    }
    let cote = COTE.min(l as u32).min(h as u32);
    // moyenne de chaque carré de la source : net, sans crénelage
    let bornes = |i: usize, n: usize| (i * n / cote as usize, ((i + 1) * n / cote as usize).max(i * n / cote as usize + 1));
    let mut image = SharedPixelBuffer::<Rgb8Pixel>::new(cote, cote);
    for (i, p) in image.make_mut_slice().iter_mut().enumerate() {
        let (x0, x1) = bornes(i % cote as usize, l);
        let (y0, y1) = bornes(i / cote as usize, h);
        let mut s = [0u32; 3];
        for y in y0..y1 {
            for x in x0..x1 {
                for (c, s) in s.iter_mut().enumerate() {
                    *s += pixels[(y * l + x) * 3 + c] as u32;
                }
            }
        }
        let n = ((x1 - x0) * (y1 - y0)) as u32;
        *p = Rgb8Pixel::new((s[0] / n) as u8, (s[1] / n) as u8, (s[2] / n) as u8);
    }
    Some(image)
}

/// Pochette abstraite de la démonstration.
fn factice(id: &str) -> SharedPixelBuffer<Rgb8Pixel> {
    let n = id.bytes().fold(7u32, |a, b| a.wrapping_mul(31).wrapping_add(b as u32));
    let teintes = [[159, 184, 255], [255, 106, 69], [111, 211, 160], [209, 213, 219], [164, 168, 178]];
    let t = teintes[n as usize % teintes.len()];
    let mut image = SharedPixelBuffer::<Rgb8Pixel>::new(COTE, COTE);
    for (i, p) in image.make_mut_slice().iter_mut().enumerate() {
        let (x, y) = (i as f32 % COTE as f32 / COTE as f32, i as f32 / (COTE * COTE) as f32);
        let onde = (((x * 6.0 + (n % 6) as f32).sin() * 0.18 + y) * 9.0).sin() * 0.5 + 0.5;
        let v = |c: i32| (18.0 + c as f32 * 0.72 * onde * (1.0 - y * 0.6)) as u8;
        *p = Rgb8Pixel::new(v(t[0]), v(t[1]), v(t[2]));
    }
    image
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nombre_borne_et_une_seule_demande() {
        let mut i = Images::default();
        assert_eq!(i.voir("a").size().width, 0);
        i.voir("a");
        assert_eq!(i.a_demander, ["a"]);
        for n in 0..MAX + 20 {
            i.recevoir(format!("faux{n}"), "");
        }
        assert_eq!(i.gardees.len(), MAX);
        assert_eq!(i.voir(&format!("faux{}", MAX + 19)).size().width, COTE);
        i.recevoir("cassee".into(), "bm9uLCBwYXMgdW4ganBlZw==");
        assert_eq!(i.voir("cassee").size().width, 0);
        assert_eq!(i.a_demander, ["a"], "une image illisible n'est pas redemandée");
        i.oublier_attentes();
        i.voir("cassee");
        assert_eq!(i.a_demander, ["a", "cassee"], "sauf après une reconnexion");
    }

    #[test]
    fn jpeg_reduit() {
        // 16 × 16 pixels, gris uni
        let jpeg = include_bytes!("../tests/gris.jpg");
        let r = reduire(jpeg).unwrap();
        assert_eq!((r.width(), r.height()), (16, 16));
        assert!(r.as_slice().iter().all(|p| (p.r as i32 - 128).abs() < 4));
        assert!(reduire(&jpeg[..40]).is_none());
    }
}
