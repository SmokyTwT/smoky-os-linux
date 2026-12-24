//! Relie la fenêtre (Slint), la bibliothèque, les choix de l'utilisateur et les lancements.

use crate::etat::{self, Etat};
use crate::images::{Atelier, Demande, Forme, Images, Pixels};
use crate::lancer::{self, Essai, Ordre, PageSteam};
use crate::manette::{Geste, Manette};
use crate::menu::{self, Appli};
use crate::modele::{self, Affiches, Genre, Jeu, Source, Tri};
use crate::prefs::Prefs;
use crate::{Lieux, epic, steam};
use slint::platform::{Key, WindowEvent};
use slint::{ComponentHandle, Image, ModelRc, SharedString, Timer, TimerMode, VecModel};
use smokyd::prereglage::{self, Prereglage};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::process::Child;
use std::rc::Rc;
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::{Duration, Instant, SystemTime};

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Carte, Choix, Fait, Fenetre, Page, Phase, Pont, Rangee, Theme};

/// Sans signe du jeu après ce temps, on arrête d'attendre : Steam peut demander quelque chose dans sa fenêtre.
const ATTENTE: Duration = Duration::from_secs(300);
/// Une appli du menu encore ouverte après ce temps a démarré.
const DEMARREE: Duration = Duration::from_millis(2500);
/// Le lanceur a déjà reçu la demande : un second clic ne la répète pas avant ce temps.
const REPETE: u64 = 30;
const RECENTS: usize = 12;

pub struct Bibliotheque {
    jeux: Vec<Jeu>,
    /// Le reste du menu, à ajouter à la main
    applis: Vec<Appli>,
}

pub fn lire_bibliotheque(l: &Lieux) -> Bibliotheque {
    let mut jeux = steam::jeux(l);
    jeux.extend(epic::jeux(l));
    let mut applis = menu::applis(l);
    applis.sort_by_cached_key(|a| modele::simple(&a.jeu.nom));
    Bibliotheque { jeux, applis }
}

pub enum Nouvelle {
    Bibliotheque(Box<Bibliotheque>),
    Image(Demande, Pixels),
    Geste(Geste),
    Montrer,
}

/// Boîte aux lettres de l'interface : on y dépose depuis n'importe quel fil.
#[derive(Clone)]
pub struct Boite(Sender<Nouvelle>);

impl Boite {
    pub fn deposer(&self, n: Nouvelle) {
        if self.0.send(n).is_ok() {
            let _ = slint::invoke_from_event_loop(|| {
                if let Some(i) = ICI.with_borrow(Clone::clone) {
                    i.relever();
                }
            });
        }
    }
}

pub struct Lancement {
    cle: String,
    depuis: Instant,
    enfant: Option<Child>,
}

impl Drop for Lancement {
    /// On ne suit plus ce lancement, mais sa commande peut tourner encore : un fil attend sa fin, sans processus fantôme.
    fn drop(&mut self) {
        if let Some(mut c) = self.enfant.take() {
            std::thread::spawn(move || c.wait());
        }
    }
}

struct Etage {
    lieux: Lieux,
    prefs: Prefs,
    jeux: Vec<Jeu>,
    applis: Vec<Appli>,
    /// Montrés dans la bibliothèque, dans l'ordre
    montres: Vec<Carte>,
    etat: Etat,
    fiche: String,
    lancement: Option<Lancement>,
    lue: Option<Instant>,
}

pub struct Interface {
    pub fenetre: Fenetre,
    etage: RefCell<Etage>,
    boite: Boite,
    rx: Receiver<Nouvelle>,
    images: RefCell<Images>,
    affiches: RefCell<HashMap<String, Affiches>>,
    icones: RefCell<HashMap<String, Image>>,
    manette: RefCell<Option<Manette>>,
    /// Lecture et dessin dans d'autres fils ; faux pour les captures et les tests
    en_fond: bool,
    demo: bool,
    essai: RefCell<Essai>,
    colonnes: Cell<usize>,
    montree: Cell<bool>,
    devant: Cell<bool>,
    /// Dessinée depuis le dernier relevé de l'état
    dessinee: Cell<bool>,
    minuterie_etat: Timer,
    minuterie_lancement: Timer,
    minuterie_message: Timer,
    minuterie_fin: Timer,
}

thread_local! {
    static ICI: RefCell<Option<Rc<Interface>>> = const { RefCell::new(None) };
}

pub fn fermer() {
    ICI.set(None);
}

fn maintenant() -> u64 {
    SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs())
}

/// Minuit, heure du PC. L'heure d'été décale au pire « Hier » d'une heure.
fn minuit() -> u64 {
    let m = maintenant();
    let decalage = decalage_local(m).unwrap_or(0);
    let local = m as i64 + decalage;
    (local - local.rem_euclid(86_400) - decalage) as u64
}

/// Décalage de l'heure locale, lu dans `/etc/localtime` (format TZif, partie 64 bits).
fn decalage_local(m: u64) -> Option<i64> {
    let f = std::fs::read("/etc/localtime").ok()?;
    let n = |d: usize| Some(u32::from_be_bytes(f.get(d..d + 4)?.try_into().ok()?) as usize);
    if f.get(..4)? != b"TZif" || *f.get(4)? < b'2' {
        return None;
    }
    let tailles = |d: usize| Some([n(d + 20)?, n(d + 24)?, n(d + 28)?, n(d + 32)?, n(d + 36)?, n(d + 40)?]);
    let [isut, isstd, secondes, transitions, genres, noms] = tailles(0)?;
    let d = 44 + transitions * 5 + genres * 6 + noms + secondes * 8 + isstd + isut;
    let [_, _, _, transitions, ..] = tailles(d)?;
    let dates = d + 44;
    let date = |i: usize| Some(i64::from_be_bytes(f.get(dates + i * 8..dates + i * 8 + 8)?.try_into().ok()?));
    let i = (0..transitions).take_while(|i| date(*i).is_some_and(|t| t <= m as i64)).last();
    let genre = i.and_then(|i| f.get(dates + transitions * 8 + i)).copied().unwrap_or(0) as usize;
    n(dates + transitions * 9 + genre * 6).map(|v| v as u32 as i32 as i64)
}

fn initiales(nom: &str) -> String {
    let mots = nom.split(|c: char| !c.is_alphanumeric()).filter(|m| !m.is_empty());
    mots.take(2).filter_map(|m| m.chars().next()).flat_map(char::to_uppercase).collect()
}

impl Interface {
    pub fn nouvelle(lieux: Lieux, prefs: Prefs, en_fond: bool, demo: bool) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let (tx, rx) = channel();
        let boite = Boite(tx);
        let atelier = en_fond.then(|| {
            let b = boite.clone();
            Atelier::nouveau(move |d, p| b.deposer(Nouvelle::Image(d, p)))
        });
        let i = Rc::new(Interface {
            fenetre,
            etage: RefCell::new(Etage {
                lieux,
                prefs,
                jeux: vec![],
                applis: vec![],
                montres: vec![],
                etat: Etat::default(),
                fiche: String::new(),
                lancement: None,
                lue: None,
            }),
            boite,
            rx,
            images: RefCell::new(Images::nouvelles(atelier)),
            affiches: Default::default(),
            icones: Default::default(),
            manette: Default::default(),
            en_fond,
            demo,
            essai: Default::default(),
            colonnes: Cell::new(1),
            montree: Cell::new(true),
            devant: Cell::new(false),
            dessinee: Cell::new(true),
            minuterie_etat: Timer::default(),
            minuterie_lancement: Timer::default(),
            minuterie_message: Timer::default(),
            minuterie_fin: Timer::default(),
        });
        i.fenetre.global::<Theme>().set_classique(smoky_socle::fenetre::police_classique());
        i.pont().set_demo(demo);
        i.brancher();
        ICI.set(Some(i.clone()));
        i.relire_etat();
        i.rythme();
        Ok(i)
    }

    pub fn pont(&self) -> Pont<'_> {
        self.fenetre.global::<Pont>()
    }

    pub fn boite(&self) -> Boite {
        self.boite.clone()
    }

    fn brancher(self: &Rc<Self>) {
        let p = self.pont();
        macro_rules! geste {
            ($regler:ident, |$i:ident $(, $a:ident)*| $corps:expr) => {{
                let faible = Rc::downgrade(self);
                p.$regler(move |$($a),*| if let Some($i) = faible.upgrade() { $corps; });
            }};
        }
        geste!(on_colonnes, |i, n| {
            i.colonnes.set(n.max(1) as usize);
            i.ranger();
        });
        geste!(on_filtrer, |i| {
            i.pont().set_choix(0);
            i.choisir();
        });
        geste!(on_ouvrir, |i, cle| i.ouvrir_fiche(&cle));
        geste!(on_fermer_fiche, |i| i.pont().set_page(i.pont().get_retour()));
        geste!(on_jouer, |i, cle| i.jouer(&cle));
        geste!(on_annuler, |i| i.phase(None, Phase::Rien, ""));
        geste!(on_favori, |i, cle| {
            Prefs::basculer(&mut i.etage.borrow_mut().prefs.favoris, &cle);
            i.garder();
            i.peindre();
        });
        geste!(on_masquer, |i, cle| {
            let masque = Prefs::basculer(&mut i.etage.borrow_mut().prefs.masques, &cle);
            i.garder();
            if masque {
                i.pont().set_page(i.pont().get_retour());
                i.dire("Masqué. Il revient depuis Réglages.");
            }
            i.peindre();
        });
        geste!(on_ajouter, |i, cle| {
            Prefs::basculer(&mut i.etage.borrow_mut().prefs.ajoutes, &cle);
            i.garder();
            i.peindre();
        });
        geste!(on_regler, |i, n| i.regler(n));
        geste!(on_regler_commun, |i, n| {
            let config = i.etage.borrow().lieux.config.clone();
            if let Some(c) = Prereglage::TOUS.get(n.max(0) as usize).filter(|_| !i.demo)
                && prereglage::enregistrer(&config, *c).is_err()
            {
                i.dire("Réglage non enregistré");
            }
            i.peindre();
        });
        geste!(on_garder_ouverte, |i, oui| {
            i.etage.borrow_mut().prefs.rester_ouverte = oui;
            i.garder();
            i.peindre();
        });
        geste!(on_steam, |i, n| i.page_steam(n));
        geste!(on_epic, |i| i.ouvrir_lanceur(&lancer::ouvrir_epic(), "Epic"));
        geste!(on_relire, |i| i.relire());
        let claude = smoky_socle::assistant::Assistant::pour("Jeux", &self.fenetre);
        p.on_demander(move || claude.ouvrir());
        geste!(on_fleche, |i, sens| {
            // après l'évènement en cours : la flèche devient Tab ou Maj+Tab
            let f = i.fenetre.as_weak();
            let touche: SharedString = if sens > 0 { Key::Tab } else { Key::Backtab }.into();
            Timer::single_shot(Duration::ZERO, move || {
                if let Some(f) = f.upgrade() {
                    taper(f.window(), touche);
                }
            });
        });
        let faible = Rc::downgrade(self);
        p.on_image(move |cle, bandeau, l, h, rayon, echelle, _| {
            let Some(i) = faible.upgrade() else { return Image::default() };
            let px = |v: f32| (v * echelle).round().max(0.0) as u32;
            let forme = if bandeau { Forme::Bandeau } else { Forme::Jaquette };
            let d = Demande { cle: cle.to_string(), forme, l: px(l), h: px(h), rayon: px(rayon) };
            let mut images = i.images.borrow_mut();
            images.voir(d, || {
                let a = i.affiches.borrow().get(cle.as_str()).cloned().unwrap_or_default();
                if bandeau { a.bandeau.or(a.jaquette) } else { a.jaquette }
            })
        });
    }

    // ---------------------------------------------------------------- bibliothèque

    /// Relit les fichiers des lanceurs, dans un autre fil.
    pub fn relire(&self) {
        let l = {
            let mut e = self.etage.borrow_mut();
            e.lue = Some(Instant::now());
            e.lieux.clone()
        };
        if self.demo {
            return;
        }
        if self.en_fond {
            let b = self.boite.clone();
            std::thread::spawn(move || b.deposer(Nouvelle::Bibliotheque(Box::new(lire_bibliotheque(&l)))));
        } else {
            self.recevoir_bibliotheque(lire_bibliotheque(&l));
        }
    }

    pub fn recevoir_bibliotheque(&self, b: Bibliotheque) {
        self.poser(b.jeux, b.applis);
    }

    pub fn poser(&self, jeux: Vec<Jeu>, applis: Vec<Appli>) {
        let affiches = jeux.iter().map(|j| (j.cle.clone(), j.affiches.clone())).collect();
        if *self.affiches.borrow() != affiches {
            *self.affiches.borrow_mut() = affiches;
            self.images.borrow_mut().oublier();
            self.arrivage();
        }
        {
            let mut e = self.etage.borrow_mut();
            e.jeux = jeux;
            e.applis = applis;
        }
        self.pont().set_prete(true);
        self.peindre();
    }

    fn arrivage(&self) {
        let p = self.pont();
        p.set_arrivages(p.get_arrivages().wrapping_add(1));
    }

    fn icone(&self, e: &Etage, nom: &str) -> Image {
        let mut m = self.icones.borrow_mut();
        m.entry(nom.to_string())
            .or_insert_with(|| menu::icone(&e.lieux, nom).and_then(|p| Image::load_from_path(&p).ok()).unwrap_or_default())
            .clone()
    }

    fn carte(&self, e: &Etage, j: &Jeu, minuit: u64) -> Carte {
        let par_taille = self.pont().get_tri() == 3;
        let joue = j.joue.max(e.prefs.lances.get(&j.cle).copied().unwrap_or(0));
        let temps = modele::duree(j.temps.unwrap_or(0));
        let mut d = if par_taille { vec![modele::taille(j.taille), temps] } else { vec![temps, modele::quand(joue, minuit)] };
        d.retain(|t| !t.is_empty());
        if d.is_empty() {
            d.push(if j.taille > 0 { modele::taille(j.taille) } else { j.source().nom().into() });
        }
        Carte {
            cle: j.cle.as_str().into(),
            nom: j.nom.as_str().into(),
            detail: d.join(" · ").into(),
            source: j.source().nom().into(),
            initiales: initiales(&j.nom).into(),
            icone: if let Genre::Menu { icone, .. } = &j.genre { self.icone(e, icone) } else { Image::default() },
            illustree: j.affiches.jaquette.is_some(),
            favori: e.prefs.favoris.contains(&j.cle),
            marque: if j.incomplet { "Installation" } else if j.maj { "Mise à jour" } else { "" }.into(),
        }
    }

    /// Jeux à montrer : ceux des lanceurs, les applis de jeu du menu, celles ajoutées à la main ; jamais les masqués.
    fn visibles(e: &Etage) -> Vec<Jeu> {
        let du_menu = e.applis.iter().filter(|a| a.de_jeu || e.prefs.ajoutes.contains(&a.jeu.cle)).map(|a| &a.jeu);
        let mut v: Vec<Jeu> = e.jeux.iter().chain(du_menu).filter(|j| !e.prefs.masques.contains(&j.cle)).cloned().collect();
        for j in &mut v {
            j.joue = j.joue.max(e.prefs.lances.get(&j.cle).copied().unwrap_or(0));
        }
        v
    }

    fn trouver(e: &Etage, cle: &str) -> Option<Jeu> {
        e.jeux.iter().chain(e.applis.iter().map(|a| &a.jeu)).find(|j| j.cle == cle).cloned()
    }

    pub fn peindre(&self) {
        let p = self.pont();
        {
            let e = self.etage.borrow();
            let minuit = minuit();
            let mut v = Self::visibles(&e);
            modele::trier(&mut v, Tri::Recents);
            p.set_total(v.len() as i32);
            if let Some(j) = v.iter().find(|j| !j.incomplet).or(v.first()) {
                p.set_dernier(self.carte(&e, j, minuit));
                p.set_dernier_sur(if j.joue > 0 { "Reprendre" } else { "Pour commencer" }.into());
                let recents = v.iter().filter(|x| x.cle != j.cle).take(RECENTS);
                p.set_recents(modele_de(recents.map(|j| self.carte(&e, j, minuit)).collect()));
            }
            let choix = |j: &Jeu, choisi| Choix { cle: j.cle.as_str().into(), nom: j.nom.as_str().into(), choisi };
            let connus = e.jeux.iter().chain(e.applis.iter().map(|a| &a.jeu));
            p.set_masques(modele_de(connus.filter(|j| e.prefs.masques.contains(&j.cle)).map(|j| choix(j, true)).collect()));
            let autres = e.applis.iter().filter(|a| !a.de_jeu);
            p.set_applis(modele_de(autres.map(|a| choix(&a.jeu, e.prefs.ajoutes.contains(&a.jeu.cle))).collect()));
            p.set_rester_ouverte(e.prefs.rester_ouverte);
            if !self.demo {
                p.set_reglage_commun(rang(prereglage::choisi(&e.lieux.config)));
            }
        }
        self.peindre_fiche();
        self.choisir();
    }

    /// Recherche, filtre et tri de la bibliothèque.
    fn choisir(&self) {
        let p = self.pont();
        let cherche = p.get_cherche();
        let tri = match p.get_tri() {
            1 => Tri::Nom,
            2 => Tri::Temps,
            3 => Tri::Taille,
            _ => Tri::Recents,
        };
        {
            let mut e = self.etage.borrow_mut();
            let mut v = Self::visibles(&e);
            v.retain(|j| {
                (match p.get_filtre() {
                    1 => e.prefs.favoris.contains(&j.cle),
                    2 => j.source() == Source::Steam,
                    3 => j.source() == Source::Epic,
                    4 => j.source() == Source::Menu,
                    _ => true,
                }) && modele::trouve(&j.nom, &cherche)
            });
            modele::trier(&mut v, tri);
            let minuit = minuit();
            e.montres = v.iter().map(|j| self.carte(&e, j, minuit)).collect();
            p.set_nombre(e.montres.len() as i32);
            p.set_choix(p.get_choix().clamp(0, (e.montres.len() as i32 - 1).max(0)));
        }
        self.ranger();
    }

    fn ranger(&self) {
        let e = self.etage.borrow();
        let r = e.montres.chunks(self.colonnes.get()).map(|c| Rangee { cartes: modele_de(c.to_vec()) }).collect();
        self.pont().set_rangees(modele_de(r));
    }

    // ---------------------------------------------------------------- fiche

    pub fn ouvrir_fiche(&self, cle: &str) {
        let p = self.pont();
        self.etage.borrow_mut().fiche = cle.into();
        self.peindre_fiche();
        if p.get_page() != Page::Fiche {
            p.set_retour(p.get_page());
        }
        p.set_page(Page::Fiche);
    }

    fn peindre_fiche(&self) {
        let p = self.pont();
        let e = self.etage.borrow();
        p.set_alerte(alerte(&e.etat).into());
        let Some(j) = Self::trouver(&e, &e.fiche) else { return };
        let minuit = minuit();
        p.set_fiche(self.carte(&e, &j, minuit));
        let joue = j.joue.max(e.prefs.lances.get(&j.cle).copied().unwrap_or(0));
        let source = match &j.genre {
            Genre::Steam { flatpak: true, .. } => "Steam (Flatpak)",
            Genre::Steam { id: None, .. } => "Steam, ajouté à la main",
            Genre::Steam { .. } => "Steam",
            Genre::Epic { .. } => "Epic Games",
            Genre::Menu { .. } => "Menu des applis",
        };
        let faits = [
            ("Temps de jeu", modele::duree(j.temps.unwrap_or(0))),
            ("Dernière partie", modele::quand(joue, minuit)),
            ("Taille", modele::taille(j.taille)),
            ("Vient de", source.to_string()),
        ];
        p.set_faits(modele_de(
            faits.into_iter().filter(|(_, v)| !v.is_empty()).map(|(n, v)| Fait { nom: n.into(), valeur: v.into() }).collect(),
        ));
        let id = j.id_steam();
        p.set_fiche_steam(id.is_some());
        p.set_fiche_epic(j.source() == Source::Epic);
        p.set_fiche_maj(j.maj);
        let propre = id.as_ref().and_then(|id| prereglage::particuliers(&e.lieux.config).into_iter().find(|(i, _)| i == id));
        let applique = propre.as_ref().map_or_else(|| prereglage::choisi(&e.lieux.config), |(_, p)| *p);
        let flatpak = matches!(j.genre, Genre::Steam { flatpak: true, .. });
        p.set_reglable(id.is_some() && !flatpak);
        if !self.demo {
            p.set_reglage(propre.map_or(0, |(_, p)| rang(p) + 1));
        }
        let ouvert = p.get_phase() == Phase::EnCours && p.get_lance() == j.cle.as_str();
        p.set_verite(verite(&j, applique, ouvert, !self.demo && lancer::steam_ouvert(&e.lieux)).into());
    }

    fn regler(&self, n: i32) {
        if self.demo {
            self.pont().set_reglage(n);
            return;
        }
        let r = {
            let e = self.etage.borrow();
            let Some(id) = Self::trouver(&e, &e.fiche).and_then(|j| j.id_steam()) else { return };
            let choix = (n > 0).then(|| Prereglage::TOUS.get(n as usize - 1).copied()).flatten();
            prereglage::enregistrer_pour(&e.lieux.config, &id, choix)
        };
        if r.is_err() {
            self.dire("Réglage non enregistré");
        }
        self.peindre_fiche();
    }

    fn garder(&self) {
        if self.etage.borrow().prefs.enregistrer().is_err() {
            self.dire("Choix non enregistré : le disque est peut-être plein");
        }
    }

    // ---------------------------------------------------------------- lancer

    pub fn phase(&self, l: Option<Lancement>, phase: Phase, texte: &str) {
        let p = self.pont();
        if let Some(l) = l {
            p.set_lance(l.cle.as_str().into());
            self.etage.borrow_mut().lancement = Some(l);
        }
        if p.get_au_clavier() && p.get_phase() != phase {
            self.fenetre.invoke_reprendre(); // « Jouer » ou « Ne plus attendre » va disparaître
        }
        p.set_phase(phase);
        p.set_lance_texte(texte.into());
        if phase == Phase::Preparation {
            self.minuterie_lancement.start(TimerMode::Repeated, Duration::from_millis(1500), || {
                if let Some(i) = ICI.with_borrow(Clone::clone) {
                    i.suivre_lancement();
                }
            });
        } else {
            self.minuterie_lancement.stop();
        }
        if matches!(phase, Phase::Rien | Phase::Erreur) {
            self.etage.borrow_mut().lancement = None;
        }
        self.rythme();
        self.peindre_fiche();
    }

    pub fn jouer(&self, cle: &str) {
        let p = self.pont();
        let (phase, lance) = (p.get_phase(), p.get_lance());
        let ici = lance == cle;
        if matches!(phase, Phase::Preparation) || (ici && phase == Phase::EnCours) {
            if !ici {
                self.dire("Un autre jeu est déjà en préparation");
            }
            return;
        }
        let Some(j) = Self::trouver(&self.etage.borrow(), cle) else { return };
        if self.demo {
            p.set_lance(cle.into());
            self.phase(None, Phase::Preparation, attente(&j, false));
            self.minuterie_lancement.stop();
            return;
        }
        if let Genre::Steam { id: Some(id), flatpak, .. } = &j.genre
            && j.incomplet
        {
            self.ouvrir_lanceur(&lancer::page_steam(PageSteam::Fiche(*id), *flatpak), "Steam");
            return;
        }
        let l = self.etage.borrow().lieux.clone();
        let ouverts = lancer::ouverts(&l.proc);
        p.set_lance(cle.into());
        if ouverts.contient(&j) {
            self.phase(None, Phase::EnCours, "Déjà ouvert : reviens à sa fenêtre.");
            return;
        }
        if !ouverts.aucun() && !(ici && phase == Phase::Confirmer) {
            let nom = etat::lire(&l).jeu.unwrap_or_else(|| "Un autre jeu".into());
            self.phase(None, Phase::Confirmer, &format!("{nom} est encore ouvert. Deux jeux se partageraient la mémoire de la carte graphique."));
            return;
        }
        let demande = self.etage.borrow().prefs.lances.get(cle).copied().unwrap_or(0);
        if !(ici && phase == Phase::Erreur) && maintenant().abs_diff(demande) < REPETE {
            self.phase(None, Phase::Rien, "");
            self.dire(&format!("Déjà demandé à l'instant : {} s'en occupe", j.source().nom()));
            return;
        }
        let steam_ouvert = lancer::steam_ouvert(&l);
        let ordre = lancer::jouer(&j, steam_ouvert);
        match lancer::executer(&ordre, &self.essai.borrow()) {
            Ok(enfant) => {
                self.etage.borrow_mut().prefs.lances.insert(cle.into(), maintenant());
                self.garder();
                let l = Lancement { cle: cle.into(), depuis: Instant::now(), enfant: Some(enfant) };
                self.phase(Some(l), Phase::Preparation, attente(&j, steam_ouvert));
            }
            Err(_) => self.phase(None, Phase::Erreur, &format!("{} n'est pas installé sur ce PC.", ordre.commande[0])),
        }
    }

    fn suivre_lancement(&self) {
        enum Suite {
            Attendre,
            Parti,
            Echec(String),
        }
        let suite = {
            let mut e = self.etage.borrow_mut();
            let proc = e.lieux.proc.clone();
            let Some(l) = &e.lancement else { return self.minuterie_lancement.stop() };
            let Some(j) = Self::trouver(&e, &l.cle) else { return self.minuterie_lancement.stop() };
            let l = e.lancement.as_mut().unwrap();
            let fini = l.enfant.as_mut().and_then(|c| c.try_wait().ok().flatten());
            if fini.is_some() {
                l.enfant = None;
            }
            let menu = j.source() == Source::Menu;
            let par = j.source().nom();
            match fini {
                Some(s) if !s.success() && menu => Suite::Echec(format!("{} s'est fermé aussitôt, ou était déjà ouvert.", j.nom)),
                _ if menu && (fini.is_some() || l.depuis.elapsed() >= DEMARREE) => Suite::Parti,
                _ if menu => Suite::Attendre,
                _ if lancer::ouverts(&proc).contient(&j) => Suite::Parti,
                Some(s) if !s.success() => Suite::Echec(format!("{par} s'est fermé avec une erreur. Ouvre-le pour voir ce qu'il demande.")),
                _ if l.depuis.elapsed() >= ATTENTE => {
                    Suite::Echec(format!("Le jeu n'a pas démarré. Regarde la fenêtre de {par} : il attend peut-être une réponse."))
                }
                _ => Suite::Attendre,
            }
        };
        match suite {
            Suite::Attendre => {}
            Suite::Echec(t) => self.phase(None, Phase::Erreur, &t),
            Suite::Parti => {
                self.phase(None, Phase::EnCours, "");
                if !self.etage.borrow().prefs.rester_ouverte {
                    // le jeu a sa fenêtre : celle-ci rend sa mémoire
                    self.minuterie_fin.start(TimerMode::SingleShot, Duration::from_millis(1500), || {
                        let _ = slint::quit_event_loop();
                    });
                }
            }
        }
    }

    fn page_steam(&self, n: i32) {
        let (id, flatpak) = {
            let e = self.etage.borrow();
            match Self::trouver(&e, &e.fiche).map(|j| j.genre) {
                Some(Genre::Steam { id: Some(id), flatpak, .. }) if n >= 2 => (id, flatpak),
                // sans jeu précis : le Steam qui est là
                _ => (0, steam::racines(&e.lieux).first().is_some_and(|r| r.flatpak)),
            }
        };
        let page = match n {
            0 => PageSteam::Bibliotheque,
            1 => PageSteam::Magasin,
            _ if id == 0 => return,
            2 => PageSteam::Fiche(id),
            3 => PageSteam::MagasinDuJeu(id),
            4 => PageSteam::Verifier(id),
            _ => PageSteam::Desinstaller(id),
        };
        self.ouvrir_lanceur(&lancer::page_steam(page, flatpak), "Steam");
    }

    fn ouvrir_lanceur(&self, o: &Ordre, nom: &str) {
        if self.demo {
            return self.dire("Démonstration : rien n'est ouvert");
        }
        match lancer::executer(o, &self.essai.borrow()) {
            Ok(mut enfant) => {
                // un fil qui dort jusqu'à sa fin : pas de processus fantôme
                std::thread::spawn(move || enfant.wait());
                self.dire(&format!("{nom} s'ouvre"));
            }
            Err(_) => self.dire(&format!("{nom} n'est pas installé sur ce PC")),
        }
    }

    /// Tests : où chercher les lanceurs, et avec ou sans systemd.
    pub fn essayer(&self, path: std::ffi::OsString, systemd: bool) {
        *self.essai.borrow_mut() = Essai { path: Some(path), systemd: Some(systemd) };
    }

    /// Tests : comme si les derniers lancements dataient.
    pub fn oublier_lancements(&self) {
        self.etage.borrow_mut().prefs.lances.clear();
    }

    // ---------------------------------------------------------------- état, visibilité, manette

    fn relire_etat(&self) {
        let etat = if self.demo { crate::demo::etat() } else { etat::lire(&self.etage.borrow().lieux) };
        let fini = self.pont().get_phase() == Phase::EnCours && etat.jeu.is_none() && !self.demo;
        if fini && lancer::ouverts(&self.etage.borrow().lieux.proc).aucun() {
            self.phase(None, Phase::Rien, "");
            self.relire(); // temps de jeu et dernière partie
        }
        if self.etage.borrow().etat == etat {
            return;
        }
        let p = self.pont();
        p.set_mode(etat.mode.as_str().into());
        p.set_carte(etat.carte.as_str().into());
        p.set_alimentation(etat.alimentation.as_str().into());
        p.set_temperature(etat.temperature.as_str().into());
        p.set_en_jeu(etat.jeu.as_deref().unwrap_or_default().into());
        self.etage.borrow_mut().etat = etat;
        self.rythme();
        self.peindre_fiche();
    }

    /// Toutes les 5 s. Sous Wayland, rien n'annonce qu'une fenêtre est cachée (`Occluded` n'est jamais envoyé), mais le bureau
    /// ne redemande alors aucun dessin : un dessin demandé et jamais fait veut dire « cachée ».
    fn releve(&self) {
        if !self.devant.get() && !self.dessinee.replace(false) {
            self.regardee(Some(false), None);
            return;
        }
        self.relire_etat();
        self.fenetre.window().request_redraw();
    }

    pub fn dessinee(&self) {
        self.dessinee.set(true);
        if !self.montree.get() {
            self.regardee(Some(true), None);
        }
    }

    /// Cachée : plus aucun réveil. Derrière une autre fenêtre : la manette ne lui parle plus.
    pub fn regardee(&self, montree: Option<bool>, devant: Option<bool>) {
        let avant = (self.montree.get(), self.devant.get());
        self.montree.set(montree.unwrap_or(avant.0));
        self.devant.set(devant.unwrap_or(avant.1));
        if avant != (self.montree.get(), self.devant.get()) {
            self.rythme();
            let vieille = self.etage.borrow().lue.is_some_and(|t| t.elapsed() > Duration::from_secs(20));
            if self.montree.get() && self.devant.get() && vieille {
                self.relire(); // un jeu a pu être installé entre-temps
            }
        }
    }

    fn rythme(&self) {
        // un jeu est ouvert et une autre fenêtre est devant : on dort, même si KWin nous croit visible
        let joue = self.pont().get_phase() == Phase::EnCours || self.etage.borrow().etat.jeu.is_some();
        let vue = self.montree.get() && (self.devant.get() || !joue) && self.en_fond && !self.demo;
        if vue && !self.minuterie_etat.running() {
            self.minuterie_etat.start(TimerMode::Repeated, Duration::from_secs(5), || {
                if let Some(i) = ICI.with_borrow(Clone::clone) {
                    i.releve();
                }
            });
            self.relire_etat();
        } else if !vue {
            self.minuterie_etat.stop();
        }
        let ecoute = self.en_fond && self.montree.get() && self.devant.get();
        let mut m = self.manette.borrow_mut();
        if !ecoute {
            *m = None;
        } else if m.is_none() {
            let b = self.boite.clone();
            *m = Manette::ecouter("/dev/input".into(), move |g| b.deposer(Nouvelle::Geste(g)));
        }
    }

    pub fn endormie(&self) -> bool {
        !self.minuterie_etat.running() && !self.minuterie_lancement.running() && self.manette.borrow().is_none()
    }

    pub fn geste(&self, g: Geste) {
        let p = self.pont();
        p.set_au_clavier(true);
        let touche = match g {
            Geste::Haut => Key::UpArrow,
            Geste::Bas => Key::DownArrow,
            Geste::Gauche => Key::LeftArrow,
            Geste::Droite => Key::RightArrow,
            Geste::Valider => Key::Return,
            Geste::Retour => Key::Escape,
            Geste::PagePrecedente | Geste::PageSuivante => {
                let pages = [Page::Accueil, Page::Bibliotheque, Page::Reglages];
                let ici = pages.iter().position(|x| *x == p.get_page()).unwrap_or(1);
                let n = if g == Geste::PageSuivante { ici + 1 } else { ici + pages.len() - 1 };
                self.fenetre.invoke_reprendre(); // la page quittée emporte l'élément choisi
                p.set_page(pages[n % pages.len()]);
                return;
            }
        };
        taper(self.fenetre.window(), touche.into());
    }

    pub fn relever(&self) {
        let mut arrivees = false;
        while let Ok(n) = self.rx.try_recv() {
            match n {
                Nouvelle::Bibliotheque(b) => self.recevoir_bibliotheque(*b),
                Nouvelle::Image(d, p) => {
                    self.images.borrow_mut().ranger(d, p);
                    arrivees = true;
                }
                Nouvelle::Geste(g) => self.geste(g),
                Nouvelle::Montrer => {
                    self.fenetre.window().set_minimized(false);
                    let _ = self.fenetre.show();
                    smoky_socle::fenetre::demander_attention(self.fenetre.window());
                }
            }
        }
        if arrivees {
            self.arrivage();
        }
    }

    pub fn dire(&self, t: &str) {
        self.pont().set_message(t.into());
        let f = self.fenetre.as_weak();
        self.minuterie_message.start(TimerMode::SingleShot, Duration::from_secs(4), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_message("".into());
            }
        });
    }
}

fn taper(w: &slint::Window, touche: SharedString) {
    w.dispatch_event(WindowEvent::KeyPressed { text: touche.clone() });
    w.dispatch_event(WindowEvent::KeyReleased { text: touche });
}

fn modele_de<T: Clone + 'static>(v: Vec<T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from(v))
}

fn rang(p: Prereglage) -> i32 {
    Prereglage::TOUS.iter().position(|x| *x == p).unwrap_or(0) as i32
}

fn attente(j: &Jeu, steam_ouvert: bool) -> &'static str {
    match &j.genre {
        Genre::Steam { .. } if steam_ouvert => "Steam prépare le jeu. S'il demande quelque chose, sa fenêtre s'ouvre.",
        Genre::Steam { .. } => "Steam démarre en arrière-plan : la première fois de la journée, compte un moment.",
        Genre::Epic { .. } => "Le lanceur d'Epic prend la suite : sa fenêtre s'ouvre, puis le jeu.",
        Genre::Menu { .. } => "",
    }
}

fn alerte(e: &Etat) -> &'static str {
    match () {
        _ if e.sans_rtx && e.batterie => "Sur batterie, RTX coupée : le jeu tournera sur la puce Intel. Pour la RTX, branche le chargeur et passe la carte en Standard dans Helper.",
        _ if e.sans_rtx => "RTX coupée (mode Éco) : le jeu tournera sur la puce Intel. Pour la RTX, passe la carte en Standard dans Helper.",
        _ if e.batterie && !e.mode.is_empty() => "Sur batterie : le jeu sera plus lent et l'autonomie courte.",
        _ => "",
    }
}

/// Ce que le préréglage fera vraiment pour ce jeu.
pub fn verite(j: &Jeu, p: Prereglage, ouvert: bool, steam_ouvert: bool) -> String {
    let (option, proton) = match &j.genre {
        Genre::Epic { .. } => {
            return format!(
                "Epic donne le même réglage à tous ses jeux : le réglage commun, « {} ». Après un changement, ferme puis rouvre Epic.",
                p.libelle()
            );
        }
        Genre::Menu { .. } => return "SMOKY ne règle pas ce jeu : ses propres options s'appliquent.".into(),
        Genre::Steam { flatpak: true, .. } => return "Steam Flatpak est isolé du système : SMOKY ne peut pas régler ses jeux.".into(),
        Genre::Steam { id: None, .. } => return "Jeu ajouté à la main dans Steam : son réglage se fait dans ses propriétés, dans Steam.".into(),
        Genre::Steam { option, proton, .. } => (option.as_deref(), *proton),
    };
    if p == Prereglage::Jeu {
        return "SMOKY ne change rien : le jeu garde ses propres réglages.".into();
    }
    let mut t = match option {
        Some(o) if !o.contains("smoky-jeu") => {
            return format!(
                "Sans effet pour l'instant : ce jeu a déjà une option de lancement à toi dans Steam, que SMOKY ne touche pas. Mets « {} » à la place de « %command% » pour les combiner.",
                smokyd::steam::OPTION
            );
        }
        None if steam_ouvert => "Quitte Steam, puis lance le jeu d'ici : le réglage est posé quand Steam démarre.".to_string(),
        _ if ouvert => "Le jeu est ouvert : le réglage comptera à la prochaine partie.".into(),
        _ => match p {
            Prereglage::Qualite => "Au prochain lancement : 60 images par seconde au plus, belle image.",
            Prereglage::Equilibre => "Au prochain lancement : 120 images par seconde au plus, latence réduite.",
            _ => "Au prochain lancement : aucun plafond, textures allégées, latence au plus bas.",
        }
        .into(),
    };
    if !proton {
        t.push_str(" Ce jeu n'a pas encore tourné avec Proton : s'il est natif pour Linux, le plafond n'agira pas.");
    }
    t
}

/// Bibliothèque en texte, pour vérifier ce qui est trouvé sans ouvrir la fenêtre.
pub fn liste(l: &Lieux) -> String {
    let b = lire_bibliotheque(l);
    let mut t = String::new();
    for j in b.jeux.iter().chain(b.applis.iter().filter(|a| a.de_jeu).map(|a| &a.jeu)) {
        let jaquette = if j.affiches.jaquette.is_some() { "jaquette" } else { "sans jaquette" };
        t.push_str(&format!("{}\t{}\t{}\t{}\t{jaquette}\n", j.source().nom(), j.nom, modele::taille(j.taille), modele::duree(j.temps.unwrap_or(0))));
    }
    t
}

#[cfg(test)]
mod tests {
    use super::*;

    fn jeu(option: Option<&str>, proton: bool) -> Jeu {
        Jeu {
            cle: "steam:1".into(),
            nom: "Hadès II".into(),
            genre: Genre::Steam { id: Some(1), lancement: 1, flatpak: false, proton, option: option.map(String::from) },
            taille: 0,
            temps: None,
            joue: 0,
            maj: false,
            incomplet: false,
            affiches: Default::default(),
        }
    }

    #[test]
    fn la_verite_sur_le_reglage() {
        let ok = jeu(Some(smokyd::steam::OPTION), true);
        assert!(verite(&ok, Prereglage::Qualite, false, true).starts_with("Au prochain lancement : 60"));
        assert!(verite(&ok, Prereglage::Qualite, true, true).contains("prochaine partie"));
        assert!(verite(&ok, Prereglage::Jeu, false, true).contains("ne change rien"));
        assert!(verite(&jeu(Some("PROTON_LOG=1 %command%"), true), Prereglage::Perf, false, false).starts_with("Sans effet"));
        assert!(verite(&jeu(None, true), Prereglage::Perf, false, true).starts_with("Quitte Steam"));
        assert!(verite(&jeu(None, false), Prereglage::Perf, false, false).contains("natif pour Linux"));
    }

    #[test]
    fn initiales_et_heure() {
        assert_eq!([initiales("Hadès II"), initiales("élan"), initiales("™"), initiales("3 mondes")], ["HI", "É", "", "3M"]);
        let m = minuit();
        assert!(m <= maintenant() && maintenant() - m < 90_000);
    }
}
