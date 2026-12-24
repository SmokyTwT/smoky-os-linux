//! Rendu sans écran ni bureau : la vraie interface, dessinée par le même moteur logiciel, dans un PNG.

use slint::platform::software_renderer::{MinimalSoftwareWindow, RepaintBufferType};
use slint::platform::{EventLoopProxy, Platform, WindowAdapter, WindowEvent};
use slint::{EventLoopError, PhysicalSize, PlatformError, Rgb8Pixel, SharedPixelBuffer};
use std::path::Path;
use std::rc::Rc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub struct SansEcran {
    pub fenetre: Rc<MinimalSoftwareWindow>,
    echelle: f32,
    appels: Appels,
}

/// Ce que d'autres fils demandent à la boucle de Slint (`invoke_from_event_loop`), fait par `traiter`
#[derive(Clone, Default)]
struct Appels(Arc<Mutex<Vec<Box<dyn FnOnce() + Send>>>>);

impl EventLoopProxy for Appels {
    fn quit_event_loop(&self) -> Result<(), EventLoopError> {
        Ok(())
    }
    fn invoke_from_event_loop(&self, appel: Box<dyn FnOnce() + Send>) -> Result<(), EventLoopError> {
        self.0.lock().unwrap().push(appel);
        Ok(())
    }
}

struct Plateforme(Rc<MinimalSoftwareWindow>, Instant, Appels);

impl Platform for Plateforme {
    fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, PlatformError> {
        Ok(self.0.clone())
    }
    fn duration_since_start(&self) -> Duration {
        self.1.elapsed()
    }
    fn new_event_loop_proxy(&self) -> Option<Box<dyn EventLoopProxy>> {
        Some(Box::new(self.2.clone()))
    }
}

/// Tests et captures : les polices du dépôt, comme dans l'image. À appeler avant tout le reste.
pub fn polices_du_depot() {
    let polices = Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/share/fonts/smoky");
    if !polices.is_dir() || std::env::var_os("FONTCONFIG_FILE").is_some() {
        return;
    }
    let conf = std::env::temp_dir().join(format!("smoky-polices-{}.conf", std::process::id()));
    let texte = format!("<?xml version=\"1.0\"?><fontconfig><dir>{}</dir><dir>/usr/share/fonts</dir></fontconfig>", polices.display());
    if std::fs::write(&conf, texte).is_ok() {
        // SAFETY : premier geste du programme, aucun autre fil
        unsafe { std::env::set_var("FONTCONFIG_FILE", conf) };
    }
}

/// À appeler avant de créer la fenêtre, une fois par fil. `echelle` : 1.25 comme l'écran du Z13.
pub fn sans_ecran(echelle: f32) -> SansEcran {
    let fenetre = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
    let appels = Appels::default();
    slint::platform::set_platform(Box::new(Plateforme(fenetre.clone(), Instant::now(), appels.clone()))).expect("aucune autre plateforme");
    SansEcran { fenetre, echelle, appels }
}

impl SansEcran {
    /// Taille en points (comme dans Theme), sans l'échelle.
    pub fn taille(&self, l: u32, h: u32) {
        self.fenetre.dispatch_event(WindowEvent::ScaleFactorChanged { scale_factor: self.echelle });
        self.fenetre.set_size(PhysicalSize::new((l as f32 * self.echelle) as u32, (h as f32 * self.echelle) as u32));
        self.avancer(0);
    }

    /// Laisse passer les animations et les minuteries.
    pub fn avancer(&self, ms: u64) {
        let fin = Instant::now() + Duration::from_millis(ms);
        loop {
            slint::platform::update_timers_and_animations();
            if Instant::now() >= fin {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// Fait ce que d'autres fils ont demandé.
    pub fn traiter(&self) {
        let demandes = std::mem::take(&mut *self.appels.0.lock().unwrap());
        demandes.into_iter().for_each(|a| a());
        self.avancer(0);
    }

    pub fn image(&self) -> SharedPixelBuffer<Rgb8Pixel> {
        let t = self.fenetre.size();
        let mut image = SharedPixelBuffer::<Rgb8Pixel>::new(t.width, t.height);
        self.fenetre.request_redraw();
        self.fenetre.draw_if_needed(|r| {
            r.render(image.make_mut_slice(), t.width as usize);
        });
        image
    }

    pub fn png(&self, p: &Path) -> std::io::Result<()> {
        let i = self.image();
        let mut e = png::Encoder::new(std::io::BufWriter::new(std::fs::File::create(p)?), i.width(), i.height());
        e.set_color(png::ColorType::Rgb);
        e.write_header()?.write_image_data(i.as_bytes())?;
        Ok(())
    }
}

/// « 1180x760 », dans des bornes raisonnables
pub fn lire_taille(t: &str) -> Option<(u32, u32)> {
    let (l, h) = t.split_once('x')?;
    let n = |v: &str| v.parse().ok().filter(|n| (200..=4000).contains(n));
    Some((n(l)?, n(h)?))
}
