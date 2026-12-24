//! La fenêtre : textes calculés depuis le modèle, gestes, messages. Aucune minuterie quand rien ne bouge.

use crate::modele::*;
use slint::{Color, ComponentHandle, Model, ModelRc, SharedString, Timer, TimerMode, VecModel};
use smoky_socle::assistant::Assistant;
use smoky_socle::fenetre::{accorder, animations_reduites, police_classique};
use smoky_socle::temps::Jour;
use std::cell::{Cell, RefCell};
use std::path::PathBuf;
use std::rc::{Rc, Weak};
use std::time::Duration;
use std::{fs, io};

mod genere {
    #![allow(clippy::all)]
    slint::include_modules!();
}
pub use genere::{
    Bilan as BilanVu, Categorie as CategorieVue, Choix, Colonne, Compte as CompteVu, Detail, Fenetre, Fixe as FixeVue, Graduation,
    Objectif as ObjectifVu, Operation as OperationVue, PartDepense, Plafond, Pont, Theme,
};

pub const PAGES: [&str; 6] = ["mois", "comptes", "fixes", "budgets", "epargne", "graphiques"];
const JOURS: [&str; 7] = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];

#[derive(Default)]
struct Listes {
    categories: Rc<VecModel<CategorieVue>>,
    operations: Rc<VecModel<OperationVue>>,
    comptes: Rc<VecModel<Choix>>,
    cartes: Rc<VecModel<CompteVu>>,
    fixes: Rc<VecModel<FixeVue>>,
    plafonds: Rc<VecModel<Plafond>>,
    objectifs: Rc<VecModel<ObjectifVu>>,
    colonnes: Rc<VecModel<Colonne>>,
    graduations: Rc<VecModel<Graduation>>,
    repartition: Rc<VecModel<PartDepense>>,
}

pub struct Interface {
    pub fenetre: Fenetre,
    pub budget: RefCell<Budget>,
    mois: RefCell<String>,
    filtre: RefCell<String>,
    /// Opération ou virement de la fiche ouverte
    fiche: RefCell<String>,
    periode: Cell<i32>,
    message: Timer,
    listes: Listes,
    claude: Rc<Assistant>,
}

thread_local! {
    static ICI: RefCell<Weak<Interface>> = const { RefCell::new(Weak::new()) };
}

/// Une seconde demande d'ouverture : la fenêtre se signale, sur la page demandée s'il y en a une.
pub fn montrer(page: String) {
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(i) = ICI.with_borrow(Weak::upgrade) {
            i.aller(&page);
            smoky_socle::fenetre::demander_attention(i.fenetre.window());
        }
    });
}

/// Le montant et son « € » ne se séparent pas à la ligne.
fn e(centimes: i64) -> String {
    euros(centimes).replace(" €", "\u{a0}€")
}

fn signe(centimes: i64) -> String {
    euros_signe(centimes).replace(" €", "\u{a0}€")
}

fn teinte(rvb: u32) -> Color {
    Color::from_argb_encoded(0xFF00_0000 | rvb)
}

fn majuscule(t: &str) -> String {
    let mut c = t.chars();
    c.next().map(|p| p.to_uppercase().chain(c).collect()).unwrap_or_default()
}

fn s(n: usize) -> &'static str {
    if n > 1 { "s" } else { "" }
}

const MONTANT: &str = "Montant illisible : écris par exemple 12,50";
const DEPART: &str = "Solde de départ illisible : écris par exemple 150 ou -20,50";
const DEUX_COMPTES: &str = "Choisis deux comptes différents";

/// Message d'erreur : rien n'est fait, les champs restent.
type Geste = Result<(), String>;

impl Interface {
    pub fn nouvelle(budget: Budget) -> Result<Rc<Self>, slint::PlatformError> {
        let fenetre = Fenetre::new()?;
        let claude = Assistant::pour("Budget", &fenetre);
        let i = Rc::new(Interface {
            fenetre,
            mois: RefCell::new(budget.ce_mois()),
            budget: RefCell::new(budget),
            filtre: RefCell::default(),
            fiche: RefCell::default(),
            periode: Cell::new(6),
            message: Timer::default(),
            listes: Listes::default(),
            claude,
        });
        let theme = i.fenetre.global::<Theme>();
        theme.set_classique(police_classique());
        theme.set_calme(animations_reduites());
        let p = i.pont();
        let l = &i.listes;
        p.set_categories(ModelRc::from(l.categories.clone()));
        p.set_operations(ModelRc::from(l.operations.clone()));
        p.set_comptes(ModelRc::from(l.comptes.clone()));
        p.set_cartes_comptes(ModelRc::from(l.cartes.clone()));
        p.set_fixes(ModelRc::from(l.fixes.clone()));
        p.set_plafonds(ModelRc::from(l.plafonds.clone()));
        p.set_objectifs(ModelRc::from(l.objectifs.clone()));
        p.set_colonnes(ModelRc::from(l.colonnes.clone()));
        p.set_graduations(ModelRc::from(l.graduations.clone()));
        p.set_repartition(ModelRc::from(l.repartition.clone()));
        let choix = |l: &[(&str, u32)]| {
            let l: Vec<Choix> = l.iter().map(|(n, c)| Choix { id: (*n).into(), nom: (*n).into(), teinte: teinte(*c) }).collect();
            ModelRc::new(VecModel::from(l))
        };
        p.set_choix_depenses(choix(&DEPENSES));
        p.set_choix_revenus(choix(&REVENUS));
        i.brancher();
        ICI.set(Rc::downgrade(&i));

        let perdu = i.budget.borrow().perdu;
        let crees = i.budget.borrow_mut().appliquer_fixes();
        if crees > 0 {
            i.enregistrer("");
        } else {
            i.peindre();
        }
        if perdu {
            i.dire("Fichier de budget illisible : il sera gardé à côté, rien n'est effacé.");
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
        sur!(on_decaler_mois, |i, n| i.changer_mois(decaler(&i.mois.borrow().clone(), n)));
        sur!(on_ce_mois, |i| {
            let m = i.budget.borrow().ce_mois();
            i.changer_mois(m)
        });
        sur!(on_filtrer, |i, c| {
            i.filtre.replace(c.into());
            i.peindre()
        });
        sur!(on_choisir_periode, |i, n| i.choisir_periode(n));
        sur!(on_ouvrir, |i, id| i.ouvrir(&id));
        sur!(on_fermer, |i| i.pont().set_fiche("".into()));
        p.on_compte_valide(|id, l| if l.iter().any(|c| c.id == id) { id } else { l.row_data(0).map(|c| c.id).unwrap_or_default() });
        p.on_categorie_valide(|c, defaut, l| if l.iter().any(|x| x.id == c) { c } else { defaut_de(&l, defaut) });
        sur!(on_ajouter, |i, r, m, c, t, k| i.geste(i.ajouter(r, &m, &c, &t, &k)));
        sur!(on_corriger, |i, r, m, c, t, d, k| i.geste(i.corriger(r, &m, &c, &t, &d, &k)));
        sur!(on_supprimer, |i| i.supprimer());
        sur!(on_virer, |i, de, vers, m, t| i.geste(i.virer(&de, &vers, &m, &t)));
        sur!(on_corriger_virement, |i, de, vers, m, t| i.geste(i.corriger_virement(&de, &vers, &m, &t)));
        sur!(on_ajouter_fixe, |i, r, m, c, t, j, k| i.geste(i.ajouter_fixe(r, &m, &c, &t, j, &k)));
        sur!(on_arreter_fixe, |i, id| {
            if i.budget.borrow_mut().arreter_fixe(&id) {
                i.enregistrer("Arrêté à partir du mois prochain");
            }
        });
        sur!(on_plafonner, |i, c, m| {
            i.geste(i.plafonner(&c, &m));
        });
        sur!(on_ajouter_compte, |i, n, d| i.geste(i.ajouter_compte(&n, &d)));
        sur!(on_corriger_compte, |i, id, n, d| i.geste(i.corriger_compte(&id, &n, &d)));
        sur!(on_supprimer_compte, |i, id| {
            i.geste(i.supprimer_compte(&id));
        });
        sur!(on_ajouter_objectif, |i, n, v, l, d| i.geste(i.ajouter_objectif(&n, &v, &l, &d)));
        sur!(on_bouger_objectif, |i, id, m, retrait| i.geste(i.bouger_objectif(&id, &m, retrait)));
        sur!(on_supprimer_objectif, |i, id| {
            let nom = i.budget.borrow().objectif(&id).map(|g| g.nom.clone());
            if let Some(nom) = nom.filter(|_| i.budget.borrow_mut().supprimer_objectif(&id)) {
                i.enregistrer(&format!("Objectif « {nom} » supprimé"));
            }
        });
        sur!(on_exporter, |i, tout, virements| i.exporter(tout, virements));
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
        let r = self.budget.borrow_mut().enregistrer();
        match r {
            Err(err) => self.dire(&format!("Enregistrement impossible : {err}")),
            Ok(()) if !texte.is_empty() => self.dire(texte),
            _ => {}
        }
        self.peindre();
    }

    fn geste(&self, r: Geste) -> bool {
        if let Err(e) = &r {
            self.dire(e);
        }
        r.is_ok()
    }

    // ---------------------------------------------------------------- navigation

    pub fn aller(&self, page: &str) {
        if PAGES.contains(&page) {
            self.pont().set_page(page.into());
        }
    }

    pub fn changer_mois(&self, mois: String) {
        self.mois.replace(mois);
        self.peindre();
    }

    pub fn choisir_periode(&self, n: i32) {
        self.periode.set(if n == 12 { 12 } else { 6 });
        self.peindre();
    }

    pub fn ouvrir(&self, id: &str) {
        let b = self.budget.borrow();
        let p = self.pont();
        let d = if let Some(o) = b.operation(id) {
            p.set_detail(Detail {
                revenu: o.revenu(),
                categorie: o.categorie.as_str().into(),
                montant: euros_nus(o.montant).into(),
                libelle: o.libelle.as_str().into(),
                date: jour_texte(&o.date).into(),
                compte: b.compte_de(o).into(),
                fixe: !o.fixe.is_empty(),
                ..Default::default()
            });
            "operation"
        } else if let Some(t) = b.virement(id) {
            let quand = Jour::lire(&t.date).map(|d| format!("le {} {} {}", d.jour, MOIS[d.mois as usize - 1], d.an));
            p.set_detail(Detail {
                montant: euros_nus(t.montant).into(),
                libelle: t.libelle.as_str().into(),
                compte: t.de.as_str().into(),
                vers: t.vers.as_str().into(),
                quand: quand.unwrap_or_default().into(),
                ..Default::default()
            });
            "virement"
        } else if id == "export" {
            "export"
        } else {
            return;
        };
        self.fiche.replace(id.into());
        p.set_fiche(d.into());
    }

    // ---------------------------------------------------------------- opérations

    fn compte_ou_principal(&self, id: &str) -> String {
        self.budget.borrow().compte(id).map_or(PRINCIPAL, |c| &c.id).to_string()
    }

    fn ajouter(&self, revenu: bool, montant: &str, categorie: &str, libelle: &str, compte: &str) -> Geste {
        let compte = self.compte_ou_principal(compte);
        let centimes = lire_montant(montant).ok_or(MONTANT)?;
        let mut b = self.budget.borrow_mut();
        let mois = self.mois.borrow().clone();
        let jour = if mois == b.ce_mois() { b.aujourdhui().to_string() } else { mois + "-01" };
        let genre = if revenu { REVENU } else { DEPENSE };
        b.ajouter(genre, centimes, categorie, libelle, &jour, &compte).map_err(|_| "Date illisible")?;
        b.dernier_compte = compte;
        drop(b);
        self.enregistrer(&format!("{} de {} ajouté{}", if revenu { "Revenu" } else { "Dépense" }, e(centimes), if revenu { "" } else { "e" }));
        Ok(())
    }

    fn corriger(&self, revenu: bool, montant: &str, categorie: &str, libelle: &str, date: &str, compte: &str) -> Geste {
        let id = self.fiche.borrow().clone();
        let (vieille, fixe) = self.budget.borrow().operation(&id).map(|o| (o.date.clone(), !o.fixe.is_empty())).ok_or("Cette opération n'existe plus")?;
        let centimes = lire_montant(montant).ok_or(MONTANT)?;
        let annee = Jour::lire(&vieille).map_or(self.budget.borrow().aujourdhui().an, |j| j.an);
        let jour = lire_jour(date, annee).ok_or("Date illisible : écris par exemple 03/12/2026")?;
        let vieux_mois = vieille.get(..7).unwrap_or_default();
        if fixe && &jour[..7] != vieux_mois {
            return Err(format!("Opération d'une dépense fixe : elle reste en {}", mois_long(vieux_mois)));
        }
        let compte = self.compte_ou_principal(compte);
        let genre = if revenu { REVENU } else { DEPENSE };
        let r = self.budget.borrow_mut().corriger(&id, genre, centimes, categorie, libelle, &jour, &compte);
        r.map_err(|_| "Opération refusée")?;
        let ailleurs = if jour[..7] == **self.mois.borrow() { String::new() } else { format!(" (déplacée en {})", mois_long(&jour[..7])) };
        let (nom, accord) = if revenu { ("Revenu", "") } else { ("Dépense", "e") };
        self.enregistrer(&format!("{nom} de {} enregistré{accord}{ailleurs}", e(centimes)));
        Ok(())
    }

    fn supprimer(&self) {
        let id = self.fiche.borrow().clone();
        let mut b = self.budget.borrow_mut();
        let virement = b.virement(&id).is_some();
        let fixe = b.operation(&id).filter(|o| !o.fixe.is_empty()).map(|o| mois_long(o.mois()));
        let fait = b.supprimer(&id);
        drop(b);
        self.pont().set_fiche("".into());
        if fait {
            let suite = fixe.map(|m| format!(" : elle ne reviendra pas en {m}")).unwrap_or_default();
            self.enregistrer(&(if virement { "Virement supprimé" } else { "Opération supprimée" }.to_string() + &suite));
        }
    }

    fn virement_lu(&self, de: &str, vers: &str, montant: &str) -> Result<i64, String> {
        if de == vers {
            return Err(DEUX_COMPTES.into());
        }
        let b = self.budget.borrow();
        if b.compte(de).is_none() || b.compte(vers).is_none() {
            return Err("Choisis le compte de départ et celui d'arrivée".into());
        }
        lire_montant(montant).ok_or_else(|| "Montant illisible : écris par exemple 50".into())
    }

    fn virer(&self, de: &str, vers: &str, montant: &str, libelle: &str) -> Geste {
        let centimes = self.virement_lu(de, vers, montant)?;
        self.budget.borrow_mut().virer(de, vers, centimes, libelle).map_err(|_| DEUX_COMPTES)?;
        let noms = self.noms(de, vers);
        self.enregistrer(&format!("Virement de {} : {noms}", e(centimes)));
        Ok(())
    }

    fn corriger_virement(&self, de: &str, vers: &str, montant: &str, libelle: &str) -> Geste {
        let id = self.fiche.borrow().clone();
        self.budget.borrow().virement(&id).ok_or("Ce virement n'existe plus")?;
        let centimes = self.virement_lu(de, vers, montant)?;
        self.budget.borrow_mut().corriger_virement(&id, de, vers, centimes, libelle).map_err(|_| DEUX_COMPTES)?;
        let noms = self.noms(de, vers);
        self.enregistrer(&format!("Virement de {} enregistré : {noms}", e(centimes)));
        Ok(())
    }

    fn noms(&self, de: &str, vers: &str) -> String {
        let b = self.budget.borrow();
        format!("{} → {}", b.nom_compte(de), b.nom_compte(vers))
    }

    // ---------------------------------------------------------------- dépenses fixes, budgets

    fn ajouter_fixe(&self, revenu: bool, montant: &str, categorie: &str, libelle: &str, jour: i32, compte: &str) -> Geste {
        let compte = self.compte_ou_principal(compte);
        let centimes = lire_montant(montant).ok_or("Montant illisible : écris par exemple 450")?;
        let mut b = self.budget.borrow_mut();
        let genre = if revenu { REVENU } else { DEPENSE };
        b.ajouter_fixe(libelle, centimes, genre, categorie, jour as i64, &compte).map_err(|_| MONTANT)?;
        let deja = b.appliquer_fixes() > 0;
        drop(b);
        self.enregistrer(&format!("Ajouté : chaque mois le {jour}{}", if deja { " (déjà compté ce mois-ci)" } else { "" }));
        Ok(())
    }

    fn plafonner(&self, categorie: &str, montant: &str) -> Geste {
        if montant.trim().is_empty() {
            self.budget.borrow_mut().budgets.shift_remove(categorie);
        } else {
            let centimes = lire_montant(montant).ok_or("Montant illisible")?;
            self.budget.borrow_mut().budgets.insert(categorie.into(), centimes.into());
        }
        self.enregistrer("");
        Ok(())
    }

    // ---------------------------------------------------------------- comptes

    fn ajouter_compte(&self, nom: &str, depart: &str) -> Geste {
        let depart = lire_signe(depart).ok_or(DEPART)?;
        let r = self.budget.borrow_mut().ajouter_compte(nom, depart);
        let id = r.map_err(|e| nom_refuse(e, nom, "Donne un nom au compte : Livret A, espèces…"))?;
        let t = format!("Compte « {} » créé", self.budget.borrow().nom_compte(&id));
        self.enregistrer(&t);
        Ok(())
    }

    fn corriger_compte(&self, id: &str, nom: &str, depart: &str) -> Geste {
        let depart = lire_signe(depart).ok_or(DEPART)?;
        let r = self.budget.borrow_mut().corriger_compte(id, nom, depart);
        r.map_err(|e| nom_refuse(e, nom, "Le nom du compte ne peut pas être vide"))?;
        let t = format!("Compte « {} » enregistré", self.budget.borrow().nom_compte(id));
        self.enregistrer(&t);
        Ok(())
    }

    fn supprimer_compte(&self, id: &str) -> Geste {
        let mut b = self.budget.borrow_mut();
        let nom = b.compte(id).ok_or("Ce compte n'existe plus")?.nom.clone();
        let (n, fixes) = b.usage(id);
        match b.supprimer_compte(id) {
            Err(Refus::Principal) => return Err(format!("« {nom} » est le compte principal : il ne se supprime pas")),
            Err(_) => {
                let ops = (n > 0).then(|| format!("{n} opération{}", s(n)));
                let f = (fixes > 0).then(|| format!("{fixes} dépense{} fixe{}", s(fixes), s(fixes)));
                let reste = ops.into_iter().chain(f).collect::<Vec<_>>().join(" et ");
                let ou = if fixes > 0 { " ou arrête-les" } else { "" };
                return Err(format!("Impossible de supprimer « {nom} » : il a encore {reste}, supprime-les{ou} d'abord"));
            }
            Ok(()) => {}
        }
        drop(b);
        self.enregistrer(&format!("Compte « {nom} » supprimé"));
        Ok(())
    }

    // ---------------------------------------------------------------- épargne

    fn ajouter_objectif(&self, nom: &str, vise: &str, limite: &str, deja: &str) -> Geste {
        if nom.trim().is_empty() {
            return Err("Donne un nom à l'objectif : vacances, permis, ordinateur…".into());
        }
        let vise = lire_montant(vise).ok_or("Montant visé illisible : écris par exemple 1 200")?;
        if !limite.trim().is_empty() {
            lire_mois(limite).ok_or("Date limite illisible : écris par exemple 2027-06 ou 06/2027")?;
        }
        let deja = match deja.trim() {
            "" => 0,
            d => lire_montant(d).ok_or("Montant déjà mis de côté illisible : écris par exemple 150")?,
        };
        self.budget.borrow_mut().ajouter_objectif(nom, vise, limite.trim(), deja).map_err(|_| "Objectif refusé")?;
        self.enregistrer(&format!("Objectif « {} » créé : {}", nom.trim(), e(vise)));
        Ok(())
    }

    fn bouger_objectif(&self, id: &str, montant: &str, retrait: bool) -> Geste {
        let centimes = lire_montant(montant).ok_or("Montant illisible : écris par exemple 50")?;
        let mut b = self.budget.borrow_mut();
        let (nom, cote, avant) = b.objectif(id).map(|g| (g.nom.clone(), g.cote(), g.atteint())).ok_or("Cet objectif n'existe plus")?;
        let t = if retrait {
            b.retirer(id, centimes).map_err(|_| format!("Impossible : il n'y a que {} de côté pour « {nom} »", e(cote)))?;
            format!("{} retiré de « {nom} »", e(centimes))
        } else {
            b.verser(id, centimes).map_err(|_| "Versement refusé")?;
            let atteint = !avant && b.objectif(id).is_some_and(Objectif::atteint);
            if atteint { format!("Objectif « {nom} » atteint !") } else { format!("{} mis de côté pour « {nom} »", e(centimes)) }
        };
        drop(b);
        self.enregistrer(&t);
        Ok(())
    }

    // ---------------------------------------------------------------- export

    fn exporter(&self, tout: bool, virements: bool) -> bool {
        let b = self.budget.borrow();
        let mois = self.mois.borrow().clone();
        let nom = if tout { format!("budget-tout-{}.csv", b.aujourdhui()) } else { format!("budget-{mois}.csv") };
        let p = documents().join(nom);
        let r = ecrire_export(&p, &b.csv((!tout).then_some(mois.as_str()), virements));
        match &r {
            Ok(()) => self.dire(&format!("Exporté : {}", p.display())),
            Err(err) => self.dire(&format!("Export impossible : {err}")),
        }
        r.is_ok()
    }

    // ---------------------------------------------------------------- affichage

    pub fn peindre(&self) {
        let b = self.budget.borrow();
        let p = self.pont();
        let t = self.fenetre.global::<Theme>();
        let l = &self.listes;
        let mois = self.mois.borrow().clone();
        p.set_mois(majuscule(&mois_long(&mois)).into());
        p.set_mois_courant(mois == b.ce_mois());

        // comptes d'abord : les choix en dépendent
        accorder(&l.comptes, b.comptes.iter().map(|c| Choix { id: c.id.as_str().into(), nom: c.nom.as_str().into(), teinte: t.get_glacier() }).collect());
        let plusieurs = b.comptes.len() > 1;
        p.set_plusieurs_comptes(plusieurs);
        p.set_dernier_compte(b.dernier_compte.as_str().into());
        if b.compte(&self.filtre.borrow()).is_none() {
            self.filtre.take();
        }
        let filtre = self.filtre.borrow().clone();
        p.set_filtre(filtre.as_str().into());
        let cartes = b.comptes.iter().map(|c| {
            let (solde, (n, fixes)) = (b.solde(&c.id), b.usage(&c.id));
            let mut infos: Vec<String> = vec![];
            if c.id == PRINCIPAL {
                infos.push("Compte principal".into());
            }
            infos.push(if n == 0 { "aucune opération".into() } else { format!("{n} opération{}", s(n)) });
            if fixes > 0 {
                infos.push(format!("{fixes} fixe{}", s(fixes)));
            }
            infos.push(format!("départ\u{a0}{}", e(c.depart)));
            CompteVu {
                id: c.id.as_str().into(),
                nom: c.nom.as_str().into(),
                solde: e(solde).into(),
                negatif: solde < 0,
                principal: c.id == PRINCIPAL,
                infos: infos.join(" · ").into(),
                depart: if c.depart == 0 { "".into() } else { euros_nus(c.depart).into() },
            }
        });
        accorder(&l.cartes, cartes.collect());
        p.set_total(e(b.solde_total()).into());
        p.set_total_negatif(b.solde_total() < 0);

        self.peindre_mois(&b, &mois, (!filtre.is_empty()).then_some(&filtre), plusieurs);

        let mut fixes = b.fixes_actives();
        fixes.sort_by_key(|f| (f.genre != REVENU, f.jour));
        let fixes = fixes.into_iter().map(|f| {
            let compte = if plusieurs { format!(" · {}", b.nom_compte(b.compte_de_fixe(f))) } else { String::new() };
            let revenu = f.genre == REVENU;
            FixeVue {
                id: f.id.as_str().into(),
                libelle: f.libelle.as_str().into(),
                detail: format!("le {} · {}{compte}", f.jour, f.categorie).into(),
                jour: f.jour as i32,
                montant: signe(if revenu { f.montant } else { -f.montant }).into(),
                teinte: teinte(couleur(&f.categorie)),
                encre: if revenu { t.get_mint() } else { t.get_ink() },
            }
        });
        accorder(&l.fixes, fixes.collect());
        let plafonds = DEPENSES.iter().map(|(nom, c)| Plafond {
            nom: (*nom).into(),
            valeur: if b.budget(nom) == 0 { "".into() } else { euros_nus(b.budget(nom)).into() },
            teinte: teinte(*c),
        });
        accorder(&l.plafonds, plafonds.collect());

        accorder(&l.objectifs, b.objectifs_tries().into_iter().map(|g| objectif(&b, g)).collect());
        let etats: Vec<Avancement> = b.objectifs.iter().map(|g| b.avancement(g)).collect();
        p.set_epargne(e(etats.iter().map(|a| a.cote).sum()).into());
        p.set_epargne_par_mois(e(etats.iter().filter(|a| !a.depasse).map(|a| a.par_mois).sum()).into());

        self.peindre_graphiques(&b, &mois);
    }

    fn peindre_mois(&self, b: &Budget, mois: &str, filtre: Option<&str>, plusieurs: bool) {
        let p = self.pont();
        let t = self.fenetre.global::<Theme>();
        let x = b.bilan(mois);
        p.set_bilan(BilanVu {
            reste: e(x.reste).into(),
            manque: x.reste < 0,
            avec_budget: x.budget > 0,
            budget: e(x.budget).into(),
            part: if x.budget > 0 { x.depenses as f32 / x.budget as f32 } else { 0.0 },
            par_jour: e(x.par_jour).into(),
            jours: x.jours as i32,
            a_venir: if x.a_venir > 0 { e(x.a_venir).into() } else { "".into() },
            revenus: e(x.revenus).into(),
            depenses: e(x.depenses).into(),
            solde: signe(x.revenus - x.depenses).into(),
            solde_negatif: x.revenus < x.depenses,
        });
        let categories = x.categories.iter().map(|c| CategorieVue {
            nom: c.nom.into(),
            montant: if c.budget > 0 { format!("{} / {}", e(c.depense), e(c.budget)) } else { e(c.depense) }.into(),
            teinte: teinte(c.couleur),
            part: if c.budget > 0 { c.depense as f32 / c.budget as f32 } else { 1.0 },
            depasse: c.budget > 0 && c.depense > c.budget,
        });
        accorder(&self.listes.categories, categories.collect());

        let mut lignes: Vec<(&str, &str, OperationVue)> = vec![];
        for o in b.operations_du_mois(mois, filtre) {
            let compte = if plusieurs && filtre.is_none() { format!(" · {}", b.nom_compte(b.compte_de(o))) } else { String::new() };
            let libelle = if o.libelle.is_empty() { &o.categorie } else { &o.libelle };
            let ligne = OperationVue {
                id: o.id.as_str().into(),
                jour: Default::default(),
                libelle: format!("{libelle}{}", if o.fixe.is_empty() { "" } else { "  ·  fixe" }).into(),
                detail: format!("{}{compte}", o.categorie).into(),
                montant: signe(o.signe()).into(),
                teinte: teinte(couleur(&o.categorie)),
                encre: if o.revenu() { t.get_mint() } else { t.get_ink() },
            };
            lignes.push((&o.date, &o.id, ligne));
        }
        for v in b.virements_du_mois(mois, filtre) {
            let montant = match filtre {
                None => e(v.montant), // sans signe : l'argent reste à toi
                Some(c) => signe(if v.vers == c { v.montant } else { -v.montant }),
            };
            let note = if v.libelle.is_empty() { String::new() } else { format!(" : {}", v.libelle) };
            let ligne = OperationVue {
                id: v.id.as_str().into(),
                jour: Default::default(),
                libelle: format!("Virement{note}").into(),
                detail: format!("{} → {}", b.nom_compte(&v.de), b.nom_compte(&v.vers)).into(),
                montant: montant.into(),
                teinte: t.get_glacier(),
                encre: t.get_glacier(),
            };
            lignes.push((&v.date, &v.id, ligne));
        }
        lignes.sort_by(|a, b| (b.0, b.1).cmp(&(a.0, a.1)));
        let mut dernier = "";
        for (date, _, ligne) in &mut lignes {
            if *date != dernier {
                ligne.jour = Jour::lire(date).map(|d| format!("{} {}", JOURS[d.semaine()], d.jour)).unwrap_or_default().into();
                dernier = date;
            }
        }
        accorder(&self.listes.operations, lignes.into_iter().map(|l| l.2).collect());
    }

    fn peindre_graphiques(&self, b: &Budget, mois: &str) {
        let p = self.pont();
        let n = self.periode.get();
        p.set_periode(n);
        let plage = format!("{} – {}", mois_court(&decaler(mois, 1 - n)), mois_court(mois));
        p.set_plage(plage.as_str().into());
        let totaux = b.totaux(mois, n);
        let (haut, pas) = echelle(totaux.iter().map(|x| x.1.max(x.2)).max().unwrap_or(0));
        let part = |v: i64| v as f32 / haut as f32;
        let colonnes = totaux.iter().enumerate().map(|(i, (cle, revenus, depenses))| {
            let (an, m) = lire_cle(cle).unwrap_or((0, 1));
            Colonne {
                court: MOIS_COURTS[m as usize - 1].into(),
                annee: if i == 0 || m == 1 { an.to_string().into() } else { SharedString::default() },
                long: majuscule(&mois_long(cle)).into(),
                part_revenus: part(*revenus),
                part_depenses: part(*depenses),
                revenus: e(*revenus).into(),
                depenses: e(*depenses).into(),
                solde: signe(revenus - depenses).into(),
                negatif: revenus < depenses,
            }
        });
        accorder(&self.listes.colonnes, colonnes.collect());
        // après un changement : le mois affiché
        p.set_colonne(n - 1);
        let vide = totaux.iter().all(|x| x.1 == 0 && x.2 == 0);
        let graduations: Vec<Graduation> = if vide {
            vec![]
        } else {
            (0..=haut / pas).map(|k| Graduation { part: part(k * pas), texte: euros_ronds(k * pas).replace(" €", "\u{a0}€").into() }).collect()
        };
        p.set_graduation_large(graduations.iter().map(|g| g.texte.clone()).max_by_key(|t| t.chars().count()).unwrap_or_default());
        accorder(&self.listes.graduations, graduations);

        let r = b.repartition(mois, n);
        let total: i64 = r.iter().map(|c| c.total).sum();
        p.set_repartition_texte(
            if r.is_empty() {
                format!("Aucune dépense de {plage}.")
            } else {
                format!("{plage} : {} en tout, ≈ {} par mois", e(total), e(total / n as i64))
            }
            .into(),
        );
        p.set_repartition_large(r.first().map(|c| e(c.total)).unwrap_or_default().into());
        let parts = r.iter().map(|c| PartDepense {
            nom: c.nom.as_str().into(),
            teinte: teinte(couleur(&c.nom)),
            montant: e(c.total).into(),
            pourcent: format!("{}\u{a0}%", c.pourcent).into(),
            fraction: c.total as f32 / total as f32,
        });
        accorder(&self.listes.repartition, parts.collect());
    }
}

fn defaut_de(l: &ModelRc<Choix>, defaut: SharedString) -> SharedString {
    // « Courses » n'est pas un revenu ; une catégorie inconnue donnée comme défaut est gardée
    let connue = |n: &str| DEPENSES.iter().chain(&REVENUS).any(|c| c.0 == n);
    if l.iter().any(|x| x.id == defaut) || !connue(&defaut) && !defaut.is_empty() { defaut } else { l.row_data(0).map(|c| c.id).unwrap_or_default() }
}

fn nom_refuse(r: Refus, nom: &str, vide: &str) -> String {
    match r {
        Refus::NomVide => vide.into(),
        Refus::NomPris => format!("Un compte s'appelle déjà « {} »", nom.split_whitespace().collect::<Vec<_>>().join(" ")),
        _ => "Ce compte n'existe plus".into(),
    }
}

fn objectif(b: &Budget, g: &Objectif) -> ObjectifVu {
    let a = b.avancement(g);
    let fin = mois_long(&g.limite);
    let conseil = if a.atteint {
        let avance = a.cote - g.vise;
        if avance > 0 { format!("Objectif atteint, avec {} d'avance", e(avance)) } else { "Objectif atteint".into() }
    } else if a.depasse {
        format!("Date limite dépassée ({fin}) : il manque encore {}", e(a.reste))
    } else if a.mois == 1 {
        format!("Encore {} à mettre de côté d'ici fin {fin}", e(a.reste))
    } else if a.mois > 0 {
        format!("Encore {} : {} par mois jusqu'à fin {fin} ({} mois)", e(a.reste), e(a.par_mois), a.mois)
    } else {
        format!("Encore {} à mettre de côté, sans date limite", e(a.reste))
    };
    ObjectifVu {
        id: g.id.as_str().into(),
        nom: g.nom.as_str().into(),
        avancement: format!("{} sur {}", e(a.cote), e(g.vise)).into(),
        pourcent: format!("{}\u{a0}%", a.pourcent).into(),
        part: (a.cote as f32 / g.vise.max(1) as f32).min(1.0),
        atteint: a.atteint,
        depasse: a.depasse,
        conseil: conseil.into(),
        a_retirer: a.cote > 0,
    }
}

/// Le dossier Documents choisi dans les réglages (`~/.config/user-dirs.dirs`)
fn documents() -> PathBuf {
    let maison = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
    let config = std::env::var_os("XDG_CONFIG_HOME").map_or_else(|| maison.join(".config"), PathBuf::from);
    let t = fs::read_to_string(config.join("user-dirs.dirs")).unwrap_or_default();
    let choisi = t.lines().find_map(|l| l.trim().strip_prefix("XDG_DOCUMENTS_DIR=")).map(|v| v.trim().trim_matches('"'));
    match choisi {
        Some(d) if d.starts_with('/') => d.into(),
        Some(d) if d.starts_with("$HOME/") => maison.join(&d[6..]),
        _ => maison.join("Documents"),
    }
}

/// Disque plein : l'export précédent reste entier. BOM : accents corrects dans Excel.
fn ecrire_export(p: &std::path::Path, t: &str) -> io::Result<()> {
    let dossier = p.parent().unwrap_or(p);
    fs::create_dir_all(dossier)?;
    let tmp = dossier.join(format!(".{}.tmp", p.file_name().unwrap_or_default().to_string_lossy()));
    let r = fs::write(&tmp, format!("\u{feff}{t}")).and_then(|()| fs::rename(&tmp, p));
    if r.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    r
}
