//! Surfaces du bureau sous Wayland, par des protocoles standard seulement : wlr-layer-shell, fractional-scale, viewporter,
//! cursor-shape, ext-background-effect (flou, facultatif). Rien de propre à KWin ici.

use crate::Bureau;
use crate::toile::{Point, Toile};
use slint::platform::software_renderer::RepaintBufferType;
use slint::platform::{PointerEventButton, WindowEvent};
use slint::{LogicalPosition, PhysicalSize};
use smithay_client_toolkit as sctk;
use sctk::activation::ActivationState;
use sctk::compositor::{CompositorHandler, CompositorState, Region};
use sctk::globals::GlobalData;
use sctk::output::{OutputHandler, OutputState};
use sctk::reexports::client::globals::GlobalList;
use sctk::reexports::client::protocol::{wl_output, wl_seat, wl_shm, wl_surface, wl_touch};
use sctk::reexports::client::protocol::wl_pointer::WlPointer;
use sctk::reexports::client::{Connection, Dispatch, Proxy, QueueHandle};
use sctk::registry::{ProvidesRegistryState, RegistryState};
use sctk::seat::pointer::{CursorIcon, PointerEvent, PointerEventKind, PointerHandler, ThemeSpec, ThemedPointer};
use sctk::reexports::client::protocol::wl_keyboard::WlKeyboard;
use sctk::seat::keyboard::{KeyEvent, KeyboardHandler, Keysym, Modifiers, RawModifiers};
use sctk::seat::touch::TouchHandler;
use sctk::seat::{Capability, SeatHandler, SeatState};
use sctk::shell::WaylandSurface;
use sctk::shell::wlr_layer::{Anchor, KeyboardInteractivity, Layer, LayerShell, LayerShellHandler, LayerSurface, LayerSurfaceConfigure};
use sctk::shm::slot::{Buffer, SlotPool};
use sctk::shm::{Shm, ShmHandler};
use wayland_protocols::ext::background_effect::v1::client::ext_background_effect_manager_v1::{self, ExtBackgroundEffectManagerV1};
use wayland_protocols::ext::background_effect::v1::client::ext_background_effect_surface_v1::ExtBackgroundEffectSurfaceV1;
use wayland_protocols::wp::fractional_scale::v1::client::wp_fractional_scale_manager_v1::WpFractionalScaleManagerV1;
use wayland_protocols::wp::fractional_scale::v1::client::wp_fractional_scale_v1::{self, WpFractionalScaleV1};
use wayland_protocols::wp::viewporter::client::{wp_viewport::WpViewport, wp_viewporter::WpViewporter};

const BOUTON_GAUCHE: u32 = 0x110;
const BOUTON_DROIT: u32 = 0x111;

pub struct Etats {
    pub registre: RegistryState,
    pub sieges: SeatState,
    pub sorties: OutputState,
    pub compositeur: CompositorState,
    pub shm: Shm,
    pub couches: LayerShell,
    echelles: Option<WpFractionalScaleManagerV1>,
    pub vues: Option<WpViewporter>,
    effets: Option<ExtBackgroundEffectManagerV1>,
    souris: Option<ThemedPointer>,
    tactile: Option<wl_touch::WlTouch>,
    clavier: Option<WlKeyboard>,
    pub jetons: Option<ActivationState>,
    /// siège et numéro du dernier appui : preuve, pour le compositeur, que l'utilisateur vient d'agir
    pub appui: Option<(wl_seat::WlSeat, u32)>,
    siege: Option<wl_seat::WlSeat>,
    /// un seul doigt compte : (numéro, surface, dernier point)
    doigt: Option<(i32, wl_surface::WlSurface, LogicalPosition)>,
}

impl Etats {
    pub fn new(g: &GlobalList, qh: &QueueHandle<Bureau>) -> Result<Etats, String> {
        let manque = |quoi: &str| format!("le compositeur ne fournit pas {quoi}");
        Ok(Etats {
            registre: RegistryState::new(g),
            sieges: SeatState::new(g, qh),
            sorties: OutputState::new(g, qh),
            compositeur: CompositorState::bind(g, qh).map_err(|_| manque("wl_compositor"))?,
            shm: Shm::bind(g, qh).map_err(|_| manque("wl_shm"))?,
            couches: LayerShell::bind(g, qh).map_err(|_| manque("wlr-layer-shell"))?,
            echelles: g.bind(qh, 1..=1, GlobalData).ok(),
            vues: g.bind(qh, 1..=1, GlobalData).ok(),
            effets: g.bind(qh, 1..=1, GlobalData).ok(),
            souris: None,
            tactile: None,
            clavier: None,
            jetons: ActivationState::bind(g, qh).ok(),
            appui: None,
            siege: None,
            doigt: None,
        })
    }
}

/// Où poser une surface.
pub struct Place {
    pub nom: &'static str,
    pub couche: Layer,
    pub ancres: Anchor,
    /// place réservée : les fenêtres agrandies s'arrêtent là
    pub reserve: i32,
    /// en points ; 0 : toute la largeur ou toute la hauteur
    pub taille: (u32, u32),
    pub flou: bool,
    /// reçoit tout le clavier tant qu'elle est ouverte
    pub clavier: bool,
}

pub struct Surface {
    /// None : l'écran choisi par le compositeur (celui qui sert)
    pub sortie: Option<wl_output::WlOutput>,
    pub toile: Toile,
    couche: LayerSurface,
    vue: Option<WpViewport>,
    fraction: Option<WpFractionalScaleV1>,
    effet: Option<ExtBackgroundEffectSurfaceV1>,
    reserve: SlotPool,
    tampons: Vec<Buffer>,
    dernier: usize,
    /// en points
    taille: (u32, u32),
    echelle: f64,
    configuree: bool,
    /// le compositeur dira quand redessiner : jamais plus vite que l'écran, jamais pour une surface cachée
    attend: bool,
}

impl Drop for Surface {
    fn drop(&mut self) {
        // avant la surface elle-même, détruite avec `couche`
        self.vue.take().inspect(WpViewport::destroy);
        self.fraction.take().inspect(WpFractionalScaleV1::destroy);
        self.effet.take().inspect(ExtBackgroundEffectSurfaceV1::destroy);
    }
}

impl Surface {
    pub fn new(e: &Etats, qh: &QueueHandle<Bureau>, sortie: Option<&wl_output::WlOutput>, toile: Toile, p: Place) -> Option<Surface> {
        let s = e.compositeur.create_surface(qh);
        let fraction = e.echelles.as_ref().map(|m| m.get_fractional_scale(&s, qh, s.clone()));
        let vue = e.vues.as_ref().map(|m| m.get_viewport(&s, qh, GlobalData));
        let effet = e.effets.as_ref().filter(|_| p.flou).map(|m| m.get_background_effect(&s, qh, GlobalData));
        let couche = e.couches.create_layer_surface(qh, s, p.couche, Some(p.nom), sortie);
        couche.set_anchor(p.ancres);
        couche.set_exclusive_zone(p.reserve);
        couche.set_size(p.taille.0, p.taille.1);
        couche.set_keyboard_interactivity(if p.clavier { KeyboardInteractivity::Exclusive } else { KeyboardInteractivity::None });
        couche.commit();
        Some(Surface {
            sortie: sortie.cloned(), toile, couche, vue, fraction, effet,
            reserve: SlotPool::new(4096, &e.shm).ok()?,
            tampons: Vec::new(), dernier: 0, taille: p.taille, echelle: 1.0, configuree: false, attend: false,
        })
    }

    /// Nouvelle taille demandée ; elle vaut quand le compositeur répond.
    pub fn demander_taille(&self, l: u32, h: u32) {
        if (l, h) != self.taille {
            self.couche.set_size(l, h);
            self.couche.commit();
        }
    }

    /// Marge du bas seulement ; prise en compte avec la prochaine taille.
    pub fn marge_basse(&self, m: i32) {
        self.couche.set_margin(0, 0, m, 0);
    }

    pub fn marge(&self, m: i32, droite: i32) {
        self.couche.set_margin(m, droite, m, m);
        self.couche.commit();
    }

    /// Le toucher passe au travers.
    pub fn traverser(&self, compositeur: &CompositorState) {
        if let Ok(r) = Region::new(compositeur) {
            self.couche.set_input_region(Some(r.wl_region()));
        }
    }

    pub fn est(&self, s: &wl_surface::WlSurface) -> bool {
        self.couche.wl_surface() == s
    }

    pub fn wl(&self) -> &wl_surface::WlSurface {
        self.couche.wl_surface()
    }

    fn physique(&self) -> PhysicalSize {
        let n = |v: u32| ((v as f64 * self.echelle).round() as u32).clamp(1, 16384);
        PhysicalSize::new(n(self.taille.0), n(self.taille.1))
    }

    fn retailler(&mut self, compositeur: &CompositorState) {
        if !self.configuree {
            return;
        }
        self.toile.dispatch_event(WindowEvent::ScaleFactorChanged { scale_factor: self.echelle as f32 });
        self.toile.set_size(self.physique());
        self.toile.request_redraw();
        self.tampons.clear();
        self.attend = false;
        if let Some(v) = &self.vue {
            v.set_destination(self.taille.0 as i32, self.taille.1 as i32);
        } else {
            let _ = self.couche.set_buffer_scale(self.echelle.max(1.0) as u32);
        }
        if let (Some(e), Ok(r)) = (&self.effet, Region::new(compositeur)) {
            r.add(0, 0, self.taille.0 as i32, self.taille.1 as i32);
            e.set_blur_region(Some(r.wl_region()));
        }
    }

    /// Dessine si quelque chose a changé, et seulement ce qui a changé.
    pub fn dessiner(&mut self, qh: &QueueHandle<Bureau>) {
        if !self.configuree || self.attend {
            return;
        }
        let t = self.physique();
        let (l, h) = (t.width as i32, t.height as i32);
        let toile = self.toile.clone();
        toile.draw_if_needed(|rendu| {
            let libre = (0..self.tampons.len()).find(|i| self.tampons[*i].canvas(&mut self.reserve).is_some());
            let (i, connu) = match libre {
                // le tampon affiché en dernier : seules les zones changées sont à refaire
                Some(i) => (i, i == self.dernier),
                None => {
                    let Ok((b, _)) = self.reserve.create_buffer(l, h, l * 4, wl_shm::Format::Argb8888) else {
                        eprintln!("SMOKY bureau : mémoire partagée refusée");
                        return;
                    };
                    self.tampons.push(b);
                    (self.tampons.len() - 1, false)
                }
            };
            rendu.set_repaint_buffer_type(if connu { RepaintBufferType::ReusedBuffer } else { RepaintBufferType::NewBuffer });
            let Some(points) = self.tampons[i].canvas(&mut self.reserve) else { return };
            let points = Point::vue(points);
            if !connu {
                points.fill(slint::platform::software_renderer::TargetPixel::background());
            }
            let zones = rendu.render(points, l as usize);
            let s = self.couche.wl_surface();
            if self.tampons[i].attach_to(s).is_err() {
                return;
            }
            for (p, t) in zones.iter() {
                s.damage_buffer(p.x, p.y, t.width as i32, t.height as i32);
            }
            s.frame(qh, s.clone());
            self.couche.commit();
            self.dernier = i;
            self.attend = true;
        });
    }

    pub fn envoyer(&self, e: WindowEvent) {
        self.toile.dispatch_event(e);
    }
}

impl Bureau {
    fn appuye(&mut self, s: &wl_surface::WlSurface, serie: u32, p: LogicalPosition) {
        self.etats.appui = self.etats.siege.clone().map(|x| (x, serie));
        if self.au_clavier().is_some_and(|x| x.est(s)) {
            self.touche_ici(p.x, p.y);
        }
    }
    fn surface(&mut self, s: &wl_surface::WlSurface) -> Option<&mut Surface> {
        self.surfaces().find(|x| x.est(s))
    }
}

impl CompositorHandler for Bureau {
    fn scale_factor_changed(&mut self, _: &Connection, _: &QueueHandle<Self>, s: &wl_surface::WlSurface, n: i32) {
        // sans échelle fractionnaire seulement
        let compositeur = self.etats.compositeur.clone();
        if let Some(x) = self.surface(s).filter(|x| x.fraction.is_none() && x.echelle != n as f64) {
            x.echelle = n as f64;
            x.retailler(&compositeur);
        }
    }
    fn transform_changed(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_surface::WlSurface, _: wl_output::Transform) {}
    fn frame(&mut self, _: &Connection, _: &QueueHandle<Self>, s: &wl_surface::WlSurface, _: u32) {
        if let Some(x) = self.surface(s) {
            x.attend = false;
            if x.toile.has_active_animations() {
                x.toile.request_redraw();
            }
        }
    }
    fn surface_enter(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_surface::WlSurface, _: &wl_output::WlOutput) {}
    fn surface_leave(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_surface::WlSurface, _: &wl_output::WlOutput) {}
}

impl Dispatch<WpFractionalScaleV1, wl_surface::WlSurface> for Bureau {
    fn event(b: &mut Self, _: &WpFractionalScaleV1, e: wp_fractional_scale_v1::Event, s: &wl_surface::WlSurface, _: &Connection, _: &QueueHandle<Self>) {
        let wp_fractional_scale_v1::Event::PreferredScale { scale } = e else { return };
        let echelle = (scale as f64 / 120.0).clamp(0.5, 8.0);
        let compositeur = b.etats.compositeur.clone();
        if let Some(x) = b.surface(s).filter(|x| x.echelle != echelle) {
            x.echelle = echelle;
            x.retailler(&compositeur);
        }
    }
}

impl LayerShellHandler for Bureau {
    /// Écran retiré : sa barre s'en va avec lui.
    fn closed(&mut self, _: &Connection, _: &QueueHandle<Self>, c: &LayerSurface) {
        self.retirer(c.wl_surface());
    }
    fn configure(&mut self, _: &Connection, _: &QueueHandle<Self>, c: &LayerSurface, conf: LayerSurfaceConfigure, _: u32) {
        if let Some(f) = self.fonds.iter_mut().find(|f| f.est(c.wl_surface())) {
            f.configurer(conf.new_size); // peint une fois, après toutes les réponses reçues ensemble
            return;
        }
        let compositeur = self.etats.compositeur.clone();
        let Some(x) = self.surface(c.wl_surface()) else { return };
        let voulue = |n: u32, avant: u32| if n == 0 { avant.max(1) } else { n };
        let taille = (voulue(conf.new_size.0, x.taille.0), voulue(conf.new_size.1, x.taille.1));
        if !x.configuree || taille != x.taille {
            (x.taille, x.configuree) = (taille, true);
            x.retailler(&compositeur);
        } else {
            x.toile.request_redraw(); // la réponse attendue par le compositeur part avec le prochain dessin
        }
    }
}

impl OutputHandler for Bureau {
    fn output_state(&mut self) -> &mut OutputState {
        &mut self.etats.sorties
    }
    fn new_output(&mut self, _: &Connection, qh: &QueueHandle<Self>, o: wl_output::WlOutput) {
        self.ajouter_ecran(qh, &o);
    }
    /// Écran tourné, déplacé, autre échelle : la place du dock est à revoir.
    fn update_output(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_output::WlOutput) {
        self.fenetres.change = true;
    }
    fn output_destroyed(&mut self, _: &Connection, _: &QueueHandle<Self>, o: wl_output::WlOutput) {
        self.barres.retain(|b| b.surface.sortie.as_ref() != Some(&o));
        self.fonds.retain(|f| f.sortie != o);
        self.docks.retain(|d| d.surface.sortie.as_ref() != Some(&o));
    }
}

fn point(p: (f64, f64)) -> LogicalPosition {
    LogicalPosition::new(p.0 as f32, p.1 as f32)
}

impl PointerHandler for Bureau {
    fn pointer_frame(&mut self, conn: &Connection, _: &QueueHandle<Self>, _: &WlPointer, evs: &[PointerEvent]) {
        for e in evs {
            let position = point(e.position);
            if let (PointerEventKind::Enter { .. }, Some(p)) = (&e.kind, &self.etats.souris) {
                let _ = p.set_cursor(conn, CursorIcon::Default);
            }
            if let PointerEventKind::Press { serial, .. } = &e.kind {
                self.appuye(&e.surface, *serial, position);
            }
            let Some(x) = self.surface(&e.surface) else { continue };
            let bouton = |b: u32| match b {
                BOUTON_GAUCHE => PointerEventButton::Left,
                BOUTON_DROIT => PointerEventButton::Right,
                _ => PointerEventButton::Middle,
            };
            x.envoyer(match &e.kind {
                PointerEventKind::Enter { .. } | PointerEventKind::Motion { .. } => WindowEvent::PointerMoved { position },
                PointerEventKind::Leave { .. } => WindowEvent::PointerExited,
                PointerEventKind::Press { button, .. } => WindowEvent::PointerPressed { position, button: bouton(*button) },
                PointerEventKind::Release { button, .. } => WindowEvent::PointerReleased { position, button: bouton(*button) },
                PointerEventKind::Axis { horizontal, vertical, .. } => WindowEvent::PointerScrolled {
                    position, delta_x: -horizontal.absolute as f32, delta_y: -vertical.absolute as f32,
                },
            });
        }
    }
}

/// Le doigt devient une souris qui s'en va quand il se lève. Le stylet aussi : le compositeur le traduit pour qui ne parle pas
/// le protocole des tablettes graphiques.
impl TouchHandler for Bureau {
    fn down(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch, serie: u32, _: u32, s: wl_surface::WlSurface, id: i32, p: (f64, f64)) {
        if self.etats.doigt.is_some() {
            return;
        }
        let position = point(p);
        self.appuye(&s, serie, position);
        if let Some(x) = self.surface(&s) {
            x.envoyer(WindowEvent::PointerMoved { position });
            x.envoyer(WindowEvent::PointerPressed { position, button: PointerEventButton::Left });
            self.etats.doigt = Some((id, s, position));
        }
    }
    fn up(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch, _: u32, _: u32, id: i32) {
        if let Some((_, s, position)) = self.etats.doigt.take_if(|d| d.0 == id) && let Some(x) = self.surface(&s) {
            x.envoyer(WindowEvent::PointerReleased { position, button: PointerEventButton::Left });
            x.envoyer(WindowEvent::PointerExited);
        }
    }
    fn motion(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch, _: u32, id: i32, p: (f64, f64)) {
        let Some(d) = self.etats.doigt.as_mut().filter(|d| d.0 == id) else { return };
        d.2 = point(p);
        let (s, position) = (d.1.clone(), d.2);
        if let Some(x) = self.surface(&s) {
            x.envoyer(WindowEvent::PointerMoved { position });
        }
    }
    fn shape(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch, _: i32, _: f64, _: f64) {}
    fn orientation(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch, _: i32, _: f64) {}
    /// Geste repris par le compositeur : rien n'a été touché.
    fn cancel(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &wl_touch::WlTouch) {
        if let Some((_, s, _)) = self.etats.doigt.take() && let Some(x) = self.surface(&s) {
            x.envoyer(WindowEvent::PointerExited);
        }
    }
}

/// Texte de Slint pour une touche.
fn touche(e: &KeyEvent) -> Option<slint::SharedString> {
    use slint::platform::Key;
    let k = match e.keysym {
        Keysym::Return | Keysym::KP_Enter => Key::Return,
        Keysym::Escape => Key::Escape,
        Keysym::BackSpace => Key::Backspace,
        Keysym::Delete => Key::Delete,
        Keysym::Tab => Key::Tab,
        Keysym::ISO_Left_Tab => Key::Backtab,
        Keysym::Up => Key::UpArrow,
        Keysym::Down => Key::DownArrow,
        Keysym::Left => Key::LeftArrow,
        Keysym::Right => Key::RightArrow,
        Keysym::Home => Key::Home,
        Keysym::End => Key::End,
        Keysym::Shift_L | Keysym::Shift_R => Key::Shift,
        Keysym::Control_L | Keysym::Control_R => Key::Control,
        Keysym::Alt_L | Keysym::Meta_L => Key::Alt,
        _ => return e.utf8.as_deref().filter(|t| !t.is_empty() && !t.chars().any(char::is_control)).map(Into::into),
    };
    Some(k.into())
}

/// Le clavier ne va qu'au panneau ouvert, seule surface qui le demande. Une touche tenue n'est pas répétée.
impl KeyboardHandler for Bureau {
    fn enter(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, s: &wl_surface::WlSurface, _: u32, _: &[u32], _: &[Keysym]) {
        if let Some(x) = self.surface(s) {
            x.envoyer(WindowEvent::WindowActiveChanged(true));
        }
    }
    fn leave(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, s: &wl_surface::WlSurface, _: u32) {
        if let Some(x) = self.surface(s) {
            x.envoyer(WindowEvent::WindowActiveChanged(false));
        }
    }
    fn press_key(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, serie: u32, e: KeyEvent) {
        self.etats.appui = self.etats.siege.clone().map(|s| (s, serie));
        if let (Some(text), Some(x)) = (touche(&e), self.au_clavier()) {
            x.envoyer(WindowEvent::KeyPressed { text });
        }
    }
    fn repeat_key(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, _: u32, _: KeyEvent) {}
    fn release_key(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, _: u32, e: KeyEvent) {
        if let (Some(text), Some(x)) = (touche(&e), self.au_clavier()) {
            x.envoyer(WindowEvent::KeyReleased { text });
        }
    }
    fn update_modifiers(&mut self, _: &Connection, _: &QueueHandle<Self>, _: &WlKeyboard, _: u32, _: Modifiers, _: RawModifiers, _: u32) {}
}

impl SeatHandler for Bureau {
    fn seat_state(&mut self) -> &mut SeatState {
        &mut self.etats.sieges
    }
    fn new_seat(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_seat::WlSeat) {}
    fn new_capability(&mut self, _: &Connection, qh: &QueueHandle<Self>, siege: wl_seat::WlSeat, c: Capability) {
        self.copies.siege(&siege, qh);
        self.saisie.siege(&siege, qh);
        let e = &mut self.etats;
        e.siege = Some(siege.clone());
        match c {
            Capability::Pointer if e.souris.is_none() => {
                let s = e.compositeur.create_surface(qh);
                e.souris = e.sieges.get_pointer_with_theme(qh, &siege, e.shm.wl_shm(), s, ThemeSpec::System).ok();
            }
            Capability::Keyboard if e.clavier.is_none() => e.clavier = e.sieges.get_keyboard(qh, &siege, None).ok(),
            Capability::Touch if e.tactile.is_none() => e.tactile = e.sieges.get_touch(qh, &siege).ok(),
            _ => {}
        }
    }
    fn remove_capability(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_seat::WlSeat, c: Capability) {
        // clavier du Z13 détaché : sa souris s'en va
        match c {
            Capability::Pointer => self.etats.souris = None,
            Capability::Keyboard => {
                self.etats.clavier.take().inspect(|c| if c.version() >= 3 { c.release() });
            }
            Capability::Touch => {
                self.etats.doigt = None;
                self.etats.tactile.take().inspect(|t| if t.version() >= 3 { t.release() });
            }
            _ => {}
        }
    }
    fn remove_seat(&mut self, _: &Connection, _: &QueueHandle<Self>, _: wl_seat::WlSeat) {}
}

impl ShmHandler for Bureau {
    fn shm_state(&mut self) -> &mut Shm {
        &mut self.etats.shm
    }
}

impl ProvidesRegistryState for Bureau {
    fn registry(&mut self) -> &mut RegistryState {
        &mut self.etats.registre
    }
    sctk::registry_handlers![OutputState, SeatState];
}

impl Dispatch<ExtBackgroundEffectManagerV1, GlobalData> for Bureau {
    fn event(_: &mut Self, _: &ExtBackgroundEffectManagerV1, _: ext_background_effect_manager_v1::Event, _: &GlobalData, _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<WpViewporter, GlobalData> for Bureau {
    fn event(_: &mut Self, _: &WpViewporter, _: <WpViewporter as Proxy>::Event, _: &GlobalData, _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<WpViewport, GlobalData> for Bureau {
    fn event(_: &mut Self, _: &WpViewport, _: <WpViewport as Proxy>::Event, _: &GlobalData, _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<WpFractionalScaleManagerV1, GlobalData> for Bureau {
    fn event(_: &mut Self, _: &WpFractionalScaleManagerV1, _: <WpFractionalScaleManagerV1 as Proxy>::Event, _: &GlobalData, _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<ExtBackgroundEffectSurfaceV1, GlobalData> for Bureau {
    fn event(_: &mut Self, _: &ExtBackgroundEffectSurfaceV1, _: <ExtBackgroundEffectSurfaceV1 as Proxy>::Event, _: &GlobalData, _: &Connection, _: &QueueHandle<Self>) {}
}

sctk::delegate_compositor!(Bureau);
sctk::delegate_output!(Bureau);
sctk::delegate_shm!(Bureau);
sctk::delegate_seat!(Bureau);
sctk::delegate_pointer!(Bureau);
sctk::delegate_keyboard!(Bureau);
sctk::delegate_touch!(Bureau);
sctk::delegate_layer!(Bureau);
sctk::delegate_registry!(Bureau);
