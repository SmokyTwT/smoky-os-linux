//! Échéances : ce qui reste à rendre, regroupé par date, avec l'état de chaque devoir.
//!
//! Sources (service web de l'appli mobile) :
//! - mod_assign_get_submission_status (un appel par devoir encore visible) : état du dépôt (nouveau, brouillon, envoyé, rouvert),
//!   dépôt en ligne activé ou non, prolongation personnelle, note ;
//! - core_calendar_get_action_events_by_timesort (un appel) : les autres activités datées à faire (tests, leçons, ateliers…).
//!   Moodle retire de cette liste ce qui est déjà fait.
//!
//! Copie hors ligne : echeances.json, à part de cache.json. Les clés inconnues (écrites par une version plus récente) sont gardées.
//! Jamais de jeton dans ce fichier.

use crate::depot::{Cache, Lieux, ecrire_sur, effacer_sur, lire_sur};
use crate::moodle::{Fait, Moodle};
use crate::valeurs::{Objet, date_sure, entier, liste as elements, nom, plein, texte};
use serde_json::{Value, json as j};
use smoky_session::temps::{JOUR as JOUR_US, Quand, SECONDE, civil, locale_de, unix};
use std::collections::{HashMap, HashSet};
use std::io;
use std::path::PathBuf;
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};

const VERSION: i64 = 1;
const JOUR: i64 = 86_400;
/// Un devoir en retard non rendu reste visible 7 jours…
const GARDE_RETARD: i64 = 7 * JOUR;
/// … ou tant que Moodle accepte encore un dépôt (au plus 60 jours).
const GARDE_MODIFIABLE: i64 = 60 * JOUR;
/// Un devoir rendu reste dans « Rendus » 7 jours après sa date limite.
const GARDE_RENDU: i64 = 7 * JOUR;
/// Appels d'état par mise à jour
const MAX_DEVOIRS: usize = 80;
/// Appels en parallèle (comme l'appli mobile, sans charger la Moodle)
const FILS: usize = 4;

pub const RETARD: &str = "En retard";
pub const RENDUS: &str = "Rendus";
/// Ordre d'affichage
const GROUPES: [&str; 7] = [RETARD, "Aujourd'hui", "Demain", "Dans les 7 jours", "Plus tard", "Sans date limite", RENDUS];
const JOURS: [&str; 7] = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];
pub const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

fn activite_de(module: &str) -> &'static str {
    match module {
        "quiz" => "Test",
        "lesson" => "Leçon",
        "workshop" => "Atelier",
        "feedback" => "Sondage",
        "choice" => "Choix",
        "scorm" => "SCORM",
        "forum" => "Forum",
        "data" => "Base de données",
        "glossary" => "Glossaire",
        "survey" => "Enquête",
        "chat" => "Chat",
        "lti" => "Outil externe",
        _ => "Activité",
    }
}

fn texte_etat(etat: &str) -> &'static str {
    match etat {
        "rendu" => "Rendu",
        "brouillon" => "Brouillon non envoyé",
        "a_rendre" => "À rendre",
        "sans_depot" => "Dépôt hors Moodle",
        _ => "État inconnu",
    }
}

// ==================================================================== fichier hors ligne

/// echeances.json
#[derive(Clone, Default)]
pub struct Echeances {
    chemin: PathBuf,
    pub d: Objet,
}

fn valide(d: &Objet) -> bool {
    d.get("etats").is_none_or(Value::is_object) && d.get("autres").is_none_or(Value::is_array)
}

impl Echeances {
    pub fn ouvrir(l: &Lieux) -> Self {
        let chemin = l.donnees.join("echeances.json");
        Echeances { d: lire_sur(&chemin, valide).unwrap_or_default(), chemin }
    }

    pub fn enregistrer(&mut self) -> io::Result<()> {
        let v = VERSION.max(entier(self.d.get("version")));
        self.d.insert("version".into(), j!(v));
        ecrire_sur(&self.chemin, &self.d, valide)
    }

    pub fn effacer(&mut self) {
        self.d.clear();
        effacer_sur(&self.chemin);
    }

    /// Les données seulement si elles viennent de cette Moodle (autre compte : rien).
    pub fn pour(&self, site: &str) -> Objet {
        if self.d.get("site").and_then(Value::as_str) == Some(site) { self.d.clone() } else { Objet::new() }
    }
}

// ==================================================================== lecture des réponses Moodle

/// « <b>15,00</b>&nbsp;/&nbsp;20,00 » → « 15,00 / 20,00 » : du HTML de la Moodle, il ne reste que du texte.
pub fn sans_html(html: &str) -> String {
    let (mut t, mut reste) = (String::new(), html);
    while let Some(i) = reste.find('<') {
        // « <> » n'est pas une balise
        match reste[i + 1..].find('>') {
            Some(n) if n > 0 => {
                t += &reste[..i];
                reste = &reste[i + n + 2..];
            }
            _ => {
                t += &reste[..=i];
                reste = &reste[i + 1..];
            }
        }
    }
    t += reste;
    for (a, b) in [("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&#39;", "'"), ("&quot;", "\"")] {
        t = t.replace(a, b);
    }
    t.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Un texte ou un nombre de la Moodle, sans son HTML
pub fn lisible(v: Option<&Value>) -> String {
    if plein(v) { sans_html(&nom(v)) } else { String::new() }
}

/// Réponse de mod_assign_get_submission_status → {etat, note, prolongation, modifiable, quand}.
/// etat : « rendu », « brouillon » (déposé mais pas envoyé), « a_rendre », « sans_depot » (rendu hors Moodle).
pub fn etat_du_depot(r: &Value) -> Value {
    let vide = j!({});
    let sous = |v: &Value, c: &str| v.get(c).filter(|x| plein(Some(x))).cloned().unwrap_or(vide.clone());
    let essai = sous(r, "lastattempt");
    let equipe = sous(&essai, "teamsubmission");
    let depot = if plein(equipe.get("status")) { equipe } else { sous(&essai, "submission") };
    let etat = match texte(&depot, "status").as_str() {
        "submitted" => "rendu",
        "draft" => "brouillon",
        _ if essai.get("submissionsenabled") == Some(&Value::Bool(false)) => "sans_depot",
        _ => "a_rendre", // nouveau, rouvert par l'enseignant, ou rien encore
    };
    let retour = sous(r, "feedback");
    let notee = plein(essai.get("graded")) || texte(&essai, "gradingstatus") == "graded" || plein(retour.get("grade"));
    let note = if notee { lisible(retour.get("gradefordisplay")) } else { String::new() };
    let modifiable = essai.get("canedit").map_or(etat != "rendu", |v| plein(Some(v)));
    j!({"etat": etat, "note": note, "prolongation": date_sure(essai.get("extensionduedate")), "modifiable": modifiable,
        "quand": entier(depot.get("timemodified"))})
}

/// Évènement du calendrier → activité datée à faire
pub fn activite(e: &Value) -> Value {
    let premier = |l: &[Option<&Value>]| l.iter().map(|v| nom(*v)).find(|t| !t.is_empty()).unwrap_or_default();
    let date = [e.get("timesort"), e.get("timestart")].into_iter().find(|v| plein(*v)).flatten();
    let cours = e.get("course").cloned().unwrap_or_default();
    j!({"id": e.get("id"), "nom": premier(&[e.get("activityname"), e.get("name")]), "module": texte(e, "modulename"),
        "cours": texte(&cours, "fullname"), "coursid": cours.get("id"), "date": date_sure(date),
        "url": premier(&[e.pointer("/action/url"), e.get("url")])})
}

// ==================================================================== mise à jour

/// Devoir dont l'état peut encore changer ce qui est affiché (évite des centaines d'appels)
fn a_suivre(a: &Value, etat: Option<&Value>, now: i64) -> bool {
    let vide = Value::Null;
    let etat = etat.unwrap_or(&vide);
    let due = entier(a.get("due")).max(entier(etat.get("prolongation")));
    if due == 0 {
        return texte(etat, "etat") != "rendu" || now - entier(etat.get("quand")) < 30 * JOUR;
    }
    due >= now - GARDE_MODIFIABLE
}

#[derive(Debug, PartialEq)]
pub struct Bilan {
    pub ok: usize,
    pub erreurs: usize,
    pub calendrier: bool,
}

/// Met à jour les états des devoirs du cache et les autres activités datées. Un appel en échec garde l'état précédent de ce devoir.
/// Le jeton vient d'être accepté : un refus ici (« accessexception ») veut dire que la Moodle n'ouvre pas cette fonction, pas que la
/// connexion a expiré. Il compte comme une erreur, sans déconnecter. À enregistrer ensuite.
pub fn synchroniser(m: &Moodle, cache: &Cache, ech: &mut Echeances, now: i64) -> Bilan {
    if ech.d.get("site").and_then(Value::as_str) != Some(&m.site) {
        ech.d.retain(|k, _| !matches!(k.as_str(), "etats" | "autres" | "fetched"));
    }
    let anciens = ech.d.get("etats").and_then(Value::as_object).cloned().unwrap_or_default();
    let mut devoirs: Vec<&Value> = cache.devoirs().iter().filter(|a| a_suivre(a, anciens.get(&nom(a.get("id"))), now)).collect();
    devoirs.sort_by_key(|a| (Some(entier(a.get("due"))).filter(|d| *d != 0).unwrap_or(now) - now).abs());
    devoirs.truncate(MAX_DEVOIRS);

    let recus = Mutex::new(vec![None; devoirs.len()]);
    let suivant = AtomicUsize::new(0);
    std::thread::scope(|s| {
        for _ in 0..FILS.min(devoirs.len()) {
            s.spawn(|| {
                while let Some((i, a)) = Some(suivant.fetch_add(1, Ordering::Relaxed)).and_then(|i| Some((i, devoirs.get(i)?))) {
                    let r = m.appeler("mod_assign_get_submission_status", j!({"assignid": a["id"]})).ok().filter(Value::is_object);
                    recus.lock().unwrap_or_else(|e| e.into_inner())[i] = r.map(|r| etat_du_depot(&r));
                }
            });
        }
    });
    let connus: HashSet<String> = cache.devoirs().iter().map(|a| nom(a.get("id"))).collect();
    let mut etats: Objet = anciens.into_iter().filter(|(k, _)| connus.contains(k)).collect(); // disparus du cache : oubliés
    let mut ok = 0;
    for (a, etat) in devoirs.iter().zip(recus.into_inner().unwrap_or_else(|e| e.into_inner())) {
        if let Some(e) = etat {
            etats.insert(nom(a.get("id")), e);
            ok += 1;
        }
    }
    let recu = calendrier(m, now);
    let calendrier = recu.is_ok();
    let autres = recu.map_or_else(|_| ech.d.get("autres").cloned().unwrap_or(j!([])), Value::Array);
    let bilan = Bilan { ok, erreurs: devoirs.len() - ok, calendrier };
    for (k, v) in [("site", j!(m.site)), ("fetched", j!(now)), ("etats", Value::Object(etats)), ("autres", autres)] {
        ech.d.insert(k.into(), v);
    }
    bilan
}

fn calendrier(m: &Moodle, now: i64) -> Fait<Vec<Value>> {
    let demande = j!({"timesortfrom": now - GARDE_RETARD, "limitnum": 50, "limittononsuspendedevents": true});
    let r = m.appeler("core_calendar_get_action_events_by_timesort", demande)?;
    if !r.is_object() && !r.is_null() {
        return Err(crate::moodle::Erreur::Moodle("réponse inattendue".into()));
    }
    let evenements = elements(&r, "events").iter().filter(|e| e.is_object() && texte(e, "modulename") != "assign");
    Ok(evenements
        .map(|e| {
            let mut a = activite(e);
            // « Ouvrir » ne mène qu'à la Moodle elle-même (pas file://, pas ailleurs)
            if !m.meme_site(&texte(&a, "url")) {
                a["url"] = j!("");
            }
            a
        })
        .collect())
}

// ==================================================================== liste affichée

fn hm(q: Quand) -> String {
    format!("{:02}:{:02}", q.heure(), q.minute())
}

/// « 14 déc. »
fn jour_court(q: Quand) -> String {
    let (_, m, j) = civil(q.jour());
    format!("{j} {}", MOIS[m as usize - 1])
}

/// « 14 déc. à 18:00 »
pub fn date_et_heure(ts: i64) -> String {
    let q = locale_de(ts);
    format!("{} à {}", jour_court(q), hm(q))
}

fn libelle_date(ts: i64, now: Quand) -> String {
    if ts == 0 {
        return "sans date limite".into();
    }
    let d = locale_de(ts);
    let quand = match d.jour() - now.jour() {
        0 => "aujourd'hui".into(),
        1 => "demain".into(),
        -1 => "hier".into(),
        _ => format!("{} {}", JOURS[d.jour_semaine()], jour_court(d)),
    };
    format!("{quand} à {}", hm(d))
}

fn groupe_date(ts: i64, instant: f64, now: Quand) -> &'static str {
    if ts == 0 {
        return "Sans date limite";
    }
    if (ts as f64) < instant {
        return RETARD;
    }
    let d = locale_de(ts);
    match d.jour() - now.jour() {
        0 => "Aujourd'hui",
        1 => "Demain",
        _ if d.0 < now.0 + 7 * JOUR_US => "Dans les 7 jours",
        _ => "Plus tard",
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Element {
    pub id: Value,
    /// « devoir » ou « activite »
    pub genre: &'static str,
    pub nom: String,
    pub cours: String,
    pub quand: String,
    pub ts: i64,
    pub groupe: &'static str,
    pub etat: &'static str,
    pub etat_texte: String,
    pub note: String,
    pub prevu: bool,
    pub url: String,
    /// Porte le titre du groupe
    pub premier: bool,
    pub nb_groupe: usize,
}

impl Element {
    pub fn en_retard(&self) -> bool {
        self.groupe == RETARD
    }
    pub fn bientot(&self) -> bool {
        matches!(self.groupe, "Aujourd'hui" | "Demain")
    }
    /// « devoir 501 »
    pub fn cle(&self) -> String {
        format!("{} {}", self.genre, nom(Some(&self.id)))
    }
    pub fn planifiable(&self) -> bool {
        self.genre == "devoir" && self.etat != "rendu" && self.etat != "sans_depot"
    }
}

/// Devoirs (avec leur état) et activités datées, triés par groupe puis par date. Sans état connu : « État inconnu ».
/// `prevus` : titres des devoirs déjà dans Planner. `instant` : secondes depuis 1970.
pub fn liste(devoirs: &[Value], donnees: &Objet, site: &str, prevus: &HashSet<String>, instant: f64) -> Vec<Element> {
    let now = Quand(locale_de(instant.floor() as i64).0 + ((instant - instant.floor()) * SECONDE as f64) as i64);
    let passe = |ts: i64, garde: i64| (ts as f64) < instant - garde as f64;
    let mut l = vec![];
    for a in devoirs {
        let e = donnees.get("etats").and_then(|e| e.get(nom(a.get("id")))).cloned().unwrap_or_default();
        let etat = ["rendu", "brouillon", "a_rendre", "sans_depot"].into_iter().find(|x| texte(&e, "etat") == *x).unwrap_or("inconnu");
        let (prevu, prolonge) = (date_sure(a.get("due")), date_sure(e.get("prolongation")));
        let due = prevu.max(prolonge);
        let groupe = if etat == "rendu" {
            let quand = Some(entier(e.get("quand"))).filter(|q| *q != 0);
            if (due != 0 && passe(due, GARDE_RENDU)) || (due == 0 && quand.is_some_and(|q| passe(q, 30 * JOUR))) {
                continue;
            }
            RENDUS
        } else {
            let garde = if matches!(etat, "a_rendre" | "brouillon") && plein(e.get("modifiable")) { GARDE_MODIFIABLE } else { GARDE_RETARD };
            // rendu sur papier : plus rien à faire dans Moodle une fois la date passée
            if due != 0 && passe(due, 0) && (etat == "sans_depot" || passe(due, garde)) {
                continue;
            }
            groupe_date(due, instant, now)
        };
        let cmid = nom(a.get("cmid").filter(|c| plein(Some(c))));
        let titre = texte(a, "name");
        l.push(Element {
            id: a.get("id").cloned().unwrap_or_default(),
            genre: "devoir",
            cours: texte(a, "course"),
            quand: libelle_date(due, now) + if prolonge > prevu { " (prolongé)" } else { "" },
            ts: due,
            groupe,
            etat,
            etat_texte: if etat == "a_rendre" && groupe == RETARD { RETARD } else { texte_etat(etat) }.into(),
            note: texte(&e, "note"),
            prevu: prevus.contains(&titre),
            url: if site.is_empty() || cmid.is_empty() { String::new() } else { format!("{site}/mod/assign/view.php?id={cmid}") },
            nom: titre,
            premier: false,
            nb_groupe: 0,
        });
    }
    for ev in donnees.get("autres").and_then(Value::as_array).into_iter().flatten().filter(|e| e.is_object()) {
        let date = date_sure(ev.get("date"));
        if date != 0 && passe(date, GARDE_RETARD) {
            continue;
        }
        let groupe = groupe_date(date, instant, now);
        l.push(Element {
            id: ev.get("id").cloned().unwrap_or_default(),
            genre: "activite",
            nom: texte(ev, "nom"),
            cours: texte(ev, "cours"),
            quand: libelle_date(date, now),
            ts: date,
            groupe,
            etat: "a_faire",
            etat_texte: format!("{} {}", activite_de(&texte(ev, "module")), if groupe == RETARD { "en retard" } else { "à faire" }),
            note: String::new(),
            prevu: false,
            url: texte(ev, "url"),
            premier: false,
            nb_groupe: 0,
        });
    }
    let rang = |g: &str| GROUPES.iter().position(|x| *x == g);
    let date = |x: &Element| if x.groupe == RENDUS { -x.ts } else if x.ts == 0 { 1 << 40 } else { x.ts };
    l.sort_by(|a, b| (rang(a.groupe), date(a), &a.nom).cmp(&(rang(b.groupe), date(b), &b.nom)));
    let mut nb: HashMap<&str, usize> = HashMap::new();
    l.iter().for_each(|x| *nb.entry(x.groupe).or_default() += 1);
    let mut avant = "";
    for x in &mut l {
        (x.premier, x.nb_groupe) = (x.groupe != avant, nb[x.groupe]);
        avant = x.groupe;
    }
    l
}

/// Nombre de choses encore à faire (tout sauf « Rendus » et les dépôts hors Moodle)
pub fn a_faire(l: &[Element]) -> usize {
    l.iter().filter(|x| x.groupe != RENDUS && x.etat != "sans_depot").count()
}

/// Secondes depuis 1970 ; `SMOKY_CAMPUS_NOW` : date fixe (captures, essais)
pub fn instant() -> f64 {
    smoky_session::ecrit::var("SMOKY_CAMPUS_NOW").and_then(|t| t.parse().ok()).unwrap_or_else(unix)
}
