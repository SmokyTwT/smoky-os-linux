//! Où tombe chaque point de la photo ou de la page, et l'image de la fenêtre qui en résulte. Aucun état de Slint ici : tout se teste.
//! Longueurs en points (comme dans Theme) ; `k` : pixels par point.

use image::RgbImage;
use slint::{Rgb8Pixel, SharedPixelBuffer};

pub type Point = (f64, f64);

pub fn borner(v: f64, haut: f64) -> f64 {
    v.min(haut).max(0.0)
}

// ------------------------------------------------------------------ photo

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Photo {
    /// Fenêtre
    pub l: f64,
    pub h: f64,
    /// Photo, telle qu'affichée sans la pivoter
    pub pl: f64,
    pub ph: f64,
    /// Quarts de tour, sens horaire
    pub quarts: i32,
    pub echelle: f64,
    pub x: f64,
    pub y: f64,
    /// Décalage de la photo entière pendant un balayage
    pub glisse: f64,
}

impl Photo {
    /// Taille à l'écran, pivotée, échelle 1 : entière dans la fenêtre, agrandie 4 fois au plus
    pub fn entiere(&self) -> Point {
        let (l, h) = if self.quarts % 2 == 0 { (self.pl, self.ph) } else { (self.ph, self.pl) };
        let f = (self.l / l.max(1.0)).min(self.h / h.max(1.0)).min(4.0);
        (l * f, h * f)
    }
    pub fn dessinee(&self) -> Point {
        let (l, h) = self.entiere();
        (l * self.echelle, h * self.echelle)
    }
    pub fn agrandie(&self) -> bool {
        self.echelle > 1.01
    }
    /// Course du défilement
    pub fn course(&self) -> Point {
        let (l, h) = self.dessinee();
        ((l - self.l).max(0.0), (h - self.h).max(0.0))
    }
    /// Coin haut gauche de la photo dans la fenêtre
    pub fn coin(&self) -> Point {
        let (l, h) = self.dessinee();
        ((self.l.max(l) - l) / 2.0 - self.x + self.glisse, (self.h.max(h) - h) / 2.0 - self.y)
    }
    /// Le point de la photo sous (px, py), en fraction de celle-ci
    pub fn ancre(&self, p: Point) -> Point {
        let ((l, h), (x, y)) = (self.dessinee(), self.coin());
        (((p.0 - x) / l).clamp(0.0, 1.0), ((p.1 - y) / h).clamp(0.0, 1.0))
    }
    /// Change l'échelle en gardant ce point sous le doigt, sans jamais découvrir de vide.
    pub fn placer(&mut self, echelle: f64, a: Point, p: Point) {
        self.echelle = echelle.clamp(1.0, 8.0);
        self.x = 0.0;
        self.y = 0.0;
        let ((l, h), (x, y), c) = (self.dessinee(), self.coin(), self.course());
        self.x = borner(x - self.glisse + a.0 * l - p.0, c.0);
        self.y = borner(y + a.1 * h - p.1, c.1);
    }
    pub fn deplacer(&mut self, dx: f64, dy: f64) {
        let c = self.course();
        self.x = borner(self.x + dx, c.0);
        self.y = borner(self.y + dy, c.1);
    }
    pub fn remettre(&mut self) {
        (self.echelle, self.x, self.y, self.glisse) = (1.0, 0.0, 0.0, 0.0);
    }
}

// ------------------------------------------------------------------ PDF défilant

pub const ENTETE: f64 = 16.0;
pub const PIED: f64 = 40.0;
pub const ECART: f64 = 14.0;

/// Un point d'une page : page, puis fractions de sa largeur et de sa hauteur (négative au-dessus). Il reste juste quand le zoom ou la
/// fenêtre change.
pub type Repere = (usize, f64, f64);

#[derive(Clone, Debug, Default)]
pub struct Pages {
    /// La vue, sous la barre
    pub l: f64,
    pub h: f64,
    pub zoom: f64,
    pub x: f64,
    pub y: f64,
    /// Hauteur / largeur de chaque page, et leur somme avant chacune
    rapports: Vec<f64>,
    sommes: Vec<f64>,
}

impl Pages {
    pub fn nouvelles(rapports: Vec<f64>, (l, h): Point) -> Self {
        let mut t = 0.0;
        let sommes = rapports.iter().map(|r| (t, t += r).0).collect();
        Pages { l, h, zoom: 1.0, rapports, sommes, ..Default::default() }
    }
    pub fn nombre(&self) -> usize {
        self.rapports.len()
    }
    pub fn rapport(&self, i: usize) -> f64 {
        self.rapports[i]
    }
    pub fn largeur(&self) -> f64 {
        (self.l - 32.0).min(1100.0).max(1.0) * self.zoom
    }
    pub fn marge(&self) -> f64 {
        ((self.l - self.largeur()) / 2.0).max(16.0)
    }
    pub fn haut(&self, i: usize) -> f64 {
        ENTETE + ECART * i as f64 + self.sommes[i] * self.largeur()
    }
    pub fn hauteur(&self, i: usize) -> f64 {
        self.rapports[i] * self.largeur()
    }
    fn contenu(&self) -> f64 {
        self.nombre().checked_sub(1).map_or(0.0, |d| self.haut(d) + self.hauteur(d) + PIED)
    }
    pub fn course(&self) -> Point {
        ((self.largeur() + 32.0 - self.l).max(0.0), (self.contenu() - self.h).max(0.0))
    }
    /// La page à cette hauteur du contenu ; entre deux pages, celle du dessous
    fn a(&self, y: f64) -> usize {
        // première page dont le bas est plus bas que y
        let (mut a, mut b) = (0, self.nombre().saturating_sub(1));
        while a < b {
            let m = usize::midpoint(a, b);
            if self.haut(m) + self.hauteur(m) > y { b = m } else { a = m + 1 }
        }
        a
    }
    pub fn courante(&self) -> usize {
        self.a(self.y + self.h / 3.0)
    }
    /// Pages qui touchent la vue, agrandie de `autour` au-dessus et au-dessous
    pub fn visibles(&self, autour: f64) -> std::ops::Range<usize> {
        if self.nombre() == 0 {
            return 0..0;
        }
        let a = self.a(self.y - autour);
        let mut b = a;
        while b < self.nombre() && self.haut(b) < self.y + self.h + autour {
            b += 1;
        }
        a..b
    }
    pub fn repere(&self, p: Point) -> Repere {
        let i = self.a(self.y + p.1);
        (i, (self.x + p.0 - self.marge()) / self.largeur(), (self.y + p.1 - self.haut(i)) / self.hauteur(i))
    }
    pub fn placer(&mut self, r: Repere, p: Point) {
        if self.nombre() == 0 {
            return;
        }
        let i = r.0.min(self.nombre() - 1);
        self.x = self.marge() + r.1 * self.largeur() - p.0;
        self.y = self.haut(i) + r.2 * self.hauteur(i) - p.1;
        self.deplacer(0.0, 0.0);
    }
    pub fn zoomer(&mut self, zoom: f64, r: Repere, p: Point) {
        self.zoom = zoom.clamp(0.5, 4.0);
        self.placer(r, p);
    }
    pub fn deplacer(&mut self, dx: f64, dy: f64) {
        let c = self.course();
        self.x = borner(self.x + dx, c.0);
        self.y = borner(self.y + dy, c.1);
    }
    /// Fenêtre redimensionnée, tablette pivotée : la même ligne reste en haut.
    pub fn redimensionner(&mut self, l: f64, h: f64) {
        let r = (self.l > 0.0 && self.nombre() > 0 && self.y > 0.0).then(|| self.repere((0.0, 0.0)));
        (self.l, self.h) = (l, h);
        match r {
            Some(r) => self.placer(r, (0.0, 0.0)),
            None => self.deplacer(0.0, 0.0),
        }
    }
}

// ------------------------------------------------------------------ dessin

pub type Toile = SharedPixelBuffer<Rgb8Pixel>;

/// Un rectangle de la toile, en pixels
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Zone {
    pub x: f64,
    pub y: f64,
    pub l: f64,
    pub h: f64,
}

pub fn remplir(t: &mut Toile, z: Zone, c: Rgb8Pixel) {
    let (tl, th) = (t.width() as usize, t.height() as usize);
    let (x0, x1) = (pixel(z.x, tl), pixel(z.x + z.l, tl));
    let o = t.make_mut_slice();
    for y in pixel(z.y, th)..pixel(z.y + z.h, th) {
        o[y * tl + x0..y * tl + x1.max(x0)].fill(c);
    }
}

fn pixel(v: f64, max: usize) -> usize {
    (v.round().max(0.0) as usize).min(max)
}

/// Pose l'image dans `z` (rognée à `cadre`), tournée de `angle` degrés autour du centre de `z`. À sa taille exacte et droite, elle est copiée
/// telle quelle ; sinon chaque pixel de la toile va chercher sa couleur entre quatre pixels de l'image.
pub fn poser(t: &mut Toile, i: &RgbImage, z: Zone, cadre: Zone, angle: f64) {
    let (tl, th) = (t.width() as usize, t.height() as usize);
    let (il, ih) = (i.width() as usize, i.height() as usize);
    if il == 0 || ih == 0 || z.l <= 0.0 || z.h <= 0.0 {
        return;
    }
    let (cx0, cx1) = (pixel(cadre.x, tl), pixel(cadre.x + cadre.l, tl));
    let (cy0, cy1) = (pixel(cadre.y, th), pixel(cadre.y + cadre.h, th));
    let source = i.as_raw();
    let angle = angle.rem_euclid(360.0);
    let droite = angle == 0.0;
    if droite && (z.l - il as f64).abs() < 1.0 && (z.h - ih as f64).abs() < 1.0 {
        let (x, y) = (z.x.round() as i64, z.y.round() as i64);
        let (x0, x1) = (x.max(cx0 as i64), (x + il as i64).min(cx1 as i64));
        let o = t.make_mut_slice();
        for ly in y.max(cy0 as i64)..(y + ih as i64).min(cy1 as i64) {
            if x0 < x1 {
                let s = ((ly - y) as usize * il + (x0 - x) as usize) * 3;
                let n = (x1 - x0) as usize;
                let d = ly as usize * tl + x0 as usize;
                for (p, q) in o[d..d + n].iter_mut().zip(source[s..s + n * 3].as_chunks::<3>().0) {
                    *p = Rgb8Pixel { r: q[0], g: q[1], b: q[2] };
                }
            }
        }
        return;
    }
    // taille de l'image une fois tournée : à un quart de tour, `z` est couché
    let (centre, (sin, cos)) = ((z.x + z.l / 2.0, z.y + z.h / 2.0), exact(angle));
    let couche = (angle / 90.0).round() as i64 % 2 != 0;
    let (l, h) = if couche { (z.h, z.l) } else { (z.l, z.h) };
    let demi = ((l * cos).abs() / 2.0 + (h * sin).abs() / 2.0, (l * sin).abs() / 2.0 + (h * cos).abs() / 2.0);
    let (x0, x1) = (pixel(centre.0 - demi.0, tl).max(cx0), pixel(centre.0 + demi.0, tl).min(cx1));
    let (y0, y1) = (pixel(centre.1 - demi.1, th).max(cy0), pixel(centre.1 + demi.1, th).min(cy1));
    let (fx, fy) = (il as f64 / l, ih as f64 / h);
    // pas dans l'image pour un pixel de la toile, en virgule fixe (16 bits)
    let fixe = |v: f64| (v * 65536.0).round() as i64;
    let (dux, dvx) = (fixe(cos * fx), fixe(-sin * fy));
    let (lim_u, lim_v) = (fixe(il as f64), fixe(ih as f64));
    let demi_pixel = 32768;
    let o = t.make_mut_slice();
    for y in y0..y1 {
        let (rx, ry) = (x0 as f64 + 0.5 - centre.0, y as f64 + 0.5 - centre.1);
        let mut u = fixe((rx * cos + ry * sin + l / 2.0) * fx);
        let mut v = fixe((-rx * sin + ry * cos + h / 2.0) * fy);
        for p in &mut o[y * tl + x0..y * tl + x1.max(x0)] {
            if u >= 0 && v >= 0 && u < lim_u && v < lim_v {
                let (a, b) = ((u - demi_pixel).max(0), (v - demi_pixel).max(0));
                let (ax, by) = ((a >> 16) as usize, (b >> 16) as usize);
                let (fa, fb) = (((a >> 8) & 255) as u32, ((b >> 8) & 255) as u32);
                let (h0, b0) = (by * il * 3, (by + 1).min(ih - 1) * il * 3);
                let (g, d) = (ax * 3, (ax + 1).min(il - 1) * 3);
                let c = |k: usize| {
                    let haut = u32::from(source[h0 + g + k]) * (256 - fa) + u32::from(source[h0 + d + k]) * fa;
                    let bas = u32::from(source[b0 + g + k]) * (256 - fa) + u32::from(source[b0 + d + k]) * fa;
                    ((haut * (256 - fb) + bas * fb + 32768) >> 16) as u8
                };
                *p = Rgb8Pixel { r: c(0), g: c(1), b: c(2) };
            }
            u += dux;
            v += dvx;
        }
    }
}

/// Sinus et cosinus, exacts aux quarts de tour
fn exact(a: f64) -> (f64, f64) {
    match a {
        0.0 => (0.0, 1.0),
        90.0 => (1.0, 0.0),
        180.0 => (0.0, -1.0),
        270.0 => (-1.0, 0.0),
        _ => a.to_radians().sin_cos(),
    }
}

/// Tournée et réduite à cette taille exacte, par moyenne : nette dans une petite fenêtre
pub fn ajuster(i: &RgbImage, l: u32, h: u32, quarts: i32) -> RgbImage {
    use image::imageops::{rotate90, rotate180, rotate270, thumbnail};
    let (il, ih) = if quarts % 2 == 0 { (l, h) } else { (h, l) };
    let p = if i.dimensions() == (il, ih) { i.clone() } else { thumbnail(i, il.max(1), ih.max(1)) };
    match quarts.rem_euclid(4) {
        1 => rotate90(&p),
        2 => rotate180(&p),
        3 => rotate270(&p),
        _ => p,
    }
}
