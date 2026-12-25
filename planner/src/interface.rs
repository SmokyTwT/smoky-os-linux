//! La fenêtre : textes calculés depuis les données, gestes, téléchargements en fond.
//!
//! Aucun travail quand elle est cachée : une minuterie par minute (ligne « maintenant », « dans 12 min »), arrêtée dès qu'un dessin
//! demandé ne vient pas, reprise au dessin suivant. Un fichier réécrit par le widget, l'actualisation ou Campus est relu aussitôt
//! si la fenêtre est vue, sinon à son retour.

use crate::changements::{self, MOIS, hm, jour_court, poser};
use crate::modele::*;
use crate::{actualiser, ics};
use slint::{Color, ComponentHandle, Model, ModelRc, SharedString, Timer, TimerMode, VecModel};
use smoky_session::temps::{MINUTE, Quand, civil, iso_jour, lire_jour, locale_de, monotone};
use smoky_session::{emploi, reseau};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, demander_attention, police_classique, suivre_dessins};
use std::cell::{Cell, RefCell};
use std::collections::{HashSet, VecDeque};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};
use std::sync::{Arc, Mutex};
use std::time::Duration;

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{
    Agenda, Autre as AutreVu, Detail, Devoir as DevoirVu, Edition, EditionDevoir, EnMemeTemps, Fenetre, Genre as GenreVu, Jour as JourVu,
    Partiel, Pont, Prochain, Seance as SeanceVue, Theme,
};

const JOURS: [&str; 7] = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];
const JOURS_LONGS: [&str; 7] = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
/// Retiré par une actualisation pendant que sa fiche était ouverte
const DISPARU: &str = "Ce cours n'est plus dans l'emploi du temps.";
/// Dessins demandés et jamais venus : la fenêtre est cachée (`socle::fenetre::suivre_dessins`)
const SANS_DESSIN: u32 = 2;

/// (teinte de la case, encre lisible d'un petit texte)
fn teintes(genre: &str) -> (Color, Color) {
    let c = |rvb: u32| Color::from_argb_encoded(0xFF00_0000 | rvb);
    match genre {
        "CM" => (c(0xD1D5DB), c(0xD1D5DB)),
        "TD" => (c(0xA4A8B2), c(0xA4A8B2)),
        "TP" => (c(0x8E95A2), c(0x8E95A2)),
        "Examen" => (c(0xFF6A45), c(0xFF8A6B)),
        _ => (c(0x6A6E78), c(0xA4A8B2)),
    }
}

fn minutes(q: Quand) -> i32 {
    (q.heure() * 60 + q.minute()) as i32
}

fn heure(m: i32) -> String {
    format!("{:02}:{:02}", m / 60, m % 60)
}

fn s(n: usize) -> &'static str {
    if n > 1 { "s" } else { "" }
}

/// « 15 janv. 2027 »
fn date_longue(jour: i64) -> String {
    let (a, m, j) = civil(jour);
    format!("{j} {} {a}", MOIS[m as usize - 1])
}

/// Échéance d'un devoir
fn echeance(jour: i64, aujourdhui: i64) -> String {
    match jour - aujourdhui {
        ..0 => "en retard".into(),
        0 => "aujourd'hui".into(),
        1 => "demain".into(),
        _ => jour_court(jour),
    }
}

/// « A · B » : les intitulés, chacun une fois
fn intitules(l: &[Place]) -> String {
    let mut vus: Vec<&str> = vec![];
    for p in l {
        if !vus.contains(&p.seance.titre.as_str()) {
            vus.push(&p.seance.titre);
        }
    }
    vus.join(" · ")
}

// ==================================================================== agendas en ligne

struct Demande {
    url: String,
    nom: String,
}

/// File des téléchargements : un seul fil à la fois, qui la vide. Une adresse en attente ou en cours n'est pas redemandée.
#[derive(Default)]
struct Demandes {
    attente: VecDeque<Demande>,
    en_cours: String,
    fil: bool,
    arret: bool,
}

type FileDemandes = Arc<Mutex<Demandes>>;

fn tenir(f: &FileDemandes) -> std::sync::MutexGuard<'_, Demandes> {
    f.lock().unwrap_or_else(|e| e.into_inner())
}

/// Fil de fond : télécharge et comprend. Il ne touche jamais aux cours : le résultat part vers la fenêtre.
fn vider(file: FileDemandes) {
    loop {
        let d = {
            let mut f = tenir(&file);
            f.en_cours.clear();
            let suivante = if f.arret { None } else { f.attente.pop_front() };
            let Some(d) = suivante else {
                f.fil = false;
                return;
            };
            f.en_cours = d.url.clone();
            d
        };
        let recu = actualiser::recevoir(&d.url, false);
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(i) = ici() {
                i.appliquer(d, recu);
            }
        });
    }
}

// ==================================================================== interface

#[derive(Default)]
struct Listes {
    jours: Rc<VecModel<JourVu>>,
    seances: Rc<VecModel<SeanceVue>>,
    devoirs: Rc<VecModel<DevoirVu>>,
    cours: Rc<VecModel<SharedString>>,
    agendas: Rc<VecModel<Agenda>>,
}

/// Une séance telle que la grille la place : rangs de ses voisines dans la même liste
struct Vue {
    id: String,
    iso: String,
    jour: i64,
    debut: i32,
    couloir: usize,
    couloirs: usize,
    voisins: Vec<usize>,
}

pub struct Interface {
    pub fenetre: Fenetre,
    pub planner: RefCell<Planner>,
    /// Lundi montré
    semaine: Cell<i64>,
    vue_jour: Cell<bool>,
    jour: Cell<i64>,
    /// Séance ou devoir de la fiche ouverte
    ouvert: RefCell<(String, String)>,
    vues: RefCell<Vec<Vue>>,
    listes: Listes,
    demandes: FileDemandes,
    message: Timer,
    confirmation: Timer,
    minuterie: Timer,
    sans_dessin: Cell<u32>,
    a_relire: Cell<bool>,
    claude: Rc<Assistant>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

fn ici() -> Option<Rc<Interface>> {
    ICI.with_borrow(Weak::upgrade)
}

/// Une seconde demande d'ouverture : la fenêtre se signale, avec l'élément demandé s'il y en a un.
pub fn montrer(element: String) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(i) = ici() {
            i.montrer_element(&element);
            demander_attention(i.fenetre.window());
        }
    });
}

pub fn relire_en_ligne() {
    if let Some(i) = ici() {
        i.relire_en_ligne();
    }
}

/// Le fichier réécrit par le widget, l'actualisation ou Campus : un fil endormi, réveillé par le noyau.
pub fn suivre(fichier: &Path) {
    use rustix::fs::inotify::{self, CreateFlags, WatchFlags};
    let Some((dossier, nom)) = fichier.parent().zip(fichier.file_name()) else { return };
    let nom = nom.to_owned();
    let pret = std::fs::create_dir_all(dossier).ok().and_then(|()| {
        let i = inotify::init(CreateFlags::CLOEXEC).ok()?;
        inotify::add_watch(&i, dossier, WatchFlags::MOVED_TO | WatchFlags::CLOSE_WRITE).ok()?;
        Some(i)
    });
    let Some(ino) = pret else { return };
    smoky_session::commande::a_part(move || {
        let mut tampon = [std::mem::MaybeUninit::uninit(); 4096];
        let mut lecteur = inotify::Reader::new(&ino, &mut tampon);
        loop {
            match lecteur.next() {
                Ok(e) if e.file_name().is_some_and(|f| f.to_bytes() == nom.as_encoded_bytes()) => {
                    let _ = slint::invoke_from_event_loop(|| {
                        if let Some(i) = ici() {
                            i.fichier_change();
                        }
                    });
                }
                Ok(_) | Err(rustix::io::Errno::INTR) => {}
                Err(_) => return,
            }
        }
    });
}

type Geste = Result<(), String>;

impl Interface {
    pub fn nouvelle(planner: Planner) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Planner", &fenetre);
        let n = emploi::heure();
        let i = Rc::new(Interface {
            fenetre,
            semaine: Cell::new(lundi(n.jour())),
            vue_jour: Cell::new(false),
            jour: Cell::new(if n.jour_semaine() < 6 { n.jour_semaine() as i64 } else { 0 }),
            ouvert: RefCell::default(),
            vues: RefCell::default(),
            listes: Listes::default(),
            demandes: FileDemandes::default(),
            message: Timer::default(),
            confirmation: Timer::default(),
            minuterie: Timer::default(),
            sans_dessin: Cell::new(0),
            a_relire: Cell::new(false),
            planner: RefCell::new(planner),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let (p, l) = (i.pont(), &i.listes);
        p.set_jours(ModelRc::from(l.jours.clone()));
        p.set_seances(ModelRc::from(l.seances.clone()));
        p.set_devoirs(ModelRc::from(l.devoirs.clone()));
        p.set_cours(ModelRc::from(l.cours.clone()));
        p.set_agendas(ModelRc::from(l.agendas.clone()));
        p.set_rappels(ModelRc::new(VecModel::from(RAPPELS.map(|r| r as i32).to_vec())));
        let genres: Vec<GenreVu> = GENRES.iter().map(|g| GenreVu { nom: (*g).into(), teinte: teintes(g).0 }).collect();
        p.set_genres(ModelRc::new(VecModel::from(genres)));
        i.brancher();
        ICI.set(Rc::downgrade(&i));
        i.peindre();
        i.pont().set_defilement(i.defilement());
        if i.planner.borrow().perdu {
            i.dire("Emploi du temps illisible : l'ancien fichier sera gardé à côté.");
        }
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
                #[allow(clippy::redundant_closure_call)]
                p.$on(move |$($a),*| {
                    let $i = faible.upgrade().expect("la fenêtre vit autant que l'interface");
                    $corps
                });
            }};
        }
        sur!(on_demander, |i| i.claude.ouvrir());
        sur!(on_decaler, |i, n| i.decaler(i64::from(n)));
        sur!(on_revenir, |i| i.montrer_jour(emploi::heure().jour()));
        sur!(on_voir, |i, jour| {
            i.vue_jour.set(jour);
            i.peindre_semaine()
        });
        sur!(on_choisir_jour, |i, j| {
            i.jour.set(i64::from(j));
            i.vue_jour.set(true);
            i.peindre_semaine()
        });
        sur!(on_aller, |i, iso| i.aller(&iso));
        sur!(on_ouvrir_seance, |i, id, iso| i.ouvrir_seance(&id, &iso));
        sur!(on_nouveau_cours, |i, jour, debut| {
            let e = Edition { genre: "Autre".into(), jour, debut, fin: (debut + 120).min(23 * 60 + 45), ..Default::default() };
            i.pont().set_edition(e);
            i.pont().set_fiche("cours".into())
        });
        sur!(on_modifier, |i| i.modifier());
        sur!(on_enregistrer, |i, e| i.geste(i.enregistrer_cours(&e)));
        sur!(on_supprimer, |i, ce_jour| i.supprimer(ce_jour));
        sur!(on_ouvrir_devoir, |i, id| i.ouvrir_devoir(&id));
        sur!(on_cocher, |i, id| {
            let fait = i.planner.borrow().devoir(&id).map(|d| d.fait);
            if let Some(f) = fait {
                i.planner.borrow_mut().cocher(&id, !f);
                i.enregistrer("");
            }
        });
        sur!(on_effacer_devoir, |i, id| i.effacer_devoir(&id));
        sur!(on_ajouter_devoir, |i, titre, cours, dans| i.ajouter_devoir(titre.trim(), cours.trim(), dans));
        sur!(on_corriger_devoir, |i, titre, cours, pour| i.geste(i.corriger_devoir(titre.trim(), cours.trim(), &pour)));
        sur!(on_choisir_rappel, |i, m| i.choisir_rappel(i64::from(m)));
        sur!(on_importer_lien, |i, url, nom| i.telecharger(vec![Demande { url: url.trim().into(), nom: nom.trim().into() }]));
        sur!(on_importer_fichier, |_i| choisir_fichier());
        sur!(on_tout_relire, |i| i.tout_relire());
        sur!(on_fermer, |i| i.pont().set_fiche("".into()));

        p.on_heure(|m| heure(m).into());
        p.on_pour_dans(|n| {
            let auj = emploi::heure().jour();
            echeance(auj + i64::from(n), auj).into()
        });
        p.on_pour_le(|iso| lire_jour(&iso).map_or("sans date".into(), |j| echeance(j, emploi::heure().jour()).into()));
        p.on_decaler_jour(|iso, n| {
            // jamais avant aujourd'hui, sauf un devoir déjà en retard, qui garde sa date
            let auj = emploi::heure().jour();
            let j = lire_jour(&iso).unwrap_or(auj);
            iso_jour((j + i64::from(n)).max(j.min(auj))).into()
        });
        sur!(on_jusqu_au, |i, id, jour, semaines| date_longue(i.jour_de(&id, i64::from(jour)) + 7 * i64::from(semaines)).into());
        sur!(on_caches, |i, id, iso, couloirs| {
            let v = i.vues.borrow();
            let moi = v.iter().find(|x| id == x.id && iso == x.iso);
            moi.map_or(0, |m| m.voisins.iter().filter(|j| v[**j].couloir >= couloirs as usize).count() as i32)
        });
        sur!(on_voisine, |i, rang, jours, seances, place| i.voisine(rang, jours, seances, place));
    }

    // ---------------------------------------------------------------- messages et enregistrement

    pub fn dire(&self, t: &str) {
        self.pont().set_message(t.into());
        let f = self.fenetre.as_weak();
        self.message.start(TimerMode::SingleShot, Duration::from_secs(5), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_message("".into());
            }
        });
    }

    fn enregistrer(&self, texte: &str) {
        let r = {
            let mut p = self.planner.borrow_mut();
            p.verrouiller().and_then(|_verrou| p.enregistrer())
        };
        self.peindre();
        match r {
            Err(e) => self.dire(&format!("Enregistrement impossible : {}", panne(&e))),
            Ok(()) if !texte.is_empty() => self.dire(texte),
            _ => {}
        }
    }

    fn geste(&self, r: Geste) -> bool {
        if let Err(e) = &r {
            self.dire(e);
        }
        r.is_ok()
    }

    /// Le widget, l'actualisation ou Campus a écrit : relu tout de suite si la fenêtre est vue, sinon à son retour.
    pub fn fichier_change(&self) {
        if self.cachee() {
            self.a_relire.set(true);
        } else {
            self.relire();
        }
    }

    /// Relit le fichier s'il a été réécrit par quelqu'un d'autre.
    pub fn relire(&self) {
        self.a_relire.set(false);
        {
            let mut p = self.planner.borrow_mut();
            if !p.change_ailleurs() {
                return;
            }
            let _verrou = p.verrouiller();
            p.charger();
        }
        self.peindre();
    }

    // ---------------------------------------------------------------- minute qui passe

    pub fn cachee(&self) -> bool {
        self.sans_dessin.get() >= SANS_DESSIN
    }

    /// Une fois la fenêtre ouverte : la minute, et le retour après avoir été cachée.
    pub fn vivre(self: &Rc<Self>) {
        let faible = Rc::downgrade(self);
        suivre_dessins(self.fenetre.window(), move || {
            if let Some(i) = faible.upgrade() {
                i.dessinee();
            }
        });
        self.programmer();
    }

    fn programmer(self: &Rc<Self>) {
        let reste = MINUTE - emploi::heure().0.rem_euclid(MINUTE);
        let faible = Rc::downgrade(self);
        self.minuterie.start(TimerMode::SingleShot, Duration::from_micros(reste as u64 + 50_000), move || {
            if let Some(i) = faible.upgrade() {
                i.minute();
            }
        });
    }

    pub fn minute(self: &Rc<Self>) {
        if self.cachee() {
            return; // plus de minuterie : le prochain dessin la relance
        }
        self.sans_dessin.set(self.sans_dessin.get() + 1);
        self.peindre();
        // même si rien n'a changé : c'est la réponse à cette demande qui dit que la fenêtre est vue
        self.fenetre.window().request_redraw();
        self.programmer();
    }

    pub fn dessinee(self: &Rc<Self>) {
        if self.sans_dessin.replace(0) >= SANS_DESSIN {
            // après ce dessin, pas pendant
            let faible = Rc::downgrade(self);
            Timer::single_shot(Duration::ZERO, move || {
                if let Some(i) = faible.upgrade() {
                    i.relire();
                    i.peindre();
                    i.programmer();
                }
            });
        }
    }

    // ---------------------------------------------------------------- navigation

    fn decaler(&self, n: i64) {
        if self.vue_jour.get() {
            let j = self.semaine.get() + self.jour_montre() + n;
            self.semaine.set(lundi(j));
            self.jour.set(j - lundi(j));
        } else {
            self.semaine.set(self.semaine.get() + 7 * n);
        }
        self.peindre_semaine();
    }

    fn montrer_jour(&self, jour: i64) {
        self.semaine.set(lundi(jour));
        self.jour.set(jour - lundi(jour));
        self.peindre_semaine();
    }

    /// Vue Jour à cette date : tous les cours y sont côte à côte.
    pub fn aller(&self, iso: &str) {
        if let Some(j) = lire_jour(iso) {
            self.pont().set_devoirs_montres(false);
            self.vue_jour.set(true);
            self.montrer_jour(j);
        }
    }

    /// `--ouvrir seance:<étiquette>` ou `devoir:<étiquette>` : montre, ne change jamais une donnée. Une fiche de cours ne se lit
    /// qu'elle : elle cède la place ; toute autre fiche, un devoir à moitié tapé ou une suppression à confirmer reste intact.
    pub fn montrer_element(&self, element: &str) {
        let Some((genre @ ("seance" | "devoir"), etiq, _)) = smoky_socle::ouvrir::lire(element) else { return };
        let p = self.pont();
        let lue = p.get_fiche() == "seance";
        let saisie = !p.get_nouveau().trim().is_empty() || !p.get_cours_nouveau().is_empty() || !p.get_arme().is_empty();
        if (!p.get_fiche().is_empty() && !lue) || p.get_choix_cours() || saisie {
            return self.dire("Saisie en cours : rien d'autre n'a été ouvert");
        }
        let id = {
            let pl = self.planner.borrow();
            let ids: Vec<&String> = if genre == "devoir" { pl.devoirs.iter().map(|d| &d.id).collect() } else { pl.seances.iter().map(|s| &s.id).collect() };
            ids.into_iter().find(|x| etiquette(x) == etiq).cloned()
        };
        let Some(id) = id else {
            return self.dire(if genre == "devoir" { "Ce devoir n'existe plus" } else { "Ce cours n'existe plus" });
        };
        p.set_fiche("".into());
        if genre == "devoir" {
            return self.ouvrir_devoir(&id);
        }
        // à la semaine de la prochaine fois, ou de la première si le cours est terminé
        let jour = {
            let pl = self.planner.borrow();
            let Some((seance, debut)) = pl.seance(&id).and_then(|s| Some((s, s.debut_q()?))) else { return };
            let n = emploi::heure();
            let vues = seance.occurrences(n.jour() - 1, n.jour().max(debut.jour()) + 400);
            vues.iter().find(|(_, f)| *f > n).map_or(debut, |(d, _)| *d).jour()
        };
        p.set_devoirs_montres(false);
        self.montrer_jour(jour);
        self.ouvrir_seance(&id, &iso_jour(jour));
    }

    // ---------------------------------------------------------------- cours

    pub fn ouvrir_seance(&self, id: &str, iso: &str) {
        let pl = self.planner.borrow();
        let Some(jour) = lire_jour(iso) else { return };
        let occ = pl.occurrences(jour, jour);
        let places = disposer(&occ);
        let Some(rang) = places.iter().position(|p| p.seance.id == id) else {
            return self.dire(DISPARU);
        };
        let x = places[rang].seance;
        let horaire = |i: usize| format!("{} – {}", hm(occ[i].0), hm(occ[i].1));
        let autres = places[rang].voisins.iter().map(|&i| AutreVu {
            id: places[i].seance.id.as_str().into(),
            iso: iso.into(),
            horaire: horaire(i).into(),
            titre: places[i].seance.titre.as_str().into(),
        });
        let d = Detail {
            id: id.into(),
            iso: iso.into(),
            titre: x.titre.as_str().into(),
            genre: x.genre.as_str().into(),
            encre: teintes(&x.genre).1,
            quand: format!("{} · {}", jour_court(jour), horaire(rang)).into(),
            salle: x.salle.as_str().into(),
            prof: x.prof.as_str().into(),
            notes: x.notes.trim().into(),
            repetee: x.repetee(),
            importee: x.source != MANUEL,
            autres: ModelRc::new(VecModel::from_iter(autres)),
        };
        self.ouvert.replace((id.into(), iso.into()));
        self.pont().set_detail(d);
        self.pont().set_fiche("seance".into());
    }

    fn modifier(&self) {
        let (id, iso) = self.ouvert.borrow().clone();
        let e = {
            let pl = self.planner.borrow();
            pl.seance(&id).and_then(|x| Some((x, x.debut_q()?, x.fin_q()?))).map(|(x, d, f)| Edition {
                id: id.as_str().into(),
                titre: x.titre.as_str().into(),
                genre: x.genre.as_str().into(),
                jour: lire_jour(&iso).map_or(0, |j| (j - lundi(j)) as i32),
                debut: minutes(d),
                fin: minutes(f),
                salle: x.salle.as_str().into(),
                prof: x.prof.as_str().into(),
                semaines: lire_jour(&x.jusqu_a).map_or(0, |u| ((u - d.jour()) / 7).max(0) as i32),
            })
        };
        match e {
            None => {
                self.pont().set_fiche("".into());
                self.dire(DISPARU);
            }
            Some(e) => {
                self.pont().set_edition(e);
                self.pont().set_fiche("cours".into());
            }
        }
    }

    /// Jour de la semaine choisi dans l'éditeur : pour un cours existant, dans la semaine de sa PREMIÈRE séance (le modifier
    /// depuis une semaine plus tardive ne recale pas la série) ; pour un nouveau, dans la semaine montrée.
    fn jour_de(&self, id: &str, rang: i64) -> i64 {
        let premiere = self.planner.borrow().seance(id).and_then(Seance::debut_q);
        premiere.map_or(self.semaine.get(), |d| lundi(d.jour())) + rang
    }

    pub fn enregistrer_cours(&self, e: &Edition) -> Geste {
        let titre = e.titre.trim();
        if titre.is_empty() {
            return Err("Donne un nom au cours.".into());
        }
        if e.fin <= e.debut {
            return Err("L'heure de fin doit être après l'heure de début.".into());
        }
        let jour = self.jour_de(&e.id, i64::from(e.jour));
        let iso = iso_jour(jour);
        let jusqu_a = if e.semaines > 0 { iso_jour(jour + 7 * i64::from(e.semaines)) } else { String::new() };
        let poser = |x: Seance| Seance {
            titre: titre.into(),
            genre: if e.genre.is_empty() { ics::genre(titre).into() } else { e.genre.to_string() },
            debut: format!("{iso}T{}", heure(e.debut)),
            fin: format!("{iso}T{}", heure(e.fin)),
            salle: e.salle.trim().into(),
            prof: e.prof.trim().into(),
            jusqu_a: jusqu_a.clone(),
            ..x
        };
        let texte = {
            let mut p = self.planner.borrow_mut();
            let (id, fait) = if e.id.is_empty() {
                (p.ajouter_seance(poser(Seance { source: MANUEL.into(), ..Default::default() })), "ajouté")
            } else if let Some(x) = p.seance_mut(&e.id) {
                // changer de jour déplace toute la série : les jours sans cours (vacances) suivent du même écart
                let ecart = x.debut_q().map_or(0, |d| jour - d.jour());
                for j in x.sauf.iter_mut() {
                    if let Some(n) = lire_jour(j) {
                        *j = iso_jour(n + ecart);
                    }
                }
                *x = poser(std::mem::take(x));
                (e.id.to_string(), "modifié")
            } else {
                // retiré pendant la modification : pas de copie ajoutée à la main
                drop(p);
                self.dire(DISPARU);
                return Ok(());
            };
            format!("« {titre} » {fait}{}", p.seance(&id).map_or(String::new(), |x| avertir(&p, x)))
        };
        self.enregistrer(&texte);
        Ok(())
    }

    fn supprimer(&self, ce_jour: bool) {
        let (id, iso) = self.ouvert.borrow().clone();
        let x = self.planner.borrow().seance(&id).map(|x| (x.titre.clone(), x.repetee()));
        self.pont().set_fiche("".into());
        let Some((titre, repetee)) = x else { return self.dire(DISPARU) };
        self.planner.borrow_mut().supprimer_seance(&id, ce_jour.then_some(&iso));
        self.enregistrer(&format!("« {titre} » supprimé{}", if ce_jour && repetee { " pour ce jour" } else { "" }));
    }

    // ---------------------------------------------------------------- devoirs et rappel

    pub fn ouvrir_devoir(&self, id: &str) {
        let pl = self.planner.borrow();
        let Some(d) = pl.devoir(id) else { return };
        self.ouvert.replace((id.into(), String::new()));
        let p = self.pont();
        let pour = d.pour.get(..10).unwrap_or(&d.pour).into();
        p.set_devoir(EditionDevoir { id: id.into(), titre: d.titre.as_str().into(), cours: d.cours.as_str().into(), pour });
        p.set_cours_devoir(d.cours.as_str().into());
        p.set_fiche("devoir".into());
    }

    fn ajouter_devoir(&self, titre: &str, cours: &str, dans: i32) -> bool {
        if titre.is_empty() {
            return false;
        }
        self.planner.borrow_mut().ajouter_devoir(titre, cours, &iso_jour(emploi::heure().jour() + i64::from(dans)));
        self.enregistrer(&if cours.is_empty() { "Devoir ajouté".into() } else { format!("Devoir ajouté · {cours}") });
        true
    }

    fn corriger_devoir(&self, titre: &str, cours: &str, pour: &str) -> Geste {
        if titre.is_empty() {
            return Err("Donne un nom au devoir.".into());
        }
        let id = self.ouvert.borrow().0.clone();
        if !self.planner.borrow_mut().corriger_devoir(&id, titre, cours, pour) {
            // supprimé ailleurs pendant la modification
            self.dire("Ce devoir n'existe plus.");
            return Ok(());
        }
        self.enregistrer(&format!("« {titre} » modifié"));
        Ok(())
    }

    /// Un premier appui arme, un second dans les 4 s supprime.
    fn effacer_devoir(&self, id: &str) {
        if self.pont().get_arme() != id {
            self.pont().set_arme(id.into());
            let f = self.fenetre.as_weak();
            self.confirmation.start(TimerMode::SingleShot, Duration::from_secs(4), move || {
                if let Some(f) = f.upgrade() {
                    f.global::<Pont>().set_arme("".into());
                }
            });
            return;
        }
        self.pont().set_arme("".into());
        let titre = self.planner.borrow().devoir(id).map(|d| d.titre.clone());
        if let Some(t) = titre {
            self.planner.borrow_mut().devoirs.retain(|d| d.id != id);
            self.enregistrer(&format!("« {t} » supprimé"));
        }
    }

    /// Le service des rappels regarde la date du fichier : il prend le nouveau délai sans être relancé.
    fn choisir_rappel(&self, m: i64) {
        if RAPPELS.contains(&m) && m != self.planner.borrow().rappel {
            self.planner.borrow_mut().rappel = m;
            self.enregistrer(&if m > 0 { format!("Rappel {m} min avant chaque cours") } else { "Plus de rappel avant les cours".into() });
        }
    }

    // ---------------------------------------------------------------- import

    pub fn importer_fichier(&self, f: &Path) {
        let lire = || -> std::io::Result<String> {
            // un caractère fait quatre octets au plus : au-delà, `ics::lire` refuse sans que tout ait été lu
            let mut b = vec![];
            std::fs::File::open(f)?.take(4 * ics::TAILLE_MAX as u64 + 4).read_to_end(&mut b)?;
            Ok(String::from_utf8_lossy(&b).into_owned())
        };
        let texte = match lire() {
            Ok(t) => t,
            Err(e) => return self.dire(&format!("Fichier illisible : {}", panne(&e))),
        };
        let nom = f.file_stem().unwrap_or_default().to_string_lossy().into_owned();
        match ics::lire(&texte) {
            Err(e) => self.dire(&format!("Calendrier illisible : {e}")),
            Ok(l) if l.is_empty() => self.dire(&format!("Aucun cours dans « {nom} » : rien n'a changé")),
            Ok(l) => {
                let n = self.planner.borrow_mut().importer_fichier(&nom, l);
                self.enregistrer(&format!("{n} séance{0} importée{0} depuis « {nom} »", s(n)));
            }
        }
    }

    fn telecharger(&self, demandes: Vec<Demande>) {
        let mut f = tenir(&self.demandes);
        for d in demandes {
            if !d.url.is_empty() && d.url != f.en_cours && f.attente.iter().all(|a| a.url != d.url) {
                f.attente.push_back(d);
            }
        }
        if f.arret || f.fil || f.attente.is_empty() {
            return;
        }
        f.fil = true;
        let file = self.demandes.clone();
        if std::thread::Builder::new().name("planner-agendas".into()).spawn(move || vider(file)).is_err() {
            f.fil = false;
        }
    }

    pub fn tout_relire(&self) {
        let l = self.planner.borrow().sources.iter().map(|s| Demande { url: s.url.clone(), nom: s.nom.clone() }).collect();
        self.telecharger(l);
    }

    /// À l'ouverture. Hors ligne ou sur une connexion limitée : les derniers cours connus restent, sans message.
    pub fn relire_en_ligne(&self) {
        if self.planner.borrow().sources.iter().all(|s| s.url.is_empty()) {
            return;
        }
        smoky_session::commande::a_part(|| {
            if reseau::Reseau::default().la(monotone()) {
                let _ = slint::invoke_from_event_loop(|| {
                    if let Some(i) = ici() {
                        i.tout_relire();
                    }
                });
            }
        });
    }

    /// Pose les cours reçus sur l'état ACTUEL : devoirs et cours ajoutés pendant le téléchargement restent, seules les séances de
    /// cette source sont remplacées.
    fn appliquer(&self, d: Demande, recu: Result<Vec<Seance>, ics::Refus>) {
        if tenir(&self.demandes).arret {
            return;
        }
        let seances = match recu {
            Ok(s) => s,
            Err(e) => return self.dire(&format!("Téléchargement impossible : {e}")),
        };
        self.relire();
        let (texte, annonces) = {
            let mut p = self.planner.borrow_mut();
            let connue = p.sources.iter().find(|s| s.url == d.url).map(|s| s.id.clone());
            let id = connue.or_else(|| p.sans_adresse(&seances));
            let id = id.unwrap_or_else(|| p.nouvelle_source(if d.nom.is_empty() { "Emploi du temps" } else { &d.nom }, &d.url));
            let mut nom = String::new();
            if let Some(s) = p.sources.iter_mut().find(|s| s.id == id) {
                s.url = d.url;
                nom = s.nom.clone();
            }
            let tag = format!("ics:{id}");
            if seances.is_empty() && p.seances.iter().any(|s| s.source == tag) {
                drop(p);
                return self.dire(&format!("« {nom} » est vide en ligne : les cours déjà là sont gardés."));
            }
            let n = seances.len();
            let changes = poser(&mut p, &id, seances).unwrap_or_default();
            (format!("{n} séance{0} importée{0} depuis « {nom} »", s(n)), changes)
        };
        self.enregistrer(&texte);
        // vus ici, les rappels ne les verront plus : c'est à la fenêtre de le dire
        if !annonces.is_empty() {
            smoky_session::commande::a_part(move || actualiser::annoncer(&annonces));
        }
    }

    /// Fermeture : plus rien n'est appliqué.
    pub fn arreter(&self) {
        let mut f = tenir(&self.demandes);
        f.arret = true;
        f.attente.clear();
    }

    // ---------------------------------------------------------------- affichage

    /// Le jour choisi, ou le dernier montré si la semaine est plus courte
    fn jour_montre(&self) -> i64 {
        self.jour.get().min(self.listes.jours.row_count() as i64 - 1).max(0)
    }

    pub fn peindre(&self) {
        self.peindre_semaine();
        self.peindre_volet();
    }

    fn peindre_semaine(&self) {
        let pl = self.planner.borrow();
        let (p, n, lundi) = (self.pont(), emploi::heure(), self.semaine.get());
        let occ = pl.occurrences(lundi, lundi + 6);
        // cinq jours, ou plus si des cours tombent le week-end
        let nombre = occ.iter().map(|o| o.0.jour_semaine() + 1).max().unwrap_or(0).max(5);
        let jours = (0..nombre).map(|i| {
            let j = lundi + i as i64;
            let (_, m, q) = civil(j);
            JourVu {
                nom: format!("{} {q}", JOURS[i]).into(),
                long: format!("{} {q} {}", JOURS_LONGS[i], MOIS[m as usize - 1]).into(),
                aujourdhui: j == n.jour(),
            }
        });
        accorder(&self.listes.jours, jours.collect());

        let (a, b) = (civil(lundi), civil(lundi + 6));
        let mois = |x: (i64, i64, i64)| MOIS[x.1 as usize - 1];
        p.set_semaine(
            if a.1 == b.1 { format!("{} – {} {} {}", a.2, b.2, mois(b), b.0) } else { format!("{} {} – {} {} {}", a.2, mois(a), b.2, mois(b), b.0) }
                .into(),
        );
        let jeudi = civil(lundi + 3);
        p.set_mois(mois(jeudi).into());
        p.set_annee(jeudi.0.to_string().into());
        p.set_vue_jour(self.vue_jour.get());
        p.set_jour(self.jour_montre() as i32);
        p.set_aujourdhui(if (0..7).contains(&(n.jour() - lundi)) { (n.jour() - lundi) as i32 } else { -1 });
        p.set_maintenant(minutes(n));

        let premiere = occ.iter().map(|o| o.0.heure()).min().unwrap_or(8).min(8);
        let derniere = occ.iter().map(|o| o.1.heure() + i64::from(o.1.minute() > 0)).max().unwrap_or(19).clamp(19, 24);
        p.set_premiere_heure(premiere as i32);
        p.set_heures((derniere - premiere + 1) as i32);

        let places = disposer(&occ);
        let vue = |(x, o): (&Place, &(Quand, Quand, &Seance))| {
            let (s, debut) = (x.seance, minutes(o.0));
            let horaire = format!("{} – {}", hm(o.0), hm(o.1));
            let plus = |t: &str| if t.is_empty() { String::new() } else { format!(", {t}") };
            let conflit = if x.voisins.is_empty() { "" } else { ", en même temps qu'un autre cours" };
            SeanceVue {
                id: s.id.as_str().into(),
                iso: iso_jour(o.0.jour()).into(),
                titre: s.titre.as_str().into(),
                long: s.titre.split_whitespace().max_by_key(|m| m.chars().count()).unwrap_or_default().into(),
                mots: s.titre.split_whitespace().take(40).collect::<Vec<_>>().join("\n").into(),
                dit: format!("{}, {} {horaire}{}{conflit}", s.titre, JOURS_LONGS[o.0.jour_semaine()], plus(&s.salle)).into(),
                horaire: horaire.into(),
                salle: s.salle.as_str().into(),
                prof: s.prof.as_str().into(),
                teinte: teintes(&s.genre).0,
                jour: o.0.jour_semaine() as i32,
                debut,
                // finie après minuit : jusqu'en bas de sa journée
                fin: if o.1.jour() > o.0.jour() { 24 * 60 } else { minutes(o.1).max(debut + 15) },
                couloir: x.couloir as i32,
                couloirs: x.couloirs as i32,
                conflit: !x.voisins.is_empty(),
            }
        };
        let vues: Vec<SeanceVue> = places.iter().zip(&occ).map(vue).collect();
        let places = places.into_iter().zip(&vues).map(|(x, v)| Vue {
            id: v.id.to_string(),
            iso: v.iso.to_string(),
            jour: i64::from(v.jour),
            debut: v.debut,
            couloir: x.couloir,
            couloirs: x.couloirs,
            voisins: x.voisins,
        });
        self.vues.replace(places.collect());
        accorder(&self.listes.seances, vues);
    }

    /// Minute en haut de la grille à l'ouverture : une heure avant maintenant, ou plus tôt si un cours pas encore fini a commencé.
    fn defilement(&self) -> i32 {
        let n = emploi::heure();
        let en_cours = self.planner.borrow().occurrences(n.jour(), n.jour()).iter().filter(|o| o.1 > n).map(|o| minutes(o.0) - 15).min();
        (minutes(n) - 60).min(en_cours.unwrap_or(i32::MAX)).clamp(0, 18 * 60)
    }

    fn peindre_volet(&self) {
        let pl = self.planner.borrow();
        let (p, n) = (self.pont(), emploi::heure());
        let auj = n.jour();
        let suite = |a: &str, b: &str| if b.is_empty() { a.to_string() } else { format!("{a} · {b}") };

        let mois = pl.occurrences(auj, auj + 60);
        let partiel = mois.iter().find(|(b, _, s)| s.genre == "Examen" && *b > n).map(|(b, _, s)| {
            let j = b.jour() - auj;
            Partiel {
                la: true,
                compte: match j {
                    0 => "aujourd'hui".into(),
                    1 => "demain".into(),
                    _ => format!("J-{j}").into(),
                },
                proche: j <= 3,
                titre: s.titre.as_str().into(),
                quand: suite(&format!("{} à {}", jour_court(b.jour()), hm(*b)), &s.salle).into(),
            }
        });
        p.set_partiel(partiel.unwrap_or_default());

        let conflits = pl.conflits(auj, auj + 13);
        let a_venir: Vec<_> = conflits.iter().filter(|g| g.iter().any(|p| p.fin > n)).collect();
        let en_meme_temps = a_venir.first().and_then(|g| {
            let (debut, fin) = (g.iter().map(|p| p.debut).min()?, g.iter().map(|p| p.fin).max()?);
            Some(EnMemeTemps {
                nombre: a_venir.len() as i32,
                iso: iso_jour(debut.jour()).into(),
                quand: format!("{} · {} – {}", jour_court(debut.jour()), hm(debut), hm(fin)).into(),
                titres: intitules(g).into(),
            })
        });
        p.set_en_meme_temps(en_meme_temps.unwrap_or_default());

        let prochain = mois.iter().filter(|o| o.0.jour() <= auj + 7).find(|o| o.1 > n).map(|(b, f, s)| {
            let min = (b.0 - n.0).div_euclid(MINUTE);
            let quand = match b.jour() - auj {
                _ if *b <= n => format!("en cours, fin à {}", hm(*f)),
                0 if min < 60 => format!("dans {min} min"),
                0 => format!("aujourd'hui à {}", hm(*b)),
                1 => format!("demain à {}", hm(*b)),
                _ => format!("{} à {}", changements::JOURS[b.jour_semaine()], hm(*b)),
            };
            Prochain { la: true, titre: s.titre.as_str().into(), quand: suite(&quand, &s.salle).into(), encre: teintes(&s.genre).1 }
        });
        p.set_prochain(prochain.unwrap_or_default());

        let faits: Vec<&Devoir> = pl.devoirs.iter().filter(|d| d.fait).collect();
        let devoirs = pl.a_faire().into_iter().chain(faits[faits.len().saturating_sub(5)..].iter().copied()).map(|d| {
            let pour = d.pour_q().map(Quand::jour);
            DevoirVu {
                id: d.id.as_str().into(),
                titre: d.titre.as_str().into(),
                cours: d.cours.as_str().into(),
                pour: pour.map_or(String::new(), |j| echeance(j, auj)).into(),
                fait: d.fait,
                retard: !d.fait && pour.is_some_and(|j| j < auj),
            }
        });
        accorder(&self.listes.devoirs, devoirs.collect());

        // cours proposés pour un devoir : ceux des 30 prochains jours, le plus proche en tête, puis les autres par ordre alphabétique
        let mut vus: HashSet<&str> = HashSet::new();
        let mut cours: Vec<&str> =
            mois.iter().filter(|o| o.0.jour() <= auj + 30 && o.1 > n).map(|o| o.2.titre.as_str()).filter(|t| vus.insert(t)).collect();
        let mut reste: Vec<&str> = pl.seances.iter().map(|s| s.titre.as_str()).filter(|t| vus.insert(t)).collect();
        reste.sort_by_cached_key(|t| (t.to_lowercase(), t.to_string()));
        cours.extend(reste);
        accorder(&self.listes.cours, cours.into_iter().filter(|c| !c.is_empty()).map(SharedString::from).collect());

        p.set_rappel(pl.rappel as i32);
        let agendas = pl.sources.iter().map(|s| Agenda {
            nom: s.nom.as_str().into(),
            etat: match (s.url.is_empty(), s.importe.is_empty()) {
                (true, _) => "sans adresse, n'est plus mis à jour".into(),
                (_, true) => "".into(),
                _ => format!("mis à jour le {}", s.importe.replace('T', " à ")).into(),
            },
        });
        accorder(&self.listes.agendas, agendas.collect());
        p.set_en_ligne(pl.sources.iter().any(|s| !s.url.is_empty()));
        p.set_campus(campus().map_or(String::new(), |q| iso_minute(q).replace('T', " à ")).into());
    }

    /// Séance suivante au clavier : `jours` d'écart (la plus proche de la même heure), ou `seances` dans la même journée.
    fn voisine(&self, rang: i32, jours: i32, seances: i32, place: i32) -> i32 {
        let vues = self.vues.borrow();
        let montree = |v: &&Vue| v.couloir < v.couloirs.min(place.max(1) as usize) && (!self.vue_jour.get() || v.jour == self.jour_montre());
        let mut ordre: Vec<(usize, &Vue)> = vues.iter().enumerate().filter(|(_, v)| montree(v)).collect();
        ordre.sort_by_key(|(_, v)| (v.jour, v.debut, v.couloir));
        let Some(ici) = ordre.iter().position(|(i, _)| *i == rang.max(0) as usize) else { return ordre.first().map_or(0, |o| o.0 as i32) };
        let moi = ordre[ici].1;
        let suivante = if jours != 0 {
            let cotes = ordre.iter().filter(|(_, v)| (v.jour - moi.jour) * i64::from(jours) > 0);
            cotes.min_by_key(|(_, v)| ((v.jour - moi.jour).abs(), (v.debut - moi.debut).abs()))
        } else {
            ordre.get((ici as i32 + seances).clamp(0, ordre.len() as i32 - 1) as usize)
        };
        suivante.map_or(rang, |o| o.0 as i32)
    }
}

/// Fin du message quand le cours enregistré tombe en même temps qu'un autre : enregistré quand même, c'est parfois voulu (deux
/// groupes de TD, une option).
fn avertir(p: &Planner, s: &Seance) -> String {
    let autres = p.chevauchements(s);
    match autres[..] {
        [] => String::new(),
        [(jour, x)] => format!(" · en même temps que « {} » ({})", x.titre, jour_court(jour)),
        [(jour, _), ..] => format!(" · en même temps que {} cours (dès le {})", autres.len(), jour_court(jour)),
    }
}

/// Dernières échéances reportées par SMOKY Campus ; `None` : il n'a jamais servi.
fn campus() -> Option<Quand> {
    use std::os::unix::fs::MetadataExt;
    let d = std::env::var_os("SMOKY_CAMPUS_DIR").filter(|d| !d.is_empty()).map(PathBuf::from);
    let d = d.unwrap_or_else(|| smoky_session::ecrit::donnees().join("smoky-campus"));
    std::fs::metadata(d.join("echeances.json")).ok().map(|m| locale_de(m.mtime()))
}

/// Une panne du disque, en français quand elle est courante
fn panne(e: &std::io::Error) -> String {
    match e.kind() {
        std::io::ErrorKind::StorageFull => "le disque est plein".into(),
        std::io::ErrorKind::PermissionDenied => "accès refusé".into(),
        std::io::ErrorKind::NotFound => "il n'existe plus".into(),
        _ => e.to_string(),
    }
}

/// Même règle que `etiquette` de `smoky_ui/ouvrir.py`, dont se sert la recherche du système.
pub fn etiquette(id: &str) -> String {
    let sur = |o: u8| o.is_ascii_alphanumeric() || b"._~-".contains(&o);
    id.bytes().map(|o| if sur(o) { (o as char).to_string() } else { format!("={o:02X}") }).collect()
}

/// La boîte de Plasma, dans un fil : la fenêtre reste vivante.
fn choisir_fichier() {
    smoky_session::commande::a_part(|| {
        let outil = std::env::var("SMOKY_KDIALOG").unwrap_or_else(|_| "kdialog".into());
        let depart = std::env::var("HOME").unwrap_or_else(|_| "/".into());
        let argv = [&outil, "--title", "Choisir un fichier .ics", "--getopenfilename", &depart, "Calendrier (*.ics)"];
        let r = smoky_session::commande::lancer(smoky_session::commande::commande(&argv), 3600.0);
        let _ = slint::invoke_from_event_loop(move || {
            let Some(i) = ici() else { return };
            match r {
                Ok(s) if s.ok => i.importer_fichier(Path::new(s.texte.trim_end_matches('\n'))),
                Ok(_) => {} // annulé
                Err(_) => i.dire("La boîte de choix de fichier n'a pas pu s'ouvrir"),
            }
        });
    });
}
