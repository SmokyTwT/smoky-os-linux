//! Carte « Sauvegarde » : ce qu'elle dit. Le travail est fait par la commande smoky-sauvegarde, lancée dans sa propre session :
//! fermer Helper n'interrompt ni une sauvegarde ni une restauration.

use crate::modele::maison;
use smoky_session::commande::commande;
use smoky_session::ecrit::{faire, plein, t, texte, var};
use smoky_session::temps::{Quand, civil, heure_locale, maintenant};
use smokyd::json::{self, Val};
use std::io;
use std::os::unix::process::CommandExt;
use std::process::{Child, Stdio};

/// Jours pendant lesquels la carte redit ce qu'il reste à faire après une restauration
const RAPPEL: i64 = 7;
/// Jours sans sauvegarde avant de le montrer en ambre
const RETARD: i64 = 14;
const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

// ---------------------------------------------------------------- la commande

/// La commande part tout de suite, sans attendre.
pub fn lancer(args: &[String]) -> io::Result<Child> {
    let outil = var("SMOKY_SAUVEGARDE_CMD").unwrap_or_else(|| "/usr/bin/smoky-sauvegarde".into());
    let mut c = commande(&[&outil]);
    c.args(args).arg("--json").stdout(Stdio::piped()).stderr(Stdio::null());
    // SAFETY : setsid est permis entre fork et exec, il n'alloue rien.
    unsafe {
        c.pre_exec(|| rustix::process::setsid().map(|_| ()).map_err(io::Error::from));
    }
    c.spawn()
}

fn erreur(e: &str) -> Val {
    faire([("erreur", t(e))])
}

/// Attend sa réponse : la dernière ligne, un objet JSON. Aucune durée maximale : une grosse copie sur une clé lente est normale.
pub fn reponse(enfant: io::Result<Child>) -> Val {
    let sortie = match enfant.and_then(Child::wait_with_output) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return erreur("outil de sauvegarde introuvable"),
        Err(_) => String::new(),
        Ok(s) => String::from_utf8_lossy(&s.stdout).into_owned(),
    };
    match sortie.trim().lines().last().and_then(json::lire) {
        Some(v @ Val::Objet(_)) => v,
        _ => erreur("la sauvegarde s'est arrêtée sans répondre"),
    }
}

// ---------------------------------------------------------------- phrases

pub fn taille(octets: f64) -> String {
    for (unite, n) in [("Go", 30), ("Mo", 20), ("ko", 10)] {
        let n = f64::from(1u32 << n);
        if octets >= n {
            return format!("{:.1} {unite}", octets / n).replace('.', ",");
        }
    }
    format!("{octets} octets")
}

fn poids(v: Option<&Val>) -> String {
    taille(nombre(v))
}

fn nombre(v: Option<&Val>) -> f64 {
    v.and_then(Val::nombre).unwrap_or(0.0)
}

fn heure(q: Quand) -> String {
    format!("{:02}:{:02}", q.heure(), q.minute())
}

/// « 22 déc. 2026 à 19:27 »
pub fn date(iso: &str) -> String {
    let Some(q) = heure_locale(iso) else { return "date inconnue".into() };
    let (a, m, j) = civil(q.jour());
    format!("{j} {} {a} à {}", MOIS[m as usize - 1], heure(q))
}

fn jours(iso: &str, n: Quand) -> i64 {
    heure_locale(iso).map_or(0, |q| n.jour() - q.jour())
}

/// « aujourd'hui à 19:27 », « hier à 08:02 », « il y a 12 jours »
pub fn depuis(iso: &str, n: Quand) -> String {
    let Some(q) = heure_locale(iso) else { return "date inconnue".into() };
    match jours(iso, n) {
        ..=0 => format!("aujourd'hui à {}", heure(q)),
        1 => format!("hier à {}", heure(q)),
        j => format!("il y a {j} jours"),
    }
}

fn accorde(n: i64, un: &str, plusieurs: &str) -> String {
    format!("{n} {}", if n > 1 { plusieurs } else { un })
}

/// Première lettre en capitale
pub fn phrase(t: &str) -> String {
    let mut c = t.chars();
    c.next().map(|p| p.to_uppercase().chain(c).collect()).unwrap_or_default()
}

fn noms<'a>(cles: impl Iterator<Item = &'a str>) -> String {
    let nom = |c| match c {
        "documents" => "Documents",
        "images" => "Images",
        "bureau" => "Bureau",
        _ => "",
    };
    cles.map(nom).collect::<Vec<_>>().join(", ")
}

pub fn textes(v: Option<&Val>) -> Vec<String> {
    v.map(Val::liste).unwrap_or_default().iter().map(|x| texte(Some(x))).collect()
}

// ---------------------------------------------------------------- l'état

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Archive {
    pub nom: String,
    pub date: String,
    pub detail: String,
    pub bonne: bool,
}

/// « Mes documents » : ce qui est choisi, et l'âge de la dernière copie
#[derive(Debug, Default, Clone, PartialEq)]
pub struct Documents {
    pub choix: Vec<String>,
    pub titre: String,
    pub faits: bool,
    pub retard: bool,
    pub probleme: String,
}

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Etat {
    pub pret: bool,
    pub dossier: String,
    /// `Some(true)` : le dossier du compte
    pub defaut: Option<bool>,
    pub cle: String,
    /// (nom, chemin) des clés branchées
    pub cles: Vec<(String, String)>,
    pub auto: bool,
    pub garder: i64,
    pub exclus: Vec<String>,
    pub archives: Vec<Archive>,
    pub probleme: String,
    pub documents: Documents,
    pub titre: String,
    pub detail: String,
    pub retard: bool,
    pub rappels: Vec<String>,
    pub annuler: String,
}

pub fn presenter_documents(d: Option<&Val>, n: Quand) -> Documents {
    let champ = |c| d.and_then(|d| d.get(c)).filter(|v| plein(Some(v)));
    let (choix, der, ech) = (textes(champ("choix")), champ("derniere"), champ("echec"));
    let quand = der.map(|x| texte(x.get("quand"))).unwrap_or_default();
    let mut r = Documents { faits: der.is_some(), ..Default::default() };
    if !choix.is_empty() {
        let suite = der.map_or("pas encore copiés, touche « Sauvegarder maintenant »".into(), |x| {
            let fichiers = accorde(nombre(x.get("fichiers")) as i64, "fichier", "fichiers");
            format!("{}, {fichiers}, {}", depuis(&quand, n), poids(x.get("taille")))
        });
        r.titre = format!("{} : {suite}", noms(choix.iter().map(String::as_str)));
        r.retard = der.is_none() || jours(&quand, n) > RETARD;
        if let Some(e) = ech {
            r.probleme = format!("Tes documents n'ont pas été copiés : {}", texte(e.get("message")));
        }
    }
    r.choix = choix;
    r
}

/// L'état donné par smoky-sauvegarde, avec les textes de la carte.
pub fn presenter(e: &Val, n: Quand) -> Etat {
    let Some(dossier) = e.get("dossier").and_then(Val::texte) else { return Etat { garder: 10, ..Default::default() } };
    let champ = |c| e.get(c).filter(|v| plein(Some(v)));
    let (der, ann) = (champ("derniere"), champ("annulable"));
    let interrompue = ann.is_some_and(|a| plein(a.get("interrompue")));
    let mut probleme = texte(champ("absent"));
    if let Some(x) = champ("echec").filter(|_| probleme.is_empty()) {
        probleme = format!("Le {}, la sauvegarde automatique a échoué : {}", date(&texte(x.get("quand"))), texte(x.get("message")));
    }
    if interrompue {
        probleme = "Une restauration a été interrompue : annule-la pour retrouver tes fichiers d'avant.".into();
    }
    let archives = e.get("sauvegardes").map(Val::liste).unwrap_or_default().iter().map(|a| {
        let (nom, bonne) = (texte(a.get("nom")), plein(a.get("bonne")));
        let raison = Some(texte(a.get("erreur"))).filter(|r| !r.is_empty()).unwrap_or("abîmée".into());
        Archive {
            date: if bonne { date(&texte(a.get("quand"))) } else { nom.clone() },
            detail: if bonne { format!("{} · {}", poids(a.get("taille")), textes(a.get("applis")).join(", ")) } else { format!("inutilisable : {raison}") },
            nom,
            bonne,
        }
    });
    let (cle, auto) = (texte(e.get("cle")), e.get("auto").is_some_and(Val::vrai));
    let ann_quand = ann.map(|a| texte(a.get("quand"))).unwrap_or_default();
    let der_quand = der.map(|d| texte(d.get("quand"))).unwrap_or_default();
    Etat {
        pret: true,
        dossier: if cle.is_empty() {
            dossier.replacen(&(maison() + "/"), "~/", 1)
        } else {
            format!("{cle} › {}", dossier.trim_end_matches('/').rsplit('/').next().unwrap_or_default())
        },
        defaut: Some(e.get("defaut").is_some_and(Val::vrai)),
        cles: e.get("cles").map(Val::liste).unwrap_or_default().iter().map(|c| (texte(c.get("nom")), texte(c.get("chemin")))).collect(),
        cle,
        auto,
        garder: e.get("garder").and_then(Val::nombre).unwrap_or(10.0) as i64,
        exclus: textes(e.get("exclus")),
        archives: archives.collect(),
        probleme: phrase(&probleme),
        documents: presenter_documents(e.get("documents"), n),
        titre: der.map_or("Aucune sauvegarde".into(), |_| format!("Dernière sauvegarde : {}", depuis(&der_quand, n))),
        detail: der.map_or("Tes cours, ton budget et ton emploi du temps n'existent qu'à un seul endroit.".into(), |d| {
            format!("{} · {}", date(&der_quand), poids(d.get("taille")))
        }),
        retard: der.is_none() || jours(&der_quand, n) > RETARD,
        // plus rien une fois annulée, ou passé RAPPEL jours
        rappels: ann
            .filter(|_| !interrompue && (0..RAPPEL).contains(&jours(&ann_quand, n)))
            .map(|a| textes(a.get("rappels")).into_iter().filter(|x| !(auto && x.starts_with("Sauvegarde automatique"))).collect())
            .unwrap_or_default(),
        annuler: ann.map(|_| format!("Annuler la restauration du {}", date(&ann_quand))).unwrap_or_default(),
    }
}

// ---------------------------------------------------------------- aperçu, tailles, recherche

/// Ce qu'une restauration changerait
#[derive(Debug, Default, Clone, PartialEq)]
pub struct Apercu {
    pub nom: String,
    pub date: String,
    pub change: i64,
    pub lignes: Vec<String>,
    pub ouvertes: Vec<String>,
    pub rappels: Vec<String>,
}

pub fn presenter_apercu(r: &Val) -> Apercu {
    Apercu {
        nom: texte(r.get("nom")),
        date: date(&texte(r.get("quand"))),
        change: match r.get("change") {
            Some(Val::Liste(l)) => l.len() as i64,
            v => nombre(v) as i64,
        },
        lignes: textes(r.get("lignes")),
        ouvertes: textes(r.get("ouvertes")),
        rappels: textes(r.get("rappels")),
    }
}

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Dossier {
    pub cle: String,
    pub nom: String,
    pub detail: String,
    pub present: bool,
}

/// Tailles à montrer avant de choisir
#[derive(Debug, Default, Clone, PartialEq)]
pub struct Mesure {
    pub dossiers: Vec<Dossier>,
    pub laisses: Vec<String>,
    pub exclus: Vec<String>,
    pub place: String,
    pub manque: bool,
}

pub fn presenter_mesure(m: &Val) -> Mesure {
    let libre = m.get("libre").and_then(Val::nombre);
    let (mut dossiers, mut laisses, mut total) = (vec![], vec![], 0.0);
    for x in m.get("dossiers").map(Val::liste).unwrap_or_default() {
        let (present, a_copier) = (plein(x.get("present")), nombre(x.get("a_copier")));
        let mut detail = if present { texte(x.get("texte")) } else { "absent de ce PC".into() };
        if present && libre.is_some() && 0.0 < a_copier && a_copier < nombre(x.get("taille")) {
            detail += &format!(", dont {} à copier", taille(a_copier));
        }
        dossiers.push(Dossier { cle: texte(x.get("cle")), nom: texte(x.get("nom")), detail, present });
        laisses.extend(textes(x.get("laisses")));
        total += a_copier;
    }
    let raison = texte(m.get("raison"));
    let trop = libre.is_some_and(|l| total > l);
    let place = match libre {
        _ if !raison.is_empty() => phrase(&raison),
        Some(l) => {
            let suite = if trop { ". Tout ne tiendra pas : choisis un seul dossier, ou une clé plus grande" } else { "" };
            format!("Place libre sur la clé : {}{suite}", taille(l))
        }
        None => String::new(),
    };
    if laisses.len() > 8 {
        let reste = laisses.split_off(8).len();
        laisses.push(format!("et {reste} autres (« smoky-sauvegarde documents » les montre)"));
    }
    Mesure { dossiers, laisses, exclus: textes(m.get("exclus")), place, manque: !raison.is_empty() || trop }
}

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Trouve {
    pub reference: String,
    pub copie: String,
    pub nom: String,
    pub detail: String,
}

/// (phrase, fichiers trouvés dans la copie)
pub fn presenter_trouves(l: &[Val]) -> (String, Vec<Trouve>) {
    let titre = match l.len() {
        0 => "Rien trouvé dans la copie.",
        1..30 => "",
        _ => "Les 30 premiers : précise le nom pour en voir d'autres.",
    };
    let fichiers = l.iter().map(|x| {
        let ancienne = if plein(x.get("ancienne")) { " · ancienne version" } else { "" };
        Trouve {
            reference: texte(x.get("ref")),
            copie: texte(x.get("copie")),
            nom: texte(x.get("nom")),
            detail: format!("{} · {} · {}{ancienne}", texte(x.get("ou")), date(&texte(x.get("quand"))), poids(x.get("taille"))),
        }
    });
    (titre.into(), fichiers.collect())
}

/// Ce qui vient d'être fait, en une phrase.
pub fn bilan(quoi: &str, r: &Val) -> String {
    let compte = |c: &str| match r.get(c) {
        Some(Val::Liste(l)) => l.len() as i64,
        v => nombre(v) as i64,
    };
    match quoi {
        "faire" => {
            let abimes = textes(r.get("abimes"));
            let d = r.get("documents");
            let copies = nombre(d.and_then(|d| d.get("copies"))) as i64;
            if !abimes.is_empty() {
                format!("Sauvegarde faite, mais déjà abîmé : {}", abimes[..abimes.len().min(2)].join(", "))
            } else if d.is_some_and(|d| plein(d.get("erreur"))) {
                "Applis sauvegardées, mais pas tes documents : la raison est dans la carte".into()
            } else {
                let suite = if copies > 0 { format!(", {}", accorde(copies, "document copié", "documents copiés")) } else { String::new() };
                format!("Sauvegarde faite et relue ({}){suite}", poids(r.get("taille")))
            }
        }
        "dossiers" => match textes(r.get("choix")) {
            l if l.is_empty() => "Plus aucun dossier de documents choisi".into(),
            l => format!("Sauvegardés avec le reste : {}", noms(l.iter().map(String::as_str))),
        },
        "remettre" => match r.get("resultat").and_then(Val::texte) {
            Some("remis") => format!("Remis à sa place : {}", texte(r.get("nom"))),
            Some("identique") => "Ce fichier est déjà le même sur ce PC".into(),
            _ => format!("Ta version est gardée, la copie est à côté : {}", texte(r.get("nom"))),
        },
        "tout" => {
            let mut t = accorde(compte("remis"), "fichier remis", "fichiers remis");
            if compte("gardes") > 0 {
                t += &format!(", {}", accorde(compte("gardes"), "différent gardé", "différents gardés"));
            }
            if compte("rates") > 0 {
                t += &format!(", {}", accorde(compte("rates"), "impossible", "impossibles"));
            }
            t
        }
        "restaurer" if plein(r.get("rappels")) => "Restauré. Il reste à faire : c'est écrit dans la carte".into(),
        "restaurer" if plein(r.get("change")) => "Restauré".into(),
        "restaurer" => "Tout était déjà identique".into(),
        "annuler" => "Restauration annulée : tout est comme avant".into(),
        "auto" if plein(r.get("auto")) => "Sauvegarde automatique activée".into(),
        "auto" => "Sauvegarde automatique désactivée".into(),
        _ => "Dossier de sauvegarde changé".into(),
    }
}

// ---------------------------------------------------------------- la carte

pub struct Sauvegarde {
    pub etat: Etat,
    /// commande en cours : faire, restaurer, annuler, dossier, auto, apercu, mesure…
    pub occupe: String,
    pub erreur: String,
    pub apercu: Option<Apercu>,
    pub mesure: Mesure,
    pub trouves: (String, Vec<Trouve>),
    pub lecture: bool,
    /// relecture demandée pendant une commande ou une lecture : faite juste après
    pub relire: bool,
}

impl Default for Sauvegarde {
    fn default() -> Self {
        Sauvegarde {
            etat: presenter(&Val::Nul, Quand(0)),
            occupe: String::new(),
            erreur: String::new(),
            apercu: None,
            mesure: Mesure::default(),
            trouves: Default::default(),
            lecture: false,
            relire: false,
        }
    }
}

impl Sauvegarde {
    /// Une commande peut-elle partir ? L'état est lu à part : il ne retient pas les boutons. Une seule commande à la fois.
    pub fn prendre(&mut self, quoi: &str) -> bool {
        if quoi == "etat" {
            self.relire = self.lecture || !self.occupe.is_empty();
            self.lecture |= !self.relire;
            return !self.relire;
        }
        let libre = self.occupe.is_empty();
        if libre {
            (self.occupe, self.erreur) = (quoi.into(), String::new());
        }
        libre
    }

    /// La réponse d'une commande. Rend (phrase à montrer un instant, état à relire maintenant).
    pub fn recevoir(&mut self, quoi: &str, r: &Val) -> (Option<String>, bool) {
        let e = phrase(&texte(r.get("erreur")));
        if quoi == "etat" {
            self.lecture = false;
            if !e.is_empty() {
                self.erreur = e;
            }
            self.etat = presenter(r, maintenant());
            return (None, self.relire);
        }
        let bien = e.is_empty();
        (self.occupe, self.erreur) = (String::new(), e);
        let mut dit = None;
        match quoi {
            "apercu" => self.apercu = bien.then(|| presenter_apercu(r)),
            "mesure" => self.mesure = if bien { presenter_mesure(r) } else { Mesure::default() },
            "chercher" if bien => self.trouves = presenter_trouves(r.get("trouves").map(Val::liste).unwrap_or_default()),
            "chercher" => self.trouves = Default::default(),
            _ if bien => {
                if ["restaurer", "annuler"].contains(&quoi) {
                    self.apercu = None;
                }
                dit = Some(bilan(quoi, r));
            }
            _ => {}
        }
        (dit, !["apercu", "mesure", "chercher"].contains(&quoi) || self.relire)
    }
}

/// Les mots cherchés, jamais pris pour une option
pub fn mots(t: &str) -> Vec<String> {
    t.split_whitespace().map(|m| m.trim_start_matches('-').to_string()).filter(|m| !m.is_empty()).collect()
}
