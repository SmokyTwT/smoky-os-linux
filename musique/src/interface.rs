//! Relie la fenêtre (Slint), l'état (`appli`), le moteur et le bus de session.

use crate::appli::{Action, Appli, Connexion, Effet, Etat};
use crate::file::Repetition;
use crate::images::Images;
use crate::modele::{Commande, Debit, Evenement, Morceau, duree};
use crate::moteur::{Moteur, Sortie, oauth};
use crate::mpris::{Demande, Instantane, Retour};
use crate::reglages::{self, Qualite, Reglages};
use slint::{ComponentHandle, Model, ModelRc, SharedString, Timer, TimerMode, VecModel};
use std::cell::{Cell, RefCell};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::rc::Rc;
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::{Duration, Instant};
use tokio::sync::mpsc::UnboundedSender;

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Ecran, Fenetre, Ligne, LigneListe, Page, Pont, Theme};

const TABLEAU: &str = "https://developer.spotify.com/dashboard";
/// « À suivre » montre les prochains titres, pas toute une liste de 5 000.
const SUITE_MAX: usize = 100;

pub enum Nouvelle {
    Moteur(Evenement),
    Bus(Retour),
}

/// Boîte aux lettres de l'interface : on y dépose depuis n'importe quel fil, `reveiller` fait passer le fil de l'écran.
#[derive(Clone)]
pub struct Boite {
    tx: Sender<Nouvelle>,
    reveiller: fn(),
}

impl Boite {
    pub fn nouvelle(reveiller: fn()) -> (Self, Receiver<Nouvelle>) {
        let (tx, rx) = channel();
        (Boite { tx, reveiller }, rx)
    }
    pub fn deposer(&self, n: Nouvelle) {
        if self.tx.send(n).is_ok() {
            (self.reveiller)();
        }
    }
    pub fn moteur(&self) -> Sortie {
        let b = self.clone();
        std::sync::Arc::new(move |e| b.deposer(Nouvelle::Moteur(e)))
    }
}

struct Etage {
    appli: Appli,
    moteur: Box<dyn Moteur>,
    bus: Option<UnboundedSender<Demande>>,
    /// Où écrire les réglages ; `None` en démonstration
    chemin: Option<PathBuf>,
    /// Ce que les listes montrent déjà : (origine, nombre)
    titres_vus: (String, usize),
    resultats_vus: (String, usize),
}

pub struct Interface {
    pub fenetre: Fenetre,
    etage: RefCell<Etage>,
    rx: Receiver<Nouvelle>,
    images: Rc<RefCell<Images>>,
    titres: Rc<VecModel<Ligne>>,
    resultats: Rc<VecModel<Ligne>>,
    suite: Rc<VecModel<Ligne>>,
    listes: Rc<VecModel<LigneListe>>,
    seconde: Timer,
    message: Timer,
    images_demandees: Timer,
    visible: Cell<bool>,
    /// Secondes affichées sans que la fenêtre ait été redessinée
    sans_dessin: Cell<u32>,
}

thread_local! {
    static ICI: RefCell<Option<Rc<Interface>>> = const { RefCell::new(None) };
}

/// Fait passer le fil de l'écran relever la boîte.
pub fn reveiller_l_ecran() {
    let _ = slint::invoke_from_event_loop(|| {
        if let Some(i) = ICI.with_borrow(Clone::clone) {
            i.relever();
        }
    });
}

impl Interface {
    pub fn nouvelle(
        reglages: Reglages,
        chemin: Option<PathBuf>,
        moteur: Box<dyn Moteur>,
        rx: Receiver<Nouvelle>,
    ) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let graine = std::time::UNIX_EPOCH.elapsed().map_or(1, |d| d.as_nanos() as u64);
        let i = Rc::new(Interface {
            etage: RefCell::new(Etage {
                appli: Appli::nouvelle(reglages, graine),
                moteur,
                bus: None,
                chemin,
                titres_vus: Default::default(),
                resultats_vus: Default::default(),
            }),
            rx,
            images: Rc::default(),
            titres: Rc::default(),
            resultats: Rc::default(),
            suite: Rc::default(),
            listes: Rc::default(),
            seconde: Timer::default(),
            message: Timer::default(),
            images_demandees: Timer::default(),
            visible: Cell::new(true),
            sans_dessin: Cell::new(0),
            fenetre,
        });
        let p = i.fenetre.global::<Pont>();
        p.set_titres(ModelRc::from(i.titres.clone()));
        p.set_resultats(ModelRc::from(i.resultats.clone()));
        p.set_suite(ModelRc::from(i.suite.clone()));
        p.set_listes(ModelRc::from(i.listes.clone()));
        p.set_demo(i.etage.borrow().chemin.is_none());
        p.set_retour(oauth::RETOUR.into());
        i.fenetre.global::<Theme>().set_classique(smoky_socle::fenetre::police_classique());
        i.brancher();
        ICI.set(Some(i.clone()));
        i.peindre();
        Ok(i)
    }

    /// Relie le bus : `depart` sert au premier état annoncé.
    pub fn relier_bus(&self, bus: UnboundedSender<Demande>) {
        self.etage.borrow_mut().bus = Some(bus);
    }

    pub fn instantane(&self) -> Instantane {
        let e = self.etage.borrow();
        instantane(&e.appli)
    }

    fn brancher(self: &Rc<Self>) {
        let p = self.fenetre.global::<Pont>();
        // chaque rappel de l'interface devient une action
        macro_rules! geste {
            ($regler:ident, [$($a:ident)?] $action:expr) => {{
                let i = Rc::downgrade(self);
                p.$regler(move |$($a)?| if let Some(i) = i.upgrade() { i.agir($action) });
            }};
        }
        geste!(on_se_connecter, [] Action::SeConnecter);
        geste!(on_annuler, [] Action::Annuler);
        geste!(on_rouvrir_navigateur, [] Action::RouvrirNavigateur);
        geste!(on_reessayer, [] Action::Reessayer);
        geste!(on_se_deconnecter, [] Action::SeDeconnecter);
        geste!(on_ouvrir_officiel, [] Action::OuvrirOfficiel);
        geste!(on_lire_pause, [] Action::LirePause);
        geste!(on_suivant, [] Action::Suivant);
        geste!(on_precedent, [] Action::Precedent);
        geste!(on_aller, [s] Action::Aller((s.max(0.0) * 1000.0) as u32));
        geste!(on_regler_volume, [v] Action::Volume(v.clamp(0.0, 100.0).round() as u8));
        geste!(on_poser_volume, [] Action::VolumePose);
        geste!(on_ouvrir_liste, [u] Action::OuvrirListe(u.into()));
        geste!(on_fermer_liste, [] Action::FermerListe);
        geste!(on_lire_liste, [melange] Action::LireListe { melange });
        geste!(on_lire_titre, [n] Action::LireContenu(n.max(0) as usize));
        geste!(on_ajouter_titre, [n] Action::AjouterContenu(n.max(0) as usize));
        geste!(on_plus_de_resultats, [] Action::PlusDeResultats);
        geste!(on_lire_resultat, [n] Action::LireResultat(n.max(0) as usize));
        geste!(on_ajouter_resultat, [n] Action::AjouterResultat(n.max(0) as usize));
        geste!(on_sauter, [n] Action::SauterA(n.max(0) as usize));
        geste!(on_retirer, [n] Action::Retirer(n.max(0) as usize));
        geste!(on_vider, [] Action::ViderFile);
        geste!(on_autoriser, [id] Action::AutoriserRecherche(id.into()));
        geste!(on_oublier_recherche, [] Action::OublierRecherche);
        geste!(on_regler_qualite, [q] Action::Qualite(match q {
            1 => Qualite::Haute,
            2 => Qualite::Economie,
            _ => Qualite::Auto,
        }));
        let i = Rc::downgrade(self);
        p.on_changer_aleatoire(move || {
            if let Some(i) = i.upgrade() {
                let oui = i.etage.borrow().appli.file.aleatoire;
                i.agir(Action::Aleatoire(!oui));
            }
        });
        let i = Rc::downgrade(self);
        p.on_changer_repetition(move || {
            if let Some(i) = i.upgrade() {
                let r = match i.etage.borrow().appli.file.repetition {
                    Repetition::Non => Repetition::Tout,
                    Repetition::Tout => Repetition::Un,
                    Repetition::Un => Repetition::Non,
                };
                i.agir(Action::Repeter(r));
            }
        });
        let i = Rc::downgrade(self);
        p.on_chercher(move |t| {
            if let Some(i) = i.upgrade() {
                let lien = matches!(crate::modele::comprendre(&t), crate::modele::Saisie::Lien(_));
                let e = i.etage.borrow().appli.acces.is_some();
                let p = i.fenetre.global::<Pont>();
                if lien {
                    p.set_page(Page::Bibliotheque);
                } else if !e && !t.trim().is_empty() {
                    i.montrer("Ce n'est pas un lien Spotify");
                }
                i.agir(Action::Chercher(t.into()));
            }
        });
        p.on_ouvrir_tableau(|| ouvrir_adresse(TABLEAU));
        p.on_duree_de(|s| duree((s.max(0.0) * 1000.0) as u32).into());
        let (images, i) = (self.images.clone(), Rc::downgrade(self));
        p.on_image(move |id, _| {
            let mut im = images.borrow_mut();
            let r = im.voir(&id);
            if !im.a_demander.is_empty()
                && let Some(i) = i.upgrade()
                && !i.images_demandees.running()
            {
                // après le dessin en cours, toutes d'un coup
                let suite = Rc::downgrade(&i);
                i.images_demandees.start(TimerMode::SingleShot, Duration::from_millis(1), move || {
                    if let Some(i) = suite.upgrade() {
                        let ids = std::mem::take(&mut i.images.borrow_mut().a_demander);
                        let mut e = i.etage.borrow_mut();
                        for id in ids {
                            e.moteur.envoyer(Commande::Image(id));
                        }
                    }
                });
            }
            r
        });
    }

    /// La fenêtre vient d'être redessinée : elle est donc visible.
    pub fn dessinee(&self) {
        self.sans_dessin.set(0);
        if !self.visible.replace(true) {
            self.peindre();
        }
    }

    /// Une seconde de lecture. Trois sans dessin : la fenêtre est cachée, l'horloge s'arrête jusqu'au prochain.
    pub fn seconde(&self) {
        self.avancer();
        self.sans_dessin.set(self.sans_dessin.get() + 1);
        if self.sans_dessin.get() > 3 {
            self.visible.set(false);
            self.seconde.stop();
        }
    }

    pub fn agir(&self, a: Action) {
        let effets = {
            let mut e = self.etage.borrow_mut();
            if !matches!(a, Action::Volume(_)) {
                e.appli.agir(Action::Secteur(sur_secteur()), Instant::now());
            }
            e.appli.agir(a, Instant::now())
        };
        self.faire(effets);
        self.peindre();
    }

    /// Relève la boîte : tout ce qui est arrivé, puis un seul dessin.
    pub fn relever(&self) {
        let mut arrivees = false;
        let mut rien = true;
        while let Ok(n) = self.rx.try_recv() {
            rien = false;
            match n {
                Nouvelle::Moteur(Evenement::Image { id, jpeg }) => {
                    self.images.borrow_mut().recevoir(id, &jpeg);
                    arrivees = true;
                }
                Nouvelle::Moteur(ev) => {
                    if matches!(ev, Evenement::Connecte(_)) {
                        self.images.borrow_mut().oublier_attentes();
                        arrivees = true;
                    }
                    let effets = {
                        let mut e = self.etage.borrow_mut();
                        if matches!(ev, Evenement::Fini(_) | Evenement::Connecte(_)) {
                            e.appli.agir(Action::Secteur(sur_secteur()), Instant::now());
                        }
                        e.appli.recevoir(ev, Instant::now())
                    };
                    self.faire(effets);
                }
                Nouvelle::Bus(Retour::Action(a)) => {
                    let effets = self.etage.borrow_mut().appli.agir(a, Instant::now());
                    self.faire(effets);
                }
                Nouvelle::Bus(Retour::Montrer) => {
                    self.fenetre.window().set_minimized(false);
                    let _ = self.fenetre.show();
                    smoky_socle::fenetre::demander_attention(self.fenetre.window());
                }
                Nouvelle::Bus(Retour::Quitter) => drop(slint::quit_event_loop()),
            }
        }
        if arrivees {
            let p = self.fenetre.global::<Pont>();
            p.set_arrivages(p.get_arrivages().wrapping_add(1));
        }
        if !rien {
            self.peindre();
        }
    }

    /// Démonstration : fige un écran que la réponse du faux moteur ferait passer.
    pub fn jeter_la_boite(&self) {
        while self.rx.try_recv().is_ok() {}
    }

    fn faire(&self, effets: Vec<Effet>) {
        let mut e = self.etage.borrow_mut();
        for effet in effets {
            let demande = match effet {
                Effet::Moteur(c) => {
                    e.moteur.envoyer(c);
                    continue;
                }
                Effet::ArreterMoteur => {
                    e.moteur.arreter();
                    continue;
                }
                Effet::Navigateur(a) => {
                    ouvrir_adresse(&a);
                    continue;
                }
                Effet::SpotifyOfficiel => {
                    lancer(Command::new("smoky-appli").arg("spotify"));
                    continue;
                }
                Effet::Enregistrer => {
                    if let Some(c) = &e.chemin
                        && let Err(err) = e.appli.reglages.ecrire(c)
                    {
                        eprintln!("réglages : {err}");
                    }
                    continue;
                }
                Effet::GarderIdentifiants(i) => Demande::GarderIdentifiants(i),
                Effet::OublierIdentifiants => Demande::OublierIdentifiants,
                Effet::GarderAcces(a) => Demande::GarderAcces(a),
                Effet::OublierAcces => Demande::OublierAcces,
            };
            // démonstration : le trousseau n'est jamais touché
            if e.chemin.is_some()
                && let Some(b) = &e.bus
            {
                let _ = b.send(demande);
            }
        }
    }

    fn montrer(&self, texte: &str) {
        let f = self.fenetre.as_weak();
        self.fenetre.global::<Pont>().set_message(texte.into());
        // 3,5 s, davantage pour une longue phrase
        let ms = 3500.max(texte.chars().count() as u64 * 70);
        self.message.start(TimerMode::SingleShot, Duration::from_millis(ms), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_message("".into());
            }
        });
    }

    /// Donne l'état à la fenêtre. Slint ne redessine que ce qui a vraiment changé.
    fn peindre(&self) {
        let mut garde = self.etage.borrow_mut();
        let e = &mut *garde;
        let (a, p) = (&mut e.appli, self.fenetre.global::<Pont>());
        let message = std::mem::take(&mut a.message);

        p.set_ecran(match a.connexion {
            Connexion::Ouverture => Ecran::Ouverture,
            Connexion::Deconnecte => Ecran::Deconnecte,
            Connexion::Navigateur => Ecran::Navigateur,
            // une reconnexion ne chasse pas la page en cours
            Connexion::EnCours if a.listes.is_empty() => Ecran::Connexion,
            Connexion::EnCours | Connexion::Connecte => Ecran::Connecte,
            Connexion::HorsLigne => Ecran::HorsLigne,
            Connexion::Gratuit => Ecran::Gratuit,
        });
        p.set_compte(texte(&a.nom));
        p.set_trousseau(a.trousseau);
        p.set_refus(a.refus);

        if self.listes.row_count() != a.listes.len() || a.listes.first().is_some_and(|l| self.listes.row_data(0).is_none_or(|v| v.uri != l.uri)) {
            self.listes.set_vec(
                a.listes
                    .iter()
                    .map(|l| {
                        let mut d = vec![];
                        if l.nombre > 0 {
                            d.push(titres(l.nombre as usize));
                        }
                        if !l.auteur.is_empty() {
                            d.push(l.auteur.clone());
                        }
                        LigneListe { uri: texte(&l.uri), titre: texte(&l.titre), detail: d.join(" · ").into(), image: texte(&l.image) }
                    })
                    .collect::<Vec<_>>(),
            );
        }
        p.set_listes_en_cours(a.listes_en_cours);
        p.set_listes_erreur(texte(&a.listes_erreur));

        p.set_ouverte(a.contenu.is_some());
        let vide = Default::default();
        let c = a.contenu.as_ref().unwrap_or(&vide);
        completer(&self.titres, &mut e.titres_vus, &c.uri, &c.morceaux);
        p.set_liste_uri(texte(&c.uri));
        p.set_liste_titre(if c.titre.is_empty() { "Lecture…".into() } else { texte(&c.titre) });
        p.set_liste_detail(if c.morceaux.is_empty() && !c.fini {
            "Chargement…".into()
        } else if c.morceaux.is_empty() {
            "".into()
        } else {
            let total: u64 = c.morceaux.iter().map(|m| m.duree_ms as u64).sum();
            let suite = if c.fini { "" } else { ", la suite arrive…" };
            format!("{} · {}{suite}", titres(c.morceaux.len()), longueur(total)).into()
        });
        p.set_liste_erreur(if c.fini && c.morceaux.is_empty() && c.erreur.is_empty() && a.contenu.is_some() {
            "Cette liste est vide".into()
        } else {
            texte(&c.erreur)
        });
        p.set_liste_en_cours(!c.fini);

        let r = &a.recherche;
        p.set_recherche_possible(a.acces.is_some());
        p.set_recherche_en_cours(r.en_cours);
        p.set_recherche_reste(r.reste);
        p.set_recherche_erreur(texte(&r.erreur));
        completer(&self.resultats, &mut e.resultats_vus, &r.texte, &r.morceaux);

        let suite: Vec<Ligne> = a.file.a_venir().take(SUITE_MAX).map(ligne).collect();
        let n = a.file.a_venir().count();
        p.set_suite_detail(match n {
            0 => "".into(),
            n if n > SUITE_MAX => format!("Les {SUITE_MAX} prochains sur {n}").into(),
            n => titres(n).into(),
        });
        if !self.suite.iter().eq(suite.iter().cloned()) {
            self.suite.set_vec(suite);
        }

        let m = a.file.courant();
        p.set_titre_present(m.is_some());
        p.set_uri(m.map(|m| texte(&m.uri)).unwrap_or_default());
        p.set_titre(m.map(|m| texte(&m.titre)).unwrap_or_default());
        p.set_artistes(m.map(|m| texte(&m.artistes)).unwrap_or_default());
        p.set_pochette(m.map(|m| texte(&m.pochette)).unwrap_or_default());
        p.set_duree(m.map_or(0.0, |m| m.duree_ms as f32 / 1000.0));
        p.set_duree_lue(m.map(|m| duree(m.duree_ms)).unwrap_or_default().into());
        p.set_en_lecture(a.etat == Etat::Lecture);
        p.set_en_chargement(a.etat == Etat::Chargement);
        p.set_suivant_possible(n > 0 || (m.is_some() && a.file.repetition != Repetition::Non));
        p.set_volume(a.reglages.volume as f32);
        p.set_aleatoire(a.file.aleatoire);
        p.set_repetition(match a.file.repetition {
            Repetition::Non => 0,
            Repetition::Tout => 1,
            Repetition::Un => 2,
        });
        p.set_qualite(match a.reglages.qualite {
            Qualite::Auto => 0,
            Qualite::Haute => 1,
            Qualite::Economie => 2,
        });
        p.set_debit(if a.debit() == Debit::K320 { "En ce moment : 320.".into() } else { "En ce moment : 160.".into() });
        p.set_client_id(texte(&a.reglages.client_id));
        p.set_autorisation_en_cours(a.autorisation_en_cours);

        // une minuterie seulement pendant la lecture, fenêtre visible ; sinon l'interface dort complètement
        let compte = a.etat == Etat::Lecture && self.visible.get();
        if let Some(b) = &e.bus {
            let _ = b.send(Demande::Etat(Box::new(instantane(a))));
        }
        drop(garde);
        self.avancer();
        if compte && !self.seconde.running() {
            self.seconde.start(TimerMode::Repeated, Duration::from_secs(1), || {
                if let Some(i) = ICI.with_borrow(Clone::clone) {
                    i.seconde();
                }
            });
        } else if !compte {
            self.seconde.stop();
        }
        if !message.is_empty() {
            self.montrer(&message);
        }
    }

    fn avancer(&self) {
        let ms = self.etage.borrow().appli.position(Instant::now());
        let p = self.fenetre.global::<Pont>();
        p.set_position((ms / 1000) as f32);
        p.set_position_lue(duree(ms).into());
    }

    pub fn horloge_active(&self) -> bool {
        self.seconde.running()
    }

    pub fn page(&self, page: Page) {
        self.fenetre.global::<Pont>().set_page(page);
    }
}

impl Drop for Interface {
    fn drop(&mut self) {
        self.etage.get_mut().moteur.arreter();
    }
}

/// À la fermeture : arrête le moteur et libère la fenêtre avant la fin du fil.
pub fn fermer() {
    ICI.set(None);
}

fn instantane(a: &Appli) -> Instantane {
    let t = Instant::now();
    Instantane {
        morceau: a.file.courant().cloned(),
        etat: a.etat,
        position_ms: a.position(t),
        a: t,
        volume: a.reglages.volume,
        aleatoire: a.file.aleatoire,
        repetition: a.file.repetition,
        suivant: a.file.a_venir().next().is_some() || (a.file.courant().is_some() && a.file.repetition != Repetition::Non),
    }
}

fn sur_secteur() -> bool {
    reglages::sur_secteur(std::path::Path::new("/sys/class/power_supply"))
}

/// Texte venu de Spotify : sur une ligne, sans caractère de contrôle (dont les inversions de sens de lecture).
fn texte(s: &str) -> SharedString {
    let suspect = |c: char| c.is_control() || matches!(c, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}');
    if s.contains(suspect) { s.replace(suspect, " ").into() } else { s.into() }
}

fn ligne(m: &Morceau) -> Ligne {
    let detail = if m.album.is_empty() { m.artistes.clone() } else { format!("{} · {}", m.artistes, m.album) };
    Ligne { uri: texte(&m.uri), titre: texte(&m.titre), detail: texte(&detail), duree: duree(m.duree_ms).into(), image: texte(&m.vignette) }
}

fn titres(n: usize) -> String {
    if n < 2 { format!("{n} titre") } else { format!("{n} titres") }
}

fn longueur(ms: u64) -> String {
    let min = ms / 60_000;
    if min >= 60 { format!("{} h {:02}", min / 60, min % 60) } else { format!("{} min", min.max(1)) }
}

/// N'ajoute que ce qui vient d'arriver : une longue liste n'est pas refaite, et la vue ne revient pas en haut.
fn completer(modele: &VecModel<Ligne>, vus: &mut (String, usize), origine: &str, morceaux: &[Morceau]) {
    if vus.0 != origine || vus.1 > morceaux.len() {
        modele.set_vec(morceaux.iter().map(ligne).collect::<Vec<_>>());
    } else if vus.1 < morceaux.len() {
        modele.extend(morceaux[vus.1..].iter().map(ligne));
    }
    *vus = (origine.to_string(), morceaux.len());
}

/// Seulement les pages de Spotify prévues, dans le navigateur de l'utilisateur.
fn ouvrir_adresse(a: &str) {
    if a == TABLEAU || a.starts_with(&format!("{}?", oauth::AUTORISER)) {
        lancer(Command::new("xdg-open").arg(a));
    }
}

fn lancer(c: &mut Command) {
    match c.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() {
        Ok(mut enfant) => drop(std::thread::spawn(move || enfant.wait())),
        Err(e) => {
            eprintln!("{:?} : {e}", c.get_program());
            if let Some(i) = ICI.with_borrow(Clone::clone) {
                i.montrer("Impossible d'ouvrir cette appli");
            }
        }
    }
}
