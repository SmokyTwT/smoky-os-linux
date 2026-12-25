//! La fenêtre : montre l'état (`etat.rs`) et lui passe les gestes. Aucune minuterie quand rien ne bouge.

use crate::applis::{self, Appli};
use crate::disques::Disque;
use crate::etat::{Deplacement, Fichiers, Lieu};
use crate::icones::{Atelier, Demande, Images, Quoi, Vue, a_vignette};
use crate::infos::{self, Compte};
use crate::liste::{Entree, Tri};
use crate::{noms, types};
use slint::{ComponentHandle, Image, Model, ModelNotify, ModelRc, ModelTracker, SharedString, Timer, TimerMode, VecModel};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, demander_attention, police_classique};
use smoky_socle::regard;
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};
use std::sync::Arc;
use std::sync::atomic::Ordering::Relaxed;
use std::time::{Duration, Instant};

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Appli as AppliVue, Entree as EntreeMenu, Fenetre, Fiche, Lancement as LancementVu, Lieu as LieuVu, Ligne, Pont, Theme};

/// Un changement resté ce temps-là sans dessin : la fenêtre est cachée.
const SANS_DESSIN: Duration = Duration::from_millis(1500);

/// Les fiches des fichiers, calculées seulement pour ceux qu'on voit : 10 000 fichiers coûtent autant que 60.
struct Fiches {
    i: Weak<Interface>,
    avis: ModelNotify,
}

impl Model for Fiches {
    type Data = Fiche;
    fn row_count(&self) -> usize {
        self.i.upgrade().map_or(0, |i| i.f.borrow().entrees.len())
    }
    fn row_data(&self, rang: usize) -> Option<Fiche> {
        self.i.upgrade()?.fiche(rang)
    }
    fn model_tracker(&self) -> &dyn ModelTracker {
        &self.avis
    }
}

/// Ce que montre une ligne, pour ne redessiner que celles qui changent
type Montree = (Entree, bool);

pub struct Interface {
    pub fenetre: Fenetre,
    pub f: RefCell<Fichiers>,
    fiches: Rc<Fiches>,
    montrees: RefCell<Vec<Montree>>,
    images: RefCell<Images>,
    /// Rangs qui attendent une image
    attendent: RefCell<HashMap<Demande, Vec<usize>>>,
    lieux: Rc<VecModel<LieuVu>>,
    disques: Rc<VecModel<LieuVu>>,
    lignes: Rc<VecModel<Ligne>>,
    applis: RefCell<Vec<(Appli, bool)>>,
    /// Fichier de la boîte « Ouvrir avec »
    cible: RefCell<PathBuf>,
    compte: RefCell<Option<Arc<Compte>>>,
    calcul: Timer,
    message: Timer,
    dessin: Cell<Instant>,
    cachee: Cell<bool>,
    /// Recherche montrée au dernier passage
    recherche: RefCell<String>,
    guet: Timer,
    focus: Timer,
    claude: Rc<Assistant>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

fn ici(f: impl FnOnce(Rc<Interface>) + Send + 'static) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(i) = ICI.with_borrow(Weak::upgrade) {
            f(i);
        }
    });
}

/// Une seconde demande d'ouverture : la fenêtre se signale, dans le dossier demandé s'il y en a un.
pub fn montrer(dossier: Option<PathBuf>) {
    ici(move |i| {
        if let Some(d) = dossier {
            i.f.borrow_mut().aller(&d);
            i.peindre();
        }
        demander_attention(i.fenetre.window());
    });
}

fn modele<T: Clone + 'static>(v: &Rc<VecModel<T>>) -> ModelRc<T> {
    ModelRc::from(v.clone())
}

/// « Rapport de stage … version 3.pdf » : `part` de la largeur seulement tient. L'extension reste lisible.
pub fn court(nom: &str, part: f32) -> String {
    let l: Vec<char> = nom.chars().collect();
    let garde = ((l.len() as f32 * part.clamp(0.0, 1.0)) as usize).saturating_sub(1);
    if garde >= l.len() {
        return nom.into();
    }
    let fin = (garde / 2).max(garde.min(6)).min(garde);
    format!("{}…{}", l[..garde - fin].iter().collect::<String>().trim_end(), l[l.len() - fin..].iter().collect::<String>().trim_start())
}

impl Interface {
    /// `atelier` : images dessinées dans un fil ; sinon sur place (captures, essais)
    pub fn nouvelle(depart: Option<PathBuf>, atelier: bool) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Fichiers", &fenetre);
        let atelier = atelier.then(|| Atelier::nouveau(|d, p| ici(move |i| i.image_prete(d, p))));
        let i = Rc::new_cyclic(|moi| Interface {
            fenetre,
            f: RefCell::new(Fichiers::nouveau(depart, || ici(|i| i.relever()))),
            fiches: Rc::new(Fiches { i: moi.clone(), avis: ModelNotify::default() }),
            montrees: RefCell::default(),
            images: RefCell::new(Images::nouvelles(atelier)),
            attendent: RefCell::default(),
            lieux: Rc::default(),
            disques: Rc::default(),
            lignes: Rc::default(),
            applis: RefCell::default(),
            cible: RefCell::default(),
            compte: RefCell::default(),
            calcul: Timer::default(),
            message: Timer::default(),
            dessin: Cell::new(Instant::now()),
            cachee: Cell::new(false),
            recherche: RefCell::default(),
            guet: Timer::default(),
            focus: Timer::default(),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let p = i.pont();
        p.set_fiches(ModelRc::from(i.fiches.clone() as Rc<dyn Model<Data = Fiche>>));
        p.set_lieux(modele(&i.lieux));
        p.set_disques(modele(&i.disques));
        p.set_lignes(modele(&i.lignes));
        i.brancher();
        ICI.set(Rc::downgrade(&i));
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
        sur!(on_geste, |i, g| i.geste(&g));
        sur!(on_aller, |i, n| {
            let d = i.f.borrow().fil().get(n as usize).map(|m| m.1.clone());
            i.agir(|f| if let Some(d) = d { f.aller(&d) })
        });
        sur!(on_lieu, |i, n| {
            let l = i.f.borrow().lieux().get(n as usize).cloned();
            i.agir(|f| if let Some(l) = l { f.aller_au_lieu(&l) })
        });
        sur!(on_retirer, |i, n| {
            let l = i.f.borrow().lieux().get(n as usize).cloned();
            i.agir(|f| if let Some(l) = l { f.retirer_favori(&l.chemin) });
            // la ligne a disparu : au clavier, sa voisine prend le focus
            if i.pont().get_au_clavier() {
                i.fenetre.invoke_viser_lieu(n.min(i.lieux.row_count() as i32 - 1));
            }
        });
        sur!(on_disque, |i, n| i.disque(n, |f, d| f.ouvrir_disque(d)));
        sur!(on_ejecter, |i, n| i.disque(n, |f, d| f.ejecter(d)));
        sur!(on_cliquer, |i, n, maj, ctrl, droit| i.agir(|f| f.cliquer(n as usize, maj, ctrl, droit)));
        sur!(on_maintenir, |i, n| i.agir(|f| f.maintenir(n as usize)));
        sur!(on_touche, |i, e, colonnes, page, designe| {
            let m = &e.modifiers;
            !(m.control || m.alt || m.meta) && i.touche(&e.text, m.shift, e.repeat, colonnes as usize, page as usize, designe)
        });
        sur!(on_raccourci, |i, e, designe| {
            let m = &e.modifiers;
            i.raccourci(&e.text, (m.control, m.alt, m.shift), designe)
        });
        sur!(on_chercher, |i, t| {
            if t.trim() != i.f.borrow().recherche {
                i.agir(|f| f.chercher(&t));
            }
        });
        sur!(on_nommer, |i, t| i.nommer(&t));
        sur!(on_avec, |i, n| i.ouvrir_avec(n as usize));
        sur!(on_confirmer, |i, oui| {
            i.pont().set_boite("".into());
            i.agir(|f| f.confirmer(oui));
        });
        sur!(on_echelle, |i, _e| {
            i.fiches.avis.reset();
            i.peindre()
        });
        p.on_court(|nom, part| court(&nom, part).into());
        // boîte refermée : ce qu'elle faisait en fond s'arrête
        let faible = Rc::downgrade(self);
        self.fenetre.on_boite_fermee(move || {
            if let Some(i) = faible.upgrade() {
                i.fermer_boite();
            }
        });
    }

    // ---------------------------------------------------------------- gestes

    fn agir(&self, g: impl FnOnce(&mut Fichiers)) {
        g(&mut self.f.borrow_mut());
        self.peindre();
    }

    fn disque(&self, n: i32, g: impl FnOnce(&mut Fichiers, &Disque)) {
        let d = self.f.borrow().disques.get(n as usize).cloned();
        self.agir(|f| if let Some(d) = d { g(f, &d) });
    }

    pub fn geste(&self, g: &str) {
        let seul = || self.f.borrow().selectionnes().into_iter().next();
        match g {
            "precedent" => self.agir(|f| f.historique(false)),
            "suivant" => self.agir(|f| f.historique(true)),
            "haut" => self.agir(Fichiers::monter),
            "vue" => {
                self.agir(Fichiers::changer_vue);
                self.fenetre.invoke_montrer(self.f.borrow().courant as i32);
                // la liste se cale d'abord sur la hauteur de ses nouvelles lignes : redit une fois dessinée
                let faible = ICI.with_borrow(Weak::clone);
                Timer::single_shot(Duration::from_millis(40), move || {
                    if let Some(i) = faible.upgrade() {
                        let n = i.f.borrow().courant;
                        i.fenetre.invoke_montrer(n as i32);
                    }
                });
            }
            "caches" => self.agir(|f| f.montrer_caches(!f.caches)),
            "tri-nom" => self.agir(|f| f.trier(Tri::Nom)),
            "tri-date" => self.agir(|f| f.trier(Tri::Date)),
            "tri-taille" => self.agir(|f| f.trier(Tri::Taille)),
            "epingler" => self.agir(|f| f.epingler(&f.chemin.clone())),
            "terminal" => self.agir(Fichiers::terminal),
            "coller" => self.agir(Fichiers::coller),
            "vider" => self.agir(Fichiers::vider),
            "annuler" => self.agir(Fichiers::annuler),
            "tout" => self.agir(Fichiers::tout_selectionner),
            "deselectionner" => self.agir(Fichiers::deselectionner),
            "copier" => self.agir(|f| f.prendre(false)),
            "couper" => self.agir(|f| f.prendre(true)),
            "restaurer" => self.agir(Fichiers::restaurer),
            "jeter" => self.agir(|f| f.supprimer(false)),
            "favori" => self.agir(|f| {
                if let Some(p) = f.selectionnes().first() {
                    f.epingler(p);
                }
                f.deselectionner();
            }),
            "annoter" => self.agir(|f| {
                if let Some(p) = f.selectionnes().first() {
                    f.ouvrir_avec(p, "smoky-notes.desktop");
                }
                f.deselectionner();
            }),
            "menu" => self.ouvrir_menu(),
            "autres" => self.ouvrir_autres(),
            "nouveau" => {
                self.pont().set_nom_propose("Nouveau dossier".into());
                self.pont().set_boite("nouveau".into());
            }
            "renommer" => {
                if let Some(nom) = self.f.borrow().nom_a_changer() {
                    self.pont().set_nom_propose(nom.into());
                    self.pont().set_boite("renommer".into());
                }
            }
            "ici" => self.proprietes(vec![self.f.borrow().chemin.clone()]),
            "proprietes" => self.proprietes(self.f.borrow().selectionnes()),
            "arreter" => {
                if let Some(c) = &*self.compte.borrow() {
                    c.arret.store(true, Relaxed);
                }
                self.suivre_calcul();
            }
            "avec" => {
                if let Some(p) = seul() {
                    self.choisir_appli(p);
                }
            }
            "toutes" => self.charger_applis(true),
            "autre-appli" => {
                let p = self.f.borrow().confirmation.as_ref().map(|c| c.chemin.clone());
                self.agir(|f| f.confirmer(false));
                if let Some(p) = p {
                    self.choisir_appli(p);
                }
            }
            _ => {}
        }
    }

    fn ouvrir_menu(&self) {
        let f = self.f.borrow();
        let e = |texte: &str, geste: &str, coche: bool| EntreeMenu { texte: texte.into(), geste: geste.into(), coche };
        let v = vec![
            e("Nouveau dossier…", "nouveau", false),
            e(if f.caches { "Masquer les fichiers cachés" } else { "Afficher les fichiers cachés" }, "caches", false),
            e("Trier par nom", "tri-nom", f.tri == Tri::Nom),
            e("Trier par date", "tri-date", f.tri == Tri::Date),
            e("Trier par taille", "tri-taille", f.tri == Tri::Taille),
            e("Ajouter ce dossier aux favoris", "epingler", false),
            e("Ouvrir un terminal ici", "terminal", false),
            e("Propriétés de ce dossier", "ici", false),
        ];
        self.fenetre.set_menu(ModelRc::new(VecModel::from(v)));
        self.pont().set_boite("menu".into());
    }

    /// Ce que la barre d'actions n'a pas la place de montrer
    fn ouvrir_autres(&self) {
        let p = self.pont();
        let un = p.get_choisis() == 1 && !p.get_corbeille();
        let w = self.fenetre.window();
        let etroit = w.size().to_logical(w.scale_factor()).width < 940.0;
        let v = [
            ("Annoter dans Notes", "annoter", etroit && p.get_pdf_seul()),
            ("Ouvrir avec…", "avec", un && !p.get_dossier_seul()),
            ("Ajouter aux favoris", "favori", etroit && p.get_dossier_seul()),
            ("Propriétés", "proprietes", true),
        ];
        let v: Vec<_> = v.iter().filter(|e| e.2).map(|(t, g, _)| EntreeMenu { texte: (*t).into(), geste: (*g).into(), coche: false }).collect();
        self.fenetre.set_autres(ModelRc::new(VecModel::from(v)));
        p.set_boite("autres".into());
    }

    fn nommer(&self, nom: &str) -> bool {
        let neuf = self.pont().get_boite() == "nouveau";
        let ok = {
            let mut f = self.f.borrow_mut();
            if neuf { f.nouveau_dossier(nom) } else { f.renommer(nom) }
        };
        self.peindre();
        ok
    }

    // ---------------------------------------------------------------- clavier

    /// Touche dans les fichiers. L'anneau n'est pas à l'écran (focus venu de la souris, liste défilée) : la première touche le
    /// montre seulement, pour ne jamais ouvrir ni jeter un fichier qu'on ne voit pas désigné.
    fn touche(&self, t: &str, maj: bool, repetee: bool, colonnes: usize, page: usize, designe: bool) -> bool {
        use slint::platform::Key;
        let est = |k: Key| t == SharedString::from(k).as_str();
        if self.f.borrow().entrees.is_empty() {
            return false;
        }
        let grille = !self.f.borrow().liste;
        let fleche = [
            (Key::LeftArrow, Deplacement::Gauche),
            (Key::RightArrow, Deplacement::Droite),
            (Key::UpArrow, Deplacement::Haut),
            (Key::DownArrow, Deplacement::Bas),
            (Key::PageUp, Deplacement::PageHaut),
            (Key::PageDown, Deplacement::PageBas),
            (Key::Home, Deplacement::Debut),
            (Key::End, Deplacement::Fin),
        ];
        let d = fleche.into_iter().find(|(k, _)| est(*k)).map(|(_, d)| d);
        if !grille && matches!(d, Some(Deplacement::Gauche | Deplacement::Droite)) {
            return false;
        }
        let (entree, espace, suppr) = (est(Key::Return), t == " ", est(Key::Delete));
        if suppr && maj {
            return false; // Maj+Suppr n'est pas « Corbeille » ailleurs
        }
        if d.is_none() && !entree && !espace && !suppr {
            // une lettre : le nom qui commence ainsi
            if t.chars().next().is_none_or(|c| c.is_control() || ('\u{e000}'..'\u{f8ff}').contains(&c)) {
                return false;
            }
            self.pont().set_au_clavier(true);
            self.agir(|f| f.taper(t));
            return true;
        }
        self.f.borrow_mut().oublier_frappe();
        if !designe {
            self.pont().set_au_clavier(true);
            self.fenetre.invoke_montrer(self.f.borrow().courant as i32);
            return true;
        }
        if let Some(d) = d {
            self.agir(|f| f.deplacer(d, colonnes, page, maj));
        } else if !repetee {
            // touche gardée enfoncée : une seule ouverture, une seule corbeille
            self.agir(|f| if suppr { f.supprimer(true) } else { f.agir(entree) });
        }
        true
    }

    fn raccourci(&self, t: &str, (ctrl, alt, maj): (bool, bool, bool), designe: bool) -> bool {
        use slint::platform::Key;
        let est = |k: Key| t == SharedString::from(k).as_str();
        let lettre = t.to_lowercase();
        let choisis = !self.f.borrow().selection.is_empty();
        match (ctrl, alt, maj) {
            (false, false, false) if est(Key::Backspace) => self.geste("haut"),
            (false, false, false) if est(Key::Back) => self.geste("precedent"),
            (false, true, false) if est(Key::LeftArrow) => self.geste("precedent"),
            (false, true, false) if est(Key::RightArrow) => self.geste("suivant"),
            (false, true, false) if est(Key::Return) => {
                let f = self.f.borrow();
                let v = if choisis { f.selectionnes() } else { vec![f.designe().filter(|_| designe).unwrap_or_else(|| f.chemin.clone())] };
                drop(f);
                self.proprietes(v);
            }
            (false, false, false) if est(Key::Delete) && choisis => self.geste("jeter"),
            (false, false, false) if est(Key::F2) => self.geste("renommer"),
            (false, false, false) if est(Key::F5) => self.agir(Fichiers::actualiser),
            (false, false, false) if est(Key::Escape) => {
                if self.pont().get_recherche().is_empty() {
                    self.geste("deselectionner");
                } else {
                    self.agir(|f| f.chercher(""));
                }
            }
            (true, false, true) if lettre == "n" => self.geste("nouveau"),
            (true, false, false) => match &*lettre {
                "h" => self.geste("caches"),
                "a" => self.geste("tout"),
                "c" => self.geste("copier"),
                "x" => self.geste("couper"),
                "v" => self.geste("coller"),
                "z" if !self.f.borrow().annulable.is_empty() => self.geste("annuler"),
                _ => return false,
            },
            _ => return false,
        }
        self.f.borrow_mut().oublier_frappe();
        true
    }

    // ---------------------------------------------------------------- boîtes

    pub fn proprietes(&self, v: Vec<PathBuf>) {
        self.fermer_boite();
        let lignes = match &v[..] {
            [] => return,
            [p] => match infos::proprietes(p) {
                Ok(l) => l,
                Err(_) => return,
            },
            v => infos::selection(v),
        };
        let titre = if let [p] = &v[..] { noms::visible(p.file_name().unwrap_or(p.as_os_str())) } else { noms::pluriel(v.len() as u64, "élément", "éléments") };
        self.pont().set_cible(titre.into());
        let mut l: Vec<Ligne> = lignes.into_iter().map(|l| Ligne { nom: l.nom.into(), valeur: l.valeur.into(), copie: l.copie.into() }).collect();
        if v.len() > 1 || (v[0].is_dir() && !v[0].is_symlink()) {
            // compté dans un fil, jamais bloquant ; « Arrêter » ou fermer la boîte l'interrompt
            let c = Arc::new(Compte::default());
            for nom in ["Contenu", "Taille"] {
                l.insert(0, Ligne { nom: nom.into(), ..Default::default() });
            }
            self.compte.replace(Some(c.clone()));
            std::thread::spawn(move || c.compter(&v, &crate::liste::montages()));
            let faible = ICI.with_borrow(Weak::clone);
            self.calcul.start(TimerMode::Repeated, Duration::from_millis(150), move || {
                if let Some(i) = faible.upgrade() {
                    i.suivre_calcul();
                }
            });
        }
        accorder(&self.lignes, l);
        self.suivre_calcul();
        self.pont().set_boite("proprietes".into());
    }

    fn suivre_calcul(&self) {
        let Some(c) = self.compte.borrow().clone() else { return };
        let fini = c.fini.load(Relaxed) || c.arret.load(Relaxed);
        for (n, nom, valeur) in [(0, "Taille", c.taille()), (1, "Contenu", c.contenu())] {
            self.lignes.set_row_data(n, Ligne { nom: nom.into(), valeur: valeur.into(), copie: "".into() });
        }
        self.pont().set_calcul(!fini);
        if fini {
            self.calcul.stop();
        }
    }

    fn fermer_boite(&self) {
        self.calcul.stop();
        self.pont().set_calcul(false);
        if let Some(c) = self.compte.take() {
            c.arret.store(true, Relaxed);
        }
    }

    pub fn choisir_appli(&self, p: PathBuf) {
        self.pont().set_cible(noms::visible(p.file_name().unwrap_or_default()).into());
        self.cible.replace(p);
        self.charger_applis(false);
        if self.applis.borrow().is_empty() {
            self.charger_applis(true);
        }
        self.pont().set_boite("avec".into());
    }

    fn charger_applis(&self, toutes: bool) {
        let v = applis::pour(&self.cible.borrow(), toutes);
        let vues: Vec<_> = v
            .iter()
            .map(|(a, defaut)| AppliVue {
                nom: format!("{}{}", noms::visible(&a.nom), if *defaut { "  ·  par défaut" } else { "" }).into(),
                image: self.icone_sur_place(&[&a.icone, "application-x-executable"], 24),
            })
            .collect();
        self.applis.replace(v);
        self.pont().set_toutes(toutes);
        self.pont().set_applis(ModelRc::new(VecModel::from(vues)));
    }

    fn ouvrir_avec(&self, n: usize) {
        let Some(id) = self.applis.borrow().get(n).map(|a| a.0.id.clone()) else { return };
        let p = self.cible.borrow().clone();
        self.pont().set_boite("".into());
        self.agir(|f| {
            f.ouvrir_avec(&p, &id);
            f.deselectionner();
        });
    }

    // ---------------------------------------------------------------- images et fiches

    fn cote(&self, points: u32) -> u32 {
        (points as f32 * self.fenetre.window().scale_factor()).round() as u32
    }

    /// Quelques icônes du volet et des menus : gardées, dessinées tout de suite
    fn icone_sur_place(&self, noms: &[&str], points: u32) -> Image {
        thread_local!(static FAITES: RefCell<HashMap<Demande, Image>> = RefCell::default());
        let d = Demande { quoi: Quoi::Icone(noms.iter().filter(|n| !n.is_empty()).map(|n| n.to_string()).collect()), cote: self.cote(points) };
        FAITES.with_borrow_mut(|f| f.entry(d.clone()).or_insert_with(|| crate::icones::dessiner(&d).map(Image::from_rgba8).unwrap_or_default()).clone())
    }

    fn voir(&self, rang: usize, d: Demande) -> Vue {
        let v = self.images.borrow_mut().voir(d.clone());
        if matches!(v, Vue::EnCours) {
            let mut a = self.attendent.borrow_mut();
            let r = a.entry(d).or_default();
            if !r.contains(&rang) {
                r.push(rang);
            }
        }
        v
    }

    fn image_prete(&self, d: Demande, p: Option<crate::icones::Pixels>) {
        self.images.borrow_mut().ranger(d.clone(), p);
        for rang in self.attendent.borrow_mut().remove(&d).unwrap_or_default() {
            self.fiches.avis.row_changed(rang);
        }
    }

    fn fiche(&self, rang: usize) -> Option<Fiche> {
        let f = self.f.borrow();
        let e = f.entrees.get(rang)?;
        let o = e.nom().as_bytes();
        let b = types::base();
        let (genre, icones) = if e.dossier {
            ("Dossier".to_string(), vec!["folder".to_string(), "inode-directory".into()])
        } else {
            let t = b.du_nom(o);
            let c = b.commentaire(t);
            (if c.is_empty() { "Fichier".into() } else { c }, b.icones(t))
        };
        let points = if f.liste { 32 } else { 72 };
        let mut image = None;
        if !e.dossier && a_vignette(o, e.taille) {
            image = match self.voir(rang, Demande { quoi: Quoi::Vignette(e.chemin.clone(), e.modifie), cote: self.cote(points) }) {
                Vue::Prete(i) => Some(i),
                _ => None,
            };
        }
        let vignette = image.is_some();
        let image = image.unwrap_or_else(|| match self.voir(rang, Demande { quoi: Quoi::Icone(icones), cote: self.cote(if f.liste { 32 } else { 60 }) }) {
            Vue::Prete(i) => i,
            _ => Image::default(),
        });
        let taille = if e.dossier { String::new() } else { noms::taille(e.taille) };
        let date = if e.modifie == (0, 0) { String::new() } else { noms::date(e.modifie.0) };
        let ou = if f.recherche.is_empty() { String::new() } else { e.chemin.parent().map(noms::visible).unwrap_or_default() };
        let dit = [&genre, &taille, &date, &ou].into_iter().filter(|t| !t.is_empty()).cloned().collect::<Vec<_>>().join(", ");
        Some(Fiche {
            nom: noms::visible(e.nom()).into(),
            genre: genre.into(),
            ou: ou.into(),
            taille: taille.into(),
            date: date.into(),
            dit: dit.into(),
            cache: e.cache,
            choisie: f.selection.contains(&e.chemin),
            image,
            vignette,
        })
    }

    // ---------------------------------------------------------------- montrer

    /// Un fil de fond a déposé quelque chose.
    pub fn relever(&self) {
        let change = self.f.borrow_mut().relever();
        if change {
            self.peindre();
        }
    }

    pub fn peindre(&self) {
        let p = self.pont();
        let montrer = self.f.borrow_mut().montrer.take();
        {
            let f = self.f.borrow();
            let titre = f.titre();
            p.set_titre_fenetre(format!("{titre} — SMOKY FICHIERS").into());
            p.set_titre(titre.into());
            let fil: Vec<SharedString> = f.fil().into_iter().map(|m| m.0.into()).collect();
            if fil != p.get_fil().iter().collect::<Vec<_>>() {
                p.set_fil(ModelRc::new(VecModel::from(fil)));
            }
            p.set_avant(f.peut_reculer());
            p.set_apres(f.peut_avancer());
            p.set_liste(f.liste);
            p.set_corbeille(f.a_la_corbeille());
            // le champ garde ce qui s'y tape : il ne suit que les changements venus d'ailleurs (Échap, autre dossier)
            if self.recherche.replace(f.recherche.clone()) != f.recherche && p.get_recherche().trim() != f.recherche {
                p.set_recherche(f.recherche.as_str().into());
            }
            let (vide, conseil) = match () {
                () if f.lecture => ("Lecture du dossier…", ""),
                () if f.cherche => ("Recherche en cours…", ""),
                () if !f.recherche.is_empty() => ("Aucun résultat", ""),
                () if f.a_la_corbeille() => ("La corbeille est vide", ""),
                () => ("Ce dossier est vide", "Bouton « Plus d'options » → Nouveau dossier, ou colle des fichiers ici"),
            };
            p.set_vide(vide.into());
            p.set_conseil(conseil.into());
            // la sélection, telle qu'elle sera utilisée
            let choisis = f.selection.len();
            let seul = if choisis == 1 { f.selectionnes().into_iter().next() } else { None };
            let libre = seul.filter(|_| !f.a_la_corbeille());
            let dossier = libre.as_ref().is_some_and(|p| p.is_dir());
            p.set_dossier_seul(dossier);
            p.set_pdf_seul(!dossier && libre.as_ref().is_some_and(|p| applis::annotable(p)));
            p.set_choisis(choisis as i32);
            let (n, deplace) = f.presse();
            let coller = if n == 0 || f.a_la_corbeille() { String::new() } else { format!("{} ({n})", if deplace { "Déplacer ici" } else { "Coller ici" }) };
            p.set_coller(coller.into());
            p.set_occupe(!f.occupe.is_empty());
            accorder(&self.lieux, f.lieux().iter().map(|l| self.lieu(l, &f.chemin)).collect());
            accorder(&self.disques, f.disques.iter().map(|d| self.vue_disque(d, &f)).collect());
            if let Some(c) = &f.confirmation
                && p.get_boite() != "lancer"
            {
                p.set_lancement(LancementVu {
                    nom: c.nom.as_str().into(),
                    texte: c.texte.as_str().into(),
                    detail: c.detail.as_str().into(),
                    bouton: c.bouton.as_str().into(),
                    autre: c.autre_appli,
                });
                p.set_boite("lancer".into());
            }
        }
        self.montrer_fiches(montrer);
        self.montrer_messages();
        self.garder_le_focus();
        self.guetter();
    }

    /// Un bouton disparaît avec sa barre (« Couper », « Coller ici ») : une fois redessiné, le clavier revient aux fichiers.
    fn garder_le_focus(&self) {
        let faible = ICI.with_borrow(Weak::clone);
        self.focus.start(TimerMode::SingleShot, Duration::from_millis(60), move || {
            if let Some(i) = faible.upgrade()
                && !regard::a_le_focus(i.fenetre.window())
            {
                i.fenetre.invoke_prendre();
            }
        });
    }

    fn montrer_fiches(&self, montrer: Option<usize>) {
        let (n, courant) = {
            let f = self.f.borrow();
            let neuves: Vec<Montree> = f.entrees.iter().map(|e| (e.clone(), f.selection.contains(&e.chemin))).collect();
            (neuves, f.courant)
        };
        let p = self.pont();
        let avant = self.montrees.replace(n);
        let (total, changees) = {
            let m = self.montrees.borrow();
            let changees: Vec<usize> = m.iter().enumerate().filter(|(i, x)| avant.get(*i) != Some(x)).map(|(i, _)| i).collect();
            (m.len(), changees)
        };
        // seules les lignes qui changent sont relues ; un tout autre dossier : toutes
        if changees.len() > 200 {
            self.attendent.borrow_mut().clear();
            self.fiches.avis.reset();
        } else {
            changees.into_iter().for_each(|i| self.fiches.avis.row_changed(i));
        }
        p.set_nombre(total as i32);
        p.set_courant(courant as i32);
        if let Some(m) = montrer {
            self.fenetre.invoke_montrer(m as i32);
        }
    }

    fn montrer_messages(&self) {
        let p = self.pont();
        let (occupe, message, annulable) = {
            let f = self.f.borrow();
            (f.occupe.clone(), f.message.clone(), f.annulable.clone())
        };
        if message != p.get_message().as_str() || annulable != p.get_annulable().as_str() {
            self.message.stop();
        }
        p.set_annulable(annulable.as_str().into());
        // une opération reste affichée tant qu'elle dure
        p.set_message(if occupe.is_empty() { message.as_str() } else { occupe.as_str() }.into());
        if occupe.is_empty() && (!message.is_empty() || !annulable.is_empty()) && !self.message.running() {
            let faible = ICI.with_borrow(Weak::clone);
            let duree = Duration::from_secs(if annulable.is_empty() { 5 } else { 6 });
            self.message.start(TimerMode::SingleShot, duree, move || {
                if let Some(i) = faible.upgrade() {
                    i.agir(|f| {
                        f.message.clear();
                        f.annulable.clear();
                    });
                }
            });
        }
    }

    fn lieu(&self, l: &Lieu, ici: &Path) -> LieuVu {
        LieuVu {
            nom: l.nom.as_str().into(),
            detail: "".into(),
            image: self.icone_sur_place(&[l.icone, "folder"], 22),
            ici: l.chemin == ici,
            favori: l.favori,
            disque: false,
            bouton: if l.favori { format!("Retirer « {} » des favoris", l.nom) } else { String::new() }.into(),
            actif: true,
        }
    }

    fn vue_disque(&self, d: &Disque, f: &Fichiers) -> LieuVu {
        let en_cours = f.ejection == d.dev;
        let nom = noms::visible(&d.nom);
        let detail = if en_cours {
            "Éjection…".into()
        } else {
            let (seule, ferme) = (if d.lecture_seule { " · lecture seule" } else { "" }, if d.montage.is_empty() { " · toucher pour ouvrir" } else { "" });
            format!("{}{seule}{ferme}", d.taille)
        };
        let bouton = if d.montage.is_empty() { String::new() } else { format!("{} « {nom} »", if d.amovible { "Éjecter" } else { "Démonter" }) };
        LieuVu {
            image: self.icone_sur_place(&[if d.fs.starts_with("ntfs") { "drive-harddisk" } else { "drive-removable-media" }], 22),
            ici: !d.montage.is_empty() && f.chemin == Path::new(&d.montage),
            nom: nom.into(),
            detail: detail.into(),
            favori: false,
            disque: true,
            bouton: bouton.into(),
            actif: !en_cours && f.occupe.is_empty(),
        }
    }

    // ---------------------------------------------------------------- fenêtre cachée

    /// Appelée à chaque dessin : la fenêtre se voit.
    pub fn dessinee(self: &Rc<Self>) {
        self.dessin.set(Instant::now());
        if self.cachee.replace(false) {
            let faible = Rc::downgrade(self);
            Timer::single_shot(Duration::ZERO, move || {
                if let Some(i) = faible.upgrade() {
                    i.agir(Fichiers::actualiser);
                }
            });
        }
    }

    /// Un dessin est demandé : s'il ne vient pas, la fenêtre est cachée, et plus rien n'est surveillé.
    fn guetter(&self) {
        self.fenetre.window().request_redraw();
        if self.cachee.get() || self.guet.running() {
            return;
        }
        let (faible, demande) = (ICI.with_borrow(Weak::clone), Instant::now());
        self.guet.start(TimerMode::SingleShot, SANS_DESSIN, move || {
            if let Some(i) = faible.upgrade().filter(|i| i.dessin.get() < demande) {
                i.cachee.set(true);
                i.f.borrow_mut().dormir();
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::court;

    #[test]
    fn noms_raccourcis() {
        let c = court("Rapport de stage de fin d'études, version définitive (3).pdf", 0.5);
        assert!(c.ends_with(".pdf") && c.starts_with("Rapport") && c.contains('…') && c.chars().count() <= 31, "{c}");
        assert_eq!(court("abc", 0.0), "…");
        assert_eq!(court("éééééééé.pdf", 0.6).chars().last(), Some('f'));
    }
}
