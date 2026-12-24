//! Un relevé par seconde, et seulement quand la fenêtre est vue.

use crate::releves::{Moniteur, Releve, octets, virgule};
use slint::{Color, ComponentHandle, ModelRc, Timer, TimerMode, VecModel};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, police_classique};
use std::cell::{Cell, RefCell};
use std::collections::VecDeque;
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Chiffre, Fenetre, Ligne, Pont, Programme, Theme};

const PERIODE: Duration = Duration::from_secs(1);
/// Relevés restés sans dessin : la fenêtre est cachée (`socle::fenetre::suivre_dessins`)
const SANS_DESSIN: u32 = 3;
/// Programmes : le plus gros d'un relevé. Relus une fois sur 2 quand la liste est montrée, sinon une fois sur 3.
const TOURS_VUS: u32 = 2;
const TOURS_CACHES: u32 = 3;

pub struct Interface {
    pub fenetre: Fenetre,
    moniteur: RefCell<Moniteur>,
    minuterie: Timer,
    sans_dessin: Cell<u32>,
    tour: Cell<u32>,
    chiffres: Rc<VecModel<Chiffre>>,
    cartes: Rc<VecModel<Ligne>>,
    capteurs: Rc<VecModel<Ligne>>,
    pilotage: Rc<VecModel<Ligne>>,
    programmes: Rc<VecModel<Programme>>,
    claude: Rc<Assistant>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

/// Une seconde demande d'ouverture : la fenêtre se signale.
pub fn montrer() {
    let _ = slint::invoke_from_event_loop(|| {
        if let Some(i) = ICI.with_borrow(Weak::upgrade) {
            smoky_socle::fenetre::demander_attention(i.fenetre.window());
        }
    });
}

impl Interface {
    pub fn nouvelle(moniteur: Moniteur) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Moniteur", &fenetre);
        let i = Rc::new(Interface {
            fenetre,
            moniteur: RefCell::new(moniteur),
            minuterie: Timer::default(),
            sans_dessin: Cell::new(0),
            tour: Cell::new(0),
            chiffres: Default::default(),
            cartes: Default::default(),
            capteurs: Default::default(),
            pilotage: Default::default(),
            programmes: Default::default(),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let p = i.pont();
        p.set_chiffres(ModelRc::from(i.chiffres.clone()));
        p.set_cartes(ModelRc::from(i.cartes.clone()));
        p.set_capteurs(ModelRc::from(i.capteurs.clone()));
        p.set_pilotage(ModelRc::from(i.pilotage.clone()));
        p.set_programmes(ModelRc::from(i.programmes.clone()));
        let c = i.claude.clone();
        p.on_demander(move || c.ouvrir());
        ICI.set(Rc::downgrade(&i));
        i.relever(true, Instant::now());
        Ok(i)
    }

    pub fn pont(&self) -> Pont<'_> {
        self.fenetre.global::<Pont>()
    }

    // ---------------------------------------------------------------- rythme

    pub fn demarrer(self: &Rc<Self>) {
        let faible = Rc::downgrade(self);
        self.minuterie.start(TimerMode::Repeated, PERIODE, move || {
            if let Some(i) = faible.upgrade() {
                i.seconde(Instant::now());
            }
        });
    }

    pub fn active(&self) -> bool {
        self.minuterie.running()
    }

    pub fn seconde(&self, maintenant: Instant) {
        if self.sans_dessin.get() >= SANS_DESSIN {
            return self.minuterie.stop();
        }
        self.sans_dessin.set(self.sans_dessin.get() + 1);
        let tours = if self.pont().get_programmes_vus() { TOURS_VUS } else { TOURS_CACHES };
        let tour = (self.tour.get() + 1) % tours;
        self.tour.set(tour);
        self.relever(tour == 0, maintenant);
        // même si rien n'a changé : c'est la réponse à cette demande qui dit que la fenêtre est vue
        self.fenetre.window().request_redraw();
    }

    /// La fenêtre vient d'être dessinée. Après une pause, écarts et courbes repartent de maintenant.
    pub fn dessinee(self: &Rc<Self>, maintenant: Instant) {
        if self.sans_dessin.replace(0) >= SANS_DESSIN && !self.active() {
            self.moniteur.borrow_mut().repartir(maintenant);
            self.demarrer();
        }
    }

    // ---------------------------------------------------------------- affichage

    pub fn relever(&self, programmes: bool, maintenant: Instant) {
        let mut m = self.moniteur.borrow_mut();
        let r = m.releve(programmes, maintenant);
        self.peindre(&r, &m.histo);
    }

    fn peindre(&self, r: &Releve, histo: &[VecDeque<f64>; 4]) {
        let p = self.pont();
        let t = self.fenetre.global::<Theme>();
        let beast = r.smokyd.mode == "BEAST";
        let accent = if beast { t.get_ember() } else { t.get_glacier() };
        let chaleur = |d: i64| match d {
            90.. => t.get_ember(),
            75.. => t.get_amber(),
            _ => t.get_mint(),
        };
        p.set_mode(r.smokyd.mode.as_str().into());
        p.set_beast(beast);
        p.set_alimentation(if r.secteur { "Secteur" } else { "Batterie" }.into());

        let c = |titre: &str, valeur: String, unite: &str, detail: String, h: usize, maxi: f64, teinte: Color| {
            let (courbe, aire) = tracer(&histo[h], maxi);
            Chiffre { titre: titre.into(), valeur: valeur.into(), unite: unite.into(), detail: detail.into(), courbe, aire, teinte }
        };
        let ou = |v: Option<String>| v.unwrap_or_else(|| "—".into());
        let b = r.batterie.as_ref();
        let ghz = r.mhz.map(|m| format!("{} GHz · {} cœurs", virgule(m as f64 / 1000.0, 1), r.coeurs.len()));
        let chaud = r.temperatures.first().map(|(n, _)| format!("le plus chaud : {n}"));
        accorder(
            &self.chiffres,
            vec![
                c("PROCESSEUR", r.cpu.to_string(), "%", ghz.unwrap_or_default(), 0, 100.0, accent),
                c(
                    "MÉMOIRE",
                    r.memoire.pourcent.to_string(),
                    "%",
                    format!("{} sur {}", go(r.memoire.utilise), go(r.memoire.total)),
                    1,
                    100.0,
                    accent,
                ),
                c(
                    if r.secteur { "ÉNERGIE · SECTEUR" } else { "ÉNERGIE · BATTERIE" },
                    ou(b.and_then(|b| b.watts).map(|w| virgule(w, 1))),
                    "W",
                    b.map_or("pas de batterie".into(), detail_batterie),
                    2,
                    20.0,
                    t.get_mint(),
                ),
                c(
                    "CHALEUR",
                    ou(r.chaleur().map(|d| d.to_string())),
                    "°C",
                    chaud.unwrap_or_default(),
                    3,
                    100.0,
                    chaleur(r.chaleur().unwrap_or(0)),
                ),
            ],
        );

        let cartes = r.cartes.iter().map(|c| {
            let valeur = match c {
                _ if !c.eveillee => "endormie · 0 W".into(),
                _ if c.charge.is_some() => {
                    let mut d = format!("{} %", c.charge.unwrap_or(0));
                    d += &c.degres.filter(|d| *d != 0).map(|d| format!(" · {d} °C")).unwrap_or_default();
                    d + &c.watts.map(|w| format!(" · {} W", virgule(w, 1))).unwrap_or_default()
                }
                _ => c.mhz.filter(|m| *m != 0).map_or("active".into(), |m| format!("{m} MHz")),
            };
            let teinte = match c {
                _ if !c.eveillee => t.get_faint(),
                _ if c.rtx => t.get_ember(),
                _ => t.get_mint(),
            };
            Ligne { nom: c.nom.into(), valeur: valeur.into(), teinte }
        });
        accorder(&self.cartes, cartes.collect());
        let mut notes = vec![];
        if r.cartes.iter().any(|c| c.rtx && !c.eveillee) {
            notes.push("La RTX dort tant qu'aucun jeu ne la demande : le Moniteur ne la réveille jamais.");
        }
        if r.cartes.iter().any(|c| c.repos()) {
            notes.push("La RTX est éveillée mais au repos : relue toutes les 30 s seulement, pour qu'elle puisse se rendormir.");
        }
        p.set_note_cartes(notes.join("\n").into());

        let temps = r.temperatures.iter().map(|(n, d)| Ligne { nom: n.into(), valeur: format!("{d} °C").into(), teinte: chaleur(*d) });
        let fans = r.ventilateurs.iter().map(|(n, v)| Ligne {
            nom: n.into(),
            valeur: if *v > 0 { format!("{v} tr/min") } else { "à l'arrêt".into() }.into(),
            teinte: t.get_dim(),
        });
        accorder(&self.capteurs, temps.chain(fans).collect());
        let (utilise, total) = r.disque;
        p.set_disque(format!("{} / {}", go(utilise), go(total)).into());
        p.set_disque_part((utilise as f64 / total.max(1) as f64 * 100.0).round() as f32 / 100.0);
        p.set_sante(b.and_then(|b| b.sante).map(|s| format!("{s} %")).unwrap_or_default().into());

        let s = &r.smokyd;
        let mode = if !s.present || s.mode.is_empty() { "—" } else { &s.mode };
        let choix = s.choisi.map_or("", |c| if c { " · choisi dans Helper" } else { " · automatique" });
        let ligne = |nom: &str, valeur: String| Ligne { nom: nom.into(), valeur: valeur.into(), teinte: t.get_dim() };
        accorder(
            &self.pilotage,
            vec![
                ligne("Mode", format!("{mode}{choix}")),
                ligne("Puissance du processeur", ou(s.cpu_watts.map(|w| virgule(w, 1) + " W"))),
                ligne("Limite longue (PL1)", ou(s.cpu_pl1_w.map(|w| format!("{w} W")))),
            ],
        );
        p.set_smokyd(s.present);
        p.set_avis(s.avis_titre.as_str().into());
        p.set_avis_detail(s.avis_message.as_str().into());
        p.set_avis_alerte(s.avis_alerte);

        let programmes = r.programmes.iter().map(|x| Programme {
            nom: x.nom.as_str().into(),
            cpu: format!("{} %", virgule(x.cpu, 1)).into(),
            memoire: if x.memoire >= 1 << 30 { go(x.memoire) } else { format!("{} Mo", (x.memoire + (1 << 19)) >> 20) }.into(),
            part: (x.cpu / 100.0).clamp(0.0, 1.0) as f32,
            fort: x.cpu >= 50.0,
        });
        accorder(&self.programmes, programmes.collect());
    }
}

fn go(n: u64) -> String {
    if n >= 1 << 40 { octets(n) } else { format!("{} Go", virgule(n as f64 / (1u64 << 30) as f64, 1)) }
}

fn detail_batterie(b: &crate::releves::Batterie) -> String {
    let mut d = b.pourcent.map_or("—".into(), |p| format!("{p} %"));
    if let Some(r) = &b.reste {
        d += &format!(" · {r}{}", if b.etat == "Charging" { " avant la fin de charge" } else { " restantes" });
    }
    d + &b.limite.filter(|l| (1..100).contains(l)).map(|l| format!(" · limite {l} %")).unwrap_or_default()
}

/// La courbe et son aire, dans un cadre de 119 × 100 ; le dernier point est au bord droit.
fn tracer(h: &VecDeque<f64>, maxi: f64) -> (slint::SharedString, slint::SharedString) {
    if h.len() < 2 {
        return Default::default();
    }
    let m = h.iter().copied().fold(maxi, f64::max);
    let x0 = 120 - h.len();
    let mut t = String::with_capacity(h.len() * 10);
    for (i, v) in h.iter().enumerate() {
        t += &format!("{}{} {:.1}", if i == 0 { "M" } else { "L" }, x0 + i, 97.0 - 94.0 * v / m);
    }
    let aire = format!("{t}L119 100L{x0} 100Z");
    (t.into(), aire.into())
}
