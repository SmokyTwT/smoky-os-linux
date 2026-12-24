//! Jaquettes et bandeaux : décodés dans un fil à part, réduits à la taille exacte de l'écran, nombre borné en mémoire.
//! Les coins arrondis et le fondu sont peints dans l'image : au défilement, il ne reste qu'une copie.

use slint::{Image, Rgb8Pixel, SharedPixelBuffer};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Condvar, Mutex};
use zune_jpeg::JpegDecoder;
use zune_jpeg::zune_core::bytestream::ZCursor;
use zune_jpeg::zune_core::colorspace::ColorSpace;
use zune_jpeg::zune_core::options::DecoderOptions;

const FICHIER_MAX: u64 = 24 * 1024 * 1024;
const COTE_MAX: usize = 4096;
/// Jaquettes gardées : 146 ko chacune à 125 %, 14 Mo au plus
const JAQUETTES_MAX: usize = 96;
const BANDEAUX_MAX: usize = 2;
/// Fond de la fenêtre et argent du thème (test `couleurs_du_theme`)
const FOND: [u8; 3] = [0x07, 0x07, 0x09];
const ARGENT: [u8; 3] = [0xD1, 0xD5, 0xDB];

pub type Pixels = SharedPixelBuffer<Rgb8Pixel>;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Forme {
    Jaquette,
    Bandeau,
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct Demande {
    pub cle: String,
    pub forme: Forme,
    pub l: u32,
    pub h: u32,
    /// Rayon des coins, en pixels
    pub rayon: u32,
}

/// Image pleine, 3 octets par pixel.
struct Brute {
    l: usize,
    h: usize,
    p: Vec<u8>,
}

fn jpeg(octets: &[u8]) -> Option<Brute> {
    let o = DecoderOptions::default().set_max_width(COTE_MAX).set_max_height(COTE_MAX).jpeg_set_out_colorspace(ColorSpace::RGB);
    let mut d = JpegDecoder::new_with_options(ZCursor::new(octets), o);
    let p = d.decode().ok()?;
    let (l, h) = d.dimensions()?;
    Some(Brute { l, h, p })
}

fn png(octets: &[u8]) -> Option<Brute> {
    let mut d = png::Decoder::new_with_limits(std::io::Cursor::new(octets), png::Limits { bytes: 80 * 1024 * 1024 });
    d.set_transformations(png::Transformations::normalize_to_color8());
    let mut r = d.read_info().ok()?;
    let (l, h) = (r.info().width as usize, r.info().height as usize);
    if l > COTE_MAX || h > COTE_MAX {
        return None;
    }
    let mut b = vec![0; r.output_buffer_size()?];
    let i = r.next_frame(&mut b).ok()?;
    let n = i.color_type.samples();
    let mut p = Vec::with_capacity(l * h * 3);
    for ligne in b.chunks_exact(i.line_size).take(h) {
        for x in ligne.chunks_exact(n).take(l) {
            let (c, a) = match n {
                1 => ([x[0]; 3], 255),
                2 => ([x[0]; 3], x[1]),
                3 => ([x[0], x[1], x[2]], 255),
                _ => ([x[0], x[1], x[2]], x[3]),
            };
            p.extend(meler3(FOND, c, a as u32));
        }
    }
    Some(Brute { l, h, p })
}

fn meler3(a: [u8; 3], b: [u8; 3], part: u32) -> [u8; 3] {
    std::array::from_fn(|i| ((a[i] as u32 * (255 - part) + b[i] as u32 * part + 127) / 255) as u8)
}

fn ouvrir(p: &Path) -> Option<Brute> {
    let o = crate::lire(p, FICHIER_MAX)?;
    let b = if o.starts_with(b"\x89PNG") { png(&o) } else { jpeg(&o) }?;
    (b.l > 0 && b.h > 0 && b.p.len() >= b.l * b.h * 3).then_some(b)
}

/// Remplit `l` × `h` en gardant les proportions ; ce qui dépasse est coupé également des deux côtés.
fn couvrir(b: &Brute, l: usize, h: usize) -> Pixels {
    let mut image = Pixels::new(l as u32, h as u32);
    // partie de la source qui a la forme voulue
    let (sl, sh) = if b.l * h > b.h * l { ((b.h * l / h).max(1), b.h) } else { (b.l, (b.l * h / l).max(1)) };
    let (ox, oy) = ((b.l - sl) / 2, (b.h - sh) / 2);
    let grossir = sl < l;
    for (i, p) in image.make_mut_slice().iter_mut().enumerate() {
        let (x, y) = (i % l, i / l);
        if grossir {
            // agrandie : interpolation, pour ne pas montrer de carrés
            let sur = |v: usize, n: usize, s: usize| {
                let f = ((v as f32 + 0.5) * s as f32 / n as f32 - 0.5).clamp(0.0, (s - 1) as f32);
                (f as usize, (f as usize + 1).min(s - 1), f.fract())
            };
            let ((x0, x1, fx), (y0, y1, fy)) = (sur(x, l, sl), sur(y, h, sh));
            let v = |x: usize, y: usize, c: usize| b.p[((y + oy) * b.l + x + ox) * 3 + c] as f32;
            let c = |c: usize| {
                let (haut, bas) = (v(x0, y0, c) * (1.0 - fx) + v(x1, y0, c) * fx, v(x0, y1, c) * (1.0 - fx) + v(x1, y1, c) * fx);
                (haut * (1.0 - fy) + bas * fy + 0.5) as u8
            };
            *p = Rgb8Pixel::new(c(0), c(1), c(2));
            continue;
        }
        // réduite : moyenne de chaque carré de la source
        let bornes = |v: usize, n: usize, s: usize| (v * s / n, ((v + 1) * s / n).max(v * s / n + 1));
        let ((x0, x1), (y0, y1)) = (bornes(x, l, sl), bornes(y, h, sh));
        let mut s = [0u32; 3];
        for yy in y0..y1 {
            let d = ((yy + oy) * b.l + ox + x0) * 3;
            for px in b.p[d..d + (x1 - x0) * 3].chunks_exact(3) {
                (0..3).for_each(|c| s[c] += px[c] as u32);
            }
        }
        let n = ((x1 - x0) * (y1 - y0)) as u32;
        *p = Rgb8Pixel::new((s[0] / n) as u8, (s[1] / n) as u8, (s[2] / n) as u8);
    }
    image
}

fn graine(cle: &str) -> u32 {
    cle.bytes().fold(0x811c_9dc5, |a, b| (a ^ b as u32).wrapping_mul(0x0100_0193))
}

/// Jaquette de secours : plis de métal sombre, différents pour chaque jeu, toujours les mêmes pour le même.
fn metal(cle: &str, l: usize, h: usize) -> Pixels {
    let g = graine(cle);
    let part = |d: u32| (g >> d & 0xff) as f32 / 255.0;
    let (phase, pente, plis) = (part(0) * 6.3, 0.5 + part(8) * 1.1, 1.6 + part(16) * 1.3);
    let mut image = Pixels::new(l as u32, h as u32);
    for (i, p) in image.make_mut_slice().iter_mut().enumerate() {
        let (x, y) = ((i % l) as f32 / l as f32, (i / l) as f32 / l as f32);
        let t = (y * plis + x * pente + 0.22 * (x * 5.1 + phase).sin() + 0.13 * (y * 7.3 - phase + x * 2.0).sin()) * 3.6 + phase;
        // arête fine et brillante, creux profonds : du chrome, pas un dégradé
        let reflet = (t.sin() * 0.5 + 0.5).powi(7) * 0.42 + ((t * 0.5).cos() * 0.5 + 0.5) * 0.13;
        let bas = 1.0 - (y * l as f32 / h as f32) * 0.45;
        let v = meler3(FOND, ARGENT, ((0.03 + reflet * bas) * 255.0) as u32);
        *p = Rgb8Pixel::new(v[0], v[1], v[2]);
    }
    image
}

/// Part de l'image dans un pixel d'un rectangle aux coins arrondis, 0 à 255.
fn coin(x: usize, y: usize, l: usize, h: usize, r: f32) -> u32 {
    let d = |v: usize, n: usize| (r - (v as f32 + 0.5)).max(v as f32 + 0.5 - (n as f32 - r)).max(0.0);
    let (dx, dy) = (d(x, l), d(y, h));
    if dx == 0.0 || dy == 0.0 {
        return 255;
    }
    ((r + 0.5 - (dx * dx + dy * dy).sqrt()).clamp(0.0, 1.0) * 255.0) as u32
}

fn finir(mut image: Pixels, d: &Demande) -> Pixels {
    let (l, h) = (d.l as usize, d.h as usize);
    for (i, p) in image.make_mut_slice().iter_mut().enumerate() {
        let (x, y) = (i % l, i / l);
        let mut part = coin(x, y, l, h, d.rayon as f32);
        if d.forme == Forme::Bandeau {
            // le texte est posé à gauche et en bas : le fond y reste presque plein, quel que soit le dessin
            let (fx, fy) = (x as f32 / l as f32, y as f32 / h as f32);
            let doux = |v: f32| v.clamp(0.0, 1.0) * v.clamp(0.0, 1.0) * (3.0 - 2.0 * v.clamp(0.0, 1.0));
            let clair = doux((fx - 0.30) / 0.55) * (1.0 - 0.75 * doux((fy - 0.55) / 0.45));
            part = part.min((255.0 * (0.10 + 0.82 * clair)) as u32);
        }
        if part < 255 {
            let v = meler3(FOND, [p.r, p.g, p.b], part);
            *p = Rgb8Pixel::new(v[0], v[1], v[2]);
        }
    }
    image
}

/// `None` dans `fichier`, ou image illisible : le dessin de secours.
pub fn dessiner(d: &Demande, fichier: Option<&Path>) -> Pixels {
    let (l, h) = (d.l as usize, d.h as usize);
    let image = fichier.and_then(ouvrir).map(|b| couvrir(&b, l, h)).unwrap_or_else(|| metal(&d.cle, l, h));
    finir(image, d)
}

#[derive(Default)]
struct File {
    demandes: Vec<(Demande, Option<PathBuf>)>,
    fermee: bool,
}

/// Fil de dessin : la dernière demande passe devant, c'est elle qui est à l'écran.
pub struct Atelier(Arc<(Mutex<File>, Condvar)>);

impl Atelier {
    pub fn nouveau(rendre: impl Fn(Demande, Pixels) + Send + 'static) -> Atelier {
        let file = Arc::new((Mutex::new(File::default()), Condvar::new()));
        let f = file.clone();
        std::thread::spawn(move || {
            loop {
                let mut g = f.0.lock().unwrap();
                let (d, p) = loop {
                    if g.fermee {
                        return;
                    }
                    match g.demandes.pop() {
                        Some(x) => break x,
                        None => g = f.1.wait(g).unwrap(),
                    }
                };
                drop(g);
                let image = dessiner(&d, p.as_deref());
                rendre(d, image);
            }
        });
        Atelier(file)
    }
    fn demander(&self, d: Demande, p: Option<PathBuf>) {
        self.0.0.lock().unwrap().demandes.push((d, p));
        self.0.1.notify_one();
    }
}

impl Drop for Atelier {
    fn drop(&mut self) {
        self.0.0.lock().unwrap().fermee = true;
        self.0.1.notify_one();
    }
}

/// Images prêtes, les moins vues oubliées d'abord.
pub struct Images {
    pretes: HashMap<Demande, (Image, u64)>,
    attendues: HashSet<Demande>,
    atelier: Option<Atelier>,
    horloge: u64,
}

impl Images {
    /// Sans atelier : dessinées sur place (captures et tests).
    pub fn nouvelles(atelier: Option<Atelier>) -> Images {
        Images { pretes: HashMap::new(), attendues: HashSet::new(), atelier, horloge: 0 }
    }

    /// L'image, ou une image vide en attendant.
    pub fn voir(&mut self, d: Demande, fichier: impl FnOnce() -> Option<PathBuf>) -> Image {
        if d.cle.is_empty() || d.l == 0 || d.h == 0 || d.l > 4096 || d.h > 2048 {
            return Image::default();
        }
        self.horloge += 1;
        if let Some((i, vue)) = self.pretes.get_mut(&d) {
            *vue = self.horloge;
            return i.clone();
        }
        match &self.atelier {
            None => {
                let i = dessiner(&d, fichier().as_deref());
                self.ranger(d.clone(), i);
                self.pretes[&d].0.clone()
            }
            Some(a) => {
                if self.attendues.insert(d.clone()) {
                    a.demander(d, fichier());
                }
                Image::default()
            }
        }
    }

    pub fn ranger(&mut self, d: Demande, p: Pixels) {
        self.attendues.remove(&d);
        let max = if d.forme == Forme::Jaquette { JAQUETTES_MAX } else { BANDEAUX_MAX };
        while self.pretes.keys().filter(|k| k.forme == d.forme).count() >= max {
            let vieille = self.pretes.iter().filter(|(k, _)| k.forme == d.forme).min_by_key(|(_, (_, vue))| *vue);
            let Some(k) = vieille.map(|(k, _)| k.clone()) else { break };
            self.pretes.remove(&k);
        }
        self.horloge += 1;
        self.pretes.insert(d, (Image::from_rgb8(p), self.horloge));
    }

    /// La bibliothèque a été relue : une jaquette a pu arriver depuis.
    pub fn oublier(&mut self) {
        self.pretes.clear();
        self.attendues.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn d(cle: &str, forme: Forme) -> Demande {
        Demande { cle: cle.into(), forme, l: 60, h: 90, rayon: 8 }
    }

    #[test]
    fn nombre_borne() {
        let mut i = Images::nouvelles(None);
        for n in 0..JAQUETTES_MAX + 10 {
            assert_eq!(i.voir(d(&n.to_string(), Forme::Jaquette), || None).size().width, 60);
        }
        for n in 0..5 {
            i.voir(d(&n.to_string(), Forme::Bandeau), || None);
        }
        assert_eq!(i.pretes.len(), JAQUETTES_MAX + BANDEAUX_MAX);
        assert_eq!(i.voir(d("", Forme::Jaquette), || None).size().width, 0);
    }

    #[test]
    fn image_abimee_hostile_ou_absente() {
        let dir = std::env::temp_dir().join(format!("smoky-jeux-img-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let secours = dessiner(&d("a", Forme::Jaquette), None);
        // PNG qui annonce 60 000 × 60 000 pixels
        let mut geant = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\xea\x60\0\0\xea\x60\x08\x02\0\0\0".to_vec();
        geant.extend([0; 40]);
        for (n, o) in [("vide.jpg", &b""[..]), ("texte.jpg", b"bonjour"), ("coupe.jpg", b"\xff\xd8\xff\xe0\0\x10JFIF"), ("geant.png", &geant)] {
            let p = dir.join(n);
            std::fs::write(&p, o).unwrap();
            assert_eq!(dessiner(&d("a", Forme::Jaquette), Some(&p)).as_bytes(), secours.as_bytes(), "{n}");
        }
        std::fs::remove_dir_all(&dir).unwrap();
        assert_ne!(dessiner(&d("b", Forme::Jaquette), None).as_bytes(), secours.as_bytes());
    }

    #[test]
    fn couvre_sans_deformer() {
        // moitié gauche noire, moitié droite blanche, deux fois trop large : seul le centre reste
        let b = Brute { l: 40, h: 10, p: (0..400).flat_map(|i| [if i % 40 < 20 { 0 } else { 255 }; 3]).collect() };
        let i = couvrir(&b, 10, 10);
        assert_eq!((i.as_slice()[0].r, i.as_slice()[9].r), (0, 255));
        assert_eq!(couvrir(&b, 100, 100).as_slice()[0].r, 0);
        assert_eq!(couvrir(&Brute { l: 1, h: 1, p: vec![9; 3] }, 7, 3).as_slice()[20].g, 9);
    }

    #[test]
    fn texte_du_bandeau_lisible_sur_une_image_blanche() {
        // titre et boutons : 45 % à gauche
        let blanc = Pixels::from_iter_blanc(400, 160);
        let i = finir(blanc, &Demande { cle: "x".into(), forme: Forme::Bandeau, l: 400, h: 160, rayon: 0 });
        let lin = |c: u8| (c as f32 / 255.0).powf(2.2);
        for (n, p) in i.as_slice().iter().enumerate().filter(|(n, _)| n % 400 < 180) {
            let contraste = 1.05 / (lin(p.g) + 0.05);
            assert!(contraste >= 5.0, "{},{} : {contraste}", n % 400, n / 400);
        }
    }

    trait Blanc {
        fn from_iter_blanc(l: u32, h: u32) -> Pixels;
    }
    impl Blanc for Pixels {
        fn from_iter_blanc(l: u32, h: u32) -> Pixels {
            let mut i = Pixels::new(l, h);
            i.make_mut_bytes().fill(255);
            i
        }
    }

    #[test]
    fn couleurs_du_theme() {
        let t = include_str!("../../musique/socle/ui/theme.slint");
        for (n, c) in [("bg", FOND), ("silver", ARGENT)] {
            assert!(t.contains(&format!("<color> {n}: #{:02X}{:02X}{:02X};", c[0], c[1], c[2])), "{n}");
        }
    }
}
