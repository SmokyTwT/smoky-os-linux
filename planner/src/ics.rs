//! Lecture d'emplois du temps au format iCalendar (.ics) : ADE, Hyperplanning, Google Agenda…
//!
//! Gère : lignes repliées, fuseaux (TZID, heures en UTC « Z »), journées entières (ignorées), répétitions hebdomadaires (RRULE
//! FREQ=WEEKLY avec UNTIL / COUNT), EXDATE, dates déplacées ou annulées d'une série, caractères échappés. Les autres répétitions
//! sont dépliées jusqu'à 30 semaines.
//!
//! Même résultat que l'ancien `smoky_planner/ics.py`, au caractère près (preuve : `tests/croise.rs`), y compris ce qu'il refuse : un
//! calendrier dont une seule date est illisible n'est pas importé du tout, l'emploi du temps connu reste.

use crate::fuseau::Fuseau;
use crate::modele::{Seance, iso_minute};
use smoky_session::temps::{HEURE, JOUR, MINUTE, Quand, SECONDE, iso_jour, lire_jour, locale_de};
use std::collections::{HashMap, HashSet};

// Un calendrier vient d'un serveur ou d'une pièce jointe : ces bornes, très au-dessus d'un vrai emploi du temps (une année
// ≈ 1 000 séances), évitent qu'un fichier piégé fige Planner et ses rappels, ou remplisse la mémoire.
/// Caractères
pub const TAILLE_MAX: usize = 10_000_000;
/// Après dépliage des répétitions
pub const SEANCES_MAX: usize = 20_000;
/// Une répétition s'arrête au plus tard dix ans après son début
const REPETITION_MAX: i64 = 3660 * JOUR;
const SEMAINE: i64 = 7 * JOUR;

/// Pourquoi un calendrier est refusé : message écrit ici, jamais l'adresse (celle d'un agenda privé vaut un mot de passe).
pub type Refus = String;

fn illisible() -> Refus {
    "une date ou une répétition est illisible".into()
}

// ==================================================================== lecture

/// Lignes, repliées ou non, réunies
fn deplier(texte: &str) -> Vec<String> {
    let mut lignes: Vec<String> = vec![];
    for l in texte.replace("\r\n", "\n").replace('\r', "\n").split('\n') {
        match lignes.last_mut() {
            Some(d) if l.starts_with([' ', '\t']) => d.push_str(&l[1..]),
            _ => lignes.push(l.into()),
        }
    }
    lignes
}

fn debut(t: &str, n: usize) -> &str {
    t.char_indices().nth(n).map_or(t, |(i, _)| &t[..i])
}

/// Caractères échappés rendus, caractères illisibles retirés, longueur bornée
fn texte_borne(v: &str, max: usize) -> String {
    let v: String = debut(v, 2 * max).chars().filter(|c| !matches!(c, '\0'..='\x08' | '\x0b'..='\x1f' | '\x7f')).collect();
    let v = v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\");
    debut(v.trim(), max).into()
}

/// Un nombre de la date, comme le lit `strptime` : le premier essai qui convient, sans regarder la suite (« 0 » seul n'est ni un
/// jour ni un mois). `essais` : tous les débuts possibles, dans l'ordre.
fn essais(t: &[u8], champ: u8) -> Vec<(i64, usize)> {
    let c = |i: usize| t.get(i).copied().unwrap_or(0);
    let ch = |i: usize| c(i).is_ascii_digit();
    let v = |i: usize| i64::from(c(i).wrapping_sub(b'0'));
    let (deux, un) = ((v(0) * 10 + v(1), 2), (v(0), 1));
    let mut out = vec![];
    let mut si = |vrai: bool, x| if vrai { out.push(x) };
    match champ {
        b'Y' => si((0..4).all(ch), (v(0) * 1000 + v(1) * 100 + v(2) * 10 + v(3), 4)),
        b'm' => {
            si(c(0) == b'1' && matches!(c(1), b'0'..=b'2') || c(0) == b'0' && matches!(c(1), b'1'..=b'9'), deux);
            si(matches!(c(0), b'1'..=b'9'), un);
        }
        b'd' => {
            si(c(0) == b'3' && matches!(c(1), b'0' | b'1') || matches!(c(0), b'1' | b'2') && ch(1) || c(0) == b'0' && matches!(c(1), b'1'..=b'9'), deux);
            si(matches!(c(0), b'1'..=b'9'), un);
            si(c(0) == b' ' && matches!(c(1), b'1'..=b'9'), (v(1), 2));
        }
        b'H' => {
            si(c(0) == b'2' && matches!(c(1), b'0'..=b'3') || matches!(c(0), b'0' | b'1') && ch(1), deux);
            si(ch(0), un);
            si(c(0) == b' ' && ch(1), (v(1), 2));
        }
        b'M' | b'S' => {
            si(champ == b'S' && c(0) == b'6' && matches!(c(1), b'0' | b'1') || matches!(c(0), b'0'..=b'5') && ch(1), deux);
            si(ch(0), un);
        }
        // une lettre du format
        _ => si(c(0).eq_ignore_ascii_case(&champ), (0, 1)),
    }
    out
}

fn suivre(t: &[u8], format: &[u8], v: &mut Vec<i64>) -> Option<usize> {
    let Some((&champ, suite)) = format.split_first() else { return Some(0) };
    for (x, n) in essais(t, champ) {
        v.push(x);
        if let Some(reste) = suivre(&t[n..], suite, v) {
            return Some(n + reste);
        }
        v.pop();
    }
    None
}

/// `datetime.strptime` pour « %Y%m%d » puis, avec une heure, « T%H%M%S » et « Z ». Tolérante comme elle : « 20261207T0815 » se lit
/// 08:01:05, ce que l'ancienne appli affichait déjà.
fn date_heure(t: &str, format: &str) -> Option<Quand> {
    let mut v = vec![];
    if suivre(t.as_bytes(), format.as_bytes(), &mut v)? != t.len() {
        return None;
    }
    let jour = lire_jour(&format!("{:04}-{:02}-{:02}", v[0], v[1], v[2]))?;
    let (h, m, s) = v.get(4..7).map_or((0, 0, 0), |x| (x[0], x[1], x[2]));
    (s < 60).then_some(Quand(jour * JOUR + h * HEURE + m * MINUTE + s * SECONDE))
}

#[derive(Default)]
struct Fuseaux(HashMap<String, Option<Fuseau>>);

impl Fuseaux {
    /// (heure locale, journée entière ?)
    fn date(&mut self, v: &str, params: &HashMap<&str, &str>) -> Option<(Quand, bool)> {
        if params.get("VALUE") == Some(&"DATE") || v.len() == 8 && v.bytes().all(|c| c.is_ascii_digit()) {
            return Some((date_heure(debut(v, 8), "Ymd")?, true));
        }
        if v.ends_with('Z') {
            return Some((locale(date_heure(v, "YmdTHMSZ")?.0 / SECONDE)?, false));
        }
        let q = date_heure(debut(v, 15), "YmdTHMS")?;
        let Some(nom) = params.get("TZID").filter(|n| !n.is_empty()) else { return Some((q, false)) };
        let nom = nom.trim_matches('"');
        let f = self.0.entry(nom.into()).or_insert_with(|| Fuseau::nomme(nom));
        // fuseau inconnu : heure prise telle quelle
        Some((f.as_ref().and_then(|f| locale(f.instant(q.0 / SECONDE))).unwrap_or(q), false))
    }
}

fn locale(instant: i64) -> Option<Quand> {
    let dans = |q: Quand| q.plus(0);
    dans(Quand(instant.checked_mul(SECONDE)?)).and_then(|_| dans(locale_de(instant)))
}

/// Entier écrit comme Python le lit : espaces autour, signe, « _ » entre deux chiffres. Trop grand : au plus loin.
fn entier(t: &str) -> Option<i64> {
    let t = t.trim_matches(|c: char| c.is_whitespace() || matches!(c, '\x1c'..='\x1f'));
    let (signe, c) = match t.strip_prefix('-') {
        Some(c) => (-1, c),
        None => (1, t.strip_prefix('+').unwrap_or(t)),
    };
    let chiffres = c.split('_').all(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()));
    let c = c.replace('_', "");
    (chiffres && c.len() <= 4300).then(|| signe * c.parse::<i64>().unwrap_or(i64::MAX))
}

#[derive(Default)]
struct Evenement {
    debut: Option<(Quand, bool)>,
    fin: Option<Quand>,
    titre: Option<String>,
    salle: String,
    notes: String,
    uid: String,
    regle: Option<HashMap<String, String>>,
    sauf: Vec<String>,
    /// Date de la série que cet évènement remplace
    remplace: Option<String>,
    annule: bool,
}

pub fn lire(texte: &str) -> Result<Vec<Seance>, Refus> {
    if texte.len() > TAILLE_MAX && texte.chars().count() > TAILLE_MAX {
        return Err("calendrier trop gros".into());
    }
    let mut evenements = decouper(&deplier(texte)).ok_or_else(illisible)?;
    // Une date d'une série déplacée ou annulée (Google Agenda, Outlook) arrive en plus de la série : sans la retirer de celle-ci,
    // le cours s'afficherait à l'ancienne heure ET à la nouvelle, ou resterait alors qu'il est annulé.
    let mut series: HashMap<String, usize> = HashMap::new();
    for (i, e) in evenements.iter().enumerate() {
        if e.regle.is_some() && e.remplace.is_none() && !e.uid.is_empty() {
            series.entry(e.uid.clone()).or_insert(i);
        }
    }
    for i in 0..evenements.len() {
        if let (Some(d), Some(&s)) = (evenements[i].remplace.clone(), series.get(&evenements[i].uid)) {
            evenements[s].sauf.push(d);
        }
    }
    let mut out = vec![];
    for e in evenements {
        seances(e, &mut out).ok_or_else(illisible)?;
        if out.len() > SEANCES_MAX {
            return Err(format!("calendrier trop gros (plus de {SEANCES_MAX} séances)"));
        }
    }
    Ok(out)
}

/// None : une date illisible
fn decouper(lignes: &[String]) -> Option<Vec<Evenement>> {
    let mut fuseaux = Fuseaux::default();
    let (mut out, mut cours) = (vec![], None::<Evenement>);
    for l in lignes {
        match l.as_str() {
            "BEGIN:VEVENT" => cours = Some(Evenement::default()),
            "END:VEVENT" => out.extend(cours.take()),
            _ => {
                let (Some(e), Some((tete, v))) = (&mut cours, l.split_once(':')) else { continue };
                let mut tete = tete.split(';');
                let nom = tete.next().unwrap_or_default().to_uppercase();
                let params: HashMap<&str, &str> = tete.filter_map(|p| p.split_once('=')).collect();
                let jour = |f: &mut Fuseaux, v: &str| f.date(v, &params).map(|d| iso_jour(d.0.jour()));
                match nom.as_str() {
                    "DTSTART" => e.debut = Some(fuseaux.date(v, &params)?),
                    "DTEND" => e.fin = Some(fuseaux.date(v, &params)?.0),
                    "SUMMARY" => e.titre = Some(texte_borne(v, 500)),
                    "LOCATION" => e.salle = texte_borne(v, 500),
                    "UID" => e.uid = texte_borne(v, 1000),
                    "DESCRIPTION" => e.notes = texte_borne(v, 20_000),
                    "RRULE" => {
                        let r = v.split(';').filter_map(|p| p.split_once('=')).map(|(c, v)| (c.into(), v.into()));
                        e.regle = Some(r.collect());
                    }
                    "EXDATE" => {
                        for v in v.split(',') {
                            e.sauf.push(jour(&mut fuseaux, v)?);
                        }
                    }
                    "RECURRENCE-ID" => e.remplace = Some(jour(&mut fuseaux, v)?),
                    "STATUS" => e.annule = v.to_uppercase() == "CANCELLED",
                    _ => {}
                }
            }
        }
    }
    Some(out)
}

// ==================================================================== séances

fn seances(e: Evenement, out: &mut Vec<Seance>) -> Option<()> {
    let Some((debut, journee)) = e.debut else { return Some(()) };
    if e.annule || journee {
        return Some(());
    }
    let sans_fin = debut.plus(HEURE)?;
    let fin = e.fin.unwrap_or(sans_fin);
    let titre = e.titre.filter(|t| !t.is_empty()).unwrap_or_else(|| "Cours".into());
    let modele = Seance {
        genre: genre(&format!("{titre} {}", e.notes.split('\n').next().unwrap_or_default())).into(),
        titre,
        salle: e.salle,
        prof: enseignant(&e.notes),
        notes: e.notes,
        uid: e.uid,
        sauf: e.sauf,
        ..Default::default()
    };
    let une = |b: Quand, f: Quand| Seance { debut: iso_minute(b), fin: iso_minute(f), ..modele.clone() };
    let Some(r) = e.regle.filter(|r| !r.is_empty()) else {
        out.push(une(debut, fin));
        return Some(());
    };
    let v = |c: &str| r.get(c).map(String::as_str);
    if v("FREQ") == Some("WEEKLY") && v("INTERVAL").unwrap_or("1") == "1" && v("BYDAY").is_none() {
        let jusqu_a = match (v("UNTIL"), v("COUNT")) {
            (Some(u), _) => Fuseaux::default().date(u, &HashMap::new())?.0,
            (None, Some(n)) => debut.plus(entier(n)?.checked_sub(1)?.checked_mul(SEMAINE)?)?,
            _ => debut.plus(30 * SEMAINE)?,
        };
        let jusqu_a = jusqu_a.jour().min(debut.plus(REPETITION_MAX)?.jour());
        out.push(Seance { jusqu_a: iso_jour(jusqu_a), ..une(debut, fin) });
        return Some(());
    }
    // Répétition plus rare : dépliée séance par séance
    let sauf: HashSet<&str> = modele.sauf.iter().map(String::as_str).collect();
    let duree = fin.0 - debut.0;
    for b in repeter(debut, &r)? {
        if !sauf.contains(iso_jour(b.jour()).as_str()) {
            out.push(Seance { sauf: vec![], ..une(b, b.plus(duree)?) });
        }
    }
    Some(())
}

fn repeter(debut: Quand, r: &HashMap<String, String>) -> Option<Vec<Quand>> {
    let v = |c: &str| r.get(c).map(String::as_str);
    let pas = entier(v("INTERVAL").unwrap_or("1"))?.max(1); // 0 : boucle sans fin
    let jusqu_a = match v("UNTIL") {
        Some(u) => Fuseaux::default().date(u, &HashMap::new())?.0,
        None => debut.plus(30 * SEMAINE)?,
    };
    let jusqu_a = jusqu_a.min(debut.plus(REPETITION_MAX)?);
    let nombre = v("COUNT").map_or(Some(SEANCES_MAX as i64), entier)?.clamp(0, SEANCES_MAX as i64) as usize;
    let mut out = vec![];
    match v("FREQ") {
        Some("DAILY") => {
            let mut d = debut;
            while d <= jusqu_a && out.len() < nombre {
                out.push(d);
                d = d.plus(pas.checked_mul(JOUR)?)?;
            }
        }
        Some("WEEKLY") => {
            const JOURS: [&str; 7] = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
            let rang = |x: &str| {
                let fin = x.char_indices().rev().nth(1).map_or(x, |(i, _)| &x[i..]);
                JOURS.iter().position(|j| *j == fin)
            };
            let mut jours: Vec<usize> = v("BYDAY").unwrap_or_default().split(',').filter_map(rang).collect();
            if jours.is_empty() {
                jours.push(debut.jour_semaine());
            }
            jours.sort_unstable();
            let lundi = debut.plus(-(debut.jour_semaine() as i64) * JOUR)?;
            let mut s = 0i64;
            while out.len() < nombre {
                let semaine = lundi.plus(s.checked_mul(SEMAINE)?)?;
                if semaine > jusqu_a {
                    break;
                }
                for j in &jours {
                    let d = semaine.plus(*j as i64 * JOUR)?;
                    if debut <= d && d <= jusqu_a && out.len() < nombre {
                        out.push(d);
                    }
                }
                s = s.checked_add(pas)?;
            }
        }
        _ => out.push(debut),
    }
    Some(out)
}

/// Type d'une séance d'après son titre
pub fn genre(titre: &str) -> &'static str {
    let t = titre.to_uppercase();
    const EXAMENS: [&str; 9] = ["EXAMEN", "EXAM", "PARTIEL", "DS", "CC", "CONTRÔLE", "CONTROLE", "INTERRO", "SOUTENANCE"];
    if t.split(|c: char| !c.is_alphanumeric() && c != '_').any(|m| EXAMENS.contains(&m)) {
        return "Examen";
    }
    ["CM", "TD", "TP"].into_iter().find(|k| t.split(|c: char| !c.is_ascii_uppercase()).any(|m| m == *k)).unwrap_or("Autre")
}

/// ADE met souvent groupes et enseignants dans la description : on garde une ligne « NOM Prénom » ou « Enseignant : … ».
fn enseignant(notes: &str) -> String {
    for l in notes.split('\n').map(str::trim) {
        if nom_prenom(l) {
            return l.into();
        }
        if let Some(n) = annonce(l) {
            return n.into();
        }
    }
    String::new()
}

fn annonce(l: &str) -> Option<&str> {
    let (mot, nom) = l.split_once(':')?;
    let mot = mot.trim_end().to_lowercase();
    (matches!(mot.as_str(), "enseignant" | "prof" | "professeur" | "intervenant") && !nom.is_empty()).then(|| nom.trim())
}

/// « DUPONT Marie », « LE GOFF Anne Claire »
fn nom_prenom(l: &str) -> bool {
    let grande = |c: char| matches!(c, 'A'..='Z' | 'À'..='Ý');
    let petite = |c: char| matches!(c, 'a'..='z' | 'à'..='ÿ' | '\'' | '-');
    let prenom = |m: &[char]| m.len() > 1 && grande(m[0]) && m[1..].iter().all(|c| petite(*c));
    let c: Vec<char> = l.chars().collect();
    if !c.first().is_some_and(|x| grande(*x)) {
        return false;
    }
    // nom : 2 à 31 caractères, jamais de minuscule, puis une espace
    let nom = c.iter().skip(1).take_while(|x| grande(**x) || matches!(x, '\'' | ' ' | '-')).count() + 1;
    (2..=nom.min(31)).filter(|i| c.get(*i) == Some(&' ')).any(|i| {
        let reste = &c[i + 1..];
        let blanc = reste.iter().position(|x| *x == ' ');
        prenom(reste) || blanc.is_some_and(|b| prenom(&reste[..b]) && prenom(&reste[b + 1..]))
    })
}
