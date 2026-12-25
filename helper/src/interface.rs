//! La fenêtre. Elle ne lit que des fichiers de /run/smoky (en mémoire) ; tout le reste (smokyd, programmes, gros fichiers) se fait
//! dans d'autres fils et revient ici par `relever`. Aucune animation ne suit une mesure : un relevé redessine ce qui a changé, une fois.

use crate::automatique::{self, Automatique};
use crate::modele::{self, Ecran, Essai, Version, envoyer, publie};
use crate::sauvegarde::{self, Sauvegarde};
use slint::{ComponentHandle, ModelRc, SharedString, Timer, TimerMode, VecModel};
use smoky_session::ecrit::{plein, texte};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, police_classique};
use smokyd::json::Val;
use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::process::Stdio;
use std::rc::{Rc, Weak};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

pub(crate) mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
use genere::{Apercu, Archive, Dossier, Mesure, Trouve};
pub use genere::{Fenetre, FenetreXg, Pont, Possible, Theme};

const PERIODE: Duration = Duration::from_secs(2);
/// Relevés restés sans dessin : la fenêtre est cachée (`socle::fenetre::suivre_dessins`)
const SANS_DESSIN: u32 = 3;
/// Un toucher est toujours suivi d'un signe : passé ce délai sans réponse, on le dit.
const PATIENCE: Duration = Duration::from_millis(800);
/// Points montrés tant qu'on ne demande pas la suite : la batterie et les modes restent en haut
const APERCU: usize = 3;

type Suite = Box<dyn FnOnce(&Rc<Interface>) + Send>;
type Ordre = Box<dyn FnOnce() -> Suite + Send>;

#[derive(Default)]
struct Donnees {
    etat: Objet,
    maj: Objet,
    sante: Objet,
    message: String,
    /// `None` : pas encore lu
    ecran: Option<Ecran>,
    police: Option<String>,
    animations: Option<String>,
    prereglage: String,
    nouveautes: Vec<Version>,
    essais: Vec<Essai>,
    auto: Automatique,
    sauvegarde: Sauvegarde,
    /// choix faits avant que la valeur actuelle soit connue : repris à son arrivée
    differes: Vec<(String, String)>,
    /// `--ouvrir` d'une carte pas encore là
    demande: String,
    /// confirmations en attente, et jusqu'à quand
    armes: BTreeMap<String, Instant>,
    /// cartes paresseuses à l'écran
    vues: BTreeMap<String, bool>,
}

/// Un objet JSON, vide au départ
struct Objet(Val);
impl Default for Objet {
    fn default() -> Self {
        Objet(Val::Objet(Default::default()))
    }
}

macro_rules! listes {
    ($($nom:ident / $poser:ident : $t:ty),* $(,)?) => {
        #[derive(Default)]
        struct Listes { $($nom: Rc<VecModel<$t>>),* }
        impl Listes {
            fn brancher(&self, p: &Pont) { $(p.$poser(ModelRc::from(self.$nom.clone()));)* }
        }
    };
}
listes! {
    mode / set_o_mode: Possible,
    gpu / set_o_gpu: Possible,
    ecran / set_o_ecran: Possible,
    clavier / set_o_clavier: Possible,
    charge / set_o_charge: Possible,
    jeux / set_o_jeux: Possible,
    ventilateurs / set_o_ventilateurs: Possible,
    police / set_o_police: Possible,
    animations / set_o_animations: Possible,
    mesures / set_mesures: Mesure,
    essais / set_essais: genere::Essai,
    rappels / set_s_rappels: SharedString,
    cles / set_s_cles: Possible,
    archives / set_s_archives: Archive,
    exclus / set_s_exclus: SharedString,
    dossiers / set_s_dossiers: Dossier,
    laisses / set_s_laisses: SharedString,
    jamais / set_s_jamais: SharedString,
    trouves / set_s_trouves: Trouve,
    a_lignes / set_a_lignes: SharedString,
    a_rappels / set_a_rappels: SharedString,
}

pub struct Interface {
    pub fenetre: Fenetre,
    version: String,
    d: RefCell<Donnees>,
    listes: Listes,
    tx: Sender<Suite>,
    rx: Receiver<Suite>,
    /// commandes : une à la fois, dans l'ordre des touchers
    ordres: RefCell<Option<Sender<Ordre>>>,
    ouvrier: RefCell<Option<JoinHandle<()>>>,
    en_route: Cell<u32>,
    diagnostic: Cell<bool>,
    dossier: Cell<bool>,
    minuterie: Timer,
    tard: Timer,
    lent: Timer,
    message: Timer,
    cartes: Timer,
    sans_dessin: Cell<u32>,
    claude: Rc<Assistant>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

fn ici(f: impl FnOnce(&Rc<Interface>) + Send + 'static) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(i) = ICI.with_borrow(Weak::upgrade) {
            f(&i);
        }
    });
}

/// Une seconde demande d'ouverture : la fenêtre se signale et montre la carte voulue.
pub fn montrer(cle: String) {
    ici(move |i| {
        smoky_socle::fenetre::demander_attention(i.fenetre.window());
        i.ouvrir(&cle);
    });
}

/// Les trois réglages lus par des programmes : lancés ensemble avant même la fenêtre, elle ne les attend pas.
pub struct Lectures(Receiver<Suite>, Sender<Suite>);

impl Lectures {
    pub fn lancer() -> Self {
        let (tx, rx) = channel::<Suite>();
        fn lire<T: Send + 'static>(tx: &Sender<Suite>, f: fn() -> T, poser: fn(&mut Donnees, T)) {
            let tx = tx.clone();
            std::thread::spawn(move || {
                let lu = f();
                let _ = tx.send(Box::new(move |i| {
                    poser(&mut i.d.borrow_mut(), lu);
                    i.reglage_lu();
                }));
                ici(|i| i.relever());
            });
        }
        lire(&tx, modele::lire_police, |d, v| d.police = Some(v));
        lire(&tx, modele::lire_animations, |d, v| d.animations = Some(v));
        lire(&tx, modele::lire_ecran, |d, v| d.ecran = Some(v));
        Lectures(rx, tx)
    }
}

impl Interface {
    pub fn nouvelle(Lectures(rx, tx): Lectures) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Helper", &fenetre);
        let (ordres, file) = channel::<Ordre>();
        let retour = tx.clone();
        let ouvrier = std::thread::spawn(move || {
            for ordre in file {
                let _ = retour.send(ordre());
                ici(|i| i.relever());
            }
        });
        let version = modele::version_os();
        let donnees = Donnees {
            prereglage: modele::lire_prereglage(),
            nouveautes: modele::nouveautes(&version),
            essais: modele::essais(),
            ..Default::default()
        };
        let i = Rc::new(Interface {
            fenetre,
            version,
            d: RefCell::new(donnees),
            listes: Listes::default(),
            tx,
            rx,
            ordres: RefCell::new(Some(ordres)),
            ouvrier: RefCell::new(Some(ouvrier)),
            en_route: Cell::new(0),
            diagnostic: Cell::new(false),
            dossier: Cell::new(false),
            minuterie: Timer::default(),
            tard: Timer::default(),
            lent: Timer::default(),
            message: Timer::default(),
            cartes: Timer::default(),
            sans_dessin: Cell::new(0),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        i.brancher();
        ICI.set(Rc::downgrade(&i));
        i.pont().set_version(i.version.as_str().into());
        i.relire();
        i.peindre();
        i.relever();
        Ok(i)
    }

    pub fn pont(&self) -> Pont<'_> {
        self.fenetre.global::<Pont>()
    }

    fn brancher(self: &Rc<Self>) {
        let p = self.pont();
        self.listes.brancher(&p);
        macro_rules! sur {
            ($signal:ident, |$i:ident $(, $a:ident)*| $corps:expr) => {{
                let faible = Rc::downgrade(self);
                p.$signal(move |$($a),*| {
                    if let Some($i) = faible.upgrade() {
                        $corps
                    }
                });
            }};
        }
        sur!(on_choisir, |i, carte, cle| i.choisir(&carte, &cle));
        sur!(on_aller, |i, page| i.aller(&page));
        sur!(on_agir, |i, quoi| i.agir(&quoi));
        sur!(on_marquer, |i, id, etat| i.marquer(&id, &etat));
        sur!(on_regler_auto, |i, cle, oui| i.regler_auto(&cle, oui));
        sur!(on_sauver, |i, quoi, a, b| i.sauver(&quoi, &a, &b));
        sur!(on_vue, |i, cle, oui| i.vue(&cle, oui));
        sur!(on_arme, |i, nom, oui| {
            let mut d = i.d.borrow_mut();
            match oui {
                true => d.armes.insert(nom.into(), Instant::now() + Duration::from_secs(4)),
                false => d.armes.remove(nom.as_str()),
            };
        });
    }

    // ---------------------------------------------------------------- autres fils

    /// Un travail à part, puis sa suite dans le fil de la fenêtre.
    fn a_part<T: Send + 'static>(&self, travail: impl FnOnce() -> T + Send + 'static, suite: impl FnOnce(&Rc<Self>, T) + Send + 'static) {
        let tx = self.tx.clone();
        std::thread::spawn(move || {
            let r = travail();
            let _ = tx.send(Box::new(move |i| suite(i, r)));
            ici(|i| i.relever());
        });
    }

    /// Une commande : après celles d'avant, jamais perdue même si la fenêtre se ferme (`finir`).
    fn ordonner<T: Send + 'static>(
        self: &Rc<Self>,
        travail: impl FnOnce() -> T + Send + 'static,
        suite: impl FnOnce(&Rc<Self>, T) + Send + 'static,
    ) {
        let ordre: Ordre = Box::new(move || {
            let r = travail();
            Box::new(move |i| {
                i.en_route.set(i.en_route.get() - 1);
                suite(i, r);
            })
        });
        if self.ordres.borrow().as_ref().is_some_and(|o| o.send(ordre).is_ok()) {
            self.en_route.set(self.en_route.get() + 1);
            let faible = Rc::downgrade(self);
            self.lent.start(TimerMode::SingleShot, PATIENCE, move || {
                if let Some(i) = faible.upgrade().filter(|i| i.en_route.get() > 0) {
                    i.dire("en attente de la réponse…", false);
                }
            });
        }
    }

    /// Ce que les autres fils ont fini.
    pub fn relever(self: &Rc<Self>) {
        while let Ok(suite) = self.rx.try_recv() {
            suite(self);
        }
    }

    pub fn occupee(&self) -> bool {
        self.en_route.get() > 0
    }

    /// smoky-sauvegarde tourne encore
    pub fn sauvegarde(&self) -> bool {
        let s = &self.d.borrow().sauvegarde;
        s.lecture || !s.occupe.is_empty()
    }

    /// Fenêtre fermée : les commandes déjà touchées partent quand même. Chacune a sa durée maximale.
    pub fn finir(&self) {
        self.ordres.take();
        if let Some(o) = self.ouvrier.take() {
            let _ = o.join();
        }
    }

    /// En bas de la page, et un instant par-dessus (la page a pu défiler).
    fn dire(&self, t: &str, erreur: bool) {
        self.d.borrow_mut().message = t.into();
        self.pied();
        self.annoncer(t, if erreur { 9 } else { 5 });
    }

    fn annoncer(&self, t: &str, secondes: u64) {
        self.pont().set_toast(t.into());
        let f = self.fenetre.as_weak();
        self.message.start(TimerMode::SingleShot, Duration::from_secs(secondes), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_toast("".into());
            }
        });
    }

    fn dire_resultat(&self, r: &Result<String, String>) {
        match r {
            Ok(t) => self.dire(t, false),
            Err(t) => self.dire(t, true),
        }
    }

    // ---------------------------------------------------------------- rythme

    pub fn demarrer(self: &Rc<Self>) {
        let faible = Rc::downgrade(self);
        self.minuterie.start(TimerMode::Repeated, PERIODE, move || {
            if let Some(i) = faible.upgrade() {
                i.battement();
            }
        });
    }

    pub fn active(&self) -> bool {
        self.minuterie.running()
    }

    pub fn battement(&self) {
        if self.sans_dessin.get() >= SANS_DESSIN {
            return self.minuterie.stop();
        }
        self.sans_dessin.set(self.sans_dessin.get() + 1);
        self.relire();
        // même si rien n'a changé : c'est la réponse à cette demande qui dit que la fenêtre est vue
        self.fenetre.window().request_redraw();
    }

    /// La fenêtre vient d'être dessinée. Après une pause, rien de périmé ne reste à l'écran.
    pub fn dessinee(self: &Rc<Self>) {
        if self.sans_dessin.replace(0) >= SANS_DESSIN && !self.active() {
            self.demarrer();
            self.relire();
        }
    }

    /// Retour dans la fenêtre : clé branchée, réglage changé ailleurs…
    pub fn revenue(self: &Rc<Self>) {
        self.lire_cartes();
    }

    /// Les trois fichiers publiés ; ne repeint que si l'un d'eux a changé.
    pub fn relire(&self) {
        let lus = ["state.json", "update.json", "sante.json"].map(publie);
        let change = {
            let mut d = self.d.borrow_mut();
            let [etat, maj, sante] = lus;
            let change = [etat != d.etat.0, maj != d.maj.0 || sante != d.sante.0];
            (d.etat.0, d.maj.0, d.sante.0) = (etat, maj, sante);
            let Donnees { auto, etat, .. } = &mut *d;
            auto.suivre(&etat.0);
            change
        };
        if change[0] {
            self.peindre_etat();
        }
        if change[1] {
            self.peindre_systeme();
        }
        self.peindre_auto();
    }

    // ---------------------------------------------------------------- commandes

    fn envoyer(self: &Rc<Self>, ordre: String) {
        self.ordonner(
            move || envoyer(&ordre),
            |i, r| {
                i.dire_resultat(&r);
                i.relire();
                let faible = Rc::downgrade(i);
                i.tard.start(TimerMode::SingleShot, Duration::from_millis(700), move || {
                    if let Some(i) = faible.upgrade() {
                        i.relire();
                    }
                });
            },
        );
    }

    fn choisir(self: &Rc<Self>, carte: &str, cle: &str) {
        let differer = || self.d.borrow_mut().differes.push((carte.into(), cle.into()));
        let neuf = cle.to_string();
        match carte {
            "mode" => self.envoyer(format!("profil {cle}")),
            "gpu" => self.envoyer(format!("gpu {cle}")),
            "clavier" => self.envoyer(format!("clavier {cle}")),
            "charge" => self.envoyer(format!("charge {cle}")),
            "ventilateurs" => self.envoyer(format!("ventilos {cle}")),
            "ecran" => {
                let (choix, voulu) = {
                    let d = self.d.borrow();
                    let silent = texte(d.etat.0.get("mode")) == "SILENT" && !plein(d.etat.0.get("on_ac"));
                    let choix = cle.parse().ok();
                    (choix, choix.unwrap_or(if silent { 60 } else { 120 }))
                };
                self.ordonner(
                    move || (modele::regler_ecran(choix, voulu), modele::lire_ecran()),
                    |i, (r, ecran)| {
                        i.dire_resultat(&r);
                        i.d.borrow_mut().ecran = Some(ecran);
                        i.peindre_reglages();
                    },
                );
            }
            "jeux" => self.ordonner(
                move || modele::regler_prereglage(&neuf),
                |i, r| {
                    i.dire_resultat(&r);
                    i.d.borrow_mut().prereglage = modele::lire_prereglage();
                    i.peindre_reglages();
                },
            ),
            "police" => {
                let actuelle = self.d.borrow().police.clone();
                match actuelle {
                    None => differer(),
                    Some(a) if a == cle => {}
                    _ => self.ordonner(
                        move || (modele::regler_police(&neuf), neuf),
                        |i, (r, neuf)| {
                            i.dire_resultat(&r);
                            if r.is_ok() {
                                i.d.borrow_mut().police = Some(neuf);
                                i.peindre_reglages();
                            }
                        },
                    ),
                }
            }
            "animations" => {
                let actuelles = self.d.borrow().animations.clone();
                match actuelles {
                    None => differer(),
                    Some(a) if a == cle => {}
                    _ => self.ordonner(
                        move || (modele::regler_animations(&neuf), neuf),
                        |i, (r, neuf)| {
                            i.dire_resultat(&r);
                            if r.is_ok() {
                                i.fenetre.global::<Theme>().set_calme(neuf == "reduites");
                                i.d.borrow_mut().animations = Some(neuf);
                                i.peindre_reglages();
                            }
                        },
                    ),
                }
            }
            _ => {}
        }
    }

    fn agir(self: &Rc<Self>, quoi: &str) {
        match quoi {
            "claude" => self.claude.ouvrir(),
            "debrancher" => self.envoyer("gpu standard".into()),
            "maj" => self.envoyer("maj".into()),
            "garder" | "reessayer" => self.envoyer(format!("sante {quoi}")),
            "redemarrer" => self.a_part(modele::redemarrer("SMOKY_HELPER_REBOOT"), |i, r| {
                if let Err(e) = r {
                    i.dire(&e, true);
                }
            }),
            "diagnostic" => self.diagnostiquer(),
            "lues" => {
                if let Err(e) = modele::nouveautes_lues(&self.version) {
                    self.dire(&format!("nouveautés : lecture non enregistrée ({e})"), true);
                }
                self.d.borrow_mut().nouveautes.clear();
                self.peindre_nouveautes();
            }
            "tout-voir" => {
                let p = self.pont();
                p.set_tout_voir(!p.get_tout_voir());
                self.peindre_nouveautes();
            }
            _ => {}
        }
    }

    fn diagnostiquer(self: &Rc<Self>) {
        if self.diagnostic.replace(true) {
            return;
        }
        self.dire("rapport de diagnostic en cours (une minute au plus)…", false);
        self.a_part(modele::rapport, |i, chemin| {
            i.diagnostic.set(false);
            let Some(c) = chemin else { return i.dire("le rapport de diagnostic n'a pas pu être créé", true) };
            i.dire(&format!("rapport enregistré : {} · envoie-le tel quel", c.replace(&modele::maison(), "~")), false);
            smoky_session::commande::a_part(move || smoky_session::commande::ouvrir(&["xdg-open", &c]));
        });
    }

    fn marquer(self: &Rc<Self>, id: &str, etat: &str) {
        let actuel = self.d.borrow().essais.iter().find(|e| e.id == id).map(|e| e.etat.clone()).unwrap_or_default();
        let neuf = if etat == actuel { "" } else { etat };
        if let Err(e) = modele::marquer(id, neuf, &self.version) {
            return self.dire(&format!("réponse non enregistrée : {e}"), true);
        }
        // l'ordre ne bouge pas pendant qu'on coche : trié au prochain lancement
        self.d.borrow_mut().essais.iter_mut().filter(|e| e.id == id).for_each(|e| e.etat = neuf.into());
        self.peindre_essais();
        if neuf == "probleme" {
            self.dire("noté : décris le problème dans ton prochain rapport", false);
        }
    }

    fn regler_auto(&self, cle: &str, oui: bool) {
        {
            let Donnees { auto, etat, .. } = &mut *self.d.borrow_mut();
            auto.regler(cle, oui);
            auto.suivre(&etat.0);
        }
        self.peindre_auto();
    }

    /// Un réglage vient d'arriver : ce qui l'attendait part maintenant.
    fn reglage_lu(self: &Rc<Self>) {
        self.peindre_reglages();
        let differes = std::mem::take(&mut self.d.borrow_mut().differes);
        for (carte, cle) in differes {
            self.choisir(&carte, &cle);
        }
        let demande = std::mem::take(&mut self.d.borrow_mut().demande);
        if !demande.is_empty() {
            self.ouvrir(&demande);
        }
    }

    // ---------------------------------------------------------------- cartes montrées

    /// Une carte paresseuse arrive à l'écran, ou en sort. Traversée par un défilement rapide : rien n'est lu.
    fn vue(self: &Rc<Self>, cle: &str, oui: bool) {
        self.d.borrow_mut().vues.insert(cle.into(), oui);
        if oui {
            let faible = Rc::downgrade(self);
            self.cartes.start(TimerMode::SingleShot, Duration::from_millis(150), move || {
                if let Some(i) = faible.upgrade() {
                    i.lire_cartes();
                }
            });
        }
    }

    fn lire_cartes(self: &Rc<Self>) {
        let vue = |cle| self.d.borrow().vues.get(cle) == Some(&true);
        if vue("sauvegarde") {
            self.sauvegarder("etat", vec!["etat".into()]);
        }
        if vue("automatique") {
            let lire = {
                let Donnees { auto, etat, .. } = &mut *self.d.borrow_mut();
                auto.reglages = smoky_session::auto::reglages();
                auto.suivre(&etat.0);
                !std::mem::replace(&mut auto.lecture, true)
            };
            self.peindre_auto();
            if lire {
                self.a_part(automatique::cours, |i, periodes| {
                    {
                        let Donnees { auto, etat, .. } = &mut *i.d.borrow_mut();
                        (auto.lecture, auto.periodes) = (false, periodes);
                        auto.suivre(&etat.0);
                    }
                    i.peindre_auto();
                });
            }
        }
    }

    /// Accueil (« ») ou page. Les cartes quittées ne lisent plus rien et leurs confirmations tombent.
    pub fn aller(self: &Rc<Self>, page: &str) {
        let p = self.pont();
        if p.get_page() == page {
            return;
        }
        let mut d = self.d.borrow_mut();
        d.vues.clear();
        d.armes.clear();
        drop(d);
        p.set_page(page.into());
    }

    /// `--ouvrir <carte>` : la page va jusqu'à elle et l'entoure quelques secondes ; aucun réglage n'est appliqué. Une confirmation en
    /// attente reste à l'écran telle quelle.
    pub fn ouvrir(self: &Rc<Self>, cle: &str) {
        let (arme, ecran_lu, connue) = {
            let d = self.d.borrow();
            let en_ligne = Self::en_ligne(&d);
            let connue = match cle {
                "nouveautes" => !d.nouveautes.is_empty(),
                "mode" | "gpu" | "charge" | "ventilateurs" => en_ligne,
                "clavier" => en_ligne && !clavier(&d.etat.0).is_empty(),
                "ecran" => d.ecran.as_ref().is_some_and(|e| e.taux.len() > 1),
                "essais" => !d.essais.is_empty(),
                "automatique" | "jeux" | "police" | "animations" | "systeme" | "sauvegarde" => true,
                _ => false,
            };
            (d.armes.values().any(|t| *t > Instant::now()), d.ecran.is_some(), connue)
        };
        if cle.is_empty() || arme {
            return;
        }
        if cle == "ecran" && !ecran_lu {
            self.d.borrow_mut().demande = cle.into();
            return;
        }
        if !connue {
            return self.annoncer("Cette carte n'est pas affichée en ce moment", 5);
        }
        let p = self.pont();
        if p.get_page() != "tout" {
            self.aller(match cle {
                "automatique" | "jeux" => "jeux",
                "ecran" | "clavier" | "police" | "animations" => "style",
                "essais" | "systeme" => "systeme",
                "sauvegarde" => "sauvegarde",
                _ => "",
            });
        }
        p.set_visee(cle.into());
        // cartes tout juste créées ou agrandies : la page prend sa hauteur un peu après
        for ms in [0, 60, 250, 700] {
            let f = self.fenetre.as_weak();
            Timer::single_shot(Duration::from_millis(ms), move || {
                if let Some(f) = f.upgrade() {
                    let p = f.global::<Pont>();
                    p.set_visee_tour(p.get_visee_tour() + 1);
                }
            });
        }
        let (f, cle) = (self.fenetre.as_weak(), SharedString::from(cle));
        Timer::single_shot(Duration::from_millis(2500), move || {
            if let Some(f) = f.upgrade().filter(|f| f.global::<Pont>().get_visee() == cle) {
                f.global::<Pont>().set_visee("".into());
            }
        });
    }

    // ---------------------------------------------------------------- sauvegarde

    fn sauver(self: &Rc<Self>, quoi: &str, a: &str, b: &str) {
        let p = self.pont();
        let l = |m: &[&str]| m.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        match quoi {
            "faire" => self.sauvegarder("faire", l(&["faire"])),
            "annuler" => self.sauvegarder("annuler", l(&["annuler"])),
            "dossier" => self.sauvegarder("dossier", l(&["dossier", if a.is_empty() { "defaut" } else { a }])),
            "ailleurs" => self.choisir_dossier(),
            "auto" => self.sauvegarder("auto", l(&["auto", a])),
            "voir" => self.sauvegarder("apercu", l(&["restaurer", a])),
            "restaurer" => self.sauvegarder("restaurer", l(&["restaurer", a, "--oui"])),
            "choix" => {
                p.set_choix_ouvert(!p.get_choix_ouvert());
                if !p.get_choix_ouvert() {
                    self.d.borrow_mut().sauvegarde.apercu = None;
                    self.peindre_sauvegarde();
                }
            }
            "toutes" => {
                p.set_toutes(!p.get_toutes());
                self.peindre_sauvegarde();
            }
            "docs" => {
                p.set_docs_ouverts(!p.get_docs_ouverts());
                if p.get_docs_ouverts() {
                    self.sauvegarder("mesure", l(&["documents"]));
                }
            }
            "basculer" => {
                let mut choix = self.d.borrow().sauvegarde.etat.documents.choix.clone();
                match choix.iter().position(|c| c == a) {
                    Some(n) => drop(choix.remove(n)),
                    None => choix.push(a.into()),
                }
                if choix.is_empty() {
                    choix.push("aucun".into());
                }
                self.sauvegarder("dossiers", [l(&["documents", "choisir"]), choix].concat());
            }
            "chercher" => {
                let mots = sauvegarde::mots(a);
                if !mots.is_empty() {
                    self.sauvegarder("chercher", [l(&["documents", "chercher"]), mots].concat());
                }
            }
            "remettre" => self.sauvegarder("remettre", l(&["documents", "remettre", a, &format!("--copie={b}")])),
            "tout" => self.sauvegarder("tout", l(&["documents", "remettre", "--tout"])),
            _ => {}
        }
    }

    fn sauvegarder(self: &Rc<Self>, quoi: &'static str, args: Vec<String>) {
        if !self.d.borrow_mut().sauvegarde.prendre(quoi) {
            return;
        }
        self.peindre_sauvegarde();
        let enfant = sauvegarde::lancer(&args);
        self.a_part(move || sauvegarde::reponse(enfant), move |i, r| i.sauvegarde_recue(quoi, &r));
    }

    fn sauvegarde_recue(self: &Rc<Self>, quoi: &'static str, r: &Val) {
        let (dit, relire) = self.d.borrow_mut().sauvegarde.recevoir(quoi, r);
        if dit.is_some() && ["restaurer", "annuler"].contains(&quoi) {
            // réponses « À essayer » et choix de l'écran : ils ont pu revenir de la sauvegarde
            self.pont().set_choix_ouvert(false);
            self.d.borrow_mut().essais = modele::essais();
            self.peindre_essais();
            self.a_part(modele::lire_ecran, |i, e| {
                i.d.borrow_mut().ecran = Some(e);
                i.peindre_reglages();
            });
        }
        self.peindre_sauvegarde();
        if let Some(t) = dit {
            self.annoncer(&t, 5);
        }
        if relire {
            self.sauvegarder("etat", vec!["etat".into()]);
        }
    }

    fn choisir_dossier(self: &Rc<Self>) {
        if self.dossier.replace(true) {
            return;
        }
        let travail = || {
            let depart = modele::maison();
            smoky_session::commande::commande(&["kdialog", "--title", "Dossier des sauvegardes", "--getexistingdirectory", &depart])
                .stderr(Stdio::null())
                .output()
                .map(|s| s.status.success().then(|| String::from_utf8_lossy(&s.stdout).trim_end_matches('\n').to_string()))
        };
        self.a_part(travail, |i, r| {
            i.dossier.set(false);
            match r {
                Ok(Some(d)) if !d.is_empty() => i.sauver("dossier", &d, ""),
                Ok(_) => {}
                Err(e) => i.dire(&format!("impossible d'ouvrir le choix de dossier (kdialog) : {e}"), true),
            }
        });
    }

    // ---------------------------------------------------------------- affichage

    fn en_ligne(d: &Donnees) -> bool {
        matches!(&d.etat.0, Val::Objet(o) if o.contains_key("mode"))
    }

    pub fn peindre(&self) {
        self.peindre_etat();
        self.peindre_systeme();
        self.peindre_reglages();
        self.peindre_nouveautes();
        self.peindre_essais();
        self.peindre_auto();
        self.peindre_sauvegarde();
    }

    fn pied(&self) {
        let d = self.d.borrow();
        let pilote = || {
            let a = texte(d.etat.0.get("helper").and_then(|h| h.get("attributes")));
            if !Self::en_ligne(&d) { String::new() } else { format!("Pilote ASUS : {}", if a.is_empty() { "?" } else { &a }) }
        };
        self.pont().set_pied_message(!d.message.is_empty());
        self.pont().set_pied(if d.message.is_empty() { pilote() } else { d.message.clone() }.into());
    }

    fn peindre_etat(&self) {
        {
            let d = self.d.borrow();
            let (p, st) = (self.pont(), &d.etat.0);
            let vide = Val::Nul;
            let hp = st.get("helper").unwrap_or(&vide);
            let bat = st.get("battery").unwrap_or(&vide);
            let vrai = |v: &Val, c: &str| v.get(c).is_some_and(Val::vrai);
            let secteur = plein(st.get("on_ac"));
            let mode = texte(st.get("mode"));
            p.set_en_ligne(Self::en_ligne(&d));
            p.set_mode(if mode.is_empty() { "—" } else { &mode }.into());
            p.set_genre(match mode.as_str() {
                "BEAST" => 2,
                "SILENT" => 1,
                _ => 0,
            });
            p.set_charge_lue(ou_tiret(Some(entier(bat.get("percent"))).filter(|t| !t.is_empty())).into());
            p.set_charge_part((bat.get("percent").and_then(Val::nombre).unwrap_or(0.0) / 100.0).clamp(0.0, 1.0) as f32);
            p.set_alimentation(if secteur { "Sur secteur" } else { "Sur batterie" }.into());
            let limite = Some(entier(hp.get("charge_limit"))).filter(|_| plein(hp.get("charge_limit")));
            p.set_alimentation_detail(if secteur { limite.map(|l| format!("limite {l} %")).unwrap_or_default() } else { format!("≈ {} restantes", heures(bat.get("minutes_left"))) }.into());
            let watts = if secteur { st.get("cpu_watts").and_then(Val::nombre) } else { bat.get("watts").and_then(Val::nombre).filter(|w| *w > 0.0) };
            let mesure = |nom: &str, v: Option<String>| Mesure { nom: nom.into(), valeur: ou_tiret(v).into() };
            let mhz = st.get("cpu_mhz").and_then(Val::nombre).filter(|m| *m != 0.0);
            accorder(
                &self.listes.mesures,
                vec![
                    mesure(if secteur { "Puissance CPU" } else { "Consommation" }, watts.map(|w| un(w) + " W")),
                    mesure("Processeur", st.get("cpu_temp_c").map(|t| entier(Some(t)) + " °C")),
                    mesure("Fréquence", mhz.map(|m| un(m / 1000.0) + " GHz")),
                ],
            );

            let choisi = |c: &str, defaut: &str| Some(texte(hp.get(c))).filter(|t| !t.is_empty()).unwrap_or(defaut.into());
            let profil = choisi("profile", "auto");
            let modes = [("auto", "Auto", "selon la prise"), ("silent", "Silent", "autonomie"), ("secteur", "Équilibré", "polyvalent"), ("beast", "Beast", "performances")];
            accorder(&self.listes.mode, possibles(&modes, &profil));
            p.set_note_mode(
                if texte(st.get("hint")) == "beast_released" {
                    "Chargeur débranché : BEAST arrêté pour l'autonomie. Choisis Beast pour le reprendre."
                } else if profil == "beast" && st.get("on_ac") == Some(&Val::Bool(false)) && !vrai(st, "egpu_enabled") {
                    "BEAST sur batterie : il tient jusqu'au prochain débranchement du chargeur."
                } else {
                    ""
                }
                .into(),
            );

            let (cible, actif) = (texte(hp.get("gpu_target")), vrai(st, "egpu_enabled"));
            let gere = |c: &str| hp.get("gpu_supported").map(Val::liste).unwrap_or_default().iter().any(|v| v.texte() == Some(c));
            let cartes = [
                ("eco", "Éco", "3050 Ti coupée"),
                ("standard", "Standard", "à la demande"),
                ("ultimate", "Ultimate", "MUX"),
                ("xg", "XG Mobile", if plein(st.get("egpu_connected")) { "RTX 3080" } else { "non branché" }),
            ];
            let mut cartes = possibles(&cartes, &if cible.is_empty() { texte(hp.get("gpu_current")) } else { cible.clone() });
            cartes.iter_mut().for_each(|c| c.actif = gere(&c.cle) && !(c.cle == "xg" && st.get("egpu_connected") == Some(&Val::Bool(false))));
            accorder(&self.listes.gpu, cartes);
            let attente = vrai(hp, "gpu_pending_reboot");
            p.set_gpu_attente(attente);
            p.set_gpu_detecte(texte(st.get("hint")) == "xg_detected");
            p.set_gpu_actif(actif && cible != "standard" && cible != "eco");
            p.set_gpu_apres(actif && cible == "standard" && attente);

            accorder(&self.listes.clavier, clavier(st));
            let charge = if plein(hp.get("charge_limit")) { entier(hp.get("charge_limit")) } else { "100".into() };
            accorder(&self.listes.charge, possibles(&[("60", "60 %", "toujours branché"), ("80", "80 %", "recommandé"), ("100", "100 %", "avant un départ")], &charge));
            let ventilos = [("auto", "Auto", "suit le mode"), ("silencieux", "Silencieux", "cours, lecture"), ("perf", "Perf", "jeux, rendu"), ("usine", "Usine", "courbe ASUS")];
            let mut ventilos = possibles(&ventilos, &choisi("fans", "auto"));
            let courbes = vrai(hp, "fan_curves");
            ventilos.iter_mut().for_each(|v| v.actif = courbes || v.cle == "usine");
            accorder(&self.listes.ventilateurs, ventilos);
        }
        self.pied();
    }

    /// Ce que règlent les programmes de la session : écran, jeux, police, animations.
    fn peindre_reglages(&self) {
        let d = self.d.borrow();
        let e = d.ecran.clone().unwrap_or_default();
        let mut taux = vec![];
        if e.taux.len() > 1 {
            let courant = if e.auto { "auto".into() } else { e.actuel.to_string() };
            taux = possibles(&[("auto", "Auto", "60 batterie · 120 secteur")], &courant);
            for r in &e.taux {
                taux.extend(possibles(&[(&r.to_string(), &format!("{r} Hz"), if *r <= 60 { "économie" } else { "fluide" })], &courant));
            }
        }
        accorder(&self.listes.ecran, taux);
        let jeux = [("jeu", "Le jeu décide", "rien n'est changé"), ("qualite", "Qualité", "60 images/s, belle image"), ("equilibre", "Équilibré", "120 images/s"), ("perf", "Perf max", "latence minimale")];
        accorder(&self.listes.jeux, possibles(&jeux, &d.prereglage));
        let lu = |v: &Option<String>| v.clone().unwrap_or_default();
        accorder(&self.listes.police, possibles(&[("maquette", "Maquette", "Inter + Unbounded"), ("classique", "Classique", "Nunito, plus sobre")], &lu(&d.police)));
        let animations = [("normales", "Normales", "fondus et glissements"), ("reduites", "Réduites", "tout s'affiche d'un coup")];
        accorder(&self.listes.animations, possibles(&animations, &lu(&d.animations)));
    }

    fn peindre_nouveautes(&self) {
        let (d, p) = (self.d.borrow(), self.pont());
        let mut reste = if p.get_tout_voir() { usize::MAX } else { APERCU };
        let mut montrees = vec![];
        for v in &d.nouveautes {
            if reste == 0 {
                break;
            }
            let points: Vec<SharedString> = v.points.iter().take(reste).map(|x| x.as_str().into()).collect();
            reste -= points.len();
            montrees.push(genere::Version { version: v.version.as_str().into(), points: ModelRc::new(VecModel::from(points)) });
        }
        p.set_versions(ModelRc::new(VecModel::from(montrees)));
        p.set_points(d.nouveautes.iter().map(|v| v.points.len()).sum::<usize>() as i32);
    }

    fn peindre_essais(&self) {
        let d = self.d.borrow();
        let faits = d.essais.iter().filter(|e| !e.etat.is_empty()).count();
        self.pont().set_essais_titre(format!("À essayer · {faits} / {}", d.essais.len()).into());
        let un = |e: &Essai| genere::Essai { id: e.id.as_str().into(), titre: e.titre.as_str().into(), comment: e.comment.as_str().into(), etat: e.etat.as_str().into() };
        accorder(&self.listes.essais, d.essais.iter().map(un).collect());
    }

    fn peindre_systeme(&self) {
        let (d, p) = (self.d.borrow(), self.pont());
        let up = |c: &str| texte(d.maj.0.get(c));
        let etat = up("state");
        let (phrase, genre) = match etat.as_str() {
            "checking" if !up("size").is_empty() => (format!("Téléchargement en cours : {} au plus. Tu peux continuer à travailler.", up("size")), 0),
            "checking" => ("Recherche et téléchargement en cours…".into(), 0),
            "ready" => {
                let suite = if plein(d.maj.0.get("watched")) { " Si elle ne démarre pas, retour automatique à cette version." } else { "" };
                (format!("Mise à jour téléchargée : elle s'installe au prochain redémarrage.{suite}"), 1)
            }
            "up-to-date" => (format!("À jour · vérifié le {}", up("checked").chars().take(16).collect::<String>().replacen('T', " à ", 1)), 0),
            "error" => (format!("Échec de la vérification : {}", up("message")), 2),
            "ignored" | "waiting" => (up("message"), 0),
            _ => ("Vérification automatique toutes les 6 h quand le PC est branché.".into(), 0),
        };
        p.set_maj(phrase.into());
        p.set_maj_genre(genre);
        p.set_maj_active(etat != "checking");
        p.set_maj_prete(etat == "ready");
        let (sante, message) = (texte(d.sante.0.get("state")), texte(d.sante.0.get("message")));
        let douteux = (sante == "douteux" || sante == "erreur") && !message.is_empty();
        p.set_controle(if douteux { format!("Contrôle du démarrage : {message}") } else { String::new() }.into());
        p.set_retour(sante == "retour");
    }

    fn peindre_auto(&self) {
        let a = &self.d.borrow().auto;
        self.pont().set_automatique(genere::Automatique {
            titre: a.situation.0.as_str().into(),
            detail: a.situation.1.as_str().into(),
            erreur: a.erreur.into(),
            jeu: a.reglages.jeu,
            cours: a.reglages.cours,
            son: a.reglages.son,
            ecran: a.reglages.ecran,
        });
    }

    fn peindre_sauvegarde(&self) {
        let (d, p) = (self.d.borrow(), self.pont());
        let s = &d.sauvegarde;
        let (e, docs) = (&s.etat, &s.etat.documents);
        let note = if !e.cle.is_empty() {
            "Laisse la clé branchée jusqu'à la fin de la copie."
        } else if e.defaut == Some(false) {
            "Si ce dossier est sur ce PC, il ne protège pas d'une panne de son disque."
        } else {
            "Même disque que tes fichiers : protège d'une fausse manœuvre, pas d'une panne. Une clé USB ou une carte microSD est plus sûre : branche-la et ouvre-la dans Fichiers, elle s'affichera ici."
        };
        let ou = |t: &str, defaut: &str| SharedString::from(if t.is_empty() { defaut } else { t });
        p.set_s(genere::Sauvegarde {
            pret: e.pret,
            titre: if e.pret { e.titre.as_str() } else if s.erreur.is_empty() { "Lecture…" } else { "Indisponible" }.into(),
            retard: e.retard,
            detail: e.detail.as_str().into(),
            dossier: e.dossier.as_str().into(),
            probleme: ou(&s.erreur, &e.probleme),
            occupe: s.occupe.as_str().into(),
            libre: s.occupe.is_empty() && e.pret,
            defaut: e.defaut == Some(true),
            ailleurs: e.pret && e.defaut != Some(true) && e.cle.is_empty(),
            note: note.into(),
            auto: e.auto,
            garder: e.garder.to_string().into(),
            annuler: e.annuler.as_str().into(),
            archives: e.archives.len() as i32,
            docs_titre: ou(&docs.titre, "Documents, Images et Bureau ne sont pas encore sauvegardés."),
            docs_retard: docs.retard,
            docs_probleme: docs.probleme.as_str().into(),
            docs_faits: docs.faits,
            place: s.mesure.place.as_str().into(),
            manque: s.mesure.manque,
            trouves: s.trouves.0.as_str().into(),
        });
        let l = &self.listes;
        let mots = |v: &[String]| v.iter().map(SharedString::from).collect::<Vec<_>>();
        accorder(&l.rappels, mots(&e.rappels));
        accorder(&l.exclus, mots(&e.exclus));
        accorder(&l.laisses, mots(&s.mesure.laisses));
        accorder(&l.jamais, mots(&s.mesure.exclus));
        accorder(&l.cles, e.cles.iter().map(|(nom, chemin)| Possible { cle: chemin.into(), nom: nom.into(), sub: "".into(), actif: true, choisi: *nom == e.cle }).collect());
        let montrees = if p.get_toutes() { e.archives.len() } else { 3 };
        accorder(
            &l.archives,
            e.archives
                .iter()
                .take(montrees)
                .map(|a| {
                    // « …-192705.zip » : l'heure exacte distingue deux sauvegardes de la même minute
                    let c: Vec<char> = a.nom.chars().collect();
                    let heure: String = c[c.len().saturating_sub(10)..c.len().saturating_sub(4)].iter().collect();
                    let voix = format!("Voir la sauvegarde du {}, {heure}", a.date);
                    Archive { nom: a.nom.as_str().into(), date: a.date.as_str().into(), voix: voix.into(), detail: a.detail.as_str().into(), bonne: a.bonne }
                })
                .collect(),
        );
        accorder(
            &l.dossiers,
            s.mesure.dossiers.iter().map(|x| Dossier { cle: x.cle.as_str().into(), nom: x.nom.as_str().into(), detail: x.detail.as_str().into(), present: x.present, choisi: docs.choix.contains(&x.cle) }).collect(),
        );
        accorder(
            &l.trouves,
            s.trouves.1.iter().map(|t| Trouve { reference: t.reference.as_str().into(), copie: t.copie.as_str().into(), nom: t.nom.as_str().into(), detail: t.detail.as_str().into() }).collect(),
        );
        let a = s.apercu.clone().unwrap_or_default();
        let titre = if a.change > 0 { format!("Ce qui changerait avec la sauvegarde du {}", a.date) } else { "Tout est déjà comme dans cette sauvegarde.".into() };
        p.set_apercu(Apercu { nom: a.nom.as_str().into(), titre: titre.into(), change: a.change > 0, ouvertes: a.ouvertes.join(", ").into() });
        accorder(&l.a_lignes, if a.change > 0 { mots(&a.lignes) } else { vec![] });
        accorder(&l.a_rappels, mots(&a.rappels));
    }
}

fn ou_tiret(v: Option<String>) -> String {
    v.unwrap_or_else(|| "—".into())
}

/// Un nombre sans décimale inutile, ou un texte
fn entier(v: Option<&Val>) -> String {
    match v.and_then(Val::nombre) {
        Some(n) => n.to_string(),
        None => texte(v),
    }
}

/// Une décimale, virgule française ; 2,25 → 2,3
fn un(v: f64) -> String {
    let moitie = (v * 4.0).fract() == 0.0 && (v * 2.0).fract() != 0.0;
    format!("{:.1}", if moitie { v + 0.01 } else { v }).replace('.', ",")
}

fn heures(minutes: Option<&Val>) -> String {
    ou_tiret(minutes.and_then(Val::nombre).map(|m| format!("{} h {:02}", (m / 60.0).floor(), m % 60.0)))
}

fn possibles(l: &[(&str, &str, &str)], courant: &str) -> Vec<Possible> {
    l.iter().map(|(cle, nom, sub)| Possible { cle: (*cle).into(), nom: (*nom).into(), sub: (*sub).into(), actif: true, choisi: *cle == courant }).collect()
}

/// Niveaux du rétroéclairage ; aucun si le noyau ne donne pas la LED, ou si elle est inconnue.
fn clavier(st: &Val) -> Vec<Possible> {
    let kb = st.get("helper").and_then(|h| h.get("kbd_backlight"));
    let noms: &[&str] = match kb.and_then(|k| k.get("max")).and_then(Val::nombre) {
        Some(1.0) => &["Éteint", "Allumé"],
        Some(2.0) => &["Éteint", "Faible", "Fort"],
        Some(3.0) => &["Éteint", "Faible", "Moyen", "Fort"],
        _ => &[],
    };
    let niveau = entier(kb.and_then(|k| k.get("level")));
    noms.iter().enumerate().flat_map(|(n, nom)| possibles(&[(&n.to_string(), nom, "")], &niveau)).collect()
}

#[test]
fn nombres() {
    assert_eq!([2.25, 0.35, 23.2, 0.0].map(un), ["2,3", "0,3", "23,2", "0,0"]);
    assert_eq!(heures(Some(&Val::Nombre("125".into()))), "2 h 05");
    assert_eq!(heures(None), "—");
    assert_eq!(entier(Some(&Val::Nombre("52.0".into()))), "52");
}
