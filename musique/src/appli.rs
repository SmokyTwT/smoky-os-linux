//! Cœur de l'appli : reçoit les gestes et les nouvelles du moteur, tient l'état, rend des effets à exécuter.
//! Aucun accès au réseau, à l'écran, au disque ni à l'heure : tout est testé (`tests` en bas, et `tests/parcours.rs`).

use crate::file::{File, Repetition};
use crate::modele::*;
use crate::reglages::{Qualite, Reglages};
use std::time::{Duration, Instant};

pub const AIMES: &str = "aimes";
/// Titres refusés d'affilée avant d'arrêter : on ne parcourt pas toute une liste pour rien.
const REFUS_MAX: u32 = 3;
/// « Précédent » au-delà de ce point revient au début du titre.
const DEBUT_MS: u32 = 3000;
const SESSION_SAINE: Duration = Duration::from_secs(60);

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Connexion {
    /// Lecture du trousseau au lancement
    Ouverture,
    Deconnecte,
    Navigateur,
    EnCours,
    Connecte,
    HorsLigne,
    Gratuit,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Etat {
    Arret,
    Chargement,
    Lecture,
    Pause,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Action {
    /// Réponse du trousseau : `Err` = pas de trousseau, connexion pour la session seulement
    IdentifiantsLus(Result<Option<Identifiants>, ()>),
    AccesRechercheLu(Option<AccesRecherche>),
    /// Le trousseau a refusé d'enregistrer
    TrousseauRefuse,
    SeConnecter,
    Annuler,
    RouvrirNavigateur,
    Reessayer,
    SeDeconnecter,
    OuvrirOfficiel,
    LirePause,
    Lire,
    Pause,
    Arreter,
    Suivant,
    Precedent,
    /// Position en millisecondes
    Aller(u32),
    Volume(u8),
    /// Fin du geste sur le curseur de volume : le réglage est enregistré
    VolumePose,
    Aleatoire(bool),
    Repeter(Repetition),
    OuvrirListe(String),
    FermerListe,
    /// Titre n° i de la liste ouverte
    LireContenu(usize),
    LireListe { melange: bool },
    AjouterContenu(usize),
    Chercher(String),
    PlusDeResultats,
    LireResultat(usize),
    AjouterResultat(usize),
    SauterA(usize),
    Retirer(usize),
    ViderFile,
    Qualite(Qualite),
    AutoriserRecherche(String),
    OublierRecherche,
    /// Branché ou débranché, constaté au moment de lancer un titre
    Secteur(bool),
}

#[derive(Clone, Debug, PartialEq)]
pub enum Effet {
    Moteur(Commande),
    ArreterMoteur,
    GarderIdentifiants(Identifiants),
    OublierIdentifiants,
    GarderAcces(AccesRecherche),
    OublierAcces,
    Navigateur(String),
    SpotifyOfficiel,
    Enregistrer,
}

#[derive(Default)]
pub struct Contenu {
    pub uri: String,
    pub titre: String,
    pub morceaux: Vec<Morceau>,
    pub fini: bool,
    pub erreur: String,
}

#[derive(Default)]
pub struct Recherche {
    pub texte: String,
    pub en_cours: bool,
    pub morceaux: Vec<Morceau>,
    pub reste: bool,
    pub erreur: String,
}

pub struct Appli {
    pub connexion: Connexion,
    pub nom: String,
    pub trousseau: bool,
    pub etat: Etat,
    pub file: File,
    pub listes: Vec<Liste>,
    pub listes_en_cours: bool,
    pub listes_erreur: String,
    pub contenu: Option<Contenu>,
    pub recherche: Recherche,
    pub reglages: Reglages,
    pub acces: Option<AccesRecherche>,
    pub autorisation_en_cours: bool,
    /// Message passager, retiré par l'interface une fois montré
    pub message: String,
    /// Spotify refuse les clés audio : bandeau avec le bouton vers l'appli officielle
    pub refus: bool,
    identifiants: Option<Identifiants>,
    adresse: String,
    position_ms: u32,
    depuis: Option<Instant>,
    /// À rejouer dès que la session revient : `Some(lecture)`
    reprise: Option<bool>,
    essais: u32,
    connecte_a: Option<Instant>,
    refus_suite: u32,
    /// Titre demandé dès que la liste ouverte arrive (lien de morceau collé)
    lire_a_l_arrivee: bool,
    secteur: bool,
    debit: Option<Debit>,
}

use Effet::Moteur;

impl Appli {
    pub fn nouvelle(reglages: Reglages, graine: u64) -> Self {
        let mut file = File::nouvelle(graine);
        file.aleatoire = reglages.aleatoire;
        Appli {
            connexion: Connexion::Ouverture,
            nom: String::new(),
            trousseau: true,
            etat: Etat::Arret,
            file,
            listes: vec![],
            listes_en_cours: false,
            listes_erreur: String::new(),
            contenu: None,
            recherche: Recherche::default(),
            reglages,
            acces: None,
            autorisation_en_cours: false,
            message: String::new(),
            refus: false,
            identifiants: None,
            adresse: String::new(),
            position_ms: 0,
            depuis: None,
            reprise: None,
            essais: 0,
            connecte_a: None,
            refus_suite: 0,
            lire_a_l_arrivee: false,
            secteur: true,
            debit: None,
        }
    }

    pub fn position(&self, maintenant: Instant) -> u32 {
        let fin = self.file.courant().map_or(0, |m| m.duree_ms);
        let passe = self.depuis.map_or(0, |d| maintenant.saturating_duration_since(d).as_millis() as u32);
        let p = self.position_ms.saturating_add(passe);
        if fin > 0 { p.min(fin) } else { p }
    }

    pub fn debit(&self) -> Debit {
        self.reglages.qualite.debit(self.secteur)
    }

    fn figer(&mut self, maintenant: Instant) {
        self.position_ms = self.position(maintenant);
        self.depuis = None;
    }

    // ------------------------------------------------------------------ gestes

    pub fn agir(&mut self, action: Action, t: Instant) -> Vec<Effet> {
        use Action::*;
        match action {
            // réponse tardive d'un trousseau que l'utilisateur n'a pas attendu
            IdentifiantsLus(_) if self.connexion != Connexion::Ouverture => vec![],
            IdentifiantsLus(Ok(Some(i))) => {
                self.identifiants = Some(i);
                self.reconnecter()
            }
            IdentifiantsLus(r) => {
                self.trousseau = r.is_ok();
                self.connexion = Connexion::Deconnecte;
                vec![]
            }
            AccesRechercheLu(a) => {
                self.acces = a.filter(|a| a.client_id == self.reglages.client_id);
                vec![]
            }
            TrousseauRefuse => {
                self.trousseau = false;
                self.message = "Trousseau indisponible : il faudra te reconnecter à la prochaine ouverture".into();
                vec![]
            }
            SeConnecter => {
                self.connexion = Connexion::Navigateur;
                self.autorisation_en_cours = false; // même port de retour : le moteur l'abandonne
                self.adresse.clear();
                self.identifiants = None;
                self.message.clear();
                vec![Moteur(Commande::ConnecterNavigateur)]
            }
            Annuler => {
                // « Annuler » des réglages : l'autorisation seule, pas la reconnexion en cours
                if !std::mem::take(&mut self.autorisation_en_cours) && self.connexion != Connexion::Connecte {
                    self.connexion = Connexion::Deconnecte;
                }
                vec![Moteur(Commande::AnnulerConnexion)]
            }
            RouvrirNavigateur if !self.adresse.is_empty() => vec![Effet::Navigateur(self.adresse.clone())],
            RouvrirNavigateur => vec![],
            Reessayer => {
                self.essais = 0;
                if self.identifiants.is_some() { self.reconnecter() } else { self.agir(SeConnecter, t) }
            }
            SeDeconnecter => {
                let reglages = self.reglages.clone();
                let (secteur, trousseau, acces) = (self.secteur, self.trousseau, self.acces.take());
                let graine = self.file.hasard(usize::MAX) as u64;
                *self = Appli::nouvelle(reglages, graine);
                (self.secteur, self.trousseau, self.acces) = (secteur, trousseau, acces);
                self.connexion = Connexion::Deconnecte;
                vec![Effet::ArreterMoteur, Effet::OublierIdentifiants]
            }
            OuvrirOfficiel => vec![Effet::SpotifyOfficiel],
            LirePause => match self.etat {
                Etat::Lecture | Etat::Chargement => self.agir(Pause, t),
                _ => self.agir(Lire, t),
            },
            Lire => match (self.connexion, self.etat) {
                (_, Etat::Lecture | Etat::Chargement) => vec![],
                (Connexion::Connecte, Etat::Pause) => {
                    self.etat = Etat::Chargement;
                    vec![Moteur(Commande::Lire)]
                }
                (Connexion::Connecte, Etat::Arret) => self.charger(self.position_ms, true),
                (Connexion::HorsLigne, _) if self.file.courant().is_some() => {
                    self.reprise = Some(true);
                    self.agir(Reessayer, t)
                }
                (Connexion::EnCours, _) if self.file.courant().is_some() => {
                    self.reprise = Some(true);
                    vec![]
                }
                _ => vec![],
            },
            Pause => match self.etat {
                Etat::Lecture | Etat::Chargement => {
                    vec![Moteur(Commande::Pause)]
                }
                _ => {
                    // reconnexion en cours (réveil de veille) : le titre reviendra, mais en pause
                    self.reprise = self.reprise.map(|_| false);
                    vec![]
                }
            },
            Arreter => {
                self.figer(t);
                self.position_ms = 0;
                self.etat = Etat::Arret;
                self.reprise = None;
                vec![Moteur(Commande::Arreter)]
            }
            Suivant => self.changer(true),
            Precedent => {
                if self.position(t) > DEBUT_MS {
                    return self.agir(Aller(0), t);
                }
                self.file.reculer();
                self.charger(0, true)
            }
            Aller(ms) => {
                if self.file.courant().is_none() {
                    return vec![];
                }
                let en_lecture = self.depuis.is_some();
                self.position_ms = ms;
                self.depuis = en_lecture.then_some(t);
                if self.etat == Etat::Arret { vec![] } else { vec![Moteur(Commande::Aller(ms))] }
            }
            Volume(v) => {
                self.reglages.volume = v.min(100);
                vec![Moteur(Commande::Volume(self.volume()))]
            }
            VolumePose => vec![Effet::Enregistrer],
            Aleatoire(oui) => {
                self.file.regler_aleatoire(oui);
                self.reglages.aleatoire = oui;
                vec![Effet::Enregistrer]
            }
            Repeter(r) => {
                self.file.repetition = r;
                vec![]
            }
            OuvrirListe(uri) => self.ouvrir(uri),
            FermerListe => {
                self.contenu = None;
                self.lire_a_l_arrivee = false;
                vec![]
            }
            LireContenu(i) => {
                let Some(c) = self.contenu.as_ref().filter(|c| i < c.morceaux.len()) else { return vec![] };
                let (uri, morceaux) = (c.uri.clone(), c.morceaux.clone());
                self.jouer_depuis(&uri, morceaux, i)
            }
            LireListe { melange } => {
                let mut e = if self.file.aleatoire != melange { self.agir(Aleatoire(melange), t) } else { vec![] };
                let n = self.contenu.as_ref().map_or(0, |c| c.morceaux.len());
                let debut = if melange { self.file.hasard(n) } else { 0 };
                e.extend(self.agir(LireContenu(debut), t));
                e
            }
            AjouterContenu(i) => {
                let m = self.contenu.as_ref().and_then(|c| c.morceaux.get(i)).cloned();
                self.ajouter(m)
            }
            Chercher(saisie) => match comprendre(&saisie) {
                Saisie::Vide => {
                    self.recherche = Recherche::default();
                    vec![]
                }
                Saisie::Lien(uri) => {
                    let morceau = uri.starts_with("spotify:track:");
                    let e = self.ouvrir(uri);
                    self.lire_a_l_arrivee = morceau;
                    e
                }
                Saisie::Texte(texte) => {
                    let Some(acces) = self.acces.clone() else { return vec![] };
                    self.recherche = Recherche { texte: texte.clone(), en_cours: true, ..Default::default() };
                    vec![Moteur(Commande::Rechercher { texte, depuis: 0, acces })]
                }
            },
            PlusDeResultats => {
                let Some(acces) = self.acces.clone().filter(|_| self.recherche.reste && !self.recherche.en_cours) else {
                    return vec![];
                };
                self.recherche.en_cours = true;
                self.recherche.erreur.clear();
                let (texte, depuis) = (self.recherche.texte.clone(), self.recherche.morceaux.len() as u32);
                vec![Moteur(Commande::Rechercher { texte, depuis, acces })]
            }
            LireResultat(i) if i < self.recherche.morceaux.len() => {
                let morceaux = self.recherche.morceaux.clone();
                self.jouer_depuis("recherche", morceaux, i)
            }
            LireResultat(_) => vec![],
            AjouterResultat(i) => {
                let m = self.recherche.morceaux.get(i).cloned();
                self.ajouter(m)
            }
            SauterA(n) => {
                if self.file.sauter(n).is_none() {
                    return vec![];
                }
                self.charger(0, true)
            }
            Retirer(n) => {
                self.file.retirer(n);
                vec![]
            }
            ViderFile => {
                self.file.vider();
                vec![]
            }
            Qualite(q) => {
                self.reglages.qualite = q;
                if self.etat != Etat::Arret {
                    self.message = "Le nouveau réglage du son vaut dès le prochain titre".into();
                }
                vec![Effet::Enregistrer]
            }
            AutoriserRecherche(id) => {
                let id = id.trim().to_string();
                if !client_id_valide(&id) {
                    self.message = "Un Client ID contient 32 caractères, chiffres et lettres de a à f".into();
                    return vec![];
                }
                self.reglages.client_id = id.clone();
                self.autorisation_en_cours = true;
                vec![Effet::Enregistrer, Moteur(Commande::AutoriserRecherche { client_id: id })]
            }
            OublierRecherche => {
                self.reglages.client_id.clear();
                self.acces = None;
                self.recherche = Recherche::default();
                vec![Effet::Enregistrer, Effet::OublierAcces]
            }
            Secteur(oui) => {
                self.secteur = oui;
                vec![]
            }
        }
    }

    pub fn volume(&self) -> u16 {
        (self.reglages.volume as u32 * u16::MAX as u32 / 100) as u16
    }

    fn reconnecter(&mut self) -> Vec<Effet> {
        let Some(i) = self.identifiants.clone() else {
            self.connexion = Connexion::Deconnecte;
            return vec![];
        };
        self.connexion = Connexion::EnCours;
        self.nom = i.nom.clone();
        vec![Moteur(Commande::ConnecterAvec(i))]
    }

    fn ouvrir(&mut self, uri: String) -> Vec<Effet> {
        let titre = if uri == AIMES {
            "Titres aimés".into()
        } else {
            self.listes.iter().find(|l| l.uri == uri).map(|l| l.titre.clone()).unwrap_or_default()
        };
        self.contenu = Some(Contenu { uri: uri.clone(), titre, ..Default::default() });
        self.lire_a_l_arrivee = false;
        vec![Moteur(Commande::Contenu(uri))]
    }

    fn jouer_depuis(&mut self, source: &str, morceaux: Vec<Morceau>, i: usize) -> Vec<Effet> {
        self.file.remplacer(source, morceaux, i);
        self.refus_suite = 0;
        self.charger(0, true)
    }

    fn ajouter(&mut self, m: Option<Morceau>) -> Vec<Effet> {
        let Some(m) = m else { return vec![] };
        self.message = format!("Ajouté à la file : {}", m.titre);
        let vide = self.file.courant().is_none();
        self.file.ajouter(m);
        if vide { self.charger(0, true) } else { vec![] }
    }

    fn charger(&mut self, position_ms: u32, lecture: bool) -> Vec<Effet> {
        let Some(m) = self.file.courant() else { return vec![] };
        let uri = m.uri.clone();
        self.position_ms = position_ms;
        self.depuis = None;
        if self.connexion != Connexion::Connecte {
            self.reprise = Some(lecture);
            self.etat = Etat::Arret;
            return if self.connexion == Connexion::HorsLigne {
                self.essais = 0;
                self.reconnecter()
            } else {
                vec![]
            };
        }
        self.etat = if lecture { Etat::Chargement } else { Etat::Pause };
        let mut e = vec![];
        if self.debit != Some(self.debit()) {
            self.debit = Some(self.debit());
            e.push(Moteur(Commande::Debit(self.debit())));
        }
        e.push(Moteur(Commande::Charger { uri, position_ms, lecture }));
        e
    }

    fn changer(&mut self, manuel: bool) -> Vec<Effet> {
        if self.file.avancer(manuel).is_some() {
            return self.charger(0, true);
        }
        self.position_ms = 0;
        self.depuis = None;
        self.reprise = None;
        let joue = self.etat != Etat::Arret;
        self.etat = Etat::Arret;
        if joue { vec![Moteur(Commande::Arreter)] } else { vec![] }
    }

    // ------------------------------------------------------------------ nouvelles du moteur

    pub fn recevoir(&mut self, ev: Evenement, t: Instant) -> Vec<Effet> {
        use Evenement::*;
        let courant = |s: &Self, uri: &str| s.file.courant().is_some_and(|m| m.uri == uri);
        match ev {
            OuvrirNavigateur(adresse) => {
                self.adresse = adresse.clone();
                vec![Effet::Navigateur(adresse)]
            }
            Connecte(i) => {
                self.connexion = Connexion::Connecte;
                self.connecte_a = Some(t);
                self.nom = i.nom.clone();
                self.debit = None;
                let mut e = vec![Moteur(Commande::Volume(self.volume()))];
                if self.identifiants.as_ref() != Some(&i) {
                    e.push(Effet::GarderIdentifiants(i.clone()));
                }
                self.identifiants = Some(i);
                if self.listes.is_empty() {
                    self.listes_en_cours = true;
                    self.listes_erreur.clear();
                    e.push(Moteur(Commande::Bibliotheque));
                }
                if let Some(c) = self.contenu.as_ref().filter(|c| !c.fini) {
                    e.push(Moteur(Commande::Contenu(c.uri.clone())));
                    self.contenu.as_mut().unwrap().morceaux.clear();
                }
                if let Some(lecture) = self.reprise.take() {
                    e.extend(self.charger(self.position_ms, lecture));
                }
                e
            }
            EchecConnexion(Raison::Premium) => self.recevoir(CompteGratuit, t),
            EchecConnexion(raison) => {
                self.etat = Etat::Arret;
                match raison {
                    Raison::Expiree => {
                        let avait = self.identifiants.take().is_some();
                        self.connexion = Connexion::Deconnecte;
                        self.message = "Spotify demande de te reconnecter".into();
                        if avait { vec![Effet::OublierIdentifiants] } else { vec![] }
                    }
                    Raison::Reseau | Raison::Limite if self.identifiants.is_some() => {
                        self.connexion = Connexion::HorsLigne;
                        vec![]
                    }
                    r => {
                        self.connexion = Connexion::Deconnecte;
                        self.message = phrase(r).into();
                        vec![]
                    }
                }
            }
            CompteGratuit => {
                self.connexion = Connexion::Gratuit;
                self.identifiants = None;
                self.etat = Etat::Arret;
                vec![Effet::OublierIdentifiants]
            }
            SessionPerdue | MoteurArrete => {
                let arrete = ev == MoteurArrete;
                self.figer(t);
                if arrete {
                    // ces deux demandes sont parties avec lui
                    self.autorisation_en_cours = false;
                    if std::mem::take(&mut self.recherche.en_cours) {
                        self.recherche.erreur = "La recherche s'est interrompue, recommence".into();
                    }
                }
                match self.connexion {
                    Connexion::Gratuit | Connexion::Deconnecte | Connexion::HorsLigne | Connexion::Ouverture => return vec![],
                    Connexion::Navigateur => {
                        self.connexion = Connexion::Deconnecte;
                        self.message = "La connexion s'est interrompue, recommence".into();
                        return vec![];
                    }
                    Connexion::EnCours | Connexion::Connecte => {}
                }
                if self.etat != Etat::Arret || self.reprise.is_some() {
                    let jouait = matches!(self.etat, Etat::Lecture | Etat::Chargement) || self.reprise == Some(true);
                    self.reprise = Some(jouait);
                }
                self.etat = Etat::Arret;
                // une session qui a tenu n'est pas une panne : une mise en veille coupe toujours la connexion
                if self.connecte_a.take().is_some_and(|c| t.saturating_duration_since(c) > SESSION_SAINE) {
                    self.essais = 0;
                }
                self.essais += 1;
                if self.essais > 1 {
                    self.connexion = Connexion::HorsLigne;
                    if arrete {
                        self.message = "Le lecteur s'est arrêté deux fois de suite".into();
                    }
                    return vec![];
                }
                self.reconnecter()
            }
            Chargement(uri) if courant(self, &uri) => {
                self.etat = Etat::Chargement;
                vec![]
            }
            Lecture { uri, position_ms } if courant(self, &uri) => {
                self.etat = Etat::Lecture;
                self.position_ms = position_ms;
                self.depuis = Some(t);
                (self.refus_suite, self.refus) = (0, false); // `essais` : seule une session qui a tenu l'efface
                vec![]
            }
            EnPause { uri, position_ms } if courant(self, &uri) => {
                self.etat = Etat::Pause;
                self.position_ms = position_ms;
                self.depuis = None;
                vec![]
            }
            PrechargerSuivant(uri) if courant(self, &uri) => match self.file.prochain() {
                Some(m) if m.uri != uri => vec![Moteur(Commande::Precharger(m.uri.clone()))],
                _ => vec![],
            },
            Fini(uri) if courant(self, &uri) => self.changer(false),
            Indisponible(uri) if courant(self, &uri) => {
                self.refus_suite += 1;
                if self.refus_suite >= REFUS_MAX || self.refus {
                    self.etat = Etat::Arret;
                    self.depuis = None;
                    if !self.refus {
                        self.message = "Plusieurs titres de suite sont indisponibles : lecture arrêtée".into();
                    }
                    return vec![Moteur(Commande::Arreter)];
                }
                self.message = "Titre indisponible, passage au suivant".into();
                if self.file.repetition == Repetition::Un {
                    self.file.repetition = Repetition::Non;
                }
                self.changer(true)
            }
            Chargement(_) | Lecture { .. } | EnPause { .. } | PrechargerSuivant(_) | Fini(_) | Indisponible(_) => vec![],
            CleRefusee => {
                self.refus = true;
                vec![]
            }
            SortieAudio => {
                self.message = "La sortie son ne répond pas : vérifie l'icône du volume, puis relance la lecture".into();
                vec![]
            }
            Listes(l) => {
                self.listes = l;
                self.listes_en_cours = false;
                self.listes_erreur.clear();
                vec![]
            }
            EchecListes(r) => {
                self.listes_en_cours = false;
                self.listes_erreur = phrase(r).into();
                vec![]
            }
            Contenu { uri, titre, depuis, morceaux, fini } => {
                self.file.completer(&uri, depuis as usize, &morceaux);
                let Some(c) = self.contenu.as_mut().filter(|c| c.uri == uri && c.morceaux.len() == depuis as usize) else {
                    return vec![]; // liste fermée, ou lot d'une demande précédente
                };
                if c.titre.is_empty() {
                    c.titre = titre;
                }
                c.morceaux.extend(morceaux);
                c.fini = fini;
                if std::mem::take(&mut self.lire_a_l_arrivee) { self.agir(Action::LireContenu(0), t) } else { vec![] }
            }
            EchecContenu { uri, raison } => {
                if let Some(c) = self.contenu.as_mut().filter(|c| c.uri == uri) {
                    c.fini = true;
                    c.erreur = phrase(raison).into();
                }
                vec![]
            }
            RechercheAutorisee(a) => {
                self.autorisation_en_cours = false;
                if a.client_id != self.reglages.client_id {
                    return vec![];
                }
                self.acces = Some(a.clone());
                vec![Effet::GarderAcces(a)]
            }
            EchecAutorisation(r) => {
                self.autorisation_en_cours = false;
                self.message = match r {
                    Raison::Refusee => "Spotify a refusé : vérifie le Client ID et l'adresse de retour".into(),
                    r => phrase(r).into(),
                };
                vec![]
            }
            Resultats { texte, depuis, morceaux, reste } => {
                let r = &mut self.recherche;
                if texte == r.texte && depuis as usize == r.morceaux.len() {
                    r.en_cours = false;
                    r.reste = reste && !morceaux.is_empty();
                    r.morceaux.extend(morceaux);
                    if r.morceaux.is_empty() {
                        r.erreur = "Aucun titre trouvé".into();
                    }
                }
                vec![]
            }
            EchecRecherche(raison) => {
                self.recherche.en_cours = false;
                if raison == Raison::Expiree {
                    self.acces = None;
                    self.message = "Spotify demande d'autoriser de nouveau la recherche".into();
                    return vec![Effet::OublierAcces];
                }
                self.recherche.erreur = match raison {
                    Raison::Refusee => "Spotify refuse la recherche : le compte qui a créé l'application doit être Premium".into(),
                    r => phrase(r).into(),
                };
                vec![]
            }
            Image { .. } => vec![],
        }
    }
}

pub fn phrase(r: Raison) -> &'static str {
    match r {
        Raison::Reseau => "Pas de connexion à Spotify : vérifie Internet, puis réessaie",
        Raison::Expiree => "Spotify demande de te reconnecter",
        Raison::Refusee => "Spotify a refusé la demande",
        Raison::Premium => "Spotify demande un compte Premium",
        Raison::Delai => "Personne n'a répondu dans le navigateur, recommence quand tu veux",
        Raison::Port => "Une autre appli occupe l'adresse de retour (port 8898) : ferme-la, puis recommence",
        Raison::Limite => "Trop de demandes d'un coup : réessaie dans une minute",
        Raison::Autre => "Spotify a répondu quelque chose d'inattendu, réessaie",
    }
}
