//! Parcours complets, sans réseau : l'état (`Appli`) avec le faux moteur derrière le trait `Moteur`.

use smoky_musique::appli::{AIMES, Action, Appli, Connexion, Effet, Etat};
use smoky_musique::file::Repetition;
use smoky_musique::modele::*;
use smoky_musique::moteur::{Moteur, faux::Faux, faux::morceaux};
use smoky_musique::reglages::{Qualite, Reglages};
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant};

struct Banc {
    a: Appli,
    m: Faux,
    rx: Receiver<Evenement>,
    t: Instant,
    effets: Vec<Effet>,
}

impl Banc {
    fn nouveau() -> Self {
        let (tx, rx) = channel();
        let m = Faux::nouveau(std::sync::Arc::new(move |e| drop(tx.send(e))));
        Banc { a: Appli::nouvelle(Reglages::default(), 42), m, rx, t: Instant::now(), effets: vec![] }
    }
    /// Connecté, liste « Titres aimés » ouverte
    fn connecte() -> Self {
        let mut b = Self::nouveau();
        b.agir(Action::IdentifiantsLus(Ok(None)));
        b.agir(Action::SeConnecter);
        b.agir(Action::OuvrirListe(AIMES.into()));
        b
    }
    fn agir(&mut self, a: Action) {
        let e = self.a.agir(a, self.t);
        self.suivre(e);
    }
    fn recevoir(&mut self, e: Evenement) {
        let e = self.a.recevoir(e, self.t);
        self.suivre(e);
    }
    fn suivre(&mut self, effets: Vec<Effet>) {
        for e in effets {
            if let Effet::Moteur(c) = &e {
                self.m.envoyer(c.clone());
            }
            self.effets.push(e);
        }
        while let Ok(e) = self.rx.try_recv() {
            let e = self.a.recevoir(e, self.t);
            self.suivre(e);
        }
    }
    fn titre(&self) -> &str {
        self.a.file.courant().map_or("", |m| &m.uri)
    }
    fn uri(n: usize) -> String {
        morceaux(64)[n].uri.clone()
    }
    fn passer(&mut self, s: u64) {
        self.t += Duration::from_secs(s);
    }
    fn finir(&mut self) {
        let u = self.titre().to_string();
        self.recevoir(Evenement::Fini(u));
    }
}

#[test]
fn premiere_connexion_puis_lecture_jusqu_a_la_fin() {
    let mut b = Banc::connecte();
    assert_eq!(b.a.connexion, Connexion::Connecte);
    assert!(b.effets.iter().any(|e| matches!(e, Effet::GarderIdentifiants(_))));
    assert_eq!(b.a.listes.len(), 6);
    b.agir(Action::LireContenu(62));
    assert_eq!((b.a.etat, b.titre()), (Etat::Lecture, &*Banc::uri(62)));
    assert!(b.m.recu.contains(&Commande::Debit(Debit::K320)), "320 kbit/s sur secteur");
    b.passer(30);
    assert_eq!(b.a.position(b.t), 30_000);
    b.agir(Action::Pause);
    let p = b.a.position(b.t);
    b.passer(100);
    assert_eq!(b.a.position(b.t), p, "en pause, rien n'avance");
    b.agir(Action::Lire);
    b.finir();
    assert_eq!(b.titre(), Banc::uri(63));
    b.finir();
    assert_eq!(b.a.etat, Etat::Arret);
}

#[test]
fn debit_de_la_batterie_au_titre_suivant() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    b.agir(Action::Secteur(false));
    let n = b.m.recu.len();
    b.finir();
    assert!(b.m.recu[n..].contains(&Commande::Debit(Debit::K160)));
    let n = b.m.recu.len();
    b.finir();
    assert!(!b.m.recu[n..].iter().any(|c| matches!(c, Commande::Debit(_))), "débit inchangé : rien à redire");
    b.agir(Action::Qualite(Qualite::Haute));
    assert!(b.effets.contains(&Effet::Enregistrer) && !b.a.message.is_empty());
    b.finir();
    assert!(b.m.recu.contains(&Commande::Debit(Debit::K320)));
}

#[test]
fn file_ajout_retrait_precedent() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(5));
    b.agir(Action::AjouterContenu(20));
    b.agir(Action::AjouterContenu(21));
    let suite: Vec<_> = b.a.file.a_venir().take(3).map(|m| m.uri.clone()).collect();
    assert_eq!(suite, [Banc::uri(20), Banc::uri(21), Banc::uri(6)]);
    b.agir(Action::Retirer(0));
    b.agir(Action::Suivant);
    assert_eq!(b.titre(), Banc::uri(21));
    b.passer(10);
    b.agir(Action::Precedent);
    assert_eq!((b.titre(), b.a.position(b.t)), (&*Banc::uri(21), 0), "après 3 s : retour au début");
    b.agir(Action::Precedent);
    assert_eq!(b.titre(), Banc::uri(5));
    b.agir(Action::Repeter(Repetition::Un));
    b.finir();
    assert_eq!(b.titre(), Banc::uri(5));
}

#[test]
fn coupure_reprise_au_meme_endroit_puis_hors_ligne() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(2));
    b.passer(90);
    let n = b.m.recu.len();
    b.recevoir(Evenement::SessionPerdue);
    assert!(b.m.recu[n..].iter().any(|c| matches!(c, Commande::ConnecterAvec(_))));
    assert!(b.m.recu[n..].contains(&Commande::Charger { uri: Banc::uri(2), position_ms: 90_000, lecture: true }));
    assert_eq!(b.a.etat, Etat::Lecture);
    // réseau absent : hors ligne, sans boucle, et la page reste
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(2));
    b.passer(90);
    let e = b.a.recevoir(Evenement::SessionPerdue, b.t);
    assert_eq!(e.len(), 1);
    assert!(b.a.recevoir(Evenement::EchecConnexion(Raison::Reseau), b.t).is_empty());
    assert_eq!(b.a.connexion, Connexion::HorsLigne);
    assert!(b.a.contenu.is_some());
    assert!(b.a.recevoir(Evenement::MoteurArrete, b.t).is_empty(), "aucun nouvel essai tout seul");
    b.agir(Action::Lire);
    assert_eq!((b.a.connexion, b.a.etat), (Connexion::Connecte, Etat::Lecture));
    assert_eq!(b.a.position(b.t), 90_000);
}

#[test]
fn moteur_qui_tombe_deux_fois() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    b.t += Duration::from_secs(5);
    assert_eq!(b.a.recevoir(Evenement::MoteurArrete, b.t).len(), 1);
    assert!(b.a.recevoir(Evenement::MoteurArrete, b.t).is_empty());
    assert_eq!(b.a.connexion, Connexion::HorsLigne);
    assert!(!b.a.message.is_empty());
}

#[test]
fn compte_gratuit_et_session_expiree() {
    for ev in [Evenement::CompteGratuit, Evenement::EchecConnexion(Raison::Premium)] {
        let mut b = Banc::connecte();
        b.recevoir(ev);
        assert_eq!(b.a.connexion, Connexion::Gratuit);
        assert!(b.effets.contains(&Effet::OublierIdentifiants));
        b.recevoir(Evenement::MoteurArrete);
        assert_eq!(b.a.connexion, Connexion::Gratuit, "l'arrêt du moteur ne cache pas le message");
        b.agir(Action::OuvrirOfficiel);
        assert!(b.effets.contains(&Effet::SpotifyOfficiel));
    }
    let mut b = Banc::connecte();
    b.recevoir(Evenement::EchecConnexion(Raison::Expiree));
    assert_eq!(b.a.connexion, Connexion::Deconnecte);
    assert!(b.effets.contains(&Effet::OublierIdentifiants));
}

#[test]
fn cle_refusee_on_arrete_sans_parcourir_la_liste() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    b.recevoir(Evenement::CleRefusee);
    b.recevoir(Evenement::Indisponible(Banc::uri(0)));
    assert!(b.a.refus);
    assert_eq!((b.a.etat, b.titre()), (Etat::Arret, &*Banc::uri(0)));
    // sans refus de clé : trois titres au plus
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    for n in 0..3 {
        // le faux moteur « lit » aussitôt : on ne relève pas sa réponse, comme un vrai titre indisponible
        b.a.recevoir(Evenement::Indisponible(Banc::uri(n)), b.t);
    }
    assert_eq!((b.a.etat, b.titre()), (Etat::Arret, &*Banc::uri(2)));
}

#[test]
fn nouvelles_d_un_autre_titre_ignorees() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(3));
    for e in [Evenement::Fini(Banc::uri(2)), Evenement::Indisponible(Banc::uri(2)), Evenement::EnPause { uri: Banc::uri(2), position_ms: 0 }] {
        b.recevoir(e);
    }
    assert_eq!((b.a.etat, b.titre()), (Etat::Lecture, &*Banc::uri(3)));
}

#[test]
fn sans_trousseau_pour_la_session_seulement() {
    let mut b = Banc::nouveau();
    b.agir(Action::IdentifiantsLus(Err(())));
    assert!(!b.a.trousseau && b.a.connexion == Connexion::Deconnecte);
    b.agir(Action::SeConnecter);
    assert_eq!(b.a.connexion, Connexion::Connecte);
}

#[test]
fn recherche_seulement_avec_l_application_de_l_utilisateur() {
    let mut b = Banc::connecte();
    let n = b.m.recu.len();
    b.agir(Action::Chercher("daft punk".into()));
    assert_eq!(b.m.recu.len(), n, "sans identifiant d'application, aucune demande");
    b.agir(Action::AutoriserRecherche("trop court".into()));
    assert_eq!(b.m.recu.len(), n);
    let id = "0123456789abcdef0123456789abcdef";
    b.agir(Action::AutoriserRecherche(format!(" {id} ")));
    assert!(b.effets.iter().any(|e| matches!(e, Effet::GarderAcces(a) if a.client_id == id)));
    b.agir(Action::Chercher("daft punk".into()));
    b.agir(Action::PlusDeResultats);
    assert_eq!(b.a.recherche.morceaux.len(), 20);
    b.agir(Action::LireResultat(1));
    assert_eq!(b.a.etat, Etat::Lecture);
    b.recevoir(Evenement::EchecRecherche(Raison::Expiree));
    assert!(b.a.acces.is_none() && b.effets.contains(&Effet::OublierAcces));
}

#[test]
fn lien_de_morceau_colle_lu_aussitot() {
    let mut b = Banc::connecte();
    b.agir(Action::Chercher("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC?si=x".into()));
    assert!(b.m.recu.contains(&Commande::Contenu("spotify:track:4uLU6hMCjMI75M1A2tKUQC".into())));
    assert_eq!(b.a.etat, Etat::Lecture);
}

#[test]
fn deconnexion_oublie_tout_sauf_les_reglages() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    b.agir(Action::Volume(33));
    b.agir(Action::SeDeconnecter);
    assert!(b.effets.contains(&Effet::OublierIdentifiants) && b.effets.contains(&Effet::ArreterMoteur));
    assert!(b.a.file.courant().is_none() && b.a.listes.is_empty() && b.a.nom.is_empty());
    assert_eq!((b.a.connexion, b.a.reglages.volume), (Connexion::Deconnecte, 33));
}

fn lot(de: usize, a: usize, fini: bool) -> Evenement {
    Evenement::Contenu { uri: AIMES.into(), titre: "T".into(), depuis: de as u32, morceaux: morceaux(a)[de..].to_vec(), fini }
}

/// Banc connecté dont la liste ouverte n'a reçu qu'un premier lot
fn a_moitie_chargee() -> Banc {
    let mut b = Banc::connecte();
    b.agir(Action::FermerListe);
    b.a.agir(Action::OuvrirListe(AIMES.into()), b.t); // la commande n'est pas suivie : les lots arrivent à la main
    b.recevoir(lot(0, 10, false));
    b
}

#[test]
fn rouvrir_la_liste_en_lecture_ne_double_pas_la_file() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    assert_eq!(b.a.file.a_venir().count(), 63);
    b.agir(Action::FermerListe);
    b.agir(Action::OuvrirListe(AIMES.into()));
    assert_eq!(b.a.file.a_venir().count(), 63);
}

#[test]
fn file_complete_malgre_une_coupure_ou_une_reouverture() {
    // coupure au milieu du chargement : la liste est redemandée depuis le début
    let mut b = a_moitie_chargee();
    b.agir(Action::LireContenu(0));
    b.passer(90);
    b.recevoir(Evenement::SessionPerdue);
    assert_eq!(b.a.contenu.as_ref().unwrap().morceaux.len(), 64);
    assert_eq!(b.a.file.a_venir().count(), 63);
    // liste fermée pendant qu'elle se charge : la file reçoit quand même la suite
    let mut b = a_moitie_chargee();
    b.agir(Action::LireContenu(0));
    b.agir(Action::FermerListe);
    b.recevoir(lot(10, 20, false));
    b.recevoir(lot(20, 30, true));
    assert_eq!(b.a.file.a_venir().count(), 29);
    // rouverte aussitôt : un lot de la première demande est encore en route
    let mut b = Banc::connecte();
    b.agir(Action::FermerListe);
    b.a.agir(Action::OuvrirListe(AIMES.into()), b.t);
    for e in [lot(0, 10, false), lot(0, 10, false), lot(10, 20, true)] {
        b.recevoir(e);
    }
    assert_eq!(b.a.contenu.as_ref().unwrap().morceaux.len(), 20);
}

/// Session perdue en lecture (réveil de veille), reconnexion pas encore faite
fn en_reconnexion() -> Banc {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(2));
    b.passer(90);
    b.a.recevoir(Evenement::SessionPerdue, b.t);
    assert_eq!(b.a.connexion, Connexion::EnCours);
    b
}

fn revenue(b: &mut Banc) {
    b.recevoir(Evenement::Connecte(Identifiants { nom: "camille.demo".into(), donnees: Secret("faux".into()) }));
}

#[test]
fn pause_ou_arret_pendant_la_reconnexion_ne_se_perd_pas() {
    let mut b = en_reconnexion();
    b.agir(Action::Pause);
    revenue(&mut b);
    assert_eq!((b.a.etat, b.a.position(b.t)), (Etat::Pause, 90_000));
    let mut b = en_reconnexion();
    b.agir(Action::Arreter);
    revenue(&mut b);
    assert_eq!(b.a.etat, Etat::Arret);
    // et « lire » non plus
    let mut b = en_reconnexion();
    b.agir(Action::Pause);
    b.agir(Action::Lire);
    revenue(&mut b);
    assert_eq!(b.a.etat, Etat::Lecture);
    // « suivant » au bout de la file : plus rien à reprendre
    let mut b = en_reconnexion();
    b.agir(Action::ViderFile);
    b.agir(Action::Suivant);
    revenue(&mut b);
    assert_eq!(b.a.etat, Etat::Arret);
}

#[test]
fn moteur_qui_tombe_apres_chaque_debut_de_lecture() {
    let mut b = Banc::connecte();
    b.agir(Action::LireContenu(0));
    let n = b.m.recu.len();
    for _ in 0..10 {
        b.passer(2);
        b.recevoir(Evenement::MoteurArrete);
    }
    let relances = b.m.recu[n..].iter().filter(|c| matches!(c, Commande::ConnecterAvec(_))).count();
    assert_eq!((relances, b.a.connexion), (1, Connexion::HorsLigne), "jamais relancé en boucle");
}

#[test]
fn recherche_et_autorisation_debloquees_quand_le_moteur_tombe() {
    let id = "0123456789abcdef0123456789abcdef";
    let mut b = Banc::connecte();
    b.agir(Action::AutoriserRecherche(id.into()));
    b.agir(Action::Chercher("x".into()));
    b.a.agir(Action::PlusDeResultats, b.t);
    b.a.agir(Action::AutoriserRecherche(id.into()), b.t);
    assert!(b.a.recherche.en_cours && b.a.autorisation_en_cours);
    b.passer(90);
    b.recevoir(Evenement::MoteurArrete);
    assert!(!b.a.recherche.en_cours && !b.a.autorisation_en_cours);
    assert!(!b.a.recherche.erreur.is_empty());
    b.agir(Action::PlusDeResultats);
    assert_eq!(b.a.recherche.morceaux.len(), 20);
}

#[test]
fn trousseau_muet_puis_reponse_tardive() {
    let garde = || Action::IdentifiantsLus(Ok(Some(Identifiants { nom: "ancien".into(), donnees: Secret("x".into()) })));
    let mut b = Banc::nouveau();
    b.agir(Action::Annuler);
    assert_eq!(b.a.connexion, Connexion::Deconnecte, "on n'attend pas le trousseau pour toujours");
    b.a.agir(Action::SeConnecter, b.t);
    b.agir(garde());
    assert_eq!(b.a.connexion, Connexion::Navigateur, "la réponse tardive ne remplace pas la connexion en cours");
    assert!(!b.m.recu.iter().any(|c| matches!(c, Commande::ConnecterAvec(_))));
}

#[test]
fn annuler_l_autorisation_ne_deconnecte_pas() {
    let mut b = en_reconnexion();
    b.a.agir(Action::AutoriserRecherche("0123456789abcdef0123456789abcdef".into()), b.t);
    b.agir(Action::Annuler);
    assert_eq!((b.a.connexion, b.a.autorisation_en_cours), (Connexion::EnCours, false));
}
