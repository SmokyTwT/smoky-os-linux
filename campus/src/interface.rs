//! La fenêtre : ce qu'elle montre, les gestes, et le travail en fond.
//!
//! Le réseau, le trousseau et les écritures sont dans des fils à part. Aucune minuterie au repos : rien ne se redessine tant que rien ne
//! change. Le jeton n'est jamais dans un message (`dire` le retire, au cas où une réponse le répéterait).

use crate::depot::{self, Cache, Lieux};
use crate::echeances::{self, Echeances, Element, RENDUS, RETARD};
use crate::horsligne::{self, Emplacements, Etat, Fichier, identite};
use crate::moodle::{Erreur, Fait, Moodle, lire_retour, numero, raison};
use crate::reseau::Arret;
use crate::trousseau::Trousseau;
use crate::valeurs::{Objet, entier, liste, nom, plein, texte};
use crate::versplanner;
use serde_json::{Value, json as j};
use slint::{Color, ComponentHandle, ModelRc, Timer, TimerMode, VecModel};
use smoky_planner::modele::Planner;
use smoky_session::commande::{a_part, ouvrir};
use smoky_session::ecrit::var;
use smoky_session::temps::{unix};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, demander_attention, police_classique, suivre_dessins};
use smoky_socle::ouvrir::{etiquette, lire};
use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet, VecDeque};
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread::{self, JoinHandle};
use std::time::Duration;
use url::Url;

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Cours as CoursVu, Echeance as EcheanceVue, Fenetre, Ligne, Note, Pont, Theme};

/// « Tout télécharger » laisse toujours 200 Mo libres.
pub const MARGE_DISQUE: u64 = 200 << 20;
/// Fichiers téléchargés en même temps : ménage la Moodle et le Wi-Fi
const PARALLELE: usize = 2;
/// s : retour de la page de l'université
const RETOUR_MAX: f64 = 900.0;
pub const CONTENU: usize = 0;
pub const ECHEANCES: usize = 1;
const GARDEE: &str = " ; ta version modifiée est gardée à côté";

// ==================================================================== textes

/// « 5,0 Ko »
pub fn taille(octets: u64) -> String {
    if octets < 1024 {
        return format!("{octets} o");
    }
    let (mut n, mut unite) = (octets as f64 / 1024.0, "Ko");
    for suivante in ["Mo", "Go"] {
        if n < 1024.0 {
            break;
        }
        (n, unite) = (n / 1024.0, suivante);
    }
    format!("{n:.1} {unite}").replace('.', ",")
}

/// Barème : 20 → « 20 », 12.5 → « 12,5 », absent → « »
pub fn bareme(v: Option<&Value>) -> String {
    let n = match v {
        Some(Value::String(t)) => t.trim().parse().ok(),
        Some(v) => v.as_f64(),
        None => None,
    };
    let Some(n) = n.filter(|n: &f64| n.is_finite() && n.abs() < 1e6) else { return String::new() };
    let t = format!("{n:.3}");
    t.trim_end_matches('0').trim_end_matches('.').replace('.', ",")
}

fn genre(modname: &str) -> String {
    match modname {
        "resource" => "Fichier",
        "folder" => "Dossier",
        "url" => "Lien",
        "page" => "Page",
        "assign" => "Devoir",
        "quiz" => "Test",
        "forum" => "Forum",
        "book" => "Livre",
        "lesson" => "Leçon",
        "h5pactivity" => "Activité",
        autre => {
            let mut c = autre.chars();
            return c.next().map_or(String::new(), |p| p.to_uppercase().chain(c.flat_map(char::to_lowercase)).take(20).collect());
        }
    }
    .into()
}

/// Un texte de la Moodle sur une ligne, sans caractère qui retourne la lecture
fn ligne(t: &str) -> String {
    depot::sans_inversion(t).split_whitespace().collect::<Vec<_>>().join(" ")
}

fn s(n: usize) -> &'static str {
    if n > 1 { "s" } else { "" }
}

/// Seulement une page web : jamais file:// ni une autre appli.
pub fn page_web(adresse: &str) -> Option<Url> {
    Url::parse(adresse).ok().filter(|u| matches!(u.scheme(), "https" | "http"))
}

// ==================================================================== état

enum Acces {
    /// Le trousseau n'a pas encore répondu : « En ligne », le cas courant
    Lecture,
    Jeton(String),
    Aucun,
}

/// Ce que fait un bouton d'une liste
#[derive(Clone)]
enum Geste {
    Lien(String),
    Ouvrir(Fichier),
    MettreAJour(Fichier),
    Planner(Element),
}

/// Un bouton qu'on peut désigner au clavier
#[derive(Clone)]
struct Cible {
    rang: usize,
    bouton: i32,
    cle: String,
    dit: String,
    geste: Geste,
}

/// « Tout télécharger » en cours
struct Lot {
    total: usize,
    faits: usize,
    erreurs: usize,
    premiere: String,
    arret: Arc<Arret>,
    dests: HashSet<PathBuf>,
    moodle: Arc<Moodle>,
    fils: usize,
}

type Attente = Box<dyn FnOnce(&Rc<Interface>, Option<String>)>;

pub struct Interface {
    pub fenetre: Fenetre,
    pub lieux: Lieux,
    cache: RefCell<Cache>,
    ech: RefCell<Echeances>,
    pub places: Arc<Emplacements>,
    trousseau: Trousseau,
    acces: RefCell<Acces>,
    /// Gestes qui attendent la réponse du trousseau
    attente: RefCell<Vec<Attente>>,
    ouvert: Cell<Option<i64>>,
    vise: Cell<Option<i64>>,
    occupations: RefCell<Vec<(u64, String)>>,
    numeros: Cell<u64>,
    mise_a_jour: Cell<bool>,
    lot: RefCell<Option<Lot>>,
    /// Fichiers demandés un par un, en train d'arriver
    seuls: RefCell<HashSet<PathBuf>>,
    cibles: RefCell<[Vec<Cible>; 2]>,
    designes: RefCell<[Option<(String, i32)>; 2]>,
    focalise: [Cell<bool>; 2],
    appel: Cell<i32>,
    /// Cours dont le contenu est montré, et clé de chaque ligne
    lignes: RefCell<(Option<i64>, Vec<String>)>,
    elements: RefCell<Vec<Element>>,
    visee: RefCell<String>,
    a_montrer: RefCell<String>,
    /// Change à chaque connexion et déconnexion : un travail commencé avant n'écrit plus rien. Tenu pendant les écritures.
    session: Arc<Mutex<u64>>,
    /// Trousseau à finir de vider avant de fermer
    oublis: RefCell<Vec<JoinHandle<()>>>,
    pub libre: Cell<fn(&Path) -> u64>,
    listes: Listes,
    message: Timer,
    eteindre: Timer,
    claude: Rc<Assistant>,
}

#[derive(Default)]
struct Listes {
    cours: Rc<VecModel<CoursVu>>,
    lignes: Rc<VecModel<Ligne>>,
    notes: Rc<VecModel<Note>>,
    echeances: Rc<VecModel<EcheanceVue>>,
    rang: Rc<VecModel<i32>>,
    bouton: Rc<VecModel<i32>>,
    dit: Rc<VecModel<slint::SharedString>>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

/// Depuis un autre fil : dans la fenêtre, si elle est encore là.
fn dans_la_fenetre(f: impl FnOnce(&Rc<Interface>) + Send + 'static) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(i) = ICI.with_borrow(Weak::upgrade) {
            f(&i);
        }
    });
}

/// Une seconde demande d'ouverture : un élément à montrer, ou le retour de la page de l'université.
pub fn recevoir(demande: String) {
    dans_la_fenetre(move |i| {
        if demande.starts_with("smokycampus:") {
            i.retour(&demande);
        } else if lire(&demande).is_some() {
            i.montrer_element(&demande);
        }
        demander_attention(i.fenetre.window());
    });
}

fn tenir(m: &Mutex<u64>) -> MutexGuard<'_, u64> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

struct Recu {
    cache: Cache,
    ech: Echeances,
    bilan: echeances::Bilan,
    /// La copie hors ligne n'a pas pu être écrite
    disque: Option<String>,
}

fn relire(m: &Moodle, avant: &Cache, mut ech: Echeances, lieux: &Lieux, session: &Mutex<u64>, moi: u64) -> Fait<Option<Recu>> {
    let cache = depot::synchroniser(m, avant)?;
    let now = echeances::instant();
    let bilan = echeances::synchroniser(m, &cache, &mut ech, now as i64);
    let garde = tenir(session);
    if *garde != moi {
        return Ok(None); // déconnecté entre-temps : rien ne doit revenir sur le disque
    }
    let disque = cache.enregistrer().and_then(|()| ech.enregistrer()).err().map(|e| raison(&e));
    let l = echeances::liste(cache.devoirs(), &ech.pour(&m.site), &m.site, &HashSet::new(), now);
    if versplanner::reporter(lieux, &m.site, &l, now).is_err() {
        eprintln!("échéances non reportées dans Planner"); // Campus continue
    }
    Ok(Some(Recu { cache, ech, bilan, disque }))
}

fn fichiers_du_cours(cache: &Cache, places: &Emplacements, cours: i64) -> Vec<Fichier> {
    let modules = cache.du_cours("contents", cours).iter().flat_map(|s| liste(s, "modules"));
    places.fichiers(&cache.nom_du_cours(cours), modules.flat_map(|m| liste(m, "contents")))
}

impl Interface {
    pub fn nouvelle(lieux: Lieux, trousseau: Trousseau) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Campus", &fenetre);
        let i = Rc::new(Interface {
            cache: RefCell::new(Cache::ouvrir(&lieux)),
            ech: RefCell::new(Echeances::ouvrir(&lieux)),
            places: Arc::new(Emplacements::ouvrir(&lieux)),
            fenetre,
            lieux,
            trousseau,
            acces: RefCell::new(Acces::Aucun),
            attente: RefCell::default(),
            ouvert: Cell::default(),
            vise: Cell::default(),
            occupations: RefCell::default(),
            numeros: Cell::default(),
            mise_a_jour: Cell::default(),
            lot: RefCell::default(),
            seuls: RefCell::default(),
            cibles: RefCell::default(),
            designes: RefCell::default(),
            focalise: Default::default(),
            appel: Cell::default(),
            lignes: RefCell::default(),
            elements: RefCell::default(),
            visee: RefCell::default(),
            a_montrer: RefCell::default(),
            session: Arc::default(),
            oublis: RefCell::default(),
            libre: Cell::new(depot::espace_libre),
            listes: Listes::default(),
            message: Timer::default(),
            eteindre: Timer::default(),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let (p, l) = (i.pont(), &i.listes);
        p.set_cours(ModelRc::from(l.cours.clone()));
        p.set_lignes(ModelRc::from(l.lignes.clone()));
        p.set_notes(ModelRc::from(l.notes.clone()));
        p.set_echeances(ModelRc::from(l.echeances.clone()));
        p.set_rang(ModelRc::from(l.rang.clone()));
        p.set_bouton(ModelRc::from(l.bouton.clone()));
        p.set_dit(ModelRc::from(l.dit.clone()));
        p.set_trousseau(i.trousseau.present());
        i.brancher();
        ICI.set(Rc::downgrade(&i));
        if !i.site().is_empty() {
            i.pont().set_connecte(true);
            i.ouvert.set(i.cache.borrow().cours().first().map(numero));
            i.lire_jeton();
        }
        i.peindre();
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
        sur!(on_mettre_a_jour, |i| i.mettre_a_jour());
        sur!(on_se_deconnecter, |i| i.se_deconnecter());
        sur!(on_verifier, |i, adresse| i.verifier(&adresse));
        sur!(on_se_connecter, |i| i.se_connecter());
        sur!(on_page_universite, |i| i.page_universite());
        sur!(on_ouvrir_cours, |i, rang| {
            let c = i.cache.borrow().cours().get(rang as usize).map(numero);
            if let Some(c) = c {
                i.ouvrir_cours(c);
            }
        });
        sur!(on_designer, |i, rang| {
            i.vise.set(i.cache.borrow().cours().get(rang as usize).map(numero));
            i.pont().set_vise(rang)
        });
        sur!(on_tout_telecharger, |i| if i.lot.borrow().is_some() { i.annuler() } else { i.tout_telecharger() });
        sur!(on_entrer, |i, l, gagne| i.entrer(l as usize, gagne));
        sur!(on_bouger, |i, l, n| i.bouger(l as usize, n));
        sur!(on_agir, |i, l| i.agir(l as usize));
        sur!(on_toucher, |i, l, rang, bouton| i.toucher(l as usize, rang as usize, bouton));
    }

    /// Une fois la fenêtre ouverte : l'élément demandé par la recherche est montré après le premier dessin, quand les listes ont leur place.
    pub fn vivre(self: &Rc<Self>, element: &str) {
        if element.is_empty() {
            return;
        }
        *self.a_montrer.borrow_mut() = element.into();
        let faible = Rc::downgrade(self);
        suivre_dessins(self.fenetre.window(), move || {
            if let Some(i) = faible.upgrade() {
                i.dessinee();
            }
        });
    }

    pub fn dessinee(self: &Rc<Self>) {
        let element = self.a_montrer.take();
        if !element.is_empty() {
            // après ce dessin, pas pendant
            let faible = Rc::downgrade(self);
            Timer::single_shot(Duration::ZERO, move || {
                if let Some(i) = faible.upgrade() {
                    i.montrer_element(&element);
                }
            });
        }
    }

    /// Fenêtre fermée. Un téléchargement s'arrête avec le programme et sa suite est demandée au prochain essai ; vider le trousseau
    /// après une déconnexion doit aller au bout.
    pub fn arreter(&self) {
        for f in self.oublis.take() {
            let _ = f.join();
        }
    }

    // ---------------------------------------------------------------- outils

    pub fn site(&self) -> String {
        self.cache.borrow().site()
    }

    pub fn dire(&self, t: &str) {
        let mut t: String = ligne(t).chars().take(400).collect();
        if let Acces::Jeton(j) = &*self.acces.borrow() {
            t = t.replace(j.as_str(), "…");
        }
        self.pont().set_message(t.into());
        let f = self.fenetre.as_weak();
        self.message.start(TimerMode::SingleShot, Duration::from_secs(4), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_message("".into());
            }
        });
    }

    fn dire_occupe(&self) {
        let t = self.occupations.borrow().last().map(|o| o.1.clone()).unwrap_or_default();
        self.pont().set_occupe(t.into());
    }

    /// Quelque chose est en cours : mise à jour, connexion, téléchargement
    pub fn occupe(&self) -> bool {
        !self.occupations.borrow().is_empty() || self.lot.borrow().is_some()
    }

    /// `travail` dans un fil, puis `suite` dans la fenêtre avec ce qu'il rend. `quoi` est montré entre-temps.
    fn en_fond<T: Send + 'static>(&self, quoi: &str, travail: impl FnOnce() -> T + Send + 'static, suite: impl FnOnce(&Rc<Self>, T) + Send + 'static) {
        let n = self.numeros.get() + 1;
        self.numeros.set(n);
        self.occupations.borrow_mut().push((n, ligne(quoi)));
        self.dire_occupe();
        thread::spawn(move || {
            let r = travail();
            dans_la_fenetre(move |i| {
                i.occupations.borrow_mut().retain(|o| o.0 != n);
                i.dire_occupe();
                suite(i, r);
            });
        });
    }

    // ---------------------------------------------------------------- jeton (trousseau)

    /// Verrouillé, KWallet attend son mot de passe jusqu'à 15 s : la fenêtre n'attend pas. Avant toute mise à jour, qui peut changer
    /// l'ordre des fichiers, chaque cours note la place des siens.
    fn lire_jeton(&self) {
        let (cache, places, trousseau) = (self.cache.borrow().clone(), self.places.clone(), self.trousseau.clone());
        *self.acces.borrow_mut() = if trousseau.present() { Acces::Lecture } else { Acces::Aucun };
        let moi = *tenir(&self.session);
        thread::spawn(move || {
            for c in cache.cours() {
                fichiers_du_cours(&cache, &places, numero(c));
            }
            places.enregistrer();
            let jeton = trousseau.lire(&cache.site());
            dans_la_fenetre(move |i| i.jeton_lu(moi, jeton));
        });
    }

    fn jeton_lu(self: &Rc<Self>, moi: u64, jeton: Option<String>) {
        if *tenir(&self.session) != moi || !matches!(*self.acces.borrow(), Acces::Lecture) {
            return; // connecté ou déconnecté entre-temps : l'ancien jeton ne revient pas
        }
        let la = jeton.is_some();
        *self.acces.borrow_mut() = jeton.map_or(Acces::Aucun, Acces::Jeton);
        self.peindre_etat();
        for a in self.attente.take() {
            a(self, self.jeton());
        }
        if la && var("SMOKY_CAMPUS_NO_SYNC").is_none() {
            let faible = Rc::downgrade(self);
            Timer::single_shot(Duration::from_millis(300), move || {
                if let Some(i) = faible.upgrade() {
                    i.mettre_a_jour();
                }
            });
        }
    }

    fn jeton(&self) -> Option<String> {
        if let Acces::Jeton(j) = &*self.acces.borrow() { Some(j.clone()) } else { None }
    }

    pub fn en_ligne(&self) -> bool {
        !matches!(*self.acces.borrow(), Acces::Aucun)
    }

    /// Avec le jeton, dès que le trousseau a répondu
    fn avec_jeton(self: &Rc<Self>, f: impl FnOnce(&Rc<Self>, Option<String>) + 'static) {
        if matches!(*self.acces.borrow(), Acces::Lecture) {
            self.attente.borrow_mut().push(Box::new(f));
        } else {
            f(self, self.jeton());
        }
    }

    /// Avec la Moodle ; sans jeton, dit pourquoi.
    fn avec_moodle(self: &Rc<Self>, sans: &'static str, f: impl FnOnce(&Rc<Self>, Moodle) + 'static) {
        self.avec_jeton(move |i, jeton| {
            let Some(jeton) = jeton else { return i.dire(sans) };
            match Moodle::nouvelle(&i.site(), &jeton) {
                Ok(m) => f(i, m),
                Err(e) => i.dire(&e.to_string()),
            }
        });
    }

    // ---------------------------------------------------------------- connexion

    pub fn verifier(&self, adresse: &str) {
        if adresse.trim().is_empty() {
            return;
        }
        let site = adresse.to_string();
        let demander = move || Moodle::nouvelle(&site, "").and_then(|m| m.accueil());
        self.en_fond("Vérification de la Moodle…", demander, |i, r| match r {
            Ok(a) => {
                let page = matches!(entier(a.get("typeoflogin")), 2 | 3);
                i.pont().set_par_universite(page);
                let nom = Some(texte(&a, "sitename")).filter(|n| !n.is_empty()).unwrap_or("Moodle".into());
                i.dire(&format!("{nom} : connexion par {}", if page { "la page de l'université" } else { "identifiant" }));
            }
            Err(e) => {
                i.pont().set_par_universite(false);
                i.dire(&e.to_string());
            }
        });
    }

    /// Le mot de passe est effacé de la fenêtre dès qu'il est parti ; il n'est écrit nulle part.
    fn se_connecter(&self) {
        let p = self.pont();
        let (site, identifiant, mot_de_passe) = (p.get_adresse().to_string(), p.get_identifiant().trim().to_string(), p.get_mot_de_passe().to_string());
        p.set_mot_de_passe("".into());
        let trousseau = self.trousseau.clone();
        let travail = move || {
            let m = Moodle::connecter(&site, &identifiant, &mot_de_passe)?;
            let garde = trousseau.ranger(&m.site, m.jeton());
            Ok((m, garde))
        };
        self.en_fond("Connexion…", travail, Self::connecte);
    }

    fn connecte(self: &Rc<Self>, r: Fait<(Moodle, bool)>) {
        let (m, garde) = match r {
            Ok(r) => r,
            Err(e) => return self.dire(&e.to_string()),
        };
        *tenir(&self.session) += 1;
        self.mise_a_jour.set(false);
        *self.acces.borrow_mut() = Acces::Jeton(m.jeton().into());
        self.attente.take();
        self.cache.borrow_mut().d.insert("site".into(), j!(m.site));
        self.pont().set_connecte(true);
        self.peindre();
        self.mettre_a_jour();
        if !garde {
            self.dire("Trousseau indisponible : il faudra te reconnecter au prochain démarrage");
        }
    }

    /// La copie hors ligne a changé sur le disque (tests)
    pub fn recharger(&self) {
        *self.cache.borrow_mut() = Cache::ouvrir(&self.lieux);
        *self.ech.borrow_mut() = Echeances::ouvrir(&self.lieux);
        self.peindre();
    }

    fn attente_retour(&self) -> PathBuf {
        self.lieux.donnees.join("sso.json")
    }

    /// Page de connexion de l'université (CAS, Shibboleth…), dans le navigateur. Le passeport signe la réponse et ne sert qu'une fois.
    fn page_universite(&self) {
        let m = match Moodle::nouvelle(&self.pont().get_adresse(), "") {
            Ok(m) => m,
            Err(e) => return self.dire(&e.to_string()),
        };
        let mut hasard = [0u8; 8];
        let tire = rustix::rand::getrandom(&mut hasard, rustix::rand::GetRandomFlags::empty()).is_ok_and(|n| n == hasard.len());
        let passeport: String = hasard.iter().map(|o| format!("{o:02x}")).collect();
        let note = std::fs::create_dir_all(&self.lieux.donnees)
            .and_then(|()| depot::ecrire(&self.attente_retour(), &j!({"site": m.site, "passport": passeport, "time": unix()})));
        if !tire || note.is_err() {
            return self.dire("Connexion impossible : le retour n'a pas pu être préparé");
        }
        self.montrer_dehors(&m.page_universite(&passeport));
        self.dire("Connecte-toi dans le navigateur : SMOKY Campus reprendra la main tout seul");
    }

    /// smokycampus://token=… : le navigateur nous rappelle.
    pub fn retour(&self, adresse: &str) {
        let f = self.attente_retour();
        let attendu: Option<Objet> = std::fs::read(&f).ok().and_then(|t| serde_json::from_slice(&t).ok());
        let _ = std::fs::remove_file(&f);
        let lu = attendu.and_then(|a| Some((a.get("site")?.as_str()?.to_string(), a.get("passport")?.as_str()?.to_string(), a.get("time")?.as_f64()?)));
        let Some((site, passeport, quand)) = lu else { return self.dire("Aucune connexion en attente") };
        if unix() - quand > RETOUR_MAX {
            return self.dire("retour de connexion trop ancien, recommence");
        }
        let (trousseau, adresse) = (self.trousseau.clone(), adresse.to_string());
        let travail = move || {
            let m = Moodle::nouvelle(&site, &lire_retour(&adresse, &site, &passeport)?)?;
            let garde = trousseau.ranger(&m.site, m.jeton());
            Ok((m, garde))
        };
        self.en_fond("Connexion…", travail, Self::connecte);
    }

    fn oublier_jeton(&self, site: String) {
        let t = self.trousseau.clone();
        self.oublis.borrow_mut().push(thread::spawn(move || t.oublier(&site)));
    }

    pub fn se_deconnecter(&self) {
        if let Some(l) = &*self.lot.borrow() {
            l.arret.demander();
        }
        let site = self.site();
        if !site.is_empty() {
            self.oublier_jeton(site);
        }
        {
            let mut session = tenir(&self.session);
            *session += 1;
            self.cache.borrow_mut().effacer();
            self.ech.borrow_mut().effacer();
        }
        self.mise_a_jour.set(false);
        *self.acces.borrow_mut() = Acces::Aucun;
        self.attente.take();
        self.ouvert.set(None);
        let p = self.pont();
        p.set_connecte(false);
        p.set_identifiant("".into());
        self.peindre();
        self.fenetre.invoke_au_debut();
        self.dire("Déconnecté. Les fichiers téléchargés restent dans Documents/SMOKY Campus.");
    }

    // ---------------------------------------------------------------- mise à jour

    pub fn mettre_a_jour(self: &Rc<Self>) {
        if self.mise_a_jour.get() {
            return;
        }
        self.avec_moodle("Hors ligne : reconnecte-toi pour mettre à jour", |i, m| {
            i.mise_a_jour.set(true);
            let (cache, ech, lieux, session) = (i.cache.borrow().clone(), i.ech.borrow().clone(), i.lieux.clone(), i.session.clone());
            let moi = *tenir(&session);
            i.en_fond(
                "Mise à jour des cours…",
                move || relire(&m, &cache, ech, &lieux, &session, moi),
                move |i, r| {
                    if *tenir(&i.session) == moi {
                        i.mise_a_jour.set(false);
                        i.relu(r);
                    }
                },
            );
        });
    }

    fn relu(&self, r: Fait<Option<Recu>>) {
        let message = match r {
            Ok(None) => return,
            Err(Erreur::Jeton(t)) => {
                *self.acces.borrow_mut() = Acces::Aucun;
                self.oublier_jeton(self.site());
                t
            }
            Err(e) => format!("Hors ligne : {e}"),
            Ok(Some(r)) => {
                *self.cache.borrow_mut() = r.cache;
                *self.ech.borrow_mut() = r.ech;
                let (la, premier) = {
                    let c = self.cache.borrow();
                    let cours: Vec<i64> = c.cours().iter().map(numero).collect();
                    (self.ouvert.get().is_some_and(|o| cours.contains(&o)), cours.first().copied())
                };
                if !la {
                    self.ouvert.set(premier);
                }
                if let Some(d) = r.disque {
                    format!("Cours à jour, mais la copie hors ligne n'a pas pu être enregistrée : {d}")
                } else if r.bilan.erreurs > 0 || !r.bilan.calendrier {
                    "Cours à jour, mais certaines échéances n'ont pas pu être relues : copie précédente affichée".into()
                } else {
                    "Cours à jour".into()
                }
            }
        };
        self.peindre();
        self.dire(&message);
    }

    // ---------------------------------------------------------------- cours et fichiers

    pub fn ouvrir_cours(&self, cours: i64) {
        self.ouvert.set(Some(cours));
        if self.pont().get_cours_au_clavier() {
            self.vise.set(Some(cours));
        }
        self.peindre_cours();
        self.peindre_contenu();
    }

    /// Fichiers du cours montré, une fois chacun, avec leur place sur le PC
    pub fn fichiers(&self) -> Vec<Fichier> {
        let Some(c) = self.ouvert.get() else { return vec![] };
        let l = fichiers_du_cours(&self.cache.borrow(), &self.places, c);
        self.places.enregistrer();
        l
    }

    fn ouvrir_fichier(self: &Rc<Self>, f: Fichier) {
        if f.dest.exists() {
            return self.montrer_fichier(&f.dest);
        }
        self.telecharger(f, "Hors ligne : ce fichier n'a pas encore été téléchargé", true);
    }

    fn montrer_fichier(&self, p: &Path) {
        if let Ok(u) = Url::from_file_path(p) {
            self.montrer_dehors(u.as_str());
        }
    }

    fn montrer_dehors(&self, adresse: &str) {
        if var("SMOKY_CAMPUS_NO_OPEN").is_none() {
            let a = adresse.to_string();
            a_part(move || ouvrir(&[&var("SMOKY_XDG_OPEN").unwrap_or("xdg-open".into()), &a]));
        }
    }

    pub fn ouvrir_lien(&self, adresse: &str) {
        match page_web(adresse) {
            Some(u) => self.montrer_dehors(u.as_str()),
            None => self.dire("Lien refusé : ce n'est pas une page web"),
        }
    }

    fn telecharger(self: &Rc<Self>, f: Fichier, sans: &'static str, neuf: bool) {
        self.avec_moodle(sans, move |i, m| {
            // jamais deux écritures du même fichier : elles le gâcheraient
            if i.lot.borrow().as_ref().is_some_and(|l| l.dests.contains(&f.dest)) {
                return i.dire("Ce fichier arrive avec le téléchargement du cours en cours");
            }
            if !i.seuls.borrow_mut().insert(f.dest.clone()) {
                return;
            }
            let (places, quoi, dest) = (i.places.clone(), format!("Téléchargement de {}…", f.nom), f.dest.clone());
            let travail = move || m.telecharger(&f.url, &f.dest, None, Some(&|recu| places.ranger(&f, recu))).map(|()| m.gardes.load(Ordering::Relaxed) > 0);
            i.en_fond(&quoi, travail, move |i, r| {
                i.seuls.borrow_mut().remove(&dest);
                match r {
                    Err(e) => i.dire(&e.to_string()),
                    Ok(garde) => {
                        let nom = dest.file_name().unwrap_or_default().to_string_lossy();
                        i.dire(&format!("{} : {nom}{}", if neuf { "Téléchargé" } else { "Mis à jour" }, if garde { GARDEE } else { "" }));
                        if neuf {
                            i.montrer_fichier(&dest);
                        }
                    }
                }
                i.peindre_contenu();
            });
        });
    }

    /// Tous les fichiers du cours, pour le hors ligne : deux à la fois, ceux déjà là gardés, une erreur n'arrête pas les autres
    pub fn tout_telecharger(self: &Rc<Self>) {
        if self.lot.borrow().is_some() {
            return self.dire("Un téléchargement de cours est déjà en cours");
        }
        if self.ouvert.get().is_none() {
            return;
        }
        let fichiers = self.fichiers();
        if fichiers.is_empty() {
            return self.dire("Ce cours n'a aucun fichier à télécharger");
        }
        let manque = |f: &&Fichier| self.places.etat(f) != Etat::Present && !self.seuls.borrow().contains(&f.dest);
        let a_faire: Vec<Fichier> = fichiers.iter().filter(manque).cloned().collect();
        if a_faire.is_empty() {
            let seuls = !self.seuls.borrow().is_empty();
            return self.dire(if seuls { "Le dernier fichier de ce cours arrive" } else { "Tout ce cours est déjà disponible hors ligne" });
        }
        self.avec_moodle("Hors ligne : reconnecte-toi pour télécharger ce cours", move |i, m| i.lancer_lot(m, fichiers, a_faire));
    }

    fn lancer_lot(self: &Rc<Self>, m: Moodle, fichiers: Vec<Fichier>, a_faire: Vec<Fichier>) {
        if self.lot.borrow().is_some() {
            return;
        }
        if let Some(d) = a_faire[0].dest.parent() {
            horsligne::oublier_partiels(d, &fichiers);
        }
        let besoin: u64 = a_faire.iter().map(|f| (f.taille - horsligne::deja_recu(f)).max(0) as u64).sum();
        let libre = (self.libre.get())(&self.lieux.fichiers);
        if libre < besoin.saturating_add(MARGE_DISQUE) {
            let reste = taille(libre.saturating_sub(MARGE_DISQUE));
            return self.dire(&format!("Espace disque insuffisant : {} à télécharger, {reste} disponibles", taille(besoin)));
        }
        let (n, m, arret) = (a_faire.len(), Arc::new(m), Arc::new(Arret::default()));
        let fils = PARALLELE.min(n);
        *self.lot.borrow_mut() = Some(Lot {
            total: n,
            faits: 0,
            erreurs: 0,
            premiere: String::new(),
            arret: arret.clone(),
            dests: a_faire.iter().map(|f| f.dest.clone()).collect(),
            moodle: m.clone(),
            fils,
        });
        let file = Arc::new(Mutex::new(VecDeque::from(a_faire)));
        for _ in 0..fils {
            let (file, m, arret, places) = (file.clone(), m.clone(), arret.clone(), self.places.clone());
            thread::spawn(move || {
                while !arret.demande() {
                    let Some(f) = file.lock().unwrap_or_else(|e| e.into_inner()).pop_front() else { break };
                    let r = m.telecharger(&f.url, &f.dest, Some(&arret), Some(&|recu| places.ranger(&f, recu)));
                    if r.is_err() && arret.demande() {
                        break;
                    }
                    let r = r.map_err(|e| format!("{} : {e}", f.nom));
                    dans_la_fenetre(move |i| i.un_de_plus(r));
                }
                dans_la_fenetre(|i| i.fil_fini());
            });
        }
        self.peindre_contenu();
        self.dire(&format!("Téléchargement de {n} fichier{} pour le hors ligne…", s(n)));
    }

    fn un_de_plus(&self, r: Result<(), String>) {
        if let Some(l) = &mut *self.lot.borrow_mut() {
            match r {
                Ok(()) => l.faits += 1,
                Err(e) => {
                    l.erreurs += 1;
                    if l.premiere.is_empty() {
                        l.premiere = e;
                    }
                }
            }
        }
        self.peindre_contenu();
    }

    fn fil_fini(&self) {
        let fini = self.lot.borrow_mut().take_if(|l| {
            l.fils -= 1;
            l.fils == 0
        });
        let Some(l) = fini else { return };
        let garde = if l.moodle.gardes.load(Ordering::Relaxed) > 0 { GARDEE } else { "" };
        let (n, faits) = (l.total, l.faits);
        self.peindre_contenu();
        self.dire(&if l.arret.demande() {
            format!("Téléchargement annulé : {faits} / {n} fichiers")
        } else if l.erreurs > 0 {
            format!("{faits} / {n} fichiers téléchargés, {} en erreur ({}){garde}", l.erreurs, l.premiere)
        } else {
            format!("Cours disponible hors ligne : {n} fichier{0} téléchargé{0}{garde}", s(n))
        });
    }

    pub fn annuler(&self) {
        if let Some(l) = &*self.lot.borrow() {
            l.arret.demander();
        } else {
            return;
        }
        self.dire("Annulation du téléchargement…");
    }

    fn dans_planner(&self, e: &Element) {
        match versplanner::ajouter(&self.lieux, &self.site(), e) {
            Ok(()) => self.dire(&format!("« {} » ajouté aux devoirs de SMOKY Planner", e.nom)),
            Err(e) => self.dire(&format!("SMOKY Planner indisponible : {}", raison(&e))),
        }
        self.peindre_echeances();
    }

    // ---------------------------------------------------------------- recherche du système

    /// cours:<n°>, echeance:<n°> ou activite:<n°>, dans la copie hors ligne, sans rien demander à la Moodle. Page de connexion : une
    /// adresse ou un mot de passe est peut-être en train d'être tapé, rien ne bouge.
    pub fn montrer_element(self: &Rc<Self>, element: &str) {
        let p = self.pont();
        let Some((genre, id, _)) = lire(element).filter(|_| p.get_connecte()) else { return };
        match genre {
            "cours" => {
                let rang = self.cache.borrow().cours().iter().position(|c| etiquette(&nom(c.get("id"))) == id);
                let Some(rang) = rang else { return self.dire("Ce cours n'est plus dans ta liste") };
                let c = numero(&self.cache.borrow().cours()[rang]);
                p.set_a_rendre_ouvert(false);
                self.ouvrir_cours(c);
                self.fenetre.invoke_montrer_cours(rang as i32);
            }
            "echeance" | "activite" => {
                let genre = if genre == "echeance" { "devoir" } else { genre };
                self.peindre_echeances();
                let cle = self.elements.borrow().iter().find(|e| e.genre == genre && etiquette(&nom(Some(&e.id))) == id).map(Element::cle);
                let Some(cle) = cle else { return self.dire("Cette échéance n'est plus dans la liste") };
                p.set_a_rendre_ouvert(true);
                *self.visee.borrow_mut() = cle;
                self.peindre_echeances();
                let faible = Rc::downgrade(self);
                self.eteindre.start(TimerMode::SingleShot, Duration::from_millis(2500), move || {
                    if let Some(i) = faible.upgrade() {
                        i.visee.take();
                        i.peindre_echeances();
                    }
                });
            }
            _ => {}
        }
    }

    // ---------------------------------------------------------------- clavier dans les listes

    fn entrer(&self, l: usize, gagne: bool) {
        self.focalise[l].set(gagne);
        if gagne {
            self.appeler();
        }
    }

    /// La ligne du bouton désigné revient à l'écran.
    fn appeler(&self) {
        self.appel.set(self.appel.get().wrapping_add(1));
        self.pont().set_appel(self.appel.get());
    }

    fn courante(&self, l: usize) -> Option<usize> {
        let c = &self.cibles.borrow()[l];
        let d = self.designes.borrow()[l].clone()?;
        c.iter().position(|c| (c.cle.as_str(), c.bouton) == (d.0.as_str(), d.1))
    }

    fn bouger(&self, l: usize, n: i32) {
        let nombre = self.cibles.borrow()[l].len();
        if nombre == 0 {
            return;
        }
        let i = (self.courante(l).unwrap_or(0) as i64 + i64::from(n)).clamp(0, nombre as i64 - 1) as usize;
        self.designer(l, i);
        self.appeler();
    }

    fn designer(&self, l: usize, i: usize) {
        let c = self.cibles.borrow()[l][i].clone();
        self.designes.borrow_mut()[l] = Some((c.cle, c.bouton));
        self.montrer_designes();
    }

    fn montrer_designes(&self) {
        let cible = |l: usize| self.courante(l).map(|i| self.cibles.borrow()[l][i].clone());
        let l = [cible(CONTENU), cible(ECHEANCES)];
        accorder(&self.listes.bouton, l.iter().map(|c| c.as_ref().map_or(0, |c| c.bouton)).collect());
        accorder(&self.listes.dit, l.iter().map(|c| c.as_ref().map_or(String::new(), |c| c.dit.clone()).into()).collect());
        accorder(&self.listes.rang, l.iter().map(|c| c.as_ref().map_or(-1, |c| c.rang as i32)).collect());
    }

    fn agir(self: &Rc<Self>, l: usize) {
        if let Some(i) = self.courante(l) {
            let g = self.cibles.borrow()[l][i].geste.clone();
            self.faire(g);
        }
    }

    fn toucher(self: &Rc<Self>, l: usize, rang: usize, bouton: i32) {
        let i = self.cibles.borrow()[l].iter().position(|c| c.rang == rang && c.bouton == bouton);
        if let Some(i) = i {
            self.designer(l, i);
            self.agir(l);
        }
    }

    fn faire(self: &Rc<Self>, g: Geste) {
        match g {
            Geste::Lien(a) => self.ouvrir_lien(&a),
            Geste::Ouvrir(f) => self.ouvrir_fichier(f),
            Geste::MettreAJour(f) => self.telecharger(f, "Hors ligne : reconnecte-toi pour mettre à jour ce fichier", false),
            Geste::Planner(e) => self.dans_planner(&e),
        }
    }

    /// La liste a changé : le même bouton reste désigné. Parti ou grisé : un autre de la même ligne, puis de la même activité, sinon le
    /// suivant qui reste.
    fn recaler(&self, l: usize, neuves: Vec<Cible>) {
        let ancien = self.courante(l);
        let but = self.designes.borrow()[l].as_ref().and_then(|(cle, bouton)| {
            let activite = |c: &str| c.split(' ').next().map(String::from);
            neuves
                .iter()
                .position(|c| c.cle == *cle && c.bouton == *bouton)
                .or_else(|| neuves.iter().position(|c| c.cle == *cle))
                .or_else(|| neuves.iter().position(|c| activite(&c.cle) == activite(cle)))
                .or_else(|| {
                    let (i, vieilles) = (ancien.filter(|_| self.focalise[l].get())?, &self.cibles.borrow()[l]);
                    let place = |c: &Cible| neuves.iter().position(|n| n.cle == c.cle);
                    vieilles[i..].iter().find_map(place).or_else(|| vieilles[..i].iter().rev().find_map(place))
                })
        });
        let but = but.unwrap_or(0);
        let vide = neuves.is_empty();
        self.designes.borrow_mut()[l] = neuves.get(but).map(|c| (c.cle.clone(), c.bouton));
        self.cibles.borrow_mut()[l] = neuves;
        if vide && self.focalise[l].replace(false) {
            self.fenetre.invoke_au_debut();
        }
        self.montrer_designes();
        if self.focalise[l].get() {
            self.appeler();
        }
    }

    // ---------------------------------------------------------------- affichage

    pub fn peindre(&self) {
        self.peindre_etat();
        self.peindre_cours();
        self.peindre_contenu();
        self.peindre_echeances();
    }

    fn peindre_etat(&self) {
        let (p, c) = (self.pont(), self.cache.borrow());
        p.set_en_ligne(self.en_ligne());
        p.set_utilisateur(ligne(&texte(&Value::Object(c.d.clone()), "user")).into());
        let quand = depot_date(&c);
        p.set_maj(if quand == 0 { String::new() } else { format!("mis à jour le {}", echeances::date_et_heure(quand)) }.into());
    }

    fn peindre_cours(&self) {
        let c = self.cache.borrow();
        let l = c.cours().iter().map(|c| CoursVu { nom: ligne(&texte(c, "fullname")).into(), abrege: ligne(&texte(c, "shortname")).into() });
        accorder(&self.listes.cours, l.collect());
        let rang = |n: Option<i64>| n.and_then(|n| c.cours().iter().position(|c| numero(c) == n));
        let p = self.pont();
        let ouvert = rang(self.ouvert.get());
        p.set_ouvert(ouvert.map_or(-1, |r| r as i32));
        // désigné au clavier : retenu par son numéro ; retiré de la Moodle, le cours ouvert prend sa place
        let vise = if p.get_cours_au_clavier() { rang(self.vise.get()).or(ouvert) } else { ouvert };
        p.set_vise(vise.map_or(-1, |r| r as i32));
        p.set_nom_cours(self.ouvert.get().map(|n| ligne(&c.nom_du_cours(n))).unwrap_or_default().into());
    }

    pub fn peindre_contenu(&self) {
        let p = self.pont();
        let fichiers = self.fichiers();
        let etats: HashMap<&str, (&Fichier, Etat)> = fichiers.iter().map(|f| (f.id.as_str(), (f, self.places.etat(f)))).collect();
        let c = self.cache.borrow();
        let sections = self.ouvert.get().map_or(&[][..], |n| c.du_cours("contents", n));

        let (mut lignes, mut cles, mut cibles): (Vec<Ligne>, Vec<String>, Vec<Cible>) = Default::default();
        let mut y = 0.0;
        let mut poser = |mut l: Ligne, cle: String, gestes: [Option<Geste>; 2]| {
            let h = [48.0, 58.0, 54.0][l.genre as usize];
            if l.haut && !lignes.is_empty() && lignes.last().is_some_and(|a| a.genre != 0) {
                y += 6.0; // entre deux activités
            }
            (l.y, l.h) = (y, h);
            y += h;
            for (n, (g, dit)) in gestes.into_iter().zip([&l.dit, &l.dit2]).enumerate() {
                if let Some(geste) = g {
                    cibles.push(Cible { rang: lignes.len(), bouton: n as i32, cle: cle.clone(), dit: dit.to_string(), geste });
                }
            }
            lignes.push(l);
            cles.push(cle);
        };
        for (n, section) in sections.iter().enumerate() {
            let modules: Vec<&Value> = liste(section, "modules").iter().filter(|m| texte(m, "modname") != "label").collect();
            if modules.is_empty() && !plein(section.get("summary")) {
                continue;
            }
            poser(Ligne { nom: ligne(&texte(section, "name")).to_uppercase().into(), ..Default::default() }, format!("section{} {n}", nom(section.get("id"))), [None, None]);
            for m in modules {
                let (id, titre) = (nom(m.get("id")), ligne(&texte(m, "name")));
                let contenus = liste(m, "contents");
                let recus: Vec<&Value> = contenus.iter().filter(|f| texte(f, "type") == "file").collect();
                let dehors = contenus.iter().find(|f| texte(f, "type") == "url").map(|f| texte(f, "fileurl")).filter(|u| !u.is_empty());
                let lien = Some(dehors.unwrap_or_else(|| texte(m, "url"))).filter(|u| !u.is_empty() && recus.is_empty());
                let activite = Ligne {
                    genre: 1,
                    detail: genre(&texte(m, "modname")).into(),
                    haut: true,
                    bas: recus.is_empty(),
                    bouton: if lien.is_some() { "Ouvrir" } else { "" }.into(),
                    dit: format!("Ouvrir : {titre}").into(),
                    nom: titre.into(),
                    ..Default::default()
                };
                poser(activite, format!("{id} lien"), [lien.map(Geste::Lien), None]);
                for (k, f) in recus.iter().enumerate() {
                    let ident = identite(&texte(f, "fileurl"));
                    let connu = etats.get(ident.as_str());
                    let etat = connu.map_or(Etat::Absent, |c| c.1);
                    let (local, nouvelle) = (etat != Etat::Absent, etat == Etat::Nouvelle);
                    let mut titre = ligne(&texte(f, "filename"));
                    if titre.is_empty() {
                        titre = "fichier".into();
                    }
                    let (debut, fin) = Some(horsligne::couper(&titre)).filter(|c| c.1.chars().count() <= 8).unwrap_or((&titre, ""));
                    let verbe = if local { "Ouvrir" } else { "Télécharger" };
                    let detail = taille(entier(f.get("filesize")).max(0) as u64) + if nouvelle { " · nouvelle version" } else if local { " · hors ligne ✓" } else { "" };
                    let l = Ligne {
                        genre: 2,
                        nom: debut.into(),
                        suite: fin.into(),
                        detail: detail.into(),
                        nouvelle: local,
                        bas: k + 1 == recus.len(),
                        bouton: if connu.is_some() { verbe } else { "" }.into(),
                        dit: format!("{verbe} : {titre}").into(),
                        fort: !local,
                        bouton2: if nouvelle { "Télécharger" } else { "" }.into(),
                        dit2: format!("Télécharger la nouvelle version : {titre}").into(),
                        ..Default::default()
                    };
                    let connu = connu.map(|c| c.0);
                    poser(l, format!("{id} {ident}"), [connu.cloned().map(Geste::Ouvrir), connu.cloned().filter(|_| nouvelle).map(Geste::MettreAJour)]);
                }
            }
        }

        // la première ligne montrée reste où elle était
        let (sujet, anciennes) = self.lignes.replace((self.ouvert.get(), cles));
        let haut = -p.get_defile();
        let ici = if sujet == self.ouvert.get() { slint::Model::iter(&*self.listes.lignes).position(|l| l.y + l.h > haut).filter(|_| haut > 0.0) } else { None };
        let place = ici.and_then(|i| {
            let ecart = haut - slint::Model::row_data(&*self.listes.lignes, i)?.y;
            let cle = &anciennes[i];
            let neuf = self.lignes.borrow().1.iter().position(|c| c == cle).unwrap_or(i);
            Some(lignes.get(neuf)?.y + ecart)
        });
        accorder(&self.listes.lignes, lignes);
        p.set_hauteur(y);
        if sujet != self.ouvert.get() {
            p.set_defile(0.0);
        } else if let Some(h) = place
            && (h - haut).abs() > 0.5
        {
            p.set_defile(-h);
        }

        let notes = self.ouvert.get().map_or(&[][..], |n| c.du_cours("grades", n)).iter().flat_map(|u| liste(u, "gradeitems"));
        let notes = notes.filter_map(|g| {
            let moyenne = texte(g, "itemtype") == "course";
            let nom = Some(ligne(&texte(g, "itemname"))).filter(|n| !n.is_empty()).or(moyenne.then(|| "Moyenne du cours".into()))?;
            let note = Some(echeances::lisible(g.get("gradeformatted"))).filter(|n| !n.is_empty()).unwrap_or("–".into());
            let max = bareme(g.get("grademax"));
            let note = if max.is_empty() { note } else { format!("{note} / {max}") };
            Some(Note { nom: nom.into(), note: note.into(), moyenne })
        });
        accorder(&self.listes.notes, notes.collect());

        let (total, la) = (fichiers.len(), etats.values().filter(|e| e.1 == Etat::Present).count());
        let lot = self.lot.borrow();
        let (texte, dit, actif) = match &*lot {
            Some(l) => {
                let ou = format!("{} / {}", l.faits + l.erreurs, l.total);
                (format!("Annuler · {ou}"), format!("Annuler le téléchargement du cours ({ou})"), true)
            }
            None if total == 0 => Default::default(),
            None if la >= total => ("Hors ligne ✓".into(), "Tous les fichiers du cours sont hors ligne".into(), false),
            None => ("Tout télécharger".into(), "Télécharger tous les fichiers du cours".into(), true),
        };
        p.set_tout(texte.into());
        p.set_tout_dit(dit.into());
        p.set_tout_actif(actif);
        p.set_annulable(lot.is_some());
        drop((c, lot));
        self.recaler(CONTENU, cibles);
    }

    /// Titres des devoirs déjà dans Planner ; illisible ou absent : aucun
    fn prevus(&self) -> HashSet<String> {
        Planner::ouvrir(self.lieux.planner.clone()).devoirs.into_iter().map(|d| d.titre).collect()
    }

    pub fn peindre_echeances(&self) {
        let site = self.site();
        let l = echeances::liste(self.cache.borrow().devoirs(), &self.ech.borrow().pour(&site), &site, &self.prevus(), echeances::instant());
        let (t, visee) = (self.fenetre.global::<Theme>(), self.visee.borrow().clone());
        let voile = |c: Color, a: f32| c.with_alpha(a);
        let mut cibles = vec![];
        let vues = l.iter().enumerate().map(|(rang, e)| {
            let (cle, titre) = (e.cle(), ligne(&e.nom));
            let planner = if !e.planifiable() { "" } else if e.prevu { "Dans Planner ✓" } else { "→ Planner" };
            let v = EcheanceVue {
                groupe: if e.premier { format!("{} · {}", e.groupe.to_uppercase(), e.nb_groupe) } else { String::new() }.into(),
                groupe_retard: e.groupe == RETARD,
                cours: ligne(&e.cours).into(),
                etat: e.etat_texte.clone().into(),
                teinte: match e.etat {
                    _ if e.en_retard() => t.get_ember(),
                    "rendu" => t.get_mint(),
                    "brouillon" => t.get_amber(),
                    "a_rendre" | "a_faire" => t.get_glacier(),
                    _ => t.get_faint(),
                },
                quand: e.quand.clone().into(),
                encre: if e.en_retard() { t.get_emberSoft() } else if e.bientot() { t.get_amber() } else { t.get_dim() },
                note: if e.note.is_empty() { String::new() } else { format!("Note : {}", ligne(&e.note)) }.into(),
                bord: if e.en_retard() {
                    voile(t.get_ember(), 0.6)
                } else if e.etat == "brouillon" {
                    voile(t.get_amber(), 0.5)
                } else if e.bientot() && e.groupe != RENDUS {
                    voile(t.get_amber(), 0.35)
                } else {
                    Color::default()
                },
                visee: cle == visee,
                lien: e.url.clone().into(),
                planner: planner.into(),
                dit_planner: format!("{} : {titre}", if e.prevu { "Déjà dans Planner" } else { "Ajouter à Planner" }).into(),
                prevu: e.prevu,
                nom: titre.clone().into(),
            };
            let gestes = [
                (!e.url.is_empty()).then(|| (format!("Ouvrir dans Moodle : {titre}"), Geste::Lien(e.url.clone()))),
                (e.planifiable() && !e.prevu).then(|| (format!("Ajouter à Planner : {titre}"), Geste::Planner(e.clone()))),
            ];
            for (n, g) in gestes.into_iter().enumerate() {
                if let Some((dit, geste)) = g {
                    cibles.push(Cible { rang, bouton: n as i32, cle: cle.replace(' ', "-"), dit, geste });
                }
            }
            v
        });
        accorder(&self.listes.echeances, vues.collect());
        self.pont().set_a_faire(echeances::a_faire(&l) as i32);
        *self.elements.borrow_mut() = l;
        self.recaler(ECHEANCES, cibles);
    }
}

fn depot_date(c: &Cache) -> i64 {
    crate::valeurs::date_sure(c.d.get("fetched"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn textes() {
        assert_eq!([0, 1023, 1024, 5024, 2_345_678, 5 << 30, 5 << 40].map(taille), ["0 o", "1023 o", "1,0 Ko", "4,9 Ko", "2,2 Mo", "5,0 Go", "5120,0 Go"]);
        let n = [j!(20), j!(12.5), j!("20.00000"), j!(null), j!("x"), j!(33.3333), j!([1])];
        assert_eq!(n.map(|v| bareme(Some(&v))), ["20", "12,5", "20", "", "", "33,333", ""]);
        assert_eq!(["resource", "choice", "", "ÉCOLE"].map(genre), ["Fichier", "Choice", "", "École"]);
        assert_eq!(ligne("a\n b\u{202e}c\t"), "a bc");
        for (adresse, permise) in [("https://m.fr/x", true), ("http://m.fr", true), ("file:///etc/passwd", false), ("javascript:alert(1)", false), ("steam://run/1", false), ("//m.fr", false), ("", false)] {
            assert_eq!(page_web(adresse).is_some(), permise, "{adresse}");
        }
    }
}
