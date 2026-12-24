//! Volume de la sortie son par défaut, dit par PipeWire (interface PulseAudio) quand il change : aucune relecture.

use libpulse_binding as pulse;
use pulse::callbacks::ListResult;
use pulse::context::subscribe::{Facility, InterestMaskSet};
use pulse::context::{Context, FlagSet, State};
use pulse::mainloop::standard::{IterateResult, Mainloop};
use pulse::volume::Volume;
use std::cell::{Cell, RefCell};
use std::rc::Rc;
use std::time::Duration;

/// (pourcentage, coupé) ; None : aucune sortie son
pub type Son = Option<(u32, bool)>;

fn pourcent(v: Volume) -> u32 {
    (v.0 as f64 * 100.0 / Volume::NORMAL.0 as f64).round() as u32
}

/// Rend la main quand PipeWire s'en va.
fn suivre(dire: &Rc<dyn Fn(Son)>) -> Option<()> {
    let mut boucle = Mainloop::new()?;
    let ctx = Rc::new(RefCell::new(Context::new(&boucle, "SMOKY bureau")?));
    ctx.borrow_mut().connect(None, FlagSet::NOAUTOSPAWN, None).ok()?;
    loop {
        if !matches!(boucle.iterate(true), IterateResult::Success(_)) {
            return None;
        }
        match ctx.borrow().get_state() {
            State::Ready => break,
            State::Failed | State::Terminated => return None,
            _ => {}
        }
    }
    let relire = Rc::new(Cell::new(true));
    let r = relire.clone();
    ctx.borrow_mut().set_subscribe_callback(Some(Box::new(move |f, _, _| {
        if matches!(f, Some(Facility::Sink | Facility::Server)) {
            r.set(true);
        }
    })));
    ctx.borrow_mut().subscribe(InterestMaskSet::SINK | InterestMaskSet::SERVER, |_| {});
    loop {
        if relire.replace(false) {
            let (d, vu) = (dire.clone(), Cell::new(false));
            ctx.borrow().introspect().get_sink_info_by_name("@DEFAULT_SINK@", move |l| match l {
                ListResult::Item(i) => {
                    vu.set(true);
                    d(Some((pourcent(i.volume.avg()), i.mute)));
                }
                ListResult::End | ListResult::Error if !vu.get() => d(None),
                _ => {}
            });
        }
        if !matches!(boucle.iterate(true), IterateResult::Success(_)) || ctx.borrow().get_state() != State::Ready {
            return None;
        }
    }
}

pub fn surveiller(dire: impl Fn(Son) + Send + 'static) {
    let _ = std::thread::Builder::new().name("son".into()).stack_size(256 << 10).spawn(move || {
        let dernier = Cell::new(None);
        let dire: Rc<dyn Fn(Son)> = Rc::new(move |s| if dernier.replace(Some(s)) != Some(s) { dire(s) });
        // PipeWire démarre après la barre, ou redémarre : quelques essais de plus en plus espacés, jamais sans fin rapide
        for attente in [2, 5, 15, 60].into_iter().chain(std::iter::repeat(600)) {
            suivre(&dire);
            dire(None);
            std::thread::sleep(Duration::from_secs(attente));
        }
    });
}
