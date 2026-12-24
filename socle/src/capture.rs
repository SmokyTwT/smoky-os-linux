//! Rendu sans écran ni bureau : la vraie interface, dessinée par le même moteur logiciel, dans un PNG.

use slint::platform::software_renderer::{MinimalSoftwareWindow, RepaintBufferType};
use slint::platform::{Platform, WindowAdapter, WindowEvent};
use slint::{PhysicalSize, PlatformError, Rgb8Pixel, SharedPixelBuffer};
use std::path::Path;
use std::rc::Rc;
use std::time::{Duration, Instant};

pub struct SansEcran {
    pub fenetre: Rc<MinimalSoftwareWindow>,
    echelle: f32,
}

struct Plateforme(Rc<MinimalSoftwareWindow>, Instant);

impl Platform for Plateforme {
    fn create_window_adapter(&self) -> Result<Rc<dyn WindowAdapter>, PlatformError> {
        Ok(self.0.clone())
    }
    fn duration_since_start(&self) -> Duration {
        self.1.elapsed()
    }
}

/// À appeler avant de créer la fenêtre, une fois par fil. `echelle` : 1.25 comme l'écran du Z13.
pub fn sans_ecran(echelle: f32) -> SansEcran {
    let fenetre = MinimalSoftwareWindow::new(RepaintBufferType::NewBuffer);
    slint::platform::set_platform(Box::new(Plateforme(fenetre.clone(), Instant::now()))).expect("aucune autre plateforme");
    SansEcran { fenetre, echelle }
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
