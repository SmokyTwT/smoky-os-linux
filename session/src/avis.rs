//! Notifications (notify-send) et mémoire de ce qui a déjà été dit.

use crate::commande::{self, sortie};
use crate::ecrit::{self, Objet};
use crate::temps::{Quand, SECONDE, unix};
use smokyd::json::Val;
use std::collections::HashMap;
use std::path::PathBuf;
use std::time::Duration;

/// Ce qui a déjà été dit dans cette session, gardé dans XDG_RUNTIME_DIR (tmpfs, vidé à la déconnexion) : un redémarrage du
/// service ne répète rien. Un avis lié à une situation (câble branché, mode BEAST…) ne peut revenir qu'après `repos`
/// secondes sans elle : un câble qui bouge ou un réveil de veille ne le relance pas.
pub struct Avis {
    fichier: PathBuf,
    dits: Objet,
    /// situation en cours → dernière fois qu'elle a été vue (horloge sans la veille)
    vus: HashMap<String, f64>,
    repos: f64,
}

impl Default for Avis {
    fn default() -> Self {
        Self::new()
    }
}

impl Avis {
    pub fn new() -> Avis {
        let fichier = ecrit::session().join("smoky-notify.json");
        Avis { dits: ecrit::objet(&fichier), fichier, vus: HashMap::new(), repos: ecrit::nombre("SMOKY_NOTIFY_REPOS", 30.0) }
    }

    fn garder(&self) {
        // pas de dossier de session : l'avis reste mémorisé tant que le service tourne
        if self.fichier.parent().is_some_and(|d| d.is_dir()) {
            let _ = ecrit::remplacer(&self.fichier, &ecrit::json(&Val::Objet(self.dits.clone())));
        }
    }

    /// true la première fois que « cle » prend cette valeur (empreinte d'une mise à jour…).
    pub fn nouveau(&mut self, cle: &str, valeur: Val) -> bool {
        if self.dits.get(cle) == Some(&valeur) {
            return false;
        }
        self.dits.insert(cle.into(), valeur);
        self.garder();
        true
    }

    pub fn dit(&self, cle: &str) -> bool {
        ecrit::plein(self.dits.get(cle))
    }

    /// true quand la situation commence. `present` None : on ne peut pas savoir, rien ne change.
    pub fn debut(&mut self, cle: &str, present: Option<bool>, t: f64) -> bool {
        let dit = self.dits.get(cle) == Some(&Val::Bool(true));
        if present == Some(true) || (present.is_none() && dit) || (dit && !self.vus.contains_key(cle)) {
            self.vus.insert(cle.into(), t);
        }
        if present == Some(true) {
            return self.nouveau(cle, Val::Bool(true));
        }
        if dit && t - self.vus[cle] >= self.repos {
            self.oublier(cle);
        }
        false
    }

    pub fn oublier(&mut self, cle: &str) {
        if self.dits.remove(cle).is_some() {
            self.garder();
        }
    }
}

/// « Ne pas déranger » de Plasma (choisi, ou automatique : plein écran, écran dupliqué, jeu ou cours). Sans réponse : None.
pub fn inhibe() -> Option<bool> {
    let r = sortie(&["busctl", "--user", "--timeout=2", "get-property", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
        "org.freedesktop.Notifications", "Inhibited"], 5.0)?;
    match r.trim() {
        "b true" => Some(true),
        "b false" => Some(false),
        _ => None,
    }
}

pub fn ne_pas_deranger() -> bool {
    inhibe() == Some(true)
}

#[derive(Clone)]
pub struct Message {
    pub titre: String,
    pub texte: String,
    /// low, normal ou critical
    pub urgence: &'static str,
    /// (clé, texte) des boutons
    pub boutons: Vec<(&'static str, &'static str)>,
    /// envois au plus : Plasma peut ne pas être prêt à l'ouverture de la session
    pub essais: u32,
    pub planner: bool,
}

impl Message {
    pub fn new(titre: impl Into<String>, texte: impl Into<String>) -> Message {
        Message { titre: titre.into(), texte: texte.into(), urgence: "normal", boutons: Vec::new(), essais: 1, planner: false }
    }
    pub fn urgence(mut self, u: &'static str) -> Self {
        self.urgence = u;
        self
    }
    pub fn boutons(mut self, b: &[(&'static str, &'static str)]) -> Self {
        self.boutons = b.to_vec();
        self
    }
    pub fn essais(mut self, n: u32) -> Self {
        self.essais = n;
        self
    }

    /// Affiche ; renvoie la clé du bouton choisi, ou vide. Attend la réponse s'il y a des boutons (10 min au plus).
    pub fn envoyer(&self) -> String {
        let boutons: Vec<String> = self.boutons.iter().map(|(c, t)| format!("--action={c}={t}")).collect();
        let (appli, icone) = if self.planner { ("SMOKY PLANNER", "smoky-planner") } else { ("SMOKY OS", "smoky-helper") };
        let mut argv = vec!["notify-send", "-a", appli, "-i", icone, "-u", self.urgence];
        argv.extend(boutons.iter().map(String::as_str));
        argv.extend([self.titre.as_str(), self.texte.as_str()]);
        for essai in 0..self.essais {
            if essai > 0 {
                std::thread::sleep(Duration::from_secs_f64(ecrit::nombre("SMOKY_NOTIFY_ENCORE", 20.0)));
            }
            match commande::lancer(commande::commande(&argv), if boutons.is_empty() { 10.0 } else { 600.0 }) {
                Ok(s) if s.ok => return s.texte.trim().into(),
                Ok(_) => {}
                Err(_) => break,
            }
        }
        String::new()
    }
}

/// Une commande de smokyd, par son socket ; sa réponse, ou « err … ».
pub fn smokyd(ordre: &str) -> String {
    use std::io::{BufRead, BufReader, Write};
    let parler = || {
        let mut s = std::os::unix::net::UnixStream::connect(ecrit::run().join("control.sock"))?;
        s.set_read_timeout(Some(Duration::from_secs(5)))?;
        s.set_write_timeout(Some(Duration::from_secs(5)))?;
        s.write_all(format!("{ordre}\n").as_bytes())?;
        let mut l = String::new();
        BufReader::new(s).read_line(&mut l).map(|_| l.trim().to_string())
    };
    parler().unwrap_or_else(|e: std::io::Error| format!("err {e}"))
}

/// Périodes de « jours » écoulées depuis cette date (avec fuseau) : un avis redevient nouveau à chaque période. Le PC se met en
/// veille plus qu'il ne redémarre : une session dure des semaines, et une mise à jour prête y serait oubliée.
pub fn tranche(depuis: Option<&Val>, jours: i64) -> i64 {
    match depuis.and_then(Val::texte).and_then(Quand::lire) {
        Some((q, Some(d))) => (((unix() - ((q.0 - d) / SECONDE) as f64) / 86_400.0).floor() as i64).div_euclid(jours).max(0),
        _ => 0,
    }
}

pub fn redemarrer() {
    commande::ouvrir(&["systemctl", "reboot"]);
}

const REDEMARRER: &[(&str, &str)] = &[("reboot", "Redémarrer maintenant"), ("plus-tard", "Plus tard")];

pub fn proposer_mise_a_jour() {
    let m = Message::new("Mise à jour de SMOKY OS prête",
        "Elle s'installera au prochain redémarrage. L'ancienne version reste disponible dans le menu de démarrage.");
    if m.boutons(REDEMARRER).essais(6).envoyer() == "reboot" {
        redemarrer();
    }
}

pub fn dire_retour_arriere() {
    let m = Message::new("Retour à la version précédente",
        "La dernière mise à jour de SMOKY OS n'a pas démarré. Tes fichiers ne sont pas touchés : ouvre SMOKY Helper pour la garder \
         de côté ou la réessayer.");
    if m.boutons(&[("helper", "Ouvrir SMOKY Helper")]).essais(6).envoyer() == "helper" {
        commande::ouvrir(&["smoky-helper"]);
    }
}

/// Ouvre la fenêtre SMOKY « XG Mobile détecté » (Qt, à la demande). true si elle s'est affichée : elle gère tout elle-même.
pub fn fenetre_beast() -> bool {
    let f = std::env::var("SMOKY_XG_FENETRE").unwrap_or_else(|_| "/usr/libexec/smoky-helper/smoky_xg.py".into());
    std::path::Path::new(&f).is_file()
        && commande::lancer(commande::commande(&["/usr/bin/python3", &f]), 3600.0).is_ok_and(|s| s.ok)
}

pub fn proposer_beast() {
    if ne_pas_deranger() {
        // ni fenêtre, ni avis critique (Plasma le montrerait quand même) : l'historique suffit
        Message::new("XG Mobile RTX 3080 détecté", "Pour passer en BEAST, ouvre SMOKY Helper.").envoyer();
        return;
    }
    if fenetre_beast() {
        return;
    }
    let m = Message::new("XG Mobile RTX 3080 détecté", "Passer en BEAST ? La RTX 3080 sera activée au prochain redémarrage.");
    if m.boutons(&[("beast", "Passer en BEAST"), ("plus-tard", "Plus tard")]).urgence("critical").essais(6).envoyer() != "beast" {
        return;
    }
    let r = smokyd("gpu xg");
    if !r.starts_with("ok") {
        Message::new("BEAST impossible", r.strip_prefix("err ").unwrap_or(&r).trim()).envoyer();
        return;
    }
    let m = Message::new("Prêt pour BEAST", "Enregistre ton travail, puis redémarre : la RTX 3080 s'active avant l'écran de connexion.");
    if m.boutons(REDEMARRER).envoyer() == "reboot" {
        redemarrer();
    }
}

/// v1.12 : smokyd a arrêté un BEAST choisi parce que le chargeur a été débranché (ou démarrage sur batterie) : le dire une fois,
/// avec le moyen de le reprendre.
pub fn beast_relache(avis: Option<&str>, precedent: Option<&str>, etat: &Val) -> Option<Message> {
    (avis == Some("beast_released") && precedent != avis).then(|| {
        Message::new("Mode automatique sur batterie", etat.get("hint_message").and_then(Val::texte).filter(|t| !t.is_empty())
            .unwrap_or("BEAST arrêté pour l'autonomie : mode SILENT."))
    })
}

/// Arrivée en BEAST : la RTX 3080 n'est citée que si le XG Mobile est vraiment actif.
pub fn beast(etat: &Val) -> Message {
    Message::new("Mode BEAST", if ecrit::plein(etat.get("egpu_enabled")) { "XG Mobile RTX 3080 actif · profil performances" }
        else { "Profil performances, sans le XG Mobile" })
}
