//! Alertes rares : ventilateur arrêté, sauvegarde trop vieille, erreurs du contrôle mensuel du disque.

use crate::avis::{Avis, Message};
use crate::commande;
use crate::ecrit::{self, Objet, faire, t as texte, var};
use crate::temps::{iso_avec_fuseau, jour_local, maintenant};
use smokyd::json::Val;
use std::fs;
use std::path::{Path, PathBuf};

/// Vitesse du ventilateur du processeur (tr/min), ou None si le Z13 ne la donne pas. L'autre, « gpu_fan », reste à 0 quand la
/// RTX 3050 Ti est coupée, même à 96 °C (mesuré le 19 déc.) : il ne dit rien ici.
pub fn ventilateur_cpu() -> Option<i64> {
    let lire = |d: &Path, f: &str| fs::read_to_string(d.join(f)).map(|t| t.trim().to_string()).unwrap_or_default();
    fs::read_dir(ecrit::sys("class/hwmon")).ok()?.flatten().map(|e| e.path())
        .filter(|d| lire(d, "name") == "asus" && lire(d, "fan1_label") == "cpu_fan").find_map(|d| lire(&d, "fan1_input").parse().ok())
}

/// Ventilateur du processeur à l'arrêt, processeur très chaud, pendant une minute. Mesures du Z13 (v0.87 à v0.90) :
///   - 94 à 96 °C pendant ≈ 1 min est la pointe normale d'Intel, ventilateur lancé : la température seule n'alerte jamais ;
///   - toutes les courbes SMOKY demandent au moins 45 % dès 80 °C, et le ventilateur atteint son maximum en 12 à 31 s : encore à
///     0 tr/min après 60 s à 85 °C, il ne répond pas (courbe perdue après une veille, panne, blocage) ;
///   - « Usine » : 0 tr/min à 90 °C est la courbe d'ASUS, choisie par Smoky, donc pas d'alerte.
///
/// Aucun réveil en plus : smokyd écrit son état toutes les 3 s dès qu'il fait chaud. Le ventilateur n'est lu qu'au-dessus du seuil
/// et, une fois vu en marche, pas avant 30 s.
pub struct Chaleur {
    depuis: Option<f64>,
    /// dernier relevé (horloge monotone), et sa date chez smokyd : le même état relu ne compte pas
    vu: f64,
    date: Option<Val>,
    revoir: f64,
    duree: f64,
    pub lectures: u32,
}

const CHAUD: f64 = 85.0; // °C : début du compte
const TIEDE: f64 = 80.0; // fin du compte
const FROID: f64 = 60.0; // fin de l'épisode
const REVOIR: f64 = 30.0;
const TROU: f64 = 15.0;

impl Default for Chaleur {
    fn default() -> Self {
        Self::new()
    }
}

impl Chaleur {
    pub fn new() -> Chaleur {
        Chaleur { depuis: None, vu: 0.0, date: None, revoir: 0.0, duree: ecrit::nombre("SMOKY_NOTIFY_CHALEUR", 60.0), lectures: 0 }
    }

    /// La température à annoncer : une fois par épisode (jusqu'à ce que le ventilateur tourne, ou sous 60 °C).
    pub fn passer(&mut self, etat: &Val, avis: &mut Avis, t: f64) -> Option<f64> {
        let temp = etat.get("cpu_temp_c").and_then(Val::nombre)?;
        let date = etat.get("time").cloned();
        if date == self.date {
            return None;
        }
        if t - self.vu > TROU {
            self.depuis = None; // veille, ou smokyd arrêté : on ne sait rien de l'intervalle
        }
        (self.vu, self.date) = (t, date);
        if temp < FROID {
            avis.oublier("ventilateur");
        }
        let h = etat.get("helper");
        let regle = h.and_then(|h| h.get("fan_curves")).is_some_and(Val::vrai)
            && h.and_then(|h| h.get("fans")).and_then(Val::texte) != Some("usine");
        if !regle || temp < if self.depuis.is_none() { CHAUD } else { TIEDE } {
            self.depuis = None;
            return None;
        }
        if t < self.revoir {
            return None;
        }
        self.lectures += 1;
        let tours = ventilateur_cpu();
        if tours != Some(0) {
            self.depuis = None;
            self.revoir = t + REVOIR;
            if tours.is_some() {
                avis.oublier("ventilateur");
            }
            return None;
        }
        let depuis = *self.depuis.get_or_insert(t);
        (t - depuis >= self.duree && avis.nouveau("ventilateur", Val::Bool(true))).then_some(temp)
    }
}

pub fn ventilateur(temp: f64) {
    let m = Message::new("Le ventilateur ne tourne pas", format!("Le processeur est à {temp:.0} °C et son ventilateur est arrêté depuis \
        une minute. Enregistre ton travail, puis choisis « Perf » dans SMOKY Helper, carte Ventilateurs. S'il ne démarre pas, éteins le PC."));
    if m.boutons(&[("helper", "Ouvrir les ventilateurs")]).urgence("critical").essais(6).envoyer() == "helper" {
        commande::ouvrir(&["smoky-helper", "--ouvrir", "ventilateurs"]);
    }
}

/// Sauvegarde trop vieille : un avis discret, au plus un par semaine (retenu sur le disque, donc aussi après un redémarrage),
/// jamais en silence, en jeu ou en cours. Rien si aucune sauvegarde n'a jamais été faite : la carte de SMOKY Helper le dit déjà.
/// Regardé une fois par heure, seulement quand le service est déjà réveillé.
pub struct RappelSauvegarde {
    apres: f64,
}

const VIEILLE: i64 = 14; // jours
const ENCORE: i64 = 7;

/// Jours depuis la date de ce fichier, ou None.
fn age(f: PathBuf, cle: &str) -> Option<i64> {
    let o = Val::Objet(ecrit::objet(&f));
    Some(maintenant().jour() - jour_local(o.get(cle)?.get("quand")?.texte()?)?)
}

impl RappelSauvegarde {
    pub fn new(t: f64) -> RappelSauvegarde {
        RappelSauvegarde { apres: t + 300.0 } // pas dans la bousculade de l'ouverture de session
    }

    /// (jours, « tes documents » ou « tes applis ») de la plus vieille des copies voulues, à annoncer maintenant. `occupe` n'est
    /// demandé (à Plasma) que s'il y a quelque chose à dire.
    pub fn passer(&mut self, t: f64, occupe: impl FnOnce() -> bool) -> Option<(i64, &'static str)> {
        if t < self.apres {
            return None;
        }
        self.apres = t + 3600.0;
        let e = ecrit::etat();
        let applis = age(e.join("sauvegarde.json"), "reussie").map(|j| (j, "tes applis"));
        let choisis = ecrit::plein(ecrit::objet(&ecrit::config().join("smoky/sauvegarde-documents.json")).get("dossiers"));
        let documents = choisis.then(|| age(e.join("sauvegarde-documents.json"), "reussie")).flatten().map(|j| (j, "tes documents"));
        let dit = e.join("sauvegarde-rappel.json");
        let plus_vieille = applis.max(documents)?;
        if plus_vieille.0 <= VIEILLE || age(dit.clone(), "rappel").is_some_and(|j| (0..ENCORE).contains(&j)) || occupe() {
            return None;
        }
        // noté d'abord : sans place pour l'écrire, il reviendrait chaque heure
        let note = faire([("rappel", faire([("quand", texte(iso_avec_fuseau()))]))]);
        ecrit::remplacer(&dit, &ecrit::json(&note)).ok().map(|()| plus_vieille)
    }
}

pub fn sauvegarde((jours, quoi): (i64, &str)) {
    let m = Message::new(format!("Dernière sauvegarde : il y a {jours} jours"),
        format!("Une copie de {quoi} date un peu. Branche ta clé si tu en utilises une, puis « Sauvegarder maintenant » dans SMOKY Helper."));
    if m.boutons(&[("ouvrir", "Ouvrir Helper")]).urgence("low").envoyer() == "ouvrir" {
        commande::ouvrir(&["smoky-helper", "--ouvrir", "sauvegarde"]);
    }
}

/// Contrôle mensuel du disque (/usr/libexec/smoky/scrub) : (abîmés, réparés) s'il a trouvé des erreurs pas encore dites. Retenu sur le
/// disque : une fois par contrôle, pas à chaque ouverture de session.
pub fn erreurs_disque() -> Option<(i64, i64)> {
    let mut o: Objet = ecrit::objet(Path::new(&var("SMOKY_SCRUB_ETAT").unwrap_or_else(|| "/var/lib/smoky/scrub.json".into())));
    let fini = o.remove("fini")?;
    let n = |cle: &str| fini.get(cle).and_then(Val::nombre).unwrap_or(0.0) as i64;
    let (perdus, erreurs) = (n("perdus"), n("erreurs"));
    if perdus == 0 && erreurs == 0 {
        return None;
    }
    let (quand, dit) = (ecrit::texte(fini.get("quand")), ecrit::etat().join("disque-dit"));
    if fs::read_to_string(&dit).is_ok_and(|t| t == quand) {
        return None;
    }
    ecrit::remplacer(&dit, &quand).ok().map(|()| (perdus, erreurs))
}

pub fn message_disque((perdus, erreurs): (i64, i64)) -> Message {
    if perdus == 0 {
        return Message::new("Contrôle du disque : erreurs réparées", format!("{erreurs} trouvées et réparées, rien n'est perdu. Si ce \
            message revient, pense à sauvegarder tes fichiers.")).urgence("low");
    }
    let (s, relire) = if perdus > 1 { ("s", "ne se relisent pas") } else { ("", "ne se relit pas") };
    Message::new("Contrôle du disque : des données abîmées", format!("{perdus} endroit{s} du disque {relire} correctement. Le PC peut \
        continuer à servir, mais un fichier peut être abîmé et SMOKY OS ne peut pas le réparer. Sauvegarde tes fichiers sur une clé, puis \
        crée un rapport dans SMOKY Helper.")).boutons(&[("ouvrir", "Ouvrir Helper")])
}

pub fn disque(d: (i64, i64)) {
    if message_disque(d).envoyer() == "ouvrir" {
        commande::ouvrir(&["smoky-helper", "--ouvrir", "sauvegarde"]);
    }
}
