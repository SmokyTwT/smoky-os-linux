//! La fenêtre : gestes, clavier, diaporama, présentation. Aucune minuterie quand rien ne bouge ; les images viennent du fil du
//! document et rien n'est redessiné si la fenêtre n'a rien de neuf à montrer.

use crate::atelier::{CARREAU_MAX, LARGEUR_MAX, taille_cible};
use crate::coeur::{self, Genre, Positions};
use crate::document::{Cle, Document, Nouvelle};
use crate::ecran::{self, Ecran, Eveil};
use crate::vue::{self, Pages, Photo, Point, Repere, Toile, Zone};
use image::RgbImage;
use slint::platform::Key;
use slint::winit_030::{EventResult, WinitWindowAccessor, winit::event::WindowEvent};
use slint::{ComponentHandle, Rgb8Pixel, Timer, TimerMode};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{animations_reduites, police_classique};
use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::rc::{Rc, Weak};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::{Duration, Instant};

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Fenetre, Pont, Projection, Theme};

const PAGE_MAX: u32 = 1600;
const CARREAU: u32 = 1024;
const _: () = assert!(CARREAU <= CARREAU_MAX);

fn ms(n: u64) -> Duration {
    Duration::from_millis(n)
}

/// Ce qui bouge tout seul
#[derive(Clone, Copy)]
enum Anim {
    Zoom { de: f64, a: f64, ancre: Point, repere: Repere, p: Point },
    Elan { de: Point, a: Point },
    /// La photo entière revient à sa place après un balayage trop court
    Retour { de: f64 },
    Rotation { de: f64 },
}

/// Deux doigts posés
#[derive(Clone, Copy)]
struct Pincement {
    /// Échelle au départ, et point pris entre les doigts
    depart: f64,
    prise: (Point, Repere),
    /// Dernière valeur annoncée par Slint, et vrai rapport entre l'écart des doigts et celui du départ
    annonce: f64,
    rapport: f64,
}

#[derive(Default)]
struct Doigt {
    /// Là où il s'est posé, et numéro du doigt (0 : souris ou stylet)
    pose: Point,
    numero: i32,
    dernier: Point,
    glisse: bool,
    /// Dernières positions, pour l'élan
    trace: Vec<(Instant, Point)>,
    /// Depuis quand il ne bouge plus
    immobile: Option<Instant>,
    /// Un pincement vient de finir : ce doigt déplace encore l'image, mais ne change pas de photo
    apres_pincement: bool,
    /// Ce toucher a mis le diaporama en pause
    pause: bool,
}

#[derive(Default)]
struct Ouvert {
    chemin: PathBuf,
    genre: Option<Genre>,
    voisins: Vec<PathBuf>,
    octets: u64,
    document: Option<Document>,
    /// Numéro du document : les images d'un autre arrivent trop tard
    numero: u64,
    /// Rien reçu encore : l'image précédente reste à l'écran
    attendu: bool,
    vectoriel: bool,
    photo: Photo,
    base: Option<(Cle, RgbImage)>,
    detail: Option<(Cle, RgbImage)>,
    /// La base, à la taille exacte de l'écran
    ajustee: Option<((u32, u32, i32), RgbImage)>,
    pages: Pages,
    /// Largeur en pixels pour laquelle les pages sont dessinées
    nette: u32,
    entieres: HashMap<usize, RgbImage>,
    carreaux: HashMap<Cle, RgbImage>,
    impossibles: HashSet<Cle>,
    voulues: Vec<Cle>,
}

#[derive(Default)]
struct Presentation {
    active: bool,
    page: usize,
    depart: usize,
    montree: usize,
    noir: bool,
    /// L'écran externe choisi ; reste vrai débranché : la page y revient
    externe: Option<Ecran>,
    branche: bool,
    images: HashMap<usize, (u32, RgbImage)>,
    debut: Option<Instant>,
}

const EN_PAUSE: &str = "Diaporama en pause : toucher la photo pour reprendre";

pub struct Interface {
    pub fenetre: Fenetre,
    o: RefCell<Ouvert>,
    pres: RefCell<Presentation>,
    projection: RefCell<Option<Projection>>,
    positions: RefCell<Positions>,
    rotations: RefCell<HashMap<PathBuf, i32>>,
    doigt: RefCell<Option<Doigt>>,
    pincement: Cell<Option<Pincement>>,
    dernier_toucher: Cell<Option<(Instant, Point)>>,
    anim: Cell<Option<(Instant, u64, Anim)>>,
    angle: Cell<f64>,
    diaporama: Cell<&'static str>,
    photos_restantes: Cell<usize>,
    plein_avant: Cell<bool>,
    oublie: Cell<bool>,
    focus_barre: Cell<bool>,
    active: Cell<bool>,
    calme: bool,
    fond: Rgb8Pixel,
    toile: RefCell<Option<Toile>>,
    pub duree_photo: Cell<Duration>,
    pub eveil: Eveil,
    ecrans_imposes: RefCell<Option<Vec<Ecran>>>,
    /// Lancés par les boutons ; remplacé dans les tests
    pub lances: RefCell<Vec<PathBuf>>,
    minuteries: Minuteries,
    envoi: Sender<(u64, Nouvelle)>,
    retours: Receiver<(u64, Nouvelle)>,
    claude: Rc<Assistant>,
}

#[derive(Default)]
struct Minuteries {
    message: Timer,
    barre: Timer,
    toucher: Timer,
    anim: Timer,
    nettete: Timer,
    position: Timer,
    diapo: Timer,
    grace: Timer,
    oubli: Timer,
    commandes: Timer,
    minute: Timer,
    cable: Timer,
    attente: Timer,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

impl Interface {
    pub fn nouvelle() -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Visionneuse", &fenetre);
        let theme = fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        let calme = animations_reduites();
        theme.set_calme(calme);
        let f = theme.get_bg();
        let (envoi, retours) = channel();
        let i = Rc::new(Interface {
            fenetre,
            o: RefCell::default(),
            pres: RefCell::default(),
            projection: RefCell::default(),
            positions: RefCell::new(Positions::nouvelles()),
            rotations: RefCell::default(),
            doigt: RefCell::default(),
            pincement: Cell::default(),
            dernier_toucher: Cell::default(),
            anim: Cell::default(),
            angle: Cell::default(),
            diaporama: Cell::new(""),
            photos_restantes: Cell::default(),
            plein_avant: Cell::default(),
            oublie: Cell::default(),
            focus_barre: Cell::default(),
            active: Cell::new(true),
            calme,
            fond: Rgb8Pixel { r: f.red(), g: f.green(), b: f.blue() },
            toile: RefCell::default(),
            duree_photo: Cell::new(ms(5000)),
            eveil: Eveil::default(),
            ecrans_imposes: RefCell::default(),
            lances: RefCell::default(),
            minuteries: Minuteries::default(),
            envoi,
            retours,
            claude,
        });
        i.brancher();
        i.cacher_bientot();
        ICI.set(Rc::downgrade(&i));
        Ok(i)
    }

    pub fn pont(&self) -> Pont<'_> {
        self.fenetre.global::<Pont>()
    }

    fn brancher(self: &Rc<Self>) {
        let p = self.pont();
        macro_rules! sur {
            ($on:ident, |$i:ident $(, $a:ident)*| $corps:expr) => {{
                let faible = Rc::downgrade(self);
                p.$on(move |$($a),*| {
                    let $i = faible.upgrade().expect("la fenêtre vit autant que l'interface");
                    $corps
                });
            }};
        }
        let pt = |x: f32, y: f32| (f64::from(x), f64::from(y));
        sur!(on_geometrie, |i| i.geometrie());
        sur!(on_focus_barre, |i, oui| i.focus_barre(oui));
        sur!(on_touche, |i, t, ctrl, maj| i.touche(&t, ctrl, maj));
        sur!(on_appui, |i, x, y, n| i.appui(pt(x, y), n));
        sur!(on_bouge, |i, x, y| i.bouge(pt(x, y)));
        sur!(on_leve, |i, x, y, n| i.leve(pt(x, y), n));
        sur!(on_annule, |i| i.annuler_geste());
        sur!(on_molette, |i, x, y, dx, dy, ctrl| i.molette(pt(x, y), f64::from(dx), f64::from(dy), ctrl));
        sur!(on_pince, |i, quoi, e, x, y| i.pince(quoi, f64::from(e), pt(x, y)));
        sur!(on_defiler_a, |i, f| i.defiler_a(f64::from(f)));
        sur!(on_fichier, |i, pas| i.voisin(pas));
        sur!(on_zoomer, |i, f| i.zoomer(f64::from(f)));
        sur!(on_aller, |i, t| i.aller(&t));
        sur!(on_presenter, |i, externe| i.presenter(externe));
        sur!(on_pivoter, |i| i.pivoter(1));
        sur!(on_diapo, |i| if i.diaporama.get() == "pause" { i.reprendre() } else { i.demarrer_diaporama() });
        sur!(on_arreter_diapo, |i| i.arreter_diaporama());
        sur!(on_dossier, |i| i.montrer_dossier());
        sur!(on_demander, |i| i.claude.ouvrir());
        sur!(on_corbeille, |i| i.corbeille());
        sur!(on_plein_ecran, |i| i.plein_ecran(!i.est_plein()));
        sur!(on_tourner, |i, pas| i.tourner(pas as isize));
        sur!(on_ecran_noir, |i| i.ecran_noir());
        // jamais détruit depuis son propre bouton
        sur!(on_finir, |i| {
            let f = Rc::downgrade(&i);
            Timer::single_shot(ms(0), move || _ = f.upgrade().map(|i| i.finir_presentation()));
        });
        let faible = Rc::downgrade(self);
        self.fenetre.window().on_close_requested(move || {
            if let Some(i) = faible.upgrade() {
                i.quitter();
            }
            slint::CloseRequestResponse::HideWindow
        });
        self.ecouter_focus(self.fenetre.window());
    }

    /// Une autre fenêtre ou l'écran verrouillé prend la main.
    fn ecouter_focus(self: &Rc<Self>, w: &slint::Window) {
        let faible = Rc::downgrade(self);
        w.on_winit_window_event(move |_, e| {
            if let (WindowEvent::Focused(oui), Some(i)) = (e, faible.upgrade()) {
                i.activer(*oui);
            }
            EventResult::Propagate
        });
    }

    fn plus_tard(self: &Rc<Self>, t: &Timer, d: Duration, f: impl Fn(&Rc<Self>) + 'static) {
        let faible = Rc::downgrade(self);
        t.start(TimerMode::SingleShot, d, move || _ = faible.upgrade().map(|i| f(&i)));
    }

    pub fn dire(self: &Rc<Self>, t: &str) {
        self.pont().set_message(t.into());
        self.plus_tard(&self.minuteries.message, ms(5000), |i| i.pont().set_message("".into()));
    }

    fn quitter(self: &Rc<Self>) {
        self.arreter_diaporama();
        self.finir_presentation();
        self.retenir();
        self.positions.borrow_mut().enregistrer();
        self.eveil.lacher();
        self.o.borrow_mut().document = None;
        self.claude.fermer();
        let _ = self.fenetre.hide();
        let _ = slint::quit_event_loop();
    }

    // ---------------------------------------------------------------- fichiers

    fn est_pdf(&self) -> bool {
        self.o.borrow().genre == Some(Genre::Pdf)
    }

    pub fn chemin(&self) -> PathBuf {
        self.o.borrow().chemin.clone()
    }

    pub fn charger(self: &Rc<Self>, p: &Path) {
        let Some(genre) = coeur::genre(p).filter(|_| p.is_file()) else {
            return self.dire("Fichier introuvable ou format non pris en charge");
        };
        self.retenir();
        self.figer();
        self.angle.set(0.0);
        self.pincement.set(None);
        {
            let mut o = self.o.borrow_mut();
            let numero = o.numero + 1;
            let (envoi, reveil) = (self.envoi.clone(), Self::reveil());
            let document = Document::ouvrir(p, [self.fond.r, self.fond.g, self.fond.b], move |n| {
                let _ = envoi.send((numero, n));
                reveil();
            });
            let photo = Photo { l: o.photo.l, h: o.photo.h, echelle: 1.0, quarts: self.rotations.borrow().get(p).copied().unwrap_or(0), ..Default::default() };
            let pages = Pages::nouvelles(Vec::new(), (o.pages.l, o.pages.h));
            *o = Ouvert {
                chemin: p.into(),
                genre: Some(genre),
                voisins: coeur::voisins(p),
                octets: p.metadata().map_or(0, |m| m.len()),
                document: Some(document),
                numero,
                attendu: true,
                photo,
                pages,
                ..Default::default()
            };
        }
        if genre == Genre::Pdf {
            self.arreter_diaporama();
            self.montrer_barre(true);
        } else {
            self.finir_presentation();
        }
        let p = self.pont();
        p.set_vide(false);
        p.set_pdf(genre == Genre::Pdf);
        p.set_pages_pretes(false);
        self.titrer();
        self.mesurer_vue();
        self.veiller();
    }

    fn reveil() -> impl Fn() + Send {
        || {
            let _ = slint::invoke_from_event_loop(|| {
                if let Some(i) = ICI.with_borrow(Weak::upgrade) {
                    i.traiter();
                }
            });
        }
    }

    /// Ce que le fil du document a rapporté
    pub fn traiter(self: &Rc<Self>) {
        let mut neuf = false;
        while let Ok((n, quoi)) = self.retours.try_recv() {
            if n != self.o.borrow().numero {
                continue;
            }
            neuf = true;
            match quoi {
                Nouvelle::Pdf(t) => self.pdf_ouvert(&t),
                Nouvelle::Photo { l, h, vectoriel } => {
                    let mut o = self.o.borrow_mut();
                    (o.photo.pl, o.photo.ph, o.vectoriel) = (f64::from(l), f64::from(h), vectoriel);
                }
                Nouvelle::Probleme(t) => self.probleme(&t),
                Nouvelle::Image(c, i) => self.recevoir(c, i),
            }
        }
        if neuf {
            self.titrer();
            self.peindre();
        }
    }

    fn probleme(self: &Rc<Self>, t: &str) {
        self.o.borrow_mut().attendu = false;
        if self.diaporama.get() == "lecture" {
            return self.photo_suivante(); // illisible : le diaporama la saute
        }
        self.dire(t);
    }

    fn recevoir(self: &Rc<Self>, c: Cle, i: Option<RgbImage>) {
        let Some(i) = i else {
            self.o.borrow_mut().impossibles.insert(c);
            match c {
                Cle::Photo(..) => self.probleme(crate::atelier::ILLISIBLE),
                Cle::Page(p, _) | Cle::Carreau(p, ..) => self.dire(&format!("La page {} ne peut pas être dessinée", p + 1)),
            }
            return;
        };
        if self.pres.borrow().active {
            if let Cle::Page(p, l) = c {
                self.pres.borrow_mut().images.insert(p as usize, (l, i));
            }
            return;
        }
        let mut o = self.o.borrow_mut();
        o.attendu = false;
        match c {
            Cle::Photo(..) if o.base.is_none() => {
                o.base = Some((c, i));
                drop(o);
                self.armer_diaporama();
            }
            Cle::Photo(..) => o.detail = Some((c, i)),
            Cle::Page(p, _) => _ = o.entieres.insert(p as usize, i),
            Cle::Carreau(..) => _ = o.carreaux.insert(c, i),
        }
    }

    fn titrer(&self) {
        let (o, p) = (self.o.borrow(), self.pont());
        let taille = coeur::taille_lisible(o.octets);
        let infos = if o.genre == Some(Genre::Pdf) {
            let n = o.pages.nombre();
            if n == 0 { taille } else { format!("Page {} / {n} · {n} page{} · {taille}", o.pages.courante() + 1, if n > 1 { "s" } else { "" }) }
        } else {
            let rang = o.voisins.iter().position(|v| *v == o.chemin).map_or(0, |i| i + 1);
            let place = if o.voisins.len() > 1 { format!("{rang} / {} · ", o.voisins.len()) } else { String::new() };
            if o.photo.pl > 0.0 { format!("{place}{} × {} px · {taille}", o.photo.pl, o.photo.ph) } else { format!("{place}{taille}") }
        };
        p.set_nom(coeur::nom(&o.chemin).into());
        p.set_infos(infos.into());
        p.set_plusieurs(o.voisins.len() > 1);
        p.set_plusieurs_photos(photos(&o.voisins) > 1);
    }

    /// Fichier voisin, en boucle, sans ceux supprimés entre-temps
    fn chercher_voisin(&self, pas: isize, accepte: impl Fn(&Path) -> bool) -> Option<PathBuf> {
        let o = self.o.borrow();
        let n = o.voisins.len() as isize;
        let ici = o.voisins.iter().position(|v| *v == o.chemin).map_or(-1, |i| i as isize);
        (1..n).map(|i| &o.voisins[(ici + pas * i).rem_euclid(n) as usize]).find(|v| v.is_file() && accepte(v)).cloned()
    }

    pub fn voisin(self: &Rc<Self>, pas: i32) {
        if let Some(v) = self.chercher_voisin(pas as isize, |_| true) {
            self.charger(&v);
        }
    }

    fn montrer_dossier(self: &Rc<Self>) {
        let d = self.o.borrow().chemin.parent().map(Path::to_path_buf).unwrap_or_default();
        if self.ecrans_imposes.borrow().is_some() {
            return self.lances.borrow_mut().push(d);
        }
        match Command::new("smoky-fichiers").arg(&d).spawn() {
            Ok(mut p) => _ = std::thread::spawn(move || p.wait()),
            Err(_) => self.dire("SMOKY Fichiers ne s'ouvre pas"),
        }
    }

    pub fn corbeille(self: &Rc<Self>) {
        let victime = self.chemin();
        let suivant = self.chercher_voisin(1, |_| true);
        if victime.as_os_str().is_empty() {
            return;
        }
        if let Err(e) = coeur::jeter(&victime) {
            return self.dire(&format!("Impossible : {e}"));
        }
        self.dire(&format!("« {} » mis à la corbeille", coeur::nom(&victime)));
        match suivant {
            Some(s) => self.charger(&s),
            None => self.quitter(),
        }
    }

    // ---------------------------------------------------------------- mise en page

    fn k(&self) -> f64 {
        f64::from(self.fenetre.window().scale_factor())
    }

    fn geometrie(self: &Rc<Self>) {
        self.mesurer_vue();
        self.peindre();
    }

    /// Place du haut des pages : sous la barre
    fn haut_vue(&self) -> f64 {
        if self.pont().get_barre() { f64::from(self.fenetre.get_hauteur_barre()) } else { 0.0 }
    }

    fn mesurer_vue(self: &Rc<Self>) {
        let (haut, t, k) = (self.haut_vue(), self.fenetre.window().size(), self.k());
        let mut o = self.o.borrow_mut();
        let (l, h) = (f64::from(t.width) / k, f64::from(t.height) / k);
        (o.photo.l, o.photo.h) = (l, h);
        o.photo.deplacer(0.0, 0.0);
        let h = (h - haut).max(1.0);
        if (o.pages.l, o.pages.h) != (l, h) {
            o.pages.redimensionner(l, h);
            drop(o);
            self.rendre_net(ms(200));
        }
    }

    /// Une fois le geste fini : à la taille de l'écran, au pixel près
    fn rendre_net(self: &Rc<Self>, dans: Duration) {
        self.plus_tard(&self.minuteries.nettete, dans, |i| {
            if i.pincement.get().is_some() || i.anim.get().is_some_and(|a| matches!(a.2, Anim::Zoom { .. })) {
                return i.rendre_net(ms(200));
            }
            let k = i.k();
            {
                let mut o = i.o.borrow_mut();
                let n = ((o.pages.largeur() * k).round() as u32).clamp(1, LARGEUR_MAX);
                if n != o.nette {
                    o.nette = n;
                    o.carreaux.clear();
                }
            }
            i.peindre();
        });
    }

    fn pdf_ouvert(self: &Rc<Self>, tailles: &[(f32, f32)]) {
        let reprise = self.positions.borrow().lire(&self.chemin(), tailles.len());
        let k = self.k();
        {
            let mut o = self.o.borrow_mut();
            let rapports = tailles.iter().map(|t| f64::from(t.1) / f64::from(t.0)).collect();
            o.pages = Pages::nouvelles(rapports, (o.pages.l, o.pages.h));
            o.nette = ((o.pages.largeur() * k).round() as u32).max(1);
            o.attendu = false;
            if let Some((p, y)) = reprise {
                let x = -o.pages.marge() / o.pages.largeur();
                o.pages.placer((p, x, y), (0.0, 0.0));
            }
        }
        self.pont().set_pages_pretes(true);
        if let Some((p, _)) = reprise.filter(|r| r.0 > 0) {
            self.dire(&format!("Reprise à la page {}", p + 1));
        }
        self.veiller();
    }

    fn retenir(&self) {
        let o = self.o.borrow();
        if o.genre == Some(Genre::Pdf) && o.pages.nombre() > 0 {
            let r = o.pages.repere((0.0, 0.0));
            self.positions.borrow_mut().noter(&o.chemin, r.0, r.2);
        }
    }

    /// Les pages ont bougé : page notée après 3 s sans mouvement.
    fn defile(self: &Rc<Self>) {
        self.plus_tard(&self.minuteries.position, ms(3000), |i| {
            i.vivant();
            i.retenir();
            i.positions.borrow_mut().enregistrer();
        });
        self.titrer();
        self.peindre();
    }

    pub fn aller(self: &Rc<Self>, t: &str) {
        self.fenetre.invoke_prendre_focus();
        let n = self.o.borrow().pages.nombre();
        if let Some(p) = t.trim().parse::<usize>().ok().filter(|p| (1..=n).contains(p)) {
            self.montrer_page(p - 1);
        }
    }

    fn montrer_page(self: &Rc<Self>, p: usize) {
        self.figer();
        {
            let mut o = self.o.borrow_mut();
            let x = o.pages.repere((0.0, 0.0)).1;
            o.pages.placer((p, x, 0.0), (0.0, 0.0));
        }
        self.defile();
    }

    fn defiler_a(self: &Rc<Self>, f: f64) {
        self.figer();
        {
            let mut o = self.o.borrow_mut();
            o.pages.y = o.pages.course().1 * f;
        }
        self.defile();
    }

    // ---------------------------------------------------------------- dessin

    /// Compose la fenêtre avec ce qui est prêt, puis demande ce qui manque.
    pub fn peindre(self: &Rc<Self>) {
        if self.pres.borrow().active {
            return self.peindre_presentation();
        }
        self.vouloir();
        let k = self.k();
        let t = self.fenetre.window().size();
        let mut o = self.o.borrow_mut();
        if o.attendu || t.width == 0 || t.height == 0 {
            return;
        }
        let mut toile = self.toile_vierge(t.width, t.height);
        if o.genre == Some(Genre::Pdf) {
            self.poser_pages(&o, &mut toile, k);
            let (c, v) = (o.pages.course().1, o.pages.h);
            let p = self.pont();
            p.set_ascenseur_haut(if c > 0.0 { (o.pages.y / c) as f32 } else { 0.0 });
            p.set_ascenseur_taille((v / (c + v)) as f32);
            p.set_zoom(format!("{:.0} %", o.pages.zoom * 100.0).into());
            // une page visible sans aucune image : dit après un quart de seconde
            let nues = o.pages.nombre() > 0 && o.pages.visibles(0.0).any(|i| !o.entieres.contains_key(&i) && !o.impossibles.iter().any(|c| matches!(c, Cle::Page(p, _) if *p as usize == i)));
            drop(o);
            self.faire_attendre(nues);
        } else {
            self.poser_photo(&mut o, &mut toile, k);
            drop(o);
            self.faire_attendre(false);
        }
        self.montrer(toile);
    }

    fn faire_attendre(self: &Rc<Self>, oui: bool) {
        if !oui {
            self.minuteries.attente.stop();
            self.pont().set_attente("".into());
        } else if !self.minuteries.attente.running() && self.pont().get_attente().is_empty() {
            self.plus_tard(&self.minuteries.attente, ms(250), |i| i.pont().set_attente("Dessin de la page…".into()));
        }
    }

    fn toile_vierge(&self, l: u32, h: u32) -> Toile {
        let mut t = self.toile.take().filter(|t| t.width() == l && t.height() == h).unwrap_or_else(|| Toile::new(l, h));
        t.make_mut_slice().fill(self.fond);
        t
    }

    /// L'image remplacée est rendue par Slint : elle servira au dessin suivant.
    fn montrer(&self, t: Toile) {
        let p = self.pont();
        let ancienne = p.get_toile().to_rgb8();
        p.set_toile(slint::Image::from_rgb8(t));
        *self.toile.borrow_mut() = ancienne;
    }

    fn poser_pages(&self, o: &Ouvert, toile: &mut Toile, k: f64) {
        let blanc = Rgb8Pixel { r: 255, g: 255, b: 255 };
        let (g, haut) = (&o.pages, self.haut_vue());
        let cadre = Zone { x: 0.0, y: haut * k, l: g.l * k, h: g.h * k };
        for i in g.visibles(0.0) {
            let z = Zone { x: (g.marge() - g.x) * k, y: (haut + g.haut(i) - g.y) * k, l: g.largeur() * k, h: g.hauteur(i) * k };
            let vue = Zone { y: z.y.max(cadre.y), h: z.y + z.h - z.y.max(cadre.y), ..z };
            vue::remplir(toile, vue, blanc);
            if let Some(im) = o.entieres.get(&i) {
                vue::poser(toile, im, z, cadre, 0.0);
            }
            if o.carreaux.is_empty() {
                continue;
            }
            // carreaux nets par-dessus : pendant un geste, ils s'étirent avec la page
            for (c, im) in &o.carreaux {
                if let Cle::Carreau(p, large, x, y, l, h) = *c
                    && p as usize == i
                {
                    let e = z.l / f64::from(large);
                    let [x, y, l, h] = [x, y, l, h].map(|n| f64::from(n) * e);
                    // bords communs arrondis au même pixel
                    let (x0, y0) = ((z.x.round() + x).round(), (z.y.round() + y).round());
                    let (x1, y1) = ((z.x.round() + x + l).round(), (z.y.round() + y + h).round());
                    vue::poser(toile, im, Zone { x: x0, y: y0, l: x1 - x0, h: y1 - y0 }, cadre, 0.0);
                }
            }
        }
    }

    fn poser_photo(&self, o: &mut Ouvert, toile: &mut Toile, k: f64) {
        let ((x, y), (l, h)) = (o.photo.coin(), o.photo.dessinee());
        let z = Zone { x: x * k, y: y * k, l: l * k, h: h * k };
        let cadre = Zone { x: 0.0, y: 0.0, l: f64::from(toile.width()), h: f64::from(toile.height()) };
        let Some((_, base)) = &o.base else { return };
        let angle = self.angle.get();
        let (tl, th) = (z.l.round().max(1.0) as u32, z.h.round().max(1.0) as u32);
        let q = o.photo.quarts;
        let (bl, bh) = if q % 2 == 0 { base.dimensions() } else { (base.height(), base.width()) };
        if angle == 0.0 && o.photo.echelle == 1.0 && tl <= bl && th <= bh {
            if o.ajustee.as_ref().is_none_or(|a| a.0 != (tl, th, q)) {
                o.ajustee = Some(((tl, th, q), vue::ajuster(base, tl, th, q)));
            }
            if let Some((_, a)) = &o.ajustee {
                return vue::poser(toile, a, z, cadre, 0.0);
            }
        }
        let im = o.detail.as_ref().map_or(base, |d| &d.1);
        vue::poser(toile, im, z, cadre, 90.0 * f64::from(q) + angle);
    }

    /// Ce qu'il manque à l'écran, le plus pressé d'abord. Rien de nouveau pendant un geste : ce serait à refaire à la fin.
    fn vouloir(self: &Rc<Self>) {
        let en_geste = self.pincement.get().is_some();
        let k = self.k();
        let cote = self.cote_ecran();
        let mut o = self.o.borrow_mut();
        let mut v = Vec::new();
        match o.genre {
            Some(Genre::Photo) if o.photo.pl > 0.0 => {
                let (pl, ph) = (o.photo.pl as u32, o.photo.ph as u32);
                let cible = |zoom| {
                    let (l, h) = taille_cible(pl, ph, cote, zoom, o.vectoriel);
                    Cle::Photo(l, h)
                };
                let base = cible(1.0);
                // « palier » : 2, 4 ou 8 ; libéré dès qu'on revient à la vue entière
                let palier = if o.photo.agrandie() { 2f64.powf((o.photo.echelle.log2() - 0.001).ceil()).min(8.0) } else { 1.0 };
                let fin = cible(palier);
                if palier == 1.0 {
                    o.detail = None;
                }
                if o.base.is_none() {
                    v.push(base);
                } else if fin != base && !en_geste && o.detail.as_ref().is_none_or(|d| d.0 != fin) {
                    v.push(fin);
                }
            }
            Some(Genre::Pdf) if o.pages.nombre() > 0 && !en_geste => {
                let large = o.nette;
                let entiere = large.min(PAGE_MAX);
                let autour = o.pages.visibles(o.pages.h * 2.0);
                o.entieres.retain(|i, _| autour.contains(i));
                let visibles = o.pages.visibles(0.0);
                let a_jour = |o: &Ouvert, i: usize| {
                    let voulue = crate::atelier::taille_page(entiere, o.pages.rapport(i)).0;
                    o.entieres.get(&i).is_some_and(|im| im.width() == voulue)
                };
                v.extend(visibles.clone().filter(|i| !a_jour(&o, *i)).map(|i| Cle::Page(i as u32, entiere)));
                if large > PAGE_MAX && f64::from(large) == (o.pages.largeur() * k).round() {
                    let mut utiles = HashSet::new();
                    for i in visibles.clone() {
                        for c in carreaux_visibles(&o.pages, i, large) {
                            utiles.insert(c);
                            if !o.carreaux.contains_key(&c) {
                                v.push(c);
                            }
                        }
                    }
                    o.carreaux.retain(|c, _| utiles.contains(c));
                } else if large <= PAGE_MAX {
                    o.carreaux.clear();
                }
                let mut loin: Vec<usize> = autour.filter(|i| !visibles.contains(i) && !a_jour(&o, *i)).collect();
                loin.sort_by_key(|i| (i.abs_diff(visibles.start), *i < visibles.start));
                v.extend(loin.into_iter().map(|i| Cle::Page(i as u32, entiere)));
            }
            _ => {}
        }
        v.retain(|c| !o.impossibles.contains(c));
        self.commander(&mut o, v);
    }

    fn commander(&self, o: &mut Ouvert, v: Vec<Cle>) {
        if let Some(d) = &o.document {
            d.vouloir(v.clone());
        }
        o.voulues = v;
    }

    /// Quelque chose est demandé et pas encore là
    pub fn au_travail(&self) -> bool {
        let o = self.o.borrow();
        o.attendu || !o.voulues.is_empty() || self.anim.get().is_some() || self.minuteries.nettete.running()
    }

    /// Grand côté de l'écran, en pixels
    fn cote_ecran(&self) -> f64 {
        let e = self.ecrans();
        let t = self.fenetre.window().size();
        f64::from(e.iter().map(|e| e.l.max(e.h)).max().unwrap_or(0).max(t.width).max(t.height))
    }

    // ---------------------------------------------------------------- mouvement

    /// Un nouveau geste reprend la main tout de suite.
    fn figer(&self) {
        if let Some((_, _, Anim::Rotation { .. })) = self.anim.get() {
            self.angle.set(0.0);
        }
        self.anim.set(None);
        self.minuteries.anim.stop();
        self.o.borrow_mut().photo.glisse = 0.0;
    }

    fn animer(self: &Rc<Self>, duree: u64, a: Anim) {
        let duree = if self.calme && !matches!(a, Anim::Elan { .. }) { 0 } else { duree };
        self.anim.set(Some((Instant::now(), duree, a)));
        let faible = Rc::downgrade(self);
        self.minuteries.anim.start(TimerMode::Repeated, ms(8), move || _ = faible.upgrade().map(|i| i.avancer()));
    }

    fn avancer(self: &Rc<Self>) {
        let Some((debut, duree, a)) = self.anim.get() else { return self.minuteries.anim.stop() };
        let t = if duree == 0 { 1.0 } else { (debut.elapsed().as_secs_f64() * 1000.0 / duree as f64).min(1.0) };
        let e = 1.0 - (1.0 - t).powi(3); // départ vif, fin douce
        let entre = |a: f64, b: f64| a + (b - a) * e;
        if t >= 1.0 {
            self.anim.set(None);
            self.minuteries.anim.stop();
        }
        let pdf = self.est_pdf();
        {
            let mut o = self.o.borrow_mut();
            match a {
                Anim::Zoom { de, a, ancre, repere, p } => {
                    if pdf { o.pages.zoomer(entre(de, a), repere, p) } else { o.photo.placer(entre(de, a), ancre, p) }
                }
                Anim::Elan { de, a } => {
                    let (x, y) = (entre(de.0, a.0), entre(de.1, a.1));
                    if pdf { (o.pages.x, o.pages.y) = (x, y) } else { (o.photo.x, o.photo.y) = (x, y) }
                }
                Anim::Retour { de } => o.photo.glisse = entre(de, 0.0),
                Anim::Rotation { de } => self.angle.set(if t >= 1.0 { 0.0 } else { entre(de, 0.0) }),
            }
        }
        if matches!(a, Anim::Zoom { .. }) {
            self.rendre_net(ms(200));
        }
        if pdf { self.defile() } else { self.peindre() }
    }

    /// Point de la vue : les pages commencent sous la barre
    fn dans_vue(&self, p: Point) -> Point {
        if self.est_pdf() { (p.0, p.1 - self.haut_vue()) } else { p }
    }

    fn echelle(&self) -> f64 {
        let o = self.o.borrow();
        if o.genre == Some(Genre::Pdf) { o.pages.zoom } else { o.photo.echelle }
    }

    fn prise(&self, p: Point) -> (Point, Repere) {
        let o = self.o.borrow();
        let r = if o.genre == Some(Genre::Pdf) && o.pages.nombre() > 0 { o.pages.repere(p) } else { (0, 0.0, 0.0) };
        (o.photo.ancre(p), r)
    }

    fn zoom_ancre(self: &Rc<Self>, echelle: f64, (ancre, repere): (Point, Repere), p: Point) {
        let pdf = self.est_pdf();
        {
            let mut o = self.o.borrow_mut();
            if pdf { o.pages.zoomer(echelle, repere, p) } else { o.photo.placer(echelle, ancre, p) }
        }
        if pdf {
            self.rendre_net(ms(200));
            self.defile();
        } else {
            self.peindre();
        }
    }

    fn zoom_vers(self: &Rc<Self>, a: f64, p: Point) {
        self.figer();
        let (ancre, repere) = self.prise(p);
        self.animer(250, Anim::Zoom { de: self.echelle(), a, ancre, repere, p });
    }

    fn milieu(&self) -> Point {
        let o = self.o.borrow();
        if o.genre == Some(Genre::Pdf) { (o.pages.l / 2.0, o.pages.h / 2.0) } else { (o.photo.l / 2.0, o.photo.h / 2.0) }
    }

    pub fn zoomer(self: &Rc<Self>, f: f64) {
        self.figer();
        let m = self.milieu();
        self.zoom_ancre(self.echelle() * f, self.prise(m), m);
    }

    fn deplacer(self: &Rc<Self>, dx: f64, dy: f64) {
        if self.est_pdf() {
            self.o.borrow_mut().pages.deplacer(dx, dy);
            self.defile();
        } else {
            self.o.borrow_mut().photo.deplacer(dx, dy);
            self.peindre();
        }
    }

    // ---------------------------------------------------------------- doigts, stylet et souris

    pub fn appui(self: &Rc<Self>, p: Point, numero: i32) {
        self.figer();
        let lecture = self.diaporama.get() == "lecture";
        if lecture {
            self.mettre_en_pause();
        }
        *self.doigt.borrow_mut() = Some(Doigt {
            pose: p,
            dernier: p,
            numero,
            trace: vec![(Instant::now(), p)],
            apres_pincement: self.pincement.get().is_some(),
            pause: lecture,
            ..Default::default()
        });
        self.pincement.set(None);
    }

    pub fn bouge(self: &Rc<Self>, p: Point) {
        let (dx, dy) = {
            let mut d = self.doigt.borrow_mut();
            let Some(d) = d.as_mut() else { return };
            if !d.glisse {
                if (p.0 - d.pose.0).hypot(p.1 - d.pose.1) < 10.0 {
                    return;
                }
                d.glisse = true; // pris au seuil du geste : pas de saut
                d.dernier = p;
            }
            let delta = (p.0 - d.dernier.0, p.1 - d.dernier.1);
            d.dernier = p;
            let m = Instant::now();
            // au moins une position d'avant, même si un dessin a pris plus de temps que ça
            let vieux = d.trace.iter().filter(|t| m.duration_since(t.0) >= ms(80)).count().min(d.trace.len() - 1);
            d.trace.drain(..vieux);
            d.trace.push((m, p));
            delta
        };
        if self.pres.borrow().active {
            return;
        }
        let (agrandie, seule) = {
            let o = self.o.borrow();
            (o.photo.agrandie() || o.genre == Some(Genre::Pdf), o.voisins.len() < 2)
        };
        if agrandie {
            self.deplacer(-dx, -dy);
        } else if !seule && !self.doigt.borrow().as_ref().is_some_and(|d| d.apres_pincement) {
            self.o.borrow_mut().photo.glisse += dx;
            self.peindre();
        }
        if let Some(d) = self.doigt.borrow_mut().as_mut() {
            d.immobile = Some(Instant::now()); // compté une fois le mouvement dessiné : une image lente n'est pas un arrêt du doigt
        }
    }

    pub fn leve(self: &Rc<Self>, p: Point, numero: i32) {
        let Some(d) = self.doigt.take() else { return };
        if numero != d.numero {
            // Slint relâche le premier doigt quand le second se pose : un pincement commence, ce n'est pas un doigt levé
            self.o.borrow_mut().photo.glisse = 0.0;
            return self.peindre();
        }
        if !d.glisse {
            if !d.apres_pincement {
                self.toucher(p, d.pause);
            }
            return;
        }
        if self.pres.borrow().active {
            let (dx, dy) = (p.0 - d.pose.0, p.1 - d.pose.1);
            if dx.abs() > 60.0 && dx.abs() > dy.abs() {
                self.tourner(if dx < 0.0 { 1 } else { -1 });
            }
            return;
        }
        // vitesse en points par seconde, si le doigt se lève en plein mouvement
        let vitesse = match (d.trace.first(), d.trace.last()) {
            (Some(a), Some(b)) if d.immobile.is_some_and(|i| i.elapsed() < ms(60)) && b.0 > a.0 => {
                let t = b.0.duration_since(a.0).as_secs_f64().max(0.008);
                ((b.1.0 - a.1.0) / t, (b.1.1 - a.1.1) / t)
            }
            _ => (0.0, 0.0),
        };
        let (pdf, agrandie, glisse) = {
            let o = self.o.borrow();
            (o.genre == Some(Genre::Pdf), o.photo.agrandie(), o.photo.glisse)
        };
        if pdf || agrandie {
            if vitesse.0.hypot(vitesse.1) > 80.0 {
                let o = self.o.borrow();
                let (de, c, portee) = if pdf { ((o.pages.x, o.pages.y), o.pages.course(), 0.35) } else { ((o.photo.x, o.photo.y), o.photo.course(), 0.2) };
                drop(o);
                let a = (vue::borner(de.0 - vitesse.0 * portee, c.0), vue::borner(de.1 - vitesse.1 * portee, c.1));
                self.animer(if pdf { 1000 } else { 600 }, Anim::Elan { de, a });
            }
            return;
        }
        let seuil = if vitesse.0.abs() > 800.0 && vitesse.0 * glisse > 0.0 { 30.0 } else { 80.0 };
        if glisse < -seuil {
            self.voisin(1);
        } else if glisse > seuil {
            self.voisin(-1);
        } else if glisse != 0.0 {
            self.animer(150, Anim::Retour { de: glisse });
        }
    }

    fn annuler_geste(self: &Rc<Self>) {
        self.doigt.take();
        self.o.borrow_mut().photo.glisse = 0.0;
        self.peindre();
    }

    fn toucher(self: &Rc<Self>, p: Point, vient_de_mettre_en_pause: bool) {
        if self.pres.borrow().active {
            if self.pres.borrow().noir {
                self.ecran_noir();
            } else if self.pont().get_commandes() {
                self.pont().set_commandes(false);
            } else {
                self.montrer_commandes();
            }
            return;
        }
        let double = self.dernier_toucher.take().is_some_and(|(t, q)| t.elapsed() < ms(400) && (p.0 - q.0).hypot(p.1 - q.1) < 40.0);
        if double {
            self.minuteries.toucher.stop();
            let v = self.dans_vue(p);
            let grand = self.echelle();
            if self.est_pdf() {
                self.zoom_vers(if grand > 1.05 { 1.0 } else { 1.8 }, v);
            } else if self.o.borrow().base.is_some() {
                self.zoom_vers(if grand > 1.01 { 1.0 } else { 2.5 }, v);
            }
            return;
        }
        self.dernier_toucher.set(Some((Instant::now(), p)));
        if vient_de_mettre_en_pause || self.est_pdf() {
            return;
        }
        // un double toucher n'est pas un toucher
        self.plus_tard(&self.minuteries.toucher, ms(400), |i| {
            if i.diaporama.get() == "pause" {
                i.reprendre();
            } else {
                i.minuteries.barre.stop();
                i.montrer_barre(!i.pont().get_barre());
            }
        });
    }

    pub fn pince(self: &Rc<Self>, quoi: i32, echelle: f64, p: Point) {
        let p = self.dans_vue(p);
        match quoi {
            0 => {
                self.mettre_en_pause();
                self.doigt.take();
                self.figer();
                self.pincement.set(Some(Pincement { depart: self.echelle(), prise: self.prise(p), annonce: echelle, rapport: echelle }));
            }
            1 => {
                // deux doigts qui se déplacent ensemble : l'image suit
                if let Some(mut q) = self.pincement.get() {
                    // Slint 1.19 multiplie entre eux des écarts qu'il faut additionner : doigts 4 fois plus loin, il annonce 11
                    q.rapport += echelle / q.annonce.max(1e-6) - 1.0;
                    q.annonce = echelle;
                    self.pincement.set(Some(q));
                    self.zoom_ancre(q.depart * q.rapport, q.prise, p);
                }
            }
            _ => {
                // le doigt resté posé est annoncé juste après, dans le même geste
                let f = Rc::downgrade(self);
                Timer::single_shot(ms(0), move || {
                    if let Some(i) = f.upgrade() {
                        i.pincement.set(None);
                        i.peindre();
                    }
                });
            }
        }
    }

    pub fn molette(self: &Rc<Self>, p: Point, dx: f64, dy: f64, ctrl: bool) {
        if self.pres.borrow().active || self.pont().get_vide() {
            return;
        }
        self.figer();
        if !self.est_pdf() || ctrl {
            self.mettre_en_pause();
            let v = self.dans_vue(p);
            self.zoom_ancre(self.echelle() * 1.15f64.powf(dy / 60.0), self.prise(v), v);
        } else {
            self.deplacer(-dx * 1.5, -dy * 1.5);
        }
    }

    // ---------------------------------------------------------------- clavier

    /// Vrai : la touche a servi.
    pub fn touche(self: &Rc<Self>, t: &str, ctrl: bool, maj: bool) -> bool {
        let est = |k: Key| t == slint::SharedString::from(k).as_str();
        if est(Key::Tab) || est(Key::Backtab) {
            if !self.pres.borrow().active {
                self.minuteries.barre.stop();
                self.montrer_barre(true); // le focus entre dans la barre : elle revient
            }
            return false;
        }
        if ctrl && t != "0" && t != "+" && t != "-" && t != "=" {
            return false;
        }
        let presente = self.pres.borrow().active;
        let pdf = self.est_pdf();
        let c = t.to_lowercase();
        if est(Key::RightArrow) {
            self.fleche(1.0, 0.0);
        } else if est(Key::LeftArrow) {
            self.fleche(-1.0, 0.0);
        } else if est(Key::DownArrow) {
            self.fleche(0.0, 1.0);
        } else if est(Key::UpArrow) {
            self.fleche(0.0, -1.0);
        } else if est(Key::PageDown) {
            self.avancer_de(1);
        } else if est(Key::PageUp) || est(Key::Backspace) {
            self.avancer_de(-1);
        } else if t == " " {
            match self.diaporama.get() {
                "lecture" => self.mettre_en_pause(),
                "pause" => self.reprendre(),
                _ => self.avancer_de(1),
            }
        } else if est(Key::Home) && pdf {
            if presente { self.presenter_page(0) } else { self.defiler_a(0.0) }
        } else if est(Key::End) && pdf {
            if presente { self.presenter_page(usize::MAX) } else { self.defiler_a(1.0) }
        } else if est(Key::F5) {
            match (presente, pdf, self.diaporama.get()) {
                (true, ..) => self.finir_presentation(),
                (_, true, _) => self.presenter(true),
                (_, _, "") => self.demarrer_diaporama(),
                _ => self.arreter_diaporama(),
            }
        } else if est(Key::Escape) {
            self.echapper();
        } else if presente && ["b", ".", ":"].contains(&c.as_str()) {
            // une télécommande envoie la touche « . » d'un clavier américain, qui écrit « : » en français
            self.ecran_noir();
        } else if presente {
            return false;
        } else if est(Key::F11) {
            self.plein_ecran(!self.est_plein());
        } else if ["+", "="].contains(&t) {
            self.zoomer(if pdf { 1.2 } else { 1.4 });
        } else if t == "-" {
            self.zoomer(1.0 / if pdf { 1.2 } else { 1.4 });
        } else if t == "0" || (ctrl && t == "à") {
            self.zoom_vers(1.0, self.milieu());
        } else if c == "r" && !pdf {
            self.pivoter(if maj { -1 } else { 1 });
        } else {
            return false;
        }
        true
    }

    /// Photo voisine, ou déplacement dans l'image (la page) agrandie
    fn fleche(self: &Rc<Self>, dx: f64, dy: f64) {
        if self.pres.borrow().active {
            return self.tourner((dx + dy) as isize);
        }
        let (agrandie, l, h, large) = {
            let o = self.o.borrow();
            (o.photo.agrandie(), o.photo.l, o.photo.h, o.pages.course().0 > 1.0)
        };
        if self.est_pdf() {
            self.figer();
            if dy != 0.0 {
                self.deplacer(0.0, dy * 80.0);
            } else if large {
                self.deplacer(dx * 80.0, 0.0);
            } else {
                self.voisin(dx as i32);
            }
        } else if agrandie {
            self.figer();
            self.deplacer(dx * l * 0.15, dy * h * 0.15);
        } else if dx != 0.0 {
            self.voisin(dx as i32);
        }
    }

    fn avancer_de(self: &Rc<Self>, pas: i32) {
        if self.pres.borrow().active {
            self.tourner(pas as isize);
        } else if self.est_pdf() {
            self.figer();
            let h = self.o.borrow().pages.h;
            self.deplacer(0.0, f64::from(pas) * h * 0.9);
        } else {
            self.voisin(pas);
        }
    }

    /// Du plus récent au plus général : rien ne se ferme par surprise.
    fn echapper(self: &Rc<Self>) {
        if self.pres.borrow().active {
            self.finir_presentation();
        } else if !self.diaporama.get().is_empty() {
            self.arreter_diaporama();
        } else if self.est_plein() {
            self.plein_ecran(false);
        } else {
            self.quitter();
        }
    }

    pub fn pivoter(self: &Rc<Self>, quarts: i32) {
        if self.est_pdf() || self.o.borrow().photo.pl == 0.0 {
            return;
        }
        self.figer();
        {
            let mut o = self.o.borrow_mut();
            o.photo.remettre();
            o.photo.quarts = (o.photo.quarts + quarts).rem_euclid(4);
            self.rotations.borrow_mut().insert(o.chemin.clone(), o.photo.quarts);
        }
        self.angle.set(-90.0 * f64::from(quarts));
        self.animer(250, Anim::Rotation { de: -90.0 * f64::from(quarts) });
        self.peindre();
    }

    // ---------------------------------------------------------------- barre et plein écran

    fn focus_barre(self: &Rc<Self>, oui: bool) {
        self.focus_barre.set(oui);
        if oui && !self.pres.borrow().active {
            self.minuteries.barre.stop();
            self.montrer_barre(true);
        }
    }

    fn montrer_barre(self: &Rc<Self>, oui: bool) {
        if self.pont().get_barre() == oui {
            return;
        }
        self.pont().set_barre(oui);
        if !oui {
            self.fenetre.invoke_prendre_focus(); // jamais le focus sur un bouton hors de l'écran
        }
        self.mesurer_vue();
    }

    fn cacher_bientot(self: &Rc<Self>) {
        self.plus_tard(&self.minuteries.barre, ms(3500), |i| {
            // un PDF n'a pas de toucher pour rappeler la barre
            if !i.est_pdf() && !i.pont().get_vide() && !i.focus_barre.get() && i.diaporama.get() != "pause" {
                i.montrer_barre(false);
            }
        });
    }

    pub fn est_plein(&self) -> bool {
        self.pont().get_plein()
    }

    fn plein_ecran(self: &Rc<Self>, oui: bool) {
        self.pont().set_plein(oui);
        self.fenetre.window().set_fullscreen(oui);
        self.veiller();
    }

    // ---------------------------------------------------------------- écran gardé allumé

    /// Diaporama, présentation, PDF lu en plein écran. Celui-ci est rendu si une autre fenêtre (ou le verrouillage) prend la main, et
    /// après une heure sans tourner de page : une tablette oubliée s'éteint.
    fn veiller(self: &Rc<Self>) {
        let lecture_entiere = self.est_pdf() && self.est_plein() && self.active.get() && self.o.borrow().pages.nombre() > 0;
        if lecture_entiere {
            if !self.minuteries.oubli.running() && !self.oublie.get() {
                self.plus_tard(&self.minuteries.oubli, ms(3_600_000), |i| {
                    i.oublie.set(true);
                    i.veiller();
                });
            }
        } else {
            self.minuteries.oubli.stop();
            self.oublie.set(false);
        }
        if self.diaporama.get() == "lecture" {
            self.eveil.tenir("Diaporama en cours");
        } else if self.pres.borrow().active || (lecture_entiere && !self.oublie.get()) {
            self.eveil.tenir("PDF en plein écran");
        } else {
            self.eveil.lacher();
        }
    }

    fn vivant(self: &Rc<Self>) {
        self.oublie.set(false);
        self.minuteries.oubli.stop();
        self.veiller();
    }

    pub fn activer(self: &Rc<Self>, oui: bool) {
        self.active.set(oui);
        // une seconde de grâce : le passage en plein écran, ou d'une de nos fenêtres à l'autre
        if oui {
            self.minuteries.grace.stop();
            self.chercher_ecrans();
        } else {
            self.plus_tard(&self.minuteries.grace, ms(1000), |i| i.mettre_en_pause());
        }
        self.veiller();
    }

    // ---------------------------------------------------------------- diaporama

    fn etat_diaporama(&self, e: &'static str) {
        self.diaporama.set(e);
        self.pont().set_diaporama(e.into());
    }

    pub fn demarrer_diaporama(self: &Rc<Self>) {
        let n = photos(&self.o.borrow().voisins);
        if self.est_pdf() || n < 2 {
            return;
        }
        self.figer();
        self.o.borrow_mut().photo.remettre();
        self.plein_avant.set(self.est_plein());
        self.photos_restantes.set(n - 1);
        self.etat_diaporama("lecture");
        self.minuteries.barre.stop();
        self.montrer_barre(false);
        self.plein_ecran(true);
        self.armer_diaporama();
        self.peindre();
    }

    /// Le temps d'une photo se compte une fois qu'elle est affichée ; rien ne tourne en pause ni à l'arrêt.
    fn armer_diaporama(self: &Rc<Self>) {
        if self.diaporama.get() != "lecture" || self.o.borrow().base.is_none() {
            return self.minuteries.diapo.stop();
        }
        self.plus_tard(&self.minuteries.diapo, self.duree_photo.get(), |i| i.photo_suivante());
    }

    fn photo_suivante(self: &Rc<Self>) {
        // un tour complet l'arrête : une tablette oubliée finit par s'éteindre
        let reste = self.photos_restantes.get();
        let suivante = self.chercher_voisin(1, |v| coeur::genre(v) == Some(Genre::Photo));
        if let (Some(s), true) = (suivante, reste > 0) {
            self.photos_restantes.set(reste - 1);
            return self.charger(&s);
        }
        self.arreter_diaporama();
        self.dire("Diaporama terminé");
    }

    pub fn mettre_en_pause(self: &Rc<Self>) {
        if self.diaporama.get() != "lecture" {
            return;
        }
        self.etat_diaporama("pause");
        self.armer_diaporama();
        self.minuteries.barre.stop();
        self.montrer_barre(true);
        self.veiller();
        self.dire(EN_PAUSE);
    }

    /// Repris ou arrêté : « toucher pour reprendre » n'a plus lieu d'être.
    fn taire_la_pause(&self) {
        if self.pont().get_message() == EN_PAUSE {
            self.pont().set_message("".into());
        }
    }

    fn reprendre(self: &Rc<Self>) {
        self.figer();
        self.o.borrow_mut().photo.remettre();
        self.etat_diaporama("lecture");
        self.taire_la_pause();
        self.montrer_barre(false);
        self.armer_diaporama();
        self.veiller();
        self.peindre();
    }

    fn arreter_diaporama(self: &Rc<Self>) {
        if self.diaporama.get().is_empty() {
            return;
        }
        self.etat_diaporama("");
        self.taire_la_pause();
        self.minuteries.diapo.stop();
        self.montrer_barre(true);
        self.plein_ecran(self.plein_avant.get());
    }

    // ---------------------------------------------------------------- présentation

    fn ecrans(&self) -> Vec<Ecran> {
        self.ecrans_imposes.borrow().clone().unwrap_or_else(|| ecran::ecrans(self.fenetre.window()))
    }

    /// Tests : comme si le système annonçait ces écrans. Aucune fenêtre ne s'ouvre alors sur l'écran externe.
    pub fn imposer_ecrans(self: &Rc<Self>, e: Vec<Ecran>) {
        *self.ecrans_imposes.borrow_mut() = Some(e);
        self.chercher_ecrans();
    }

    fn chercher_ecrans(self: &Rc<Self>) {
        let e = self.ecrans();
        let externe = ecran::externe(&e).map(|e| e.1.clone());
        self.pont().set_ecran_externe(externe.is_some());
        let (active, avant, branche) = {
            let p = self.pres.borrow();
            (p.active, p.externe.clone(), p.branche)
        };
        if !active || avant.is_none() || (branche && externe == avant) || (!branche && externe.is_none()) {
            return;
        }
        {
            let mut p = self.pres.borrow_mut();
            p.branche = externe.is_some();
            if externe.is_some() {
                p.externe = externe;
            }
        }
        self.ouvrir_projection();
        self.peindre();
    }

    fn ouvrir_projection(self: &Rc<Self>) {
        let ancienne = self.projection.take();
        if let Some(a) = ancienne {
            let _ = a.hide();
        }
        let cible = {
            let p = self.pres.borrow();
            p.externe.clone().filter(|_| p.active && p.branche)
        };
        let Some(e) = cible.filter(|_| self.ecrans_imposes.borrow().is_none()) else { return };
        ecran::pour_la_prochaine(self.fenetre.window(), &e);
        let Ok(f) = Projection::new() else { return };
        f.global::<Theme>().set_classique(police_classique());
        let faible = Rc::downgrade(self);
        f.on_touche(move |t, ctrl, maj| faible.upgrade().is_some_and(|i| i.touche(&t, ctrl, maj)));
        let faible = Rc::downgrade(self);
        f.on_balaye(move |pas| _ = faible.upgrade().map(|i| i.tourner(pas as isize)));
        let faible = Rc::downgrade(self);
        f.window().on_close_requested(move || {
            let faible = faible.clone();
            Timer::single_shot(ms(0), move || _ = faible.upgrade().map(|i| i.finir_presentation()));
            slint::CloseRequestResponse::HideWindow
        });
        self.ecouter_focus(f.window());
        let _ = f.show();
        *self.projection.borrow_mut() = Some(f);
    }

    pub fn presenter(self: &Rc<Self>, sur_externe: bool) {
        let n = self.o.borrow().pages.nombre();
        if !self.est_pdf() || n == 0 || self.pres.borrow().active {
            return;
        }
        self.figer();
        self.vivant();
        let e = self.ecrans();
        let externe = ecran::externe(&e).filter(|_| sur_externe).map(|(p, e)| (p.clone(), e.clone()));
        let page = self.o.borrow().pages.courante();
        self.plein_avant.set(self.est_plein());
        *self.pres.borrow_mut() = Presentation {
            active: true,
            page,
            depart: page,
            montree: page,
            branche: externe.is_some(),
            externe: externe.as_ref().map(|e| e.1.clone()),
            debut: Some(Instant::now()),
            ..Default::default()
        };
        {
            let mut o = self.o.borrow_mut(); // la liste défilante rend ses images
            o.entieres.clear();
            o.carreaux.clear();
        }
        let p = self.pont();
        p.set_presentation(true);
        p.set_commandes(false);
        p.set_sur_externe(externe.is_some());
        p.set_pages(n as i32);
        self.plein_ecran(true);
        if let Some((pc, _)) = &externe {
            if self.ecrans_imposes.borrow().is_none() {
                ecran::remplir(self.fenetre.window(), pc); // la fenêtre était peut-être sur le vidéoprojecteur
            }
            self.ouvrir_projection();
            self.battre();
            self.surveiller_cable();
        }
        self.fenetre.invoke_prendre_focus();
        self.veiller();
        self.peindre();
    }

    pub fn finir_presentation(self: &Rc<Self>) {
        if !self.pres.borrow().active {
            return;
        }
        let p = self.pres.take();
        for t in [&self.minuteries.minute, &self.minuteries.cable, &self.minuteries.commandes] {
            t.stop();
        }
        if let Some(f) = self.projection.take() {
            let _ = f.hide();
        }
        let pont = self.pont();
        pont.set_presentation(false);
        pont.set_sur_externe(false);
        pont.set_page_en_cours(slint::Image::default());
        pont.set_page_suivante(slint::Image::default());
        self.plein_ecran(self.plein_avant.get());
        self.mesurer_vue();
        if p.page != p.depart {
            self.montrer_page(p.page);
        } else {
            self.peindre();
        }
    }

    /// Le câble n'annonce rien à l'appli : regardé toutes les 2 s, seulement pendant qu'on projette.
    fn surveiller_cable(self: &Rc<Self>) {
        let faible = Rc::downgrade(self);
        self.minuteries.cable.start(TimerMode::Repeated, ms(2000), move || _ = faible.upgrade().map(|i| i.chercher_ecrans()));
    }

    /// Un réveil par minute, à la minute de la montre
    fn battre(self: &Rc<Self>) {
        let s = smoky_socle::temps::maintenant();
        let local = (s as i64 + smoky_socle::temps::decalage_local(s).unwrap_or(0)).rem_euclid(86_400);
        let ecoule = self.pres.borrow().debut.map_or(0, |d| d.elapsed().as_secs() / 60);
        let p = self.pont();
        p.set_heure(format!("{} h {:02}", local / 3600, local / 60 % 60).into());
        p.set_ecoule(if ecoule < 60 { format!("{ecoule} min") } else { format!("{} h {:02}", ecoule / 60, ecoule % 60) }.into());
        self.plus_tard(&self.minuteries.minute, Duration::from_secs(60 - s % 60) + ms(50), |i| i.battre());
    }

    pub fn montrer_commandes(self: &Rc<Self>) {
        self.pont().set_commandes(true);
        self.plus_tard(&self.minuteries.commandes, ms(3500), |i| {
            // au clavier ou sous la souris, elles restent
            if i.focus_barre.get() { i.montrer_commandes() } else { i.pont().set_commandes(false) }
        });
    }

    pub fn tourner(self: &Rc<Self>, pas: isize) {
        let p = self.pres.borrow().page;
        self.presenter_page(p.saturating_add_signed(pas));
        if self.pont().get_commandes() {
            self.montrer_commandes();
        }
    }

    fn presenter_page(self: &Rc<Self>, page: usize) {
        let n = self.o.borrow().pages.nombre();
        {
            let mut p = self.pres.borrow_mut();
            if !p.active || n == 0 {
                return;
            }
            p.page = page.min(n - 1);
            p.noir = false;
        }
        self.peindre();
    }

    pub fn ecran_noir(self: &Rc<Self>) {
        let noir = {
            let mut p = self.pres.borrow_mut();
            p.noir = !p.noir;
            p.noir
        };
        if noir {
            self.pont().set_commandes(false);
        }
        self.peindre();
    }

    /// Une page entière. La suivante et la précédente sont déjà dessinées (trois images, jamais plus) : la page demandée d'abord. En
    /// attendant, l'ancienne reste affichée.
    fn peindre_presentation(self: &Rc<Self>) {
        let k = self.k();
        let t = self.fenetre.window().size();
        let mut p = self.pres.borrow_mut();
        let mut o = self.o.borrow_mut();
        let n = o.pages.nombre();
        let surface = p.externe.as_ref().map_or((f64::from(t.width), f64::from(t.height)), |e| (f64::from(e.l), f64::from(e.h)));
        let large = |i: usize| surface.0.min(surface.1 / o.pages.rapport(i)).round().clamp(64.0, 4000.0) as u32;
        let page = p.page;
        let trio: Vec<usize> = [Some(page), Some(page + 1).filter(|i| *i < n), page.checked_sub(1)].into_iter().flatten().collect();
        p.images.retain(|i, _| trio.contains(i));
        let voulues: Vec<Cle> = trio
            .iter()
            .filter(|i| p.images.get(i).is_none_or(|im| im.0 != large(**i)))
            .map(|i| Cle::Page(*i as u32, large(*i)))
            .filter(|c| !o.impossibles.contains(c))
            .collect();
        self.commander(&mut o, voulues);
        if p.images.contains_key(&page) {
            p.montree = page;
        }
        let pont = self.pont();
        pont.set_page(page as i32);
        pont.set_noir(p.noir);
        self.faire_attendre(!p.images.contains_key(&page) && !p.noir);
        let entiere = |im: &RgbImage, l: f64, h: f64| {
            let e = (l / f64::from(im.width())).min(h / f64::from(im.height()));
            let (l, h) = (f64::from(im.width()) * e, f64::from(im.height()) * e);
            if e < 0.99 { vue::ajuster(im, l.round().max(1.0) as u32, h.round().max(1.0) as u32, 0) } else { im.clone() }
        };
        let vers_slint = |im: &RgbImage| slint::Image::from_rgb8(Toile::clone_from_slice(im.as_raw(), im.width(), im.height()));
        // tant qu'aucune page n'est prête, ce qui était à l'écran y reste
        let montree = p.images.get(&p.montree).map(|i| &i.1);
        if p.externe.is_some() {
            pont.set_etat_projection(
                if !p.branche {
                    "Écran externe débranché : la page y revient dès qu'il est rebranché."
                } else if p.noir {
                    "Écran noir : la page est cachée."
                } else {
                    ""
                }
                .into(),
            );
            let place = |l: f32, h: f32| (f64::from(l) * k, f64::from(h) * k);
            if let Some(im) = p.images.get(&page) {
                let (l, h) = place(pont.get_cours_l(), pont.get_cours_h());
                if l > 1.0 && h > 1.0 {
                    pont.set_page_en_cours(vers_slint(&entiere(&im.1, l, h)));
                }
            }
            let (l, h) = place(pont.get_suivante_l(), pont.get_suivante_h());
            match p.images.get(&(page + 1)) {
                Some(im) if l > 1.0 && h > 1.0 => pont.set_page_suivante(vers_slint(&entiere(&im.1, l, h))),
                _ => pont.set_page_suivante(slint::Image::default()),
            }
            if let (Some(f), Some(im)) = (self.projection.borrow().as_ref(), montree) {
                let e = f.window().scale_factor();
                f.set_page_l(im.width() as f32 / e);
                f.set_page_h(im.height() as f32 / e);
                f.set_page(if p.noir { slint::Image::default() } else { vers_slint(im) });
            }
            return;
        }
        let Some(im) = montree else { return };
        if t.width == 0 || t.height == 0 {
            return;
        }
        let mut toile = self.toile_vierge(t.width, t.height);
        if !p.noir {
            let (tl, th) = (f64::from(t.width), f64::from(t.height));
            let e = (tl / f64::from(im.width())).min(th / f64::from(im.height()));
            let e = if (e - 1.0).abs() < 0.003 { 1.0 } else { e };
            let (l, h) = (f64::from(im.width()) * e, f64::from(im.height()) * e);
            let z = Zone { x: (tl - l) / 2.0, y: (th - h) / 2.0, l, h };
            vue::poser(&mut toile, im, z, Zone { x: 0.0, y: 0.0, l: tl, h: th }, 0.0);
        }
        self.montrer(toile);
    }

    // ---------------------------------------------------------------- pour les tests

    /// Échelle et position de la photo, ou zoom et position des pages
    pub fn etat_vue(&self) -> (f64, f64, f64) {
        let o = self.o.borrow();
        if o.genre == Some(Genre::Pdf) { (o.pages.zoom, o.pages.x, o.pages.y) } else { (o.photo.echelle, o.photo.x, o.photo.y) }
    }
    /// Le point du document sous ce point de la fenêtre
    pub fn sous(&self, p: Point) -> (Point, Repere) {
        self.prise(self.dans_vue(p))
    }
    pub fn page_presentee(&self) -> (usize, usize, bool) {
        let p = self.pres.borrow();
        (p.page, p.montree, p.noir)
    }
    /// Pages prêtes, et pixels gardés en mémoire
    pub fn pretes(&self) -> (Vec<usize>, usize) {
        let (p, o) = (self.pres.borrow(), self.o.borrow());
        let mut v: Vec<usize> = if p.active { p.images.keys().copied().collect() } else { o.entieres.keys().copied().collect() };
        v.sort_unstable();
        let images = p.images.values().map(|i| &i.1).chain(o.entieres.values()).chain(o.carreaux.values());
        (v, images.map(|i| (i.width() * i.height()) as usize).sum())
    }
    /// Minuteries en marche, hors celles d'un seul coup très lointain
    pub fn en_marche(&self) -> usize {
        let m = &self.minuteries;
        let t = [&m.message, &m.barre, &m.toucher, &m.anim, &m.nettete, &m.position, &m.diapo, &m.grace, &m.commandes, &m.cable, &m.attente];
        t.iter().filter(|t| t.running()).count()
    }
}

fn photos(v: &[PathBuf]) -> usize {
    v.iter().filter(|p| coeur::genre(p) == Some(Genre::Photo)).count()
}

/// Les carreaux d'une page qui touchent la vue, un peu au-delà
fn carreaux_visibles(g: &Pages, i: usize, large: u32) -> Vec<Cle> {
    let e = g.largeur() / f64::from(large);
    let haut = (f64::from(large) * g.rapport(i)).round().max(1.0) as u32;
    let cote = f64::from(CARREAU) * e;
    let (x0, y0) = (g.x - g.marge() - 100.0, g.y - g.haut(i) - 200.0);
    let rang = |v: f64| (v / cote).floor().max(0.0) as u32;
    let mut c = Vec::new();
    for l in rang(y0)..=rang(y0 + g.h + 400.0) {
        for k in rang(x0)..=rang(x0 + g.l + 200.0) {
            let (x, y) = (k * CARREAU, l * CARREAU);
            if x < large && y < haut {
                c.push(Cle::Carreau(i as u32, large, x, y, CARREAU.min(large - x), CARREAU.min(haut - y)));
            }
        }
    }
    c
}
