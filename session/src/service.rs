//! Le service de session (smoky-notify.service). Entre deux états il dort : le noyau le réveille quand smokyd remplace
//! /run/smoky/state.json, donc en même temps que lui et sans retard, ou à l'heure exacte d'un cours ou d'un rappel.
//!
//! - XG Mobile branché mais pas activé → fenêtre SMOKY « Passer en BEAST » (à défaut, notification avec boutons) ; en « Ne pas
//!   déranger », seulement une ligne dans l'historique.
//! - Arrivée en BEAST, BEAST relâché sur batterie, mise à jour prête, retour arrière : un avis, dit une fois (avis.rs).
//! - Fond, thème et écran de verrouillage suivent le mode ; 60 Hz et effets allégés sur batterie ; indexation en pause (bureau.rs).
//! - En jeu, en cours, au vidéoprojecteur : silence, son, tâches de fond (auto.rs).
//! - Ventilateur arrêté à chaud, sauvegarde trop vieille, erreurs de disque (alertes.rs).
//! - Rappels de cours, partiels et devoirs de SMOKY PLANNER (rappels.rs), et l'heure de relire ce qui vient du réseau (actualiser.rs).
//!
//! La batterie basse est annoncée par Plasma (PowerDevil), pas ici : jamais deux avis.

use crate::alertes::{self, Chaleur, RappelSauvegarde};
use crate::auto::{Auto, Ecrans};
use crate::avis::{self, Avis, Message};
use crate::bureau::{self, Taux};
use crate::commande::a_part;
use crate::ecrit::{self, nombre};
use crate::emploi::{self, Emploi};
use crate::guetteur::Guetteur;
use crate::reseau::Reseau;
use crate::silence::Plasma;
use crate::temps::{Quand, iso_jour, maintenant, monotone};
use crate::{actualiser, rappels};
use smokyd::json::Val;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

/// Essais de l'écran après un échec (KWin pas prêt au réveil)
const ESSAIS_ECRAN: u32 = 5;
/// s entre la fin du silence et le rappel qui l'a fait lever : Plasma a le temps de voir notre connexion fermée
const APRES_SILENCE: f64 = 0.3;

struct Service {
    avis: Avis,
    auto: Auto,
    chaleur: Chaleur,
    sauvegarde: RappelSauvegarde,
    emploi: Emploi,
    envoyes: rappels::Envoyes,
    planner: actualiser::Planner,
    campus: actualiser::Campus,
    reseau: Reseau,
    /// question du XG Mobile affichée
    question: Arc<AtomicBool>,
    dernier_avis: Option<String>,
    dernier_mode: Option<String>,
    /// (mode, secteur ?) : la fréquence suit le branchement, pas seulement le mode
    alimentation: Option<(String, bool)>,
    dernier_jeu: bool,
    taux: Taux,
    /// essais restants pour l'écran, et pas avant (horloge monotone)
    encore: (u32, f64),
    pc_eteint: bool,
}

pub fn servir() -> ! {
    // SAFETY : un seul tas pour tous les fils ; sans ça, la glibc en crée un par question posée.
    unsafe { libc::mallopt(libc::M_ARENA_MAX, 1) };
    let mut s = Service {
        avis: Avis::new(),
        auto: Auto::new(monotone(), Box::new(Plasma::default())),
        chaleur: Chaleur::new(),
        sauvegarde: RappelSauvegarde::new(monotone()),
        emploi: Emploi::default(),
        envoyes: rappels::lire(),
        planner: Default::default(),
        campus: Default::default(),
        reseau: Reseau::default(),
        question: Arc::default(),
        dernier_avis: None,
        dernier_mode: None,
        alimentation: None,
        dernier_jeu: false,
        taux: Taux::Choix,
        encore: (0, 0.0),
        pc_eteint: false,
    };
    let mut guetteur = Guetteur::new(ecrit::run().join("state.json"), vec![ecrit::config().join("smoky"), emploi::dossier()], vec![Ecrans::fichier()]);
    loop {
        guetteur.armer();
        let echeance = s.passer();
        guetteur.attendre(echeance);
    }
}

impl Service {
    /// Un passage ; rend les secondes jusqu'à la prochaine échéance.
    fn passer(&mut self) -> Option<f64> {
        self.mises_a_jour();
        let e = ecrit::objet(&ecrit::run().join("state.json"));
        let etat = (!e.is_empty()).then_some(Val::Objet(e));
        if let Some(e) = &etat {
            self.avis_du_mode(e);
        }
        let en_jeu = self.auto.jeu;
        if let Some(age) = self.sauvegarde.passer(monotone(), || en_jeu || avis::ne_pas_deranger()) {
            a_part(move || alertes::sauvegarde(age));
        }
        if let Some(d) = alertes::erreurs_disque() {
            a_part(move || alertes::disque(d));
        }
        let n = if ecrit::var("SMOKY_PLANNER_NOW").is_some() { emploi::heure() } else { maintenant() };
        self.emploi.relire(n);
        let mode = etat.as_ref().and_then(|e| e.get("mode")).and_then(Val::texte).filter(|m| !m.is_empty()).map(str::to_string);
        if let Some(m) = mode.as_deref().filter(|m| self.dernier_mode.as_deref() != Some(m)) {
            bureau::fond(m);
            bureau::theme(m);
            bureau::verrouillage(m);
        }
        let echeance = self.auto.passer(etat.as_ref(), &self.emploi, monotone(), n);
        if let (Some(e), Some(m)) = (&etat, &mode) {
            self.accorder(m, e.get("on_ac").is_some_and(Val::vrai));
        }
        if let Some(e) = &etat {
            self.dernier_avis = e.get("hint").and_then(Val::texte).map(str::to_string);
            self.dernier_mode = mode;
        }
        [echeance, self.rappeler(n)].into_iter().flatten().min_by(f64::total_cmp)
    }

    /// Fichiers des mises à jour : /run/smoky/update.json et sante.json
    fn mises_a_jour(&mut self) {
        let m = Val::Objet(ecrit::objet(&ecrit::run().join("update.json")));
        let empreinte = ecrit::texte(m.get("staged").and_then(|s| s.get("digest")));
        if m.get("state").and_then(Val::texte) == Some("ready") && !empreinte.is_empty()
            && self.avis.nouveau("maj", ecrit::t(format!("{empreinte} {}", avis::tranche(m.get("since"), 3)))) {
            a_part(avis::proposer_mise_a_jour);
        }
        let s = Val::Objet(ecrit::objet(&ecrit::run().join("sante.json")));
        if s.get("state").and_then(Val::texte) == Some("retour") {
            let rate = Some(ecrit::texte(s.get("rate"))).filter(|r| !r.is_empty()).unwrap_or_else(|| "?".into());
            // chaque jour tant que Smoky n'a pas choisi : d'ici là, aucune mise à jour n'est préparée
            if self.avis.nouveau("retour", ecrit::t(format!("{rate} {}", iso_jour(maintenant().jour())))) {
                a_part(avis::dire_retour_arriere);
            }
        }
    }

    fn avis_du_mode(&mut self, e: &Val) {
        let t = monotone();
        let hint = e.get("hint").and_then(Val::texte);
        let beast = e.get("mode").and_then(Val::texte) == Some("BEAST");
        let xg = hint == Some("xg_detected");
        if self.avis.debut("xg", Some(xg), t) && !self.question.swap(true, Ordering::SeqCst) {
            let q = self.question.clone();
            a_part(move || {
                avis::proposer_beast();
                q.store(false, Ordering::SeqCst);
            });
        }
        if beast {
            self.avis.oublier("relache"); // choisi de nouveau : le prochain arrêt sera annoncé
        }
        // smokyd ne publie qu'un avis à la fois : « XG Mobile détecté » cache « BEAST relâché » sans y mettre fin
        let relache = avis::beast_relache(hint, self.dernier_avis.as_deref(), e);
        if self.avis.debut("relache", (!xg).then_some(hint == Some("beast_released")), t) && let Some(m) = relache {
            a_part(move || { m.envoyer(); });
        }
        // au démarrage de la session, un BEAST choisi à la main est déjà connu : seul le XG Mobile est annoncé
        if self.avis.debut("beast", Some(beast), t) && (self.dernier_mode.is_some() || ecrit::plein(e.get("egpu_enabled"))) {
            let m = avis::beast(e);
            a_part(move || { m.envoyer(); });
        }
        if let Some(temp) = self.chaleur.passer(e, &mut self.avis, t) {
            a_part(move || alertes::ventilateur(temp));
        }
    }

    /// L'écran, les effets et l'indexation suivent le mode, le chargeur et le jeu.
    fn accorder(&mut self, mode: &str, secteur: bool) {
        let jeu = self.auto.jeu;
        let (debut_jeu, fin_jeu) = (jeu && !self.dernier_jeu, self.dernier_jeu && !jeu);
        let avant = self.alimentation.as_ref().map(|a| a.1);
        let change = self.alimentation.as_ref().is_none_or(|a| (a.0.as_str(), a.1) != (mode, secteur));
        // projecteur débranché : l'écran du PC, éteint jusque-là, n'avait pas pu suivre le chargeur
        let rallume = self.pc_eteint && !self.auto.ecrans.pc_eteint;
        self.pc_eteint = self.auto.ecrans.pc_eteint;
        let t = monotone();
        let attente = nombre("SMOKY_NOTIFY_ECRAN", 10.0);
        // en jeu : 120 Hz est déjà le taux sur secteur ; seulement un nouvel essai s'il n'avait pas pu être posé
        if change || (debut_jeu && secteur && !matches!(self.taux, Taux::Pose(_))) || (rallume && self.taux == Taux::Echec) {
            self.taux = bureau::frequence(mode, secteur);
            self.encore = (ESSAIS_ECRAN, monotone() + attente);
            if change {
                bureau::effets(mode, secteur);
            }
        } else if self.taux == Taux::Echec && self.encore.0 > 0 && t >= self.encore.1 {
            // chargeur retiré pendant la veille : au réveil, KWin n'est pas toujours prêt. Sans nouvel essai, l'écran resterait à
            // 120 Hz sur batterie. Seulement quand smokyd écrit : aucun réveil en plus.
            self.taux = bureau::frequence(mode, secteur);
            self.encore = (self.encore.0 - 1, monotone() + attente);
            if matches!(self.taux, Taux::Pose(_)) {
                bureau::effets(mode, secteur);
            }
        }
        if jeu && secteur {
            if debut_jeu || avant != Some(true) {
                bureau::indexation_en_jeu(&mut self.avis, avant == Some(false));
            }
        } else if avant != Some(secteur) || (fin_jeu && self.avis.dit("indexation")) {
            bureau::indexation(secteur);
            self.avis.oublier("indexation");
        }
        self.alimentation = Some((mode.into(), secteur));
        self.dernier_jeu = jeu;
    }

    /// Rappels de Planner ; rend les secondes jusqu'au prochain.
    fn rappeler(&mut self, n: Quand) -> Option<f64> {
        if self.auto.leve {
            return Some(APRES_SILENCE);
        }
        let seconde = Quand(n.0 - n.0.rem_euclid(1_000_000));
        let messages: Vec<Message> = rappels::dus(&self.emploi, &mut self.envoyes, seconde).into_iter().map(|(_, m)| m.essais(3)).collect();
        if !messages.is_empty() {
            rappels::garder(&self.envoyes);
            a_part(move || messages.iter().for_each(|m| { m.envoyer(); }));
        }
        let t = monotone();
        let reseau = &mut self.reseau;
        self.planner.passer(&self.emploi, seconde, t, || reseau.la(t));
        self.campus.passer(t, || reseau.la(t));
        rappels::prochain(&self.emploi, seconde).map(|q| q.instant() - n.instant())
    }
}
