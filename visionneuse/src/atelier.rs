//! L'atelier : « smoky-visionneuse --atelier CHEMIN », un processus par document, qui lit le fichier et dessine ce qu'on lui demande.
//! Un fichier piégé ne peut ni figer la fenêtre, ni remplir la mémoire : mémoire, taille des images et temps sont bornés, et l'appli
//! le tue quand elle change de fichier. Il n'écrit aucun fichier et ne lance aucun programme.
//!
//! Demandes, une par ligne : « page P LARGEUR X Y L H FOND », « photo L H FOND » (FOND : RRVVBB). Réponse : voir [`Entete`].

use hayro::hayro_interpret::TransformExt;
use hayro::hayro_interpret::font::GlyphRun;
use hayro::hayro_interpret::{
    BlendMode, ClipPath, Context, Device, DrawMode, DrawProps, Image, ImageDrawProps, InterpreterCache, InterpreterSettings, SoftMask,
    interpret_page,
};
use hayro::hayro_syntax::Pdf;
use hayro::kurbo::{Affine, BezPath, Rect};
use hayro::vello_cpu::color::palette::css::WHITE;
use hayro::vello_cpu::{Pixmap, RasterizerSettings, RenderContext, Resources, TargetInit};
use hayro::{RenderCache, RenderSettings, render_into};
use image::metadata::Orientation;
use image::{DynamicImage, ImageDecoder, ImageReader, Limits, RgbImage};
use std::io::{self, BufRead, Cursor, Write};
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

/// Au zoom le plus fort : 36 Mpx au plus au lieu de la photo entière
pub const PIXELS_MAX: f64 = 36_000_000.0;
pub const COTE_MAX: f64 = 8192.0;
/// Une photo se décode en entier avant d'être réduite : au-delà, on refuse
pub const BUDGET_DECODAGE: u64 = 1 << 30;
/// Page de PDF entière
const HAUTEUR_MAX: f64 = 16_384.0;
/// Hauteur / largeur d'une page (72 × 14 400 points, le plus que le format prévoit)
const RAPPORT_MAX: f32 = 200.0;
pub const LARGEUR_MAX: u32 = 10_000;
pub const CARREAU_MAX: u32 = 2048;
const MEMOIRE_MAX: u64 = 3 << 30;

pub const IMAGE: u8 = 0;
/// `a` pages, puis deux f32 par page : largeur et hauteur en points
pub const PDF: u8 = 1;
/// `a` × `b` pixels, orientation comprise
pub const PHOTO: u8 = 2;
/// Le texte à montrer
pub const PROBLEME: u8 = 3;
/// À dessiner par poppler : ce moteur-ci rendrait mal cette page
pub const REPLI: u8 = 4;

/// Quoi, deux nombres, et la taille de ce qui suit
pub struct Entete {
    pub quoi: u8,
    pub a: u32,
    pub b: u32,
    pub octets: u32,
}

impl Entete {
    pub const TAILLE: usize = 13;
    pub fn lire(o: &[u8; Self::TAILLE]) -> Self {
        let n = |i: usize| u32::from_le_bytes([o[i], o[i + 1], o[i + 2], o[i + 3]]);
        Entete { quoi: o[0], a: n(1), b: n(5), octets: n(9) }
    }
}

fn repondre(quoi: u8, a: u32, b: u32, suite: &[u8]) -> io::Result<()> {
    let mut s = io::stdout().lock();
    s.write_all(&[quoi])?;
    for n in [a, b, suite.len() as u32] {
        s.write_all(&n.to_le_bytes())?;
    }
    s.write_all(suite)?;
    s.flush()
}

/// Bornes de ce processus et de celui qu'il deviendrait. `ecrire` : octets au plus par fichier.
pub fn borner(ecrire: u64) {
    use rustix::process::{Resource, Rlimit, Signal, setrlimit};
    for (r, n) in [(Resource::As, MEMOIRE_MAX), (Resource::Fsize, ecrire), (Resource::Core, 0)] {
        let _ = setrlimit(r, Rlimit { current: Some(n), maximum: Some(n) });
    }
    // l'appli disparaît : l'atelier aussi, même en plein dessin
    let _ = rustix::process::set_parent_process_death_signal(Some(Signal::KILL));
}

/// Largeur et hauteur à décoder pour montrer une image `l` × `h` dans un carré de `cote` pixels, agrandie `zoom` fois. Le carré suit le
/// grand côté de l'écran : pivoter la tablette ne redécode rien. Jamais plus grand que l'original, sauf un dessin vectoriel.
pub fn taille_cible(l: u32, h: u32, cote: f64, zoom: f64, vectoriel: bool) -> (u32, u32) {
    if l == 0 || h == 0 || cote <= 0.0 {
        return (0, 0);
    }
    let (l, h) = (f64::from(l), f64::from(h));
    let mut f = cote * zoom.max(1.0) / l.max(h);
    if !vectoriel {
        f = f.min(1.0);
    }
    f = f.min(COTE_MAX / l.max(h)).min((PIXELS_MAX / (l * h)).sqrt());
    let cote = |n: f64| (n * f).round().clamp(1.0, COTE_MAX) as u32;
    (cote(l), cote(h))
}

/// Taille en pixels d'une page entière dessinée à `largeur` : réduite s'il le faut.
pub fn taille_page(largeur: u32, rapport: f64) -> (u32, u32) {
    let l = f64::from(largeur.max(1));
    let h = l * rapport;
    let f = (HAUTEUR_MAX / h.max(1.0)).min((PIXELS_MAX / (l * h).max(1.0)).sqrt()).min(1.0);
    let l = (l * f).round().max(1.0);
    (l as u32, (l * rapport).round().max(1.0) as u32)
}

pub fn extension(p: &Path) -> String {
    p.extension().map(|e| e.to_string_lossy().to_lowercase()).unwrap_or_default()
}

pub fn atelier(chemin: &Path) -> io::Result<()> {
    borner(0);
    // une panique du moteur n'est pas un incident : l'appli relance un atelier et demande la page à poppler
    std::panic::set_hook(Box::new(|_| {}));
    match extension(chemin).as_str() {
        "pdf" => pdf(chemin),
        "svg" => match vectoriel(chemin) {
            Some(a) => {
                let t = a.size();
                servir_photo(t.width().ceil() as u32, t.height().ceil() as u32, |l, h, fond| dessiner_svg(&a, l, h, fond))
            }
            None => repondre(PROBLEME, 0, 0, ILLISIBLE.as_bytes()),
        },
        _ => match probleme_photo(chemin) {
            Ok((l, h, o)) => {
                let (l, h) = if quart_de_tour(o) { (h, l) } else { (l, h) };
                servir_photo(l, h, |l, h, fond| decoder(chemin, l, h, fond))
            }
            Err(p) => repondre(PROBLEME, 0, 0, p.as_bytes()),
        },
    }
}

// -------------------------------------------------------------------- photos

pub const ILLISIBLE: &str = "Image illisible (fichier abîmé ou incomplet)";

fn quart_de_tour(o: Orientation) -> bool {
    use Orientation::{Rotate90, Rotate90FlipH, Rotate270, Rotate270FlipH};
    matches!(o, Rotate90 | Rotate270 | Rotate90FlipH | Rotate270FlipH)
}

fn lecteur(chemin: &Path) -> Option<Box<dyn ImageDecoder>> {
    let f = std::io::BufReader::new(std::fs::File::open(chemin).ok()?);
    let mut r = ImageReader::new(f).with_guessed_format().ok()?;
    let mut bornes = Limits::default();
    bornes.max_alloc = Some(BUDGET_DECODAGE);
    r.limits(bornes);
    Some(Box::new(r.into_decoder().ok()?))
}

/// Taille du fichier et orientation EXIF, ou pourquoi l'image ne s'affichera pas. L'en-tête seulement est lu.
fn probleme_photo(chemin: &Path) -> Result<(u32, u32, Orientation), String> {
    let mut d = lecteur(chemin).ok_or(ILLISIBLE)?;
    let (l, h) = d.dimensions();
    if l == 0 || h == 0 {
        return Err(ILLISIBLE.into());
    }
    if d.total_bytes() > BUDGET_DECODAGE {
        let mpx = f64::from(l) * f64::from(h) / 1e6;
        let quoi = extension(chemin).to_uppercase();
        return Err(format!("Image trop grande : {mpx:.0} Mpx en {quoi} à décoder d'un bloc (plus de 1 Go)"));
    }
    let o = d.orientation().unwrap_or(Orientation::NoTransforms);
    Ok((l, h, o))
}

fn servir_photo(l: u32, h: u32, mut dessiner: impl FnMut(u32, u32, [u8; 3]) -> Option<RgbImage>) -> io::Result<()> {
    if l == 0 || h == 0 {
        return repondre(PROBLEME, 0, 0, ILLISIBLE.as_bytes());
    }
    repondre(PHOTO, l, h, &[])?;
    for ligne in io::stdin().lock().lines() {
        let ligne = ligne?;
        let m: Vec<&str> = ligne.split(' ').collect();
        let (Some(l), Some(h)) = (nombre(&m, 1), nombre(&m, 2)) else { continue };
        match dessiner(l.clamp(1, COTE_MAX as u32), h.clamp(1, COTE_MAX as u32), fond(&m, 3)) {
            Some(i) => repondre(IMAGE, i.width(), i.height(), &i)?,
            None => repondre(PROBLEME, 0, 0, ILLISIBLE.as_bytes())?,
        }
    }
    Ok(())
}

fn nombre(m: &[&str], i: usize) -> Option<u32> {
    m.get(i)?.parse().ok()
}

fn fond(m: &[&str], i: usize) -> [u8; 3] {
    let n = m.get(i).and_then(|t| u32::from_str_radix(t, 16).ok()).unwrap_or(0);
    [(n >> 16) as u8, (n >> 8) as u8, n as u8]
}

/// La photo, droite, à `l` × `h` au plus, posée sur le fond si elle est transparente.
fn decoder(chemin: &Path, l: u32, h: u32, fond: [u8; 3]) -> Option<RgbImage> {
    let mut d = lecteur(chemin)?;
    let o = d.orientation().unwrap_or(Orientation::NoTransforms);
    let (l, h) = if quart_de_tour(o) { (h, l) } else { (l, h) };
    let i = DynamicImage::from_decoder(d).ok()?;
    let mut i = if i.color().has_alpha() { poser(&i.into_rgba8(), fond) } else { i.into_rgb8() };
    if l < i.width() || h < i.height() {
        i = image::imageops::thumbnail(&i, l.min(i.width()), h.min(i.height()));
    }
    let mut i = DynamicImage::ImageRgb8(i);
    i.apply_orientation(o);
    Some(i.into_rgb8())
}

fn poser(i: &image::RgbaImage, fond: [u8; 3]) -> RgbImage {
    RgbImage::from_fn(i.width(), i.height(), |x, y| {
        let p = i.get_pixel(x, y).0;
        let a = u32::from(p[3]);
        image::Rgb([0, 1, 2].map(|c| ((u32::from(p[c]) * a + u32::from(fond[c]) * (255 - a) + 127) / 255) as u8))
    })
}

fn vectoriel(chemin: &Path) -> Option<resvg::usvg::Tree> {
    use resvg::usvg::{ImageHrefResolver, Options, Tree};
    if std::fs::metadata(chemin).ok()?.len() > 64 << 20 {
        return None;
    }
    let mut o = Options::default();
    o.fontdb_mut().load_system_fonts();
    // une image nommée dans le dessin n'est jamais lue sur le disque ; celles qu'il contient, si
    o.image_href_resolver = ImageHrefResolver { resolve_data: ImageHrefResolver::default_data_resolver(), resolve_string: Box::new(|_, _| None) };
    Tree::from_data(&std::fs::read(chemin).ok()?, &o).ok()
}

fn dessiner_svg(a: &resvg::usvg::Tree, l: u32, h: u32, fond: [u8; 3]) -> Option<RgbImage> {
    use resvg::tiny_skia::{Color, Pixmap, Transform};
    let mut p = Pixmap::new(l, h)?;
    p.fill(Color::from_rgba8(fond[0], fond[1], fond[2], 255));
    resvg::render(a, Transform::from_scale(l as f32 / a.size().width(), h as f32 / a.size().height()), &mut p.as_mut());
    RgbImage::from_raw(l, h, p.data().chunks_exact(4).flat_map(|p| [p[0], p[1], p[2]]).collect())
}

// -------------------------------------------------------------------- PDF

/// Ce que ce moteur rend mal, repéré avant de dessiner : dans un groupe « non isolé », un mélange (surligneur : « multiplier ») doit
/// voir la page derrière lui ; ici il ne la voit pas et le trait de surligneur cacherait le texte. Idem pour les groupes « knockout ».
#[derive(Default)]
struct Reperage {
    /// Pour chaque groupe ouvert : non isolé
    groupes: Vec<bool>,
    difficile: bool,
}

impl Reperage {
    fn melange(&mut self, m: BlendMode) {
        self.difficile |= m != BlendMode::Normal && self.groupes.last() == Some(&true);
    }
}

impl<'a> Device<'a> for Reperage {
    fn draw_path(&mut self, _: &BezPath, p: DrawProps<'a>, _: &DrawMode) {
        self.melange(p.blend_mode);
    }
    fn draw_rect(&mut self, _: &Rect, p: DrawProps<'a>, _: &DrawMode) {
        self.melange(p.blend_mode);
    }
    fn push_clip_path(&mut self, _: &ClipPath) {}
    fn push_clip_rect(&mut self, _: &Rect) {}
    fn push_transparency_group(&mut self, _: f32, _: Option<SoftMask<'a>>, m: BlendMode, isole: bool, knockout: bool) {
        self.melange(m);
        self.difficile |= knockout;
        self.groupes.push(!isole);
    }
    fn draw_glyph_run(&mut self, _: &GlyphRun<'_, 'a>, p: DrawProps<'a>, _: &DrawMode) {
        self.melange(p.blend_mode);
    }
    fn draw_image(&mut self, _: Image<'a, '_>, p: ImageDrawProps<'a>) {
        self.melange(p.blend_mode);
    }
    fn pop_clip(&mut self) {}
    fn pop_transparency_group(&mut self) {
        self.groupes.pop();
    }
}

fn pdf(chemin: &Path) -> io::Result<()> {
    let Ok(pdf) = Pdf::new(std::fs::read(chemin)?) else { return repondre(REPLI, 0, 0, &[]) };
    let pages = pdf.pages();
    if pages.is_empty() {
        return repondre(REPLI, 0, 0, &[]);
    }
    let tailles: Vec<(f32, f32)> = pages.iter().map(|p| bornee(p.render_dimensions())).collect();
    let octets: Vec<u8> = tailles.iter().flat_map(|t| [t.0.to_le_bytes(), t.1.to_le_bytes()]).flatten().collect();
    repondre(PDF, tailles.len() as u32, 0, &octets)?;

    let manque = Arc::new(AtomicBool::new(false));
    let reglages = InterpreterSettings {
        warning_sink: {
            let manque = manque.clone();
            // une image ou une police que ce moteur ne sait pas lire : poppler peut-être
            Arc::new(move |w| {
                use hayro::hayro_interpret::InterpreterWarning::{ImageDecodeFailure, UnsupportedFont};
                if matches!(w, ImageDecodeFailure | UnsupportedFont) {
                    manque.store(true, Ordering::Relaxed);
                }
            })
        },
        ..Default::default()
    };
    let mut vues: Vec<Option<bool>> = vec![None; tailles.len()];
    let mut memoire = RenderCache::new();
    let mut dessins = 0;
    for ligne in io::stdin().lock().lines() {
        let ligne = ligne?;
        let m: Vec<&str> = ligne.split(' ').collect();
        let lu: Option<Vec<u32>> = (1..=6).map(|i| nombre(&m, i)).collect();
        let Some([p, largeur, x, y, l, h]) = lu.as_deref().and_then(|v| <[u32; 6]>::try_from(v).ok()) else { continue };
        let Some(page) = pages.get(p as usize) else {
            repondre(PROBLEME, 0, 0, &[])?;
            continue;
        };
        dessins += 1;
        if dessins % 64 == 0 {
            memoire = RenderCache::new(); // polices et images d'une page quittée depuis longtemps
        }
        let (tl, th) = tailles[p as usize];
        // identité : le repérage ne regarde que l'état graphique
        let difficile = *vues[p as usize].get_or_insert_with(|| {
            let mut r = Reperage::default();
            let cache = InterpreterCache::new();
            let zone = Rect::new(0.0, 0.0, f64::from(tl), f64::from(th));
            let mut c = Context::new(page.initial_transform(true).to_kurbo(), zone, &cache, page.xref(), InterpreterSettings::default());
            interpret_page(page, &mut c, &mut r);
            r.difficile
        });
        if difficile {
            repondre(REPLI, 0, 0, &[])?;
            continue;
        }
        manque.store(false, Ordering::Relaxed);
        let echelle = f64::from(largeur.clamp(1, LARGEUR_MAX)) / f64::from(tl);
        let (l, h) = (l.clamp(1, 16_384) as u16, h.clamp(1, 16_384) as u16);
        let mut c = RenderContext::new(l, h);
        let t = Affine::translate((-f64::from(x), -f64::from(y))) * Affine::scale(echelle) * page.initial_transform(true).to_kurbo();
        let rendu = RenderSettings { hinting: false, ..Default::default() };
        render_into(page, &memoire, &reglages, &rendu, &mut c, t);
        c.flush();
        let mut image = Pixmap::new(l, h);
        c.render_with(
            &mut image,
            &mut Resources::default(),
            RasterizerSettings { target_init: TargetInit::Clear(WHITE), ..Default::default() },
        );
        if manque.load(Ordering::Relaxed) {
            vues[p as usize] = Some(true);
            repondre(REPLI, 0, 0, &[])?;
            continue;
        }
        let octets: Vec<u8> = image.data().iter().flat_map(|p| [p.r, p.g, p.b]).collect();
        repondre(IMAGE, u32::from(l), u32::from(h), &octets)?;
    }
    Ok(())
}

/// Sans largeur nulle ni page démesurément haute (PDF piégé ou abîmé)
pub fn bornee((l, h): (f32, f32)) -> (f32, f32) {
    let l = if l.is_finite() { l.max(0.01) } else { 595.0 };
    let h = if h.is_finite() { h.max(0.01) } else { 842.0 };
    (l, h.min(RAPPORT_MAX * l))
}

/// Pages et tailles d'après « pdfinfo -l 9999 » ; une page tournée d'un quart de tour échange les deux
pub fn tailles_poppler(sortie: &str) -> Vec<(f32, f32)> {
    let mut t: Vec<(f32, f32)> = Vec::new();
    for l in sortie.lines().filter(|l| l.starts_with("Page")) {
        if let Some((_, reste)) = l.split_once(" size:") {
            let m: Vec<&str> = reste.split_whitespace().collect();
            if let [Some(Ok(l)), Some(Ok(h))] = [0, 2].map(|i| m.get(i).map(|n| n.parse())) {
                t.push(bornee((l, h)));
            }
        } else if let Some((_, r)) = l.split_once(" rot:")
            && matches!(r.trim(), "90" | "270")
            && let Some(d) = t.last_mut()
        {
            *d = bornee((d.1, d.0));
        }
    }
    t
}

/// Le PPM que « pdftoppm » écrit sur sa sortie
pub fn lire_ppm(o: &[u8]) -> Option<RgbImage> {
    let mut c = Cursor::new(o);
    let mut champs = Vec::new();
    while champs.len() < 4 {
        let mut l = String::new();
        if c.read_line(&mut l).ok()? == 0 {
            return None;
        }
        champs.extend(l.split('#').next()?.split_whitespace().map(str::to_string));
    }
    if champs[0] != "P6" || champs[3] != "255" {
        return None;
    }
    let (l, h) = (champs[1].parse().ok()?, champs[2].parse().ok()?);
    let debut = c.position() as usize;
    RgbImage::from_raw(l, h, o.get(debut..debut + l as usize * h as usize * 3)?.to_vec())
}
