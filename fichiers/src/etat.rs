//! L'appli sans sa fenêtre : où l'on est, ce qui est sélectionné, gestes, opérations en fond. L'interface ne fait que montrer.

use crate::applis::{self, Lancement, Nature};
use crate::copie::{self, Refus};
use crate::disques::{self, Disque};
use crate::liste::{self, Entree, RECHERCHE_MAX, Tri};
use crate::{corbeille, noms};
use rustix::fs::inotify;
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::ffi::{OsStr, OsString};
use std::os::fd::OwnedFd;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

/// Ce que les fils de fond déposent pour l'interface
pub enum Evenement {
    Liste(u64, Result<Vec<Entree>, String>),
    Trouves(u64, Vec<Entree>),
    /// Recherche finie : numéro, nombre de résultats
    Cherche(u64, usize),
    Transfere(copie::Bilan),
    Vide(Result<(u64, u64), Refus>),
    Monte(String, Result<(), String>, Option<Vec<Disque>>),
    Ejecte(Result<String, String>, Option<Vec<Disque>>),
    Disques(Option<Vec<Disque>>),
    /// Le dossier surveillé a changé
    Change(i32),
}

/// Boîte aux lettres : dépose, puis réveille l'interface.
#[derive(Clone)]
pub struct Boite {
    depot: Sender<Evenement>,
    reveil: Arc<dyn Fn() + Send + Sync>,
}

impl Boite {
    pub fn poster(&self, e: Evenement) {
        let _ = self.depot.send(e);
        (self.reveil)();
    }
}

#[derive(Clone, Debug, PartialEq)]
enum Action {
    Lancer(Lancement),
    /// Ouvrir avec cette appli
    Avec(String),
    /// Appli par défaut (.exe, .jar)
    Document,
}

/// Un programme n'est jamais lancé sur un simple toucher : voici ce que c'est, et ce qui serait lancé.
#[derive(Clone, Debug, PartialEq)]
pub struct Confirmation {
    pub chemin: PathBuf,
    pub nom: String,
    pub texte: String,
    /// La commande d'un raccourci, entière
    pub detail: String,
    pub bouton: String,
    pub autre_appli: bool,
    action: Action,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Lieu {
    pub nom: String,
    pub chemin: PathBuf,
    pub icone: &'static str,
    pub favori: bool,
}

/// Où ranger les choses : `~` et les réglages d'un essai, sinon ceux du compte
pub fn maison() -> PathBuf {
    let m = PathBuf::from(std::env::var_os("HOME").unwrap_or_else(|| "/".into()));
    m.canonicalize().unwrap_or(m)
}

pub fn reglages() -> PathBuf {
    smoky_socle::fichiers::config().with_file_name("smoky-fichiers.json")
}

fn s(n: usize) -> &'static str {
    if n > 1 { "s" } else { "" }
}

pub struct Fichiers {
    pub chemin: PathBuf,
    pub recherche: String,
    precedents: Vec<PathBuf>,
    suivants: Vec<PathBuf>,
    pub entrees: Vec<Entree>,
    /// Le dossier met du temps à répondre
    pub lecture: bool,
    pub cherche: bool,
    pub caches: bool,
    pub liste: bool,
    pub tri: Tri,
    /// Favoris du fichier de réglages, même ceux d'une clé absente (gardés, pas montrés)
    favoris: Vec<PathBuf>,
    reglages: Map<String, Value>,
    pub message: String,
    pub occupe: String,
    pub ejection: String,
    presse: Vec<PathBuf>,
    presse_deplace: bool,
    /// Dans la corbeille : la dernière mise à la corbeille
    jetes: Vec<PathBuf>,
    pub annulable: String,
    pub disques: Vec<Disque>,
    corbeilles: Vec<Lieu>,
    pub confirmation: Option<Confirmation>,
    // sélection et clavier
    pub selection: HashSet<PathBuf>,
    pub courant: usize,
    ancre: Option<PathBuf>,
    deja: HashSet<PathBuf>,
    tape: String,
    frappe: Option<Instant>,
    /// En arrivant dans un dossier : l'élément à désigner (celui d'où l'on vient, celui qu'on vient de créer)
    viser: Option<PathBuf>,
    /// À montrer dans la vue (nouveau dossier ouvert : le haut)
    pub montrer: Option<usize>,
    // fils de fond
    numero: u64,
    arret: Arc<AtomicBool>,
    annoncer: bool,
    pub boite: Boite,
    lettres: Receiver<Evenement>,
    fil: Option<JoinHandle<()>>,
    bilan: Arc<Mutex<String>>,
    veille: Option<Veille>,
}

impl Fichiers {
    /// `reveil` est appelé depuis un fil de fond : l'interface doit alors `relever`.
    pub fn nouveau(depart: Option<PathBuf>, reveil: impl Fn() + Send + Sync + 'static) -> Fichiers {
        let r: Map<String, Value> = std::fs::read(reglages()).ok().and_then(|o| serde_json::from_slice(&o).ok()).unwrap_or_default();
        let (depot, lettres) = channel();
        let boite = Boite { depot, reveil: Arc::new(reveil) };
        let favoris = r.get("pins").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str).map(PathBuf::from).collect();
        let mut f = Fichiers {
            chemin: depart.and_then(|d| d.canonicalize().ok()).filter(|d| d.is_dir()).unwrap_or_else(maison),
            recherche: String::new(),
            precedents: vec![],
            suivants: vec![],
            entrees: vec![],
            lecture: false,
            cherche: false,
            caches: r.get("hidden").and_then(Value::as_bool).unwrap_or(false),
            liste: r.get("view").and_then(Value::as_str) == Some("liste"),
            tri: r.get("sort").and_then(Value::as_str).and_then(Tri::lire).unwrap_or_default(),
            favoris,
            reglages: r,
            message: String::new(),
            occupe: String::new(),
            ejection: String::new(),
            presse: vec![],
            presse_deplace: false,
            jetes: vec![],
            annulable: String::new(),
            disques: vec![],
            corbeilles: vec![],
            confirmation: None,
            selection: HashSet::new(),
            courant: 0,
            ancre: None,
            deja: HashSet::new(),
            tape: String::new(),
            frappe: None,
            viser: None,
            montrer: None,
            numero: 0,
            arret: Arc::default(),
            annoncer: false,
            veille: Veille::nouvelle(boite.clone()),
            boite,
            lettres,
            fil: None,
            bilan: Arc::default(),
        };
        f.actualiser();
        f
    }

    /// Réglages : les clés qu'une autre version y a mises restent.
    fn enregistrer(&mut self) {
        let favoris = self.favoris.iter().filter_map(|p| p.to_str()).map(Value::from).collect::<Vec<_>>();
        let neuf = [
            ("hidden", Value::from(self.caches)),
            ("view", if self.liste { "liste" } else { "grille" }.into()),
            ("sort", self.tri.nom().into()),
            ("pins", favoris.into()),
        ];
        for (k, v) in neuf {
            self.reglages.insert(k.into(), v);
        }
        let t = serde_json::to_vec_pretty(&self.reglages).unwrap_or_default();
        if let Err(e) = smoky_socle::fichiers::ecrire(&reglages(), &t) {
            self.dire(format!("Réglage non enregistré : {}", copie::raison(&e)));
        }
    }

    pub fn dire(&mut self, t: impl AsRef<OsStr>) {
        self.message = noms::visible(t);
        self.annulable.clear();
    }

    // ---------------------------------------------------------------- se déplacer

    fn entrer(&mut self, p: &Path) -> bool {
        let p = p.canonicalize().unwrap_or_else(|_| p.into());
        if let Err(e) = liste::accessible(&p) {
            self.dire(e);
            return false;
        }
        // en remontant, l'élément désigné est le dossier d'où l'on vient
        let mut dedans = self.chemin.as_path();
        while dedans.parent().is_some_and(|h| h != p) {
            dedans = dedans.parent().unwrap_or(dedans);
        }
        self.viser = (dedans.parent() == Some(&p)).then(|| dedans.into());
        self.chemin = p;
        self.recherche.clear();
        self.quitter();
        self.actualiser();
        true
    }

    /// Autre dossier, autre recherche : rien de l'ancien ne reste.
    fn quitter(&mut self) {
        self.selection.clear();
        self.ancre = None;
        self.tape.clear();
        self.courant = 0;
        self.entrees.clear();
        self.montrer = Some(0);
    }

    pub fn aller(&mut self, p: &Path) {
        let avant = self.chemin.clone();
        if self.entrer(p) && avant != self.chemin {
            self.precedents.push(avant);
            self.suivants.clear();
        }
    }

    /// `false` : en arrière ; un dossier disparu depuis est sauté.
    pub fn historique(&mut self, avant: bool) {
        loop {
            let pile = if avant { &mut self.suivants } else { &mut self.precedents };
            let Some(p) = pile.pop() else { return };
            let ici = self.chemin.clone();
            if self.entrer(&p) {
                (if avant { &mut self.precedents } else { &mut self.suivants }).push(ici);
                return;
            }
        }
    }

    pub fn peut_reculer(&self) -> bool {
        !self.precedents.is_empty()
    }
    pub fn peut_avancer(&self) -> bool {
        !self.suivants.is_empty()
    }

    pub fn monter(&mut self) {
        if let Some(p) = self.chemin.parent() {
            self.aller(&p.to_path_buf());
        }
    }

    pub fn titre(&self) -> String {
        if !self.recherche.is_empty() {
            return format!("Recherche « {} »", noms::visible(&self.recherche));
        }
        if self.chemin == maison() {
            return "Accueil".into();
        }
        if corbeille::autour(&self.chemin).as_ref() == Some(&self.chemin) {
            return "Corbeille".into();
        }
        self.chemin.file_name().map_or("/".into(), noms::visible)
    }

    /// Le fil d'Ariane : chaque morceau et son dossier
    pub fn fil(&self) -> Vec<(String, PathBuf)> {
        let m = maison();
        let (nom, base) = if self.chemin.starts_with(&m) { ("Accueil", m) } else { ("Système", "/".into()) };
        let mut v = vec![(nom.to_string(), base.clone())];
        let mut p = base.clone();
        for c in self.chemin.strip_prefix(&base).unwrap_or(Path::new("")) {
            p.push(c);
            v.push((noms::visible(c), p.clone()));
        }
        v
    }

    pub fn a_la_corbeille(&self) -> bool {
        corbeille::autour(&self.chemin).is_some()
    }

    // ---------------------------------------------------------------- contenu

    /// Relit le dossier (ou relance la recherche). Un disque lent ne fige rien : passé 150 ms, la liste arrive quand elle peut.
    pub fn actualiser(&mut self) {
        self.arret.store(true, Relaxed);
        self.arret = Arc::default();
        self.numero += 1;
        self.cherche = false;
        let (n, p, caches, tri, boite) = (self.numero, self.chemin.clone(), self.caches, self.tri, self.boite.clone());
        if let Some(v) = &mut self.veille {
            v.suivre(&p);
        }
        if !self.recherche.is_empty() {
            self.lecture = false;
            return self.lancer_recherche();
        }
        let (tx, rx) = channel();
        std::thread::spawn(move || {
            if let Err(e) = tx.send(liste::lister(&p, caches, tri)) {
                boite.poster(Evenement::Liste(n, e.0)); // plus personne n'attend : par la boîte
            }
        });
        match rx.recv_timeout(Duration::from_millis(150)) {
            Ok(r) => self.recevoir(r),
            Err(_) => {
                self.lecture = true;
                drop(rx);
            }
        }
    }

    fn recevoir(&mut self, r: Result<Vec<Entree>, String>) {
        self.lecture = false;
        let v = r.unwrap_or_else(|e| {
            self.dire(e);
            vec![]
        });
        self.poser_entrees(v);
    }

    fn poser_entrees(&mut self, v: Vec<Entree>) {
        let courant = self.viser.take().or_else(|| self.entrees.get(self.courant).map(|e| e.chemin.clone()));
        self.entrees = v;
        if !self.cherche {
            self.elaguer();
        }
        // le courant suit son fichier ; disparu, c'est son voisin
        let trouve = courant.and_then(|c| self.entrees.iter().position(|e| e.chemin == c));
        self.courant = trouve.unwrap_or(self.courant).min(self.entrees.len().saturating_sub(1));
        if self.montrer.is_some() {
            self.montrer = Some(trouve.unwrap_or(0));
        }
    }

    /// Ce qui a disparu n'est plus sélectionné.
    fn elaguer(&mut self) {
        if !self.selection.is_empty() {
            let la: HashSet<&PathBuf> = self.entrees.iter().map(|e| &e.chemin).collect();
            self.selection.retain(|p| la.contains(p));
        }
    }

    pub fn chercher(&mut self, t: &str) {
        let t = t.trim();
        if t.is_empty() && self.recherche.is_empty() {
            return;
        }
        self.recherche = t.into();
        self.annoncer = true;
        self.quitter();
        self.actualiser();
    }

    fn lancer_recherche(&mut self) {
        self.cherche = true;
        let (n, p, t, caches) = (self.numero, self.chemin.clone(), self.recherche.clone(), self.caches);
        let (arret, boite) = (self.arret.clone(), self.boite.clone());
        // relancée par un changement du dossier : les anciens résultats restent jusqu'aux nouveaux
        self.viser = self.entrees.get(self.courant).map(|e| e.chemin.clone());
        self.entrees.clear();
        std::thread::spawn(move || {
            let (mut lot, mut total, mut dernier) = (vec![], 0, Instant::now());
            let envoyer = |lot: &mut Vec<Entree>| {
                if !lot.is_empty() {
                    boite.poster(Evenement::Trouves(n, std::mem::take(lot)));
                }
            };
            liste::chercher(&p, &t, caches, &liste::montages(), || arret.load(Relaxed), |e| {
                lot.push(e);
                total += 1;
                // par lots : l'interface suit sans saccade
                if total == 1 || dernier.elapsed() > Duration::from_millis(120) {
                    envoyer(&mut lot);
                    dernier = Instant::now();
                }
                total < RECHERCHE_MAX
            });
            envoyer(&mut lot);
            boite.poster(Evenement::Cherche(n, total));
        });
    }

    /// Traite ce que les fils de fond ont déposé. `true` : quelque chose a changé.
    pub fn relever(&mut self) -> bool {
        let mut change = false;
        while let Ok(e) = self.lettres.try_recv() {
            change = true;
            self.traiter(e);
        }
        change
    }

    fn traiter(&mut self, e: Evenement) {
        match e {
            Evenement::Liste(n, r) if n == self.numero => self.recevoir(r),
            Evenement::Trouves(n, lot) if n == self.numero => {
                let mut v = std::mem::take(&mut self.entrees);
                v.extend(lot);
                let vise = self.viser.clone();
                self.poser_entrees(v);
                self.viser = vise.filter(|p| self.entrees.get(self.courant).is_none_or(|e| e.chemin != *p));
            }
            Evenement::Cherche(n, total) if n == self.numero => {
                self.cherche = false;
                self.viser = None;
                self.elaguer();
                if std::mem::take(&mut self.annoncer) {
                    self.dire(match total {
                        0 => "Aucun résultat".into(),
                        RECHERCHE_MAX => format!("{total} premiers résultats : précise ta recherche"),
                        n => format!("{n} résultat{}", s(n)),
                    });
                }
            }
            Evenement::Change(n) if self.veille.as_ref().and_then(|v| v.suivi.as_ref()).is_some_and(|(_, w)| *w == n) => self.actualiser(),
            Evenement::Liste(..) | Evenement::Trouves(..) | Evenement::Cherche(..) | Evenement::Change(_) => {}
            Evenement::Transfere(b) => self.apres_transfert(b),
            Evenement::Vide(r) => {
                self.occupe.clear();
                self.dire(bilan_vidage(&r));
                self.actualiser();
                self.suivre_corbeilles();
            }
            Evenement::Monte(dev, r, d) => {
                self.occupe.clear();
                self.poser_disques(d);
                match r {
                    Err(e) => self.dire(e),
                    Ok(()) => {
                        let m = self.disques.iter().find(|d| d.dev == dev && !d.montage.is_empty()).map(|d| d.montage.clone());
                        if let Some(m) = m {
                            self.aller(Path::new(&m));
                            self.dire("Disque ouvert");
                        }
                    }
                }
            }
            Evenement::Ejecte(r, d) => {
                self.occupe.clear();
                self.ejection.clear();
                self.poser_disques(d);
                self.dire(r.unwrap_or_else(|e| e));
            }
            Evenement::Disques(d) => self.poser_disques(d),
        }
    }

    // ---------------------------------------------------------------- réglages

    pub fn montrer_caches(&mut self, oui: bool) {
        self.caches = oui;
        self.enregistrer();
        self.actualiser();
    }

    pub fn changer_vue(&mut self) {
        self.liste = !self.liste;
        self.montrer = Some(self.courant);
        self.enregistrer();
    }

    pub fn trier(&mut self, t: Tri) {
        self.tri = t;
        self.montrer = Some(0);
        self.enregistrer();
        self.actualiser();
    }

    pub fn epingler(&mut self, p: &Path) {
        if !p.is_dir() || self.favoris.iter().any(|f| f == p) {
            return;
        }
        if p.to_str().is_none() {
            return self.dire("Ce nom ne peut pas être un favori : renomme d'abord le dossier");
        }
        self.favoris.push(p.into());
        self.dire(format!("« {} » ajouté aux favoris", noms::visible(p.file_name().unwrap_or(OsStr::new("/")))));
        self.enregistrer();
    }

    pub fn retirer_favori(&mut self, p: &Path) {
        self.favoris.retain(|f| f != p);
        self.enregistrer();
    }

    // ---------------------------------------------------------------- emplacements et disques

    pub fn lieux(&self) -> Vec<Lieu> {
        let m = maison();
        let xdg = dossiers_du_compte(&m);
        let noms = [
            ("Bureau", "DESKTOP", "Desktop", "user-desktop"),
            ("Documents", "DOCUMENTS", "Documents", "folder-documents"),
            ("Téléchargements", "DOWNLOAD", "Downloads", "folder-download"),
            ("Images", "PICTURES", "Pictures", "folder-pictures"),
            ("Musique", "MUSIC", "Music", "folder-music"),
            ("Vidéos", "VIDEOS", "Videos", "folder-videos"),
        ];
        let mut v = vec![Lieu { nom: "Accueil".into(), chemin: m.clone(), icone: "user-home", favori: false }];
        for (nom, cle, repli, icone) in noms {
            let p = xdg.iter().find(|(c, _)| c == cle).map_or_else(|| m.join(repli), |(_, p)| p.clone());
            // mêmes chemins réels que la navigation
            let Some(p) = p.canonicalize().ok().filter(|p| p.is_dir() && *p != m) else { continue };
            v.push(Lieu { nom: nom.into(), chemin: p, icone, favori: false });
        }
        for p in self.favoris.iter().filter(|p| p.is_dir()) {
            if !v.iter().any(|l| l.chemin == *p) {
                v.push(Lieu { nom: noms::visible(p.file_name().unwrap_or(OsStr::new("/"))), chemin: p.clone(), icone: "folder", favori: true });
            }
        }
        let c = corbeille::du_compte();
        v.push(Lieu { nom: "Corbeille".into(), chemin: c.canonicalize().unwrap_or(c), icone: "user-trash", favori: false });
        v.extend(self.corbeilles.iter().cloned());
        v
    }

    pub fn aller_au_lieu(&mut self, l: &Lieu) {
        if l.chemin.ends_with("Trash/files") {
            // jamais servie encore : créée vide, comme la première mise à la corbeille
            let _ = std::fs::create_dir_all(&l.chemin);
        }
        self.aller(&l.chemin);
    }

    /// Ce qui est supprimé sur une clé reste sur la clé : une ligne pour le retrouver
    fn suivre_corbeilles(&mut self) {
        let montes = self.disques.iter().filter(|d| !d.montage.is_empty());
        self.corbeilles = montes
            .filter_map(|d| {
                let p = corbeille::du_disque(Path::new(&d.montage))?;
                Some(Lieu { nom: format!("Corbeille de {}", noms::visible(&d.nom)), chemin: p, icone: "user-trash", favori: false })
            })
            .collect();
    }

    pub fn poser_disques(&mut self, d: Option<Vec<Disque>>) {
        if let Some(d) = d {
            self.disques = d;
            self.suivre_corbeilles();
        }
    }

    /// lsblk dans un fil : au départ et quand une clé arrive ou part
    pub fn relire_disques(&self) {
        let b = self.boite.clone();
        std::thread::spawn(move || b.poster(Evenement::Disques(disques::relever())));
    }

    pub fn ouvrir_disque(&mut self, d: &Disque) {
        if !d.montage.is_empty() {
            return self.aller(Path::new(&d.montage));
        }
        if !self.libre() {
            return;
        }
        self.occuper(format!("Ouverture de « {} »…", d.nom));
        let (d, b) = (d.clone(), self.boite.clone());
        std::thread::spawn(move || {
            let r = disques::monter(&d, &disques::udisks);
            b.poster(Evenement::Monte(d.dev, r, disques::relever()));
        });
    }

    /// Jamais pendant une copie : elle écrit peut-être dessus. Si l'on regarde ce disque, retour à l'accueil.
    pub fn ejecter(&mut self, d: &Disque) {
        if !self.occupe.is_empty() {
            return self.dire("Attends la fin de l'opération en cours avant d'éjecter");
        }
        if d.montage.is_empty() {
            return;
        }
        if self.chemin.starts_with(&d.montage) {
            self.aller(&maison());
        }
        // l'historique et le presse-papiers n'y ramènent plus
        self.precedents.retain(|p| !p.starts_with(&d.montage));
        self.suivants.retain(|p| !p.starts_with(&d.montage));
        // une clé à plusieurs partitions n'est éteinte que si les autres ne sont plus montées
        let eteindre = !self.disques.iter().any(|a| a.entier == d.entier && a.dev != d.dev && !a.montage.is_empty());
        self.ejection = d.dev.clone();
        self.occuper(format!("Éjection de « {} »…", d.nom));
        let (d, b, bilan) = (d.clone(), self.boite.clone(), self.bilan.clone());
        self.en_fond(move || {
            let r = disques::ejecter(&d, eteindre, &disques::udisks);
            *bilan.lock().unwrap() = r.clone().unwrap_or_else(|e| e);
            b.poster(Evenement::Ejecte(r, disques::relever()));
        });
    }

    // ---------------------------------------------------------------- opérations longues

    fn occuper(&mut self, t: String) {
        self.occupe = noms::visible(t);
        self.message.clear();
    }

    fn libre(&mut self) -> bool {
        if !self.occupe.is_empty() {
            self.dire("Attends la fin de l'opération en cours");
        }
        self.occupe.is_empty()
    }

    fn en_fond(&mut self, f: impl FnOnce() + Send + 'static) {
        self.fil = Some(std::thread::spawn(f));
    }

    /// Fenêtre fermée pendant une copie : la finir au lieu de la couper ; rend ce qu'elle a donné.
    pub fn finir(&mut self) -> Option<String> {
        let f = self.fil.take().filter(|f| !f.is_finished())?;
        let _ = f.join();
        Some(noms::visible(&*self.bilan.lock().unwrap()))
    }

    pub fn presse(&self) -> (usize, bool) {
        (self.presse.len(), self.presse_deplace)
    }

    /// Copier ou couper la sélection
    pub fn prendre(&mut self, deplace: bool) {
        let v = self.selectionnes();
        if v.is_empty() {
            return;
        }
        let n = v.len();
        self.dire(if deplace { format!("{n} élément{} à déplacer", s(n)) } else { format!("{n} élément{0} copié{0}", s(n)) });
        self.presse = v;
        self.presse_deplace = deplace;
        self.deselectionner();
    }

    pub fn coller(&mut self) {
        if self.presse.is_empty() || self.a_la_corbeille() || !self.libre() {
            return;
        }
        let (v, dest, deplace) = (self.presse.clone(), self.chemin.clone(), self.presse_deplace);
        self.occuper(if deplace { "Déplacement en cours…" } else { "Copie en cours…" }.into());
        let (b, bilan) = (self.boite.clone(), self.bilan.clone());
        self.en_fond(move || {
            let n = v.len();
            // même un défaut de l'appli ne la laisse pas « en cours »
            let r = std::panic::catch_unwind(|| copie::transferer(&v, &dest, deplace)).unwrap_or_else(|_| copie::Bilan {
                erreur: Some(Refus("Copie interrompue : l'original est gardé".into())),
                ..Default::default()
            });
            *bilan.lock().unwrap() = bilan_transfert(&r, n, deplace);
            b.poster(Evenement::Transfere(r));
        });
    }

    fn apres_transfert(&mut self, b: copie::Bilan) {
        let t = bilan_transfert(&b, self.presse.len(), self.presse_deplace);
        if self.presse_deplace {
            // arrêt en route : « Déplacer ici » reprend avec ce qui reste
            self.presse = if b.erreur.is_none() { vec![] } else { self.presse.drain(..).filter(|p| crate::appels::existe(p)).collect() };
        }
        self.occupe.clear();
        self.actualiser();
        self.dire(t);
        self.suivre_corbeilles();
    }

    // ---------------------------------------------------------------- corbeille

    pub fn jeter(&mut self, v: Vec<PathBuf>) {
        if v.is_empty() || self.a_la_corbeille() {
            return;
        }
        let (mut jetes, mut raisons) = (vec![], vec![]);
        for p in &v {
            match corbeille::jeter(p) {
                Ok(t) => jetes.push(t),
                Err(e) => raisons.push(e.0),
            }
        }
        let (n, rates) = (jetes.len(), raisons.len());
        self.deselectionner();
        self.actualiser();
        self.message.clear();
        if n == 0 {
            // un seul : dire pourquoi
            self.dire(if rates == 1 { raisons.remove(0) } else { format!("{rates} éléments n'ont pas pu aller à la corbeille") });
        } else {
            let impossibles = if rates > 0 { format!(" ({rates} impossible{})", s(rates)) } else { String::new() };
            self.annulable = format!("{n} élément{} mis à la corbeille{impossibles}", s(n));
        }
        self.jetes = jetes;
        self.suivre_corbeilles();
    }

    /// Remet exactement ce qui vient d'être jeté.
    pub fn annuler(&mut self) {
        let jetes = std::mem::take(&mut self.jetes);
        if jetes.is_empty() {
            return;
        }
        let total = jetes.len();
        let (n, erreur) = remettre(jetes.iter().rev());
        self.actualiser();
        self.dire(if n == total { format!("{n} élément{} remis en place", s(n)) } else { format!("{n} sur {total} remis en place ; {erreur}") });
        self.suivre_corbeilles();
    }

    pub fn restaurer(&mut self) {
        let v = self.selectionnes();
        if v.is_empty() {
            return;
        }
        let (n, erreur) = remettre(v.iter());
        self.deselectionner();
        self.actualiser();
        self.dire(match (n, erreur.is_empty()) {
            (0, _) => erreur,
            (_, true) => format!("{n} élément{0} restauré{0}", s(n)),
            _ => format!("{n} sur {} restaurés ; {erreur}", v.len()),
        });
        self.suivre_corbeilles();
    }

    pub fn vider(&mut self) {
        let Some(t) = corbeille::autour(&self.chemin) else { return };
        if !self.libre() {
            return;
        }
        self.jetes.clear(); // plus rien à remettre en place
        self.annulable.clear();
        self.deselectionner();
        self.occuper("Vidage de la corbeille…".into());
        let (b, bilan) = (self.boite.clone(), self.bilan.clone());
        self.en_fond(move || {
            let r = corbeille::vider(&t);
            *bilan.lock().unwrap() = bilan_vidage(&r);
            b.poster(Evenement::Vide(r));
        });
    }

    // ---------------------------------------------------------------- créer, renommer

    pub fn nouveau_dossier(&mut self, nom: &str) -> bool {
        match copie::nouveau_dossier(&self.chemin, nom) {
            Ok(p) => {
                self.arriver(p);
                self.dire(format!("Dossier « {} » créé", nom.trim()));
                true
            }
            Err(e) => {
                self.dire(e.0);
                false
            }
        }
    }

    /// Le nom à corriger, tel quel s'il est lisible
    pub fn nom_a_changer(&self) -> Option<String> {
        let v = self.selectionnes();
        if let [seul] = &v[..] { Some(seul.file_name()?.to_string_lossy().into()) } else { None }
    }

    pub fn renommer(&mut self, nom: &str) -> bool {
        let v = self.selectionnes();
        let [p] = &v[..] else { return false };
        // rien de changé : un nom à caractères cachés reste intact
        if self.nom_a_changer().as_deref() == Some(nom) {
            return true;
        }
        match copie::renommer(p, nom) {
            Ok(neuf) => {
                self.deselectionner();
                self.arriver(neuf);
                true
            }
            Err(e) => {
                self.dire(e.0);
                false
            }
        }
    }

    /// `p` vient d'apparaître ici : il devient l'élément désigné, à l'écran.
    fn arriver(&mut self, p: PathBuf) {
        self.viser = Some(p);
        self.montrer = Some(0);
        self.actualiser();
    }

    // ---------------------------------------------------------------- ouvrir

    pub fn ouvrir(&mut self, p: &Path) {
        if p.is_dir() {
            return self.aller(p);
        }
        match applis::nature(p) {
            Nature::Document => self.ouvrir_document(p),
            n => self.demander(p, n, None),
        }
    }

    fn ouvrir_document(&mut self, p: &Path) {
        if let Err(e) = applis::ouvrir(p) {
            self.dire(e);
        }
    }

    fn demander(&mut self, p: &Path, n: Nature, avec: Option<applis::Appli>) {
        let mut texte = match n {
            Nature::Raccourci => "Ce fichier est un raccourci : l'ouvrir lance la commande ci-dessous.",
            Nature::Windows => "Ce fichier est un programme Windows : il pourra lire et modifier tes fichiers.",
            Nature::Java => "Ce fichier est un programme Java : il pourra lire et modifier tes fichiers.",
            _ => "Ce fichier est un programme : il pourra lire, modifier et supprimer tes fichiers.",
        }
        .to_string();
        let (mut detail, mut bouton) = (String::new(), "Lancer".to_string());
        let autre_appli = avec.is_none() && n == Nature::Programme;
        let action = match avec {
            Some(a) => {
                let nom = noms::visible(&a.nom);
                texte += &format!(" {nom} peut l'exécuter.");
                bouton = format!("Ouvrir avec {nom}");
                Action::Avec(a.id)
            }
            None if matches!(n, Nature::Programme | Nature::Raccourci) => match applis::preparer(p) {
                Err(e) => return self.dire(e),
                Ok(l) => {
                    if n == Nature::Raccourci {
                        detail = applis::montrer(&l.commande);
                    }
                    Action::Lancer(l)
                }
            },
            None => Action::Document,
        };
        let nom = noms::visible(p.file_name().unwrap_or_default());
        self.confirmation = Some(Confirmation { chemin: p.into(), nom, texte, detail, bouton, autre_appli, action });
    }

    /// Réponse à la confirmation : seule voie vers le lancement d'un programme.
    pub fn confirmer(&mut self, oui: bool) {
        let Some(c) = self.confirmation.take().filter(|_| oui) else { return };
        match c.action {
            Action::Document => self.ouvrir_document(&c.chemin),
            Action::Lancer(l) => self.lance(applis::lancer(&c.chemin, &l)),
            Action::Avec(id) => self.lance(applis::ouvrir_avec(&id, &[c.chemin])),
        }
    }

    fn lance(&mut self, r: Result<String, String>) {
        self.dire(r.map_or_else(|e| e, |nom| format!("Ouverture de {nom}…")));
    }

    pub fn ouvrir_avec(&mut self, p: &Path, id: &str) {
        let n = applis::nature(p);
        let a = applis::trouver(id);
        // un éditeur qui déclare ce type l'ouvre comme un document ; un .exe, un .jar, ou un programme donné à une appli qui ne
        // le déclare pas (un terminal, par exemple) pourrait être exécuté : on demande
        if let Some(a) = a.filter(|a| {
            n != Nature::Document && (matches!(n, Nature::Windows | Nature::Java) || !applis::types_de(p).iter().any(|t| a.types.contains(t)))
        }) {
            return self.demander(p, n, Some(a));
        }
        self.lance(applis::ouvrir_avec(id, &[p.into()]));
    }

    pub fn terminal(&mut self) {
        let p = self.chemin.clone().into_os_string();
        let essais: [Vec<OsString>; 2] = [vec!["konsole".into(), "--workdir".into(), p.clone()], vec!["ptyxis".into(), "--working-directory".into(), p]];
        if !essais.iter().any(|c| applis::demarrer(c, &self.chemin).is_ok()) {
            self.dire("Aucun terminal trouvé");
        }
    }

    // ---------------------------------------------------------------- sélection

    /// Dans l'ordre où on les voit
    pub fn selectionnes(&self) -> Vec<PathBuf> {
        if self.selection.is_empty() {
            return vec![];
        }
        self.entrees.iter().filter(|e| self.selection.contains(&e.chemin)).map(|e| e.chemin.clone()).collect()
    }

    pub fn deselectionner(&mut self) {
        self.selection.clear();
        self.ancre = None;
    }

    pub fn tout_selectionner(&mut self) {
        self.selection = self.entrees.iter().map(|e| e.chemin.clone()).collect();
    }

    fn basculer(&mut self, i: usize) {
        if let Some(p) = self.entrees.get(i).map(|e| e.chemin.clone())
            && !self.selection.remove(&p)
        {
            self.selection.insert(p);
        }
    }

    /// De l'ancre (l'élément courant au premier Maj) à `i`, en plus de ce qui était sélectionné ; revenir vers l'ancre ne
    /// retire que ce que Maj avait ajouté.
    fn etendre(&mut self, i: usize) {
        let a = self.ancre.as_ref().and_then(|a| self.entrees.iter().position(|e| e.chemin == *a)).unwrap_or_else(|| {
            let a = self.courant.min(self.entrees.len().saturating_sub(1));
            self.ancre = self.entrees.get(a).map(|e| e.chemin.clone());
            self.deja = self.selection.clone();
            a
        });
        self.selection = self.deja.clone();
        let plage = self.entrees.iter().take(a.max(i) + 1).skip(a.min(i));
        self.selection.extend(plage.map(|e| e.chemin.clone()));
    }

    /// Toucher ou clic : ouvre, ou sélectionne si une sélection est en cours.
    pub fn cliquer(&mut self, i: usize, maj: bool, ctrl: bool, droit: bool) {
        let Some(p) = self.entrees.get(i).map(|e| e.chemin.clone()) else { return };
        if maj && !droit {
            self.etendre(i);
            self.courant = i;
            return;
        }
        self.ancre = None;
        self.courant = i;
        if droit {
            self.selection.insert(p);
        } else if ctrl || !self.selection.is_empty() {
            self.basculer(i);
        } else {
            self.ouvrir(&p);
        }
    }

    /// Appui long
    pub fn maintenir(&mut self, i: usize) {
        self.ancre = None;
        self.courant = i.min(self.entrees.len().saturating_sub(1));
        self.basculer(i);
    }

    pub fn designe(&self) -> Option<PathBuf> {
        self.entrees.get(self.courant).map(|e| e.chemin.clone())
    }

    // ---------------------------------------------------------------- clavier

    fn se_poser(&mut self, i: usize) {
        self.courant = i;
        self.montrer = Some(i);
    }

    pub fn deplacer(&mut self, d: Deplacement, colonnes: usize, page: usize, maj: bool) {
        let Some(dernier) = self.entrees.len().checked_sub(1) else { return };
        let (i, c, page) = (self.courant.min(dernier), colonnes.max(1), page.max(1) * colonnes.max(1));
        let but = match d {
            Deplacement::Gauche => i.saturating_sub(1),
            Deplacement::Droite => (i + 1).min(dernier),
            Deplacement::Haut => i.checked_sub(c).unwrap_or(i),
            // dernière rangée incomplète : on y va quand même, sur son dernier élément
            Deplacement::Bas => if i / c < dernier / c { (i + c).min(dernier) } else { i },
            Deplacement::PageHaut => i.checked_sub(page).unwrap_or(i % c),
            Deplacement::PageBas => (i + page).min(dernier),
            Deplacement::Debut => 0,
            Deplacement::Fin => dernier,
        };
        if maj {
            self.etendre(but);
        } else {
            self.ancre = None;
        }
        self.se_poser(but);
    }

    /// Entrée ou Espace sur l'élément désigné
    pub fn agir(&mut self, ouvrir: bool) {
        self.ancre = None;
        if !ouvrir {
            self.basculer(self.courant);
        } else if let Some(p) = self.designe() {
            self.ouvrir(&p);
        }
    }

    /// Suppr : la sélection, sinon l'élément désigné (`anneau` : il l'est à l'écran). Rien dans la corbeille.
    pub fn supprimer(&mut self, anneau: bool) {
        let v = self.selectionnes();
        if !v.is_empty() {
            self.jeter(v);
        } else if anneau && let Some(p) = self.designe() {
            self.jeter(vec![p]);
        }
    }

    /// Lettres tapées : le premier nom qui commence ainsi après le courant ; la même lettre répétée passe au suivant. Une
    /// seconde sans rien taper, et on recommence un mot.
    pub fn taper(&mut self, t: &str) {
        if self.frappe.is_none_or(|f| f.elapsed() > Duration::from_secs(1)) {
            self.tape.clear();
        }
        self.frappe = Some(Instant::now());
        let t = t.to_lowercase();
        let repete = !self.tape.is_empty() && self.tape == t.repeat(self.tape.chars().count());
        self.tape += &t;
        // d'abord le mot entier (« aa » peut exister), en restant sur place s'il convient encore
        let depuis = if self.tape.chars().count() > 1 { self.courant } else { self.courant + 1 };
        let mot = self.tape.clone();
        let but = self.commencant_par(&mot, depuis).or_else(|| if repete { self.commencant_par(&t, self.courant + 1) } else { None });
        if let Some(i) = but {
            self.ancre = None;
            self.se_poser(i);
        }
    }

    #[cfg(test)]
    fn oublier_frappe(&mut self) {
        self.frappe = None;
    }

    fn commencant_par(&self, t: &str, depuis: usize) -> Option<usize> {
        let (t, n) = (noms::simplifier(t), self.entrees.len());
        if t.is_empty() || n == 0 {
            return None;
        }
        (0..n).map(|k| (depuis + k) % n).find(|i| noms::simplifier(&self.entrees[*i].nom().to_string_lossy()).starts_with(&t))
    }

    // ---------------------------------------------------------------- fenêtre cachée

    /// Fenêtre cachée : plus rien n'est surveillé.
    pub fn dormir(&mut self) {
        if let Some(v) = &mut self.veille {
            v.arreter();
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Deplacement {
    Gauche,
    Droite,
    Haut,
    Bas,
    PageHaut,
    PageBas,
    Debut,
    Fin,
}

fn remettre<'a>(v: impl Iterator<Item = &'a PathBuf>) -> (usize, String) {
    let (mut n, mut erreur) = (0, String::new());
    for t in v {
        match corbeille::restaurer(t) {
            Ok(_) => n += 1,
            Err(e) => erreur = e.0,
        }
    }
    (n, erreur)
}

fn bilan_transfert(b: &copie::Bilan, total: usize, deplace: bool) -> String {
    let n = b.arrives.len();
    match &b.erreur {
        None => format!("{n} élément{0} {1}{0}", s(n), if deplace { "déplacé" } else { "collé" }),
        Some(e) if n > 0 && n < total => format!("{} ({n} sur {total} {} avant)", e.0, if deplace { "déplacés" } else { "copiés" }),
        Some(e) => e.0.clone(),
    }
}

fn bilan_vidage(r: &Result<(u64, u64), Refus>) -> String {
    match r {
        Err(e) => e.0.clone(),
        Ok((n, 0)) => format!("Corbeille vidée ({n} élément{})", s(*n as usize)),
        Ok((n, k)) => format!("Corbeille vidée ({n} élément{}), {k} impossible{} à supprimer", s(*n as usize), s(*k as usize)),
    }
}

/// `~/.config/user-dirs.dirs` : [("DOWNLOAD", "/home/x/Téléchargements"), …]
fn dossiers_du_compte(m: &Path) -> Vec<(String, PathBuf)> {
    let t = std::fs::read(reglages().with_file_name("user-dirs.dirs")).unwrap_or_default();
    let lignes = t.split(|o| *o == b'\n').filter_map(|l| {
        let l = l.trim_ascii().strip_prefix(b"XDG_")?;
        let i = l.windows(6).position(|w| w == b"_DIR=\"")?;
        let v = l[i + 6..].strip_suffix(b"\"")?;
        let p = match v.strip_prefix(b"$HOME") {
            Some(r) => m.join(OsStr::from_bytes(r.strip_prefix(b"/").unwrap_or(r))),
            None => PathBuf::from(OsString::from_vec(v.to_vec())),
        };
        Some((String::from_utf8_lossy(&l[..i]).into(), p)).filter(|x: &(String, PathBuf)| x.1.is_absolute())
    });
    lignes.collect()
}

/// Un dossier donné en argument : « file:///… » ou un chemin. Pour un fichier, le dossier qui le contient.
pub fn depart(a: &OsStr) -> Option<PathBuf> {
    let p: PathBuf = match a.as_bytes().strip_prefix(b"file://") {
        Some(r) => corbeille::lire_protege(&r[r.iter().position(|o| *o == b'/')?..]).into(),
        None => a.into(),
    };
    let p = if let Ok(r) = p.strip_prefix("~") { maison().join(r) } else { p };
    let p = std::path::absolute(p).ok()?;
    if p.is_dir() { Some(p) } else { p.symlink_metadata().ok().and_then(|_| Some(p.parent()?.into())) }
}

// -------------------------------------------------------------------- surveillance du dossier ouvert

/// Un fil qui dort dans le noyau jusqu'à ce que le dossier change.
struct Veille {
    fd: Arc<OwnedFd>,
    suivi: Option<(PathBuf, i32)>,
}

impl Veille {
    fn nouvelle(boite: Boite) -> Option<Veille> {
        let fd = Arc::new(inotify::init(inotify::CreateFlags::CLOEXEC).ok()?);
        let f = fd.clone();
        std::thread::spawn(move || {
            let mut tampon = [std::mem::MaybeUninit::uninit(); 8192];
            loop {
                let mut lecteur = inotify::Reader::new(&*f, &mut tampon);
                let mut lequel = match lecteur.next() {
                    Err(rustix::io::Errno::INTR) => continue,
                    Err(_) => return,
                    // la fin d'une surveillance n'est pas un changement du dossier
                    Ok(e) if e.events() == inotify::ReadFlags::IGNORED => continue,
                    Ok(e) => e.wd(),
                };
                // une copie de 1 000 fichiers ne relit pas le dossier 1 000 fois
                std::thread::sleep(Duration::from_millis(250));
                while !lecteur.is_buffer_empty() {
                    match lecteur.next() {
                        Ok(e) if e.events() != inotify::ReadFlags::IGNORED => lequel = lequel.max(e.wd()),
                        _ => {}
                    }
                }
                // le numéro du dossier : un changement de celui d'avant sera ignoré
                boite.poster(Evenement::Change(lequel));
            }
        });
        Some(Veille { fd, suivi: None })
    }

    fn suivre(&mut self, p: &Path) {
        if self.suivi.as_ref().is_some_and(|(s, _)| s == p) {
            return;
        }
        self.arreter();
        use inotify::WatchFlags as W;
        let quoi = W::CREATE | W::DELETE | W::MOVED_FROM | W::MOVED_TO | W::CLOSE_WRITE | W::ATTRIB | W::DELETE_SELF | W::MOVE_SELF | W::ONLYDIR;
        self.suivi = inotify::add_watch(&*self.fd, p, quoi).ok().map(|w| (p.into(), w));
    }

    fn arreter(&mut self) {
        if let Some((_, w)) = self.suivi.take() {
            let _ = inotify::remove_watch(&*self.fd, w);
        }
    }
}

#[cfg(test)]
pub(crate) mod tests;
