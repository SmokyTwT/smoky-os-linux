//! La fenêtre. Le réseau, le trousseau et rclone travaillent dans un fil à part ; aucune minuterie quand rien ne bouge.

use crate::coeur::{self, *};
use slint::{ComponentHandle, ModelRc, SharedString, Timer, TimerMode, VecModel};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, police_classique};
use std::cell::{Cell, RefCell};
use std::process::{Command, Stdio};
use std::rc::{Rc, Weak};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::Duration;

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{Fenetre, Pont, Synchro, Theme};

/// Ce qu'un fil rapporte
enum Retour {
    /// Et le NAS qui vient d'accepter la connexion : adresse, utilisateur
    Partages(Fait<(Vec<String>, Option<(String, String)>)>),
    Synchros(Fait<Etat>),
    Dossier(Result<Option<String>, ()>),
}

pub struct Interface {
    pub fenetre: Fenetre,
    pub reglages: RefCell<Reglages>,
    pub etat: RefCell<Etat>,
    partages: Rc<VecModel<SharedString>>,
    synchros: Rc<VecModel<Synchro>>,
    demo: bool,
    choix_ouvert: Cell<bool>,
    message: Timer,
    envoi: Sender<Retour>,
    retours: Receiver<Retour>,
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

/// Une seconde demande d'ouverture : la fenêtre se signale.
pub fn montrer() {
    ici(|i| smoky_socle::fenetre::demander_attention(i.fenetre.window()));
}

impl Interface {
    pub fn nouvelle(reglages: Reglages, etat: Etat, demo: bool) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("NAS", &fenetre);
        let (envoi, retours) = channel();
        let i = Rc::new(Interface {
            fenetre,
            reglages: RefCell::new(reglages),
            etat: RefCell::new(etat),
            partages: Rc::default(),
            synchros: Rc::default(),
            demo,
            choix_ouvert: Cell::default(),
            message: Timer::default(),
            envoi,
            retours,
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let p = i.pont();
        p.set_demo(demo);
        p.set_partages(ModelRc::from(i.partages.clone()));
        p.set_synchros(ModelRc::from(i.synchros.clone()));
        let connecte = !i.reglages.borrow().adresse().is_empty() && !i.reglages.borrow().utilisateur().is_empty();
        p.set_connecte(connecte);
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
                p.$on(move |$($a),*| {
                    let $i = faible.upgrade().expect("la fenêtre vit autant que l'interface");
                    $corps
                });
            }};
        }
        sur!(on_demander, |i| i.claude.ouvrir());
        sur!(on_se_connecter, |i, a, u, m| i.connecter(a.trim(), u.trim(), &m));
        sur!(on_rafraichir, |i| i.rafraichir());
        sur!(on_oublier, |i| i.oublier());
        sur!(on_parcourir, |i| {
            let adresse = i.reglages.borrow().adresse_smb();
            i.ouvrir(adresse)
        });
        sur!(on_ouvrir_web, |i| {
            let adresse = i.reglages.borrow().adresse_web();
            i.ouvrir(Ok(adresse))
        });
        sur!(on_choisir_dossier, |i| i.choisir_dossier());
        sur!(on_ajouter, |i, d| i.ajouter(&d));
        sur!(on_sauvegarder, |i| i.sauvegarder());
        sur!(on_retirer, |i, id| i.retirer(&id));
        sur!(on_synchroniser, |i| i.synchroniser());
    }

    // ---------------------------------------------------------------- messages

    pub fn dire(&self, t: &str) {
        self.pont().set_message(t.into());
        let f = self.fenetre.as_weak();
        self.message.start(TimerMode::SingleShot, Duration::from_secs(5), move || {
            if let Some(f) = f.upgrade() {
                f.global::<Pont>().set_message("".into());
            }
        });
    }

    /// Une erreur reste écrite sous la connexion, et se dit aussi en bas : cette carte peut être hors de l'écran.
    fn echouer(&self, e: &Erreur) {
        self.pont().set_etat("".into());
        self.pont().set_erreur(e.0.as_str().into());
        self.dire(&e.0);
    }

    // ---------------------------------------------------------------- travail dans un fil

    fn travailler(&self, etat: &str, f: impl FnOnce() -> Retour + Send + 'static) {
        let p = self.pont();
        if p.get_occupe() {
            return;
        }
        if self.demo {
            return self.dire("Démonstration : rien n'est envoyé");
        }
        p.set_occupe(true);
        p.set_erreur("".into());
        p.set_etat(etat.into());
        self.fil(f);
    }

    fn fil(&self, f: impl FnOnce() -> Retour + Send + 'static) {
        let envoi = self.envoi.clone();
        std::thread::spawn(move || {
            let _ = envoi.send(f());
            ici(|i| _ = i.traiter());
        });
    }

    /// Ce que les fils ont fini. Vrai s'il y avait quelque chose.
    pub fn traiter(&self) -> bool {
        let mut vu = false;
        while let Ok(r) = self.retours.try_recv() {
            vu = true;
            self.recevoir(r);
        }
        vu
    }

    fn recevoir(&self, r: Retour) {
        let p = self.pont();
        if !matches!(r, Retour::Dossier(_)) {
            p.set_occupe(false);
        }
        match r {
            Retour::Partages(Ok((noms, neuf))) => {
                // ici et pas dans le fil : une synchro ajoutée ou retirée pendant la connexion reste
                if let Some((adresse, utilisateur)) = neuf {
                    self.reglages.borrow_mut().connecter(&adresse, &utilisateur);
                    let r = self.reglages.borrow().enregistrer();
                    if let Err(e) = r {
                        self.dire(&format!("Enregistrement impossible : {e}"));
                    }
                }
                p.set_connecte(true);
                let s = if noms.len() > 1 { "s" } else { "" };
                p.set_etat(format!("connecté · {} partage{s}", noms.len()).into());
                if !noms.iter().any(|n| *n == p.get_partage().as_str()) {
                    p.set_partage("".into());
                }
                accorder(&self.partages, noms.into_iter().map(SharedString::from).collect());
                // le minuteur a pu passer depuis l'ouverture
                self.etat.replace(Etat::charger());
            }
            Retour::Synchros(Ok(etat)) => {
                let rates = self.reglages.borrow().paires().iter().filter(|x| etat.reussie(&x.id) != Some(true)).count();
                self.etat.replace(etat);
                let t = match rates {
                    0 => "tout est à jour".into(),
                    1 => "1 synchro en échec".into(),
                    n => format!("{n} synchros en échec"),
                };
                p.set_etat(t.as_str().into());
                self.dire(&t);
            }
            Retour::Partages(Err(e)) | Retour::Synchros(Err(e)) => self.echouer(&e),
            Retour::Dossier(d) => {
                self.choix_ouvert.set(false);
                match d {
                    Ok(Some(d)) => p.set_local(d.into()),
                    Ok(None) => {}
                    Err(()) => self.dire("Impossible d'ouvrir le choix du dossier (kdialog)"),
                }
            }
        }
        self.peindre();
    }

    // ---------------------------------------------------------------- gestes

    pub fn connecter(&self, adresse: &str, utilisateur: &str, secret: &str) {
        if adresse.is_empty() || utilisateur.is_empty() || secret.is_empty() {
            return self.echouer(&Erreur("Adresse, utilisateur et mot de passe nécessaires".into()));
        }
        let mut c = self.reglages.borrow().clone();
        c.connecter(adresse, utilisateur);
        let secret = secret.to_string();
        self.travailler("connexion…", move || {
            Retour::Partages((|| {
                let noms = coeur::partages(&c, &secret)?; // vérifie d'abord
                ranger_secret(c.utilisateur(), c.adresse(), &secret)?; // puis range le secret
                Ok((noms, Some((c.adresse().into(), c.utilisateur().into()))))
            })())
        });
    }

    pub fn rafraichir(&self) {
        let c = self.reglages.borrow().clone();
        self.travailler("lecture des partages…", move || {
            Retour::Partages(
                lire_secret(c.utilisateur(), c.adresse()).and_then(|s| coeur::partages(&c, &s)).map(|noms| (noms, None)),
            )
        });
    }

    pub fn synchroniser(&self) {
        let c = self.reglages.borrow().clone();
        self.travailler("synchronisation…", move || Retour::Synchros(coeur::synchroniser(&c)));
    }

    pub fn oublier(&self) {
        if self.demo {
            return self.dire("Démonstration : rien n'est changé");
        }
        if self.pont().get_occupe() {
            return self.dire("Attends la fin du travail en cours, puis réessaie");
        }
        let (u, a) = (self.reglages.borrow().utilisateur().to_string(), self.reglages.borrow().adresse().to_string());
        self.reglages.borrow_mut().connecter("", "");
        if !self.enregistrer("NAS oublié (mot de passe retiré du trousseau)") {
            return self.reglages.borrow_mut().connecter(&a, &u); // le PC garde encore ce NAS : son mot de passe aussi
        }
        if !u.is_empty() {
            std::thread::spawn(move || oublier_secret(&u, &a));
        }
        let p = self.pont();
        p.set_connecte(false);
        p.set_partage("".into());
        p.set_etat("".into());
        accorder(&self.partages, vec![]);
        self.peindre();
    }

    pub fn choisir_dossier(&self) {
        if self.choix_ouvert.replace(true) {
            return;
        }
        self.fil(|| {
            let programme = std::env::var("SMOKY_KDIALOG").unwrap_or_else(|_| "kdialog".into());
            let maison = std::env::var("HOME").unwrap_or_else(|_| "/".into());
            let mut c = Command::new(programme);
            c.args(["--title", "Dossier du PC à synchroniser", "--getexistingdirectory", &maison]);
            let r = c.stdin(Stdio::null()).stderr(Stdio::null()).output();
            Retour::Dossier(r.map_err(|_| ()).map(|r| {
                let d = String::from_utf8_lossy(&r.stdout).trim_end_matches('\n').to_string();
                (r.status.success() && !d.is_empty()).then_some(d)
            }))
        });
    }

    pub fn ajouter(&self, sous_dossier: &str) -> bool {
        let p = self.pont();
        let sens = if p.get_deux_sens() { DEUX_SENS } else { SAUVEGARDE };
        let avant = self.reglages.borrow().clone();
        let r = self.reglages.borrow_mut().ajouter(&p.get_local(), &p.get_partage(), sous_dossier, sens);
        if let Err(e) = r {
            self.dire(&e.0);
            return false;
        }
        self.enregistrer("Synchro ajoutée") || {
            self.reglages.replace(avant);
            false
        }
    }

    pub fn sauvegarder(&self) {
        let partage = self.pont().get_partage();
        let avant = self.reglages.borrow().clone();
        let r = self.reglages.borrow_mut().sauvegarder_donnees(&partage);
        let fait = match r {
            Err(e) => {
                self.dire(&e.0);
                false
            }
            Ok(1) => self.enregistrer(&format!("1 sauvegarde ajoutée vers {partage}/SMOKY OS")),
            Ok(n) => self.enregistrer(&format!("{n} sauvegardes ajoutées vers {partage}/SMOKY OS")),
        };
        if !fait {
            self.reglages.replace(avant);
        }
    }

    pub fn retirer(&self, id: &str) {
        let avant = self.reglages.borrow().clone();
        self.reglages.borrow_mut().retirer(id);
        if !self.enregistrer("Synchro retirée (rien n'est supprimé, ni sur le PC ni sur le NAS)") {
            self.reglages.replace(avant);
        }
    }

    fn enregistrer(&self, message: &str) -> bool {
        let r = if self.demo { Ok(()) } else { self.reglages.borrow().enregistrer() };
        match &r {
            Ok(()) => {
                self.dire(message);
                self.peindre();
            }
            Err(e) => self.dire(&format!("Enregistrement impossible : {e}")),
        }
        r.is_ok()
    }

    fn ouvrir(&self, adresse: Fait<String>) {
        let r = adresse.and_then(|a| {
            let mut c = Command::new("xdg-open");
            c.arg(a).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
            c.spawn().map_err(|e| Erreur(format!("Impossible d'ouvrir : {e}")))
        });
        match r {
            Err(e) => self.dire(&e.0),
            // attendu à part : pas de processus fantôme
            Ok(mut enfant) => drop(std::thread::spawn(move || enfant.wait())),
        }
    }

    // ---------------------------------------------------------------- affichage

    pub fn peindre(&self) {
        let (c, etat, p) = (self.reglages.borrow(), self.etat.borrow(), self.pont());
        p.set_adresse(c.adresse().into());
        p.set_utilisateur(c.utilisateur().into());
        let propose = if c.adresse().is_empty() { vec![] } else { c.proposition() };
        p.set_proposition(propose.iter().map(|(n, _)| *n).collect::<Vec<_>>().join(", ").into());
        let maintenant = heure();
        let synchros = c.paires().into_iter().map(|x| {
            let fleche = if x.sens == DEUX_SENS { "⇄" } else { "→" };
            let distant = if x.dossier.is_empty() { x.partage.clone() } else { format!("{}/{}", x.partage, x.dossier) };
            let retard = etat.jours_sans_synchro(&x, maintenant).filter(|j| *j >= ALERTE_JOURS);
            let mut e = retard.map_or(String::new(), |j| format!("aucune synchro réussie depuis {j} jours · "));
            e += &x.sens;
            if let Some(q) = etat.quand(&x.id) {
                e += &format!(" · {}", date_courte(q));
            }
            let reussie = etat.reussie(&x.id);
            Synchro {
                id: x.id.as_str().into(),
                nom: x.nom().into(),
                vers: format!("{fleche} {distant}").into(),
                etat: e.into(),
                message: etat.message(&x.id).into(),
                reussie: reussie == Some(true),
                jamais: reussie.is_none(),
                alerte: reussie == Some(false) || retard.is_some(),
            }
        });
        accorder(&self.synchros, synchros.collect());
    }
}
