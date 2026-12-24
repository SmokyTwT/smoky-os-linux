//! Données de Budget : opérations, dépenses fixes, budgets, objectifs d'épargne, comptes et virements. Sans interface.
//!
//! Mêmes fichiers que `smoky_budget/model.py`, dans les deux sens (preuve : `tests/croise.rs`) : budget.json et, à côté,
//! epargne.json, comptes.json et fixes.json, chacun avec sa copie `.json.bak`. Une ancienne version, après un retour arrière,
//! relit tout. En plus d'elle, ce que cette version ne comprend pas (clé ajoutée plus tard, élément abîmé) est gardé et réécrit.
//!
//! Montants en centimes, entiers, toujours positifs : le sens est dans `kind`.

use rustix::fs::{FlockOperation, flock};
use serde::Serialize;
use serde_json::ser::{PrettyFormatter, Serializer};
use serde_json::{Map, Value, json};
use sha1::{Digest, Sha1};
use smoky_socle::temps::{Jour, horodatage, jours_du_mois};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs;
use std::io::{self, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub const DEPENSE: &str = "depense";
pub const REVENU: &str = "revenu";
/// Le compte par défaut : toujours là, jamais supprimé
pub const PRINCIPAL: &str = "principal";
pub const PRINCIPAL_NOM: &str = "Compte courant";

pub const DEPENSES: [(&str, u32); 10] = [
    ("Loyer", 0xC8D2E8),
    ("Courses", 0x6FD3A0),
    ("Resto & CROUS", 0xF0B46E),
    ("Transport", 0x7FD6E0),
    ("Sorties", 0xFF8A6B),
    ("Abonnements", 0xC49BFF),
    ("Études", 0xE8E8EC),
    ("Santé", 0xFF9FB8),
    ("Shopping", 0xD8C07A),
    ("Autre", 0x8E8E96),
];
pub const REVENUS: [(&str, u32); 5] =
    [("Bourse", 0xC8D2E8), ("APL / CAF", 0x6FD3A0), ("Job", 0xF0B46E), ("Parents", 0xC49BFF), ("Autre revenu", 0x8E8E96)];
pub const MOIS: [&str; 12] =
    ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
pub const MOIS_COURTS: [&str; 12] =
    ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

pub fn couleur(categorie: &str) -> u32 {
    DEPENSES.iter().chain(&REVENUS).find(|c| c.0 == categorie).map_or(0x8E8E96, |c| c.1)
}

// ==================================================================== textes, montants, mois

/// « 12,50 € », « 12.5 », « 1 200 » → centimes. `None` si illisible ou nul.
pub fn lire_montant(t: &str) -> Option<i64> {
    let t: String = t.chars().filter(|c| !c.is_whitespace() && *c != '€').map(|c| if c == ',' { '.' } else { c }).collect();
    let (e, c) = t.split_once('.').unwrap_or((&t, "00"));
    let chiffres = |t: &str| t.bytes().all(|b| b.is_ascii_digit());
    // au-delà de mille milliards, une faute de frappe
    if !(1..=12).contains(&e.trim_start_matches('0').len().max(1)) || e.is_empty() || !(1..=2).contains(&c.len()) || !chiffres(e) || !chiffres(c) {
        return None;
    }
    let centimes = c.parse::<i64>().ok()? * if c.len() == 1 { 10 } else { 1 };
    Some(e.parse::<i64>().ok()? * 100 + centimes).filter(|v| *v != 0)
}

/// Comme `lire_montant`, avec un signe moins facultatif (compte à découvert) ; « 0 » et vide → 0.
pub fn lire_signe(t: &str) -> Option<i64> {
    let t = t.trim();
    let sans = t.strip_prefix(['-', '−']);
    let nombre = sans.unwrap_or(t).trim();
    let nu = nombre.strip_suffix('€').unwrap_or(nombre).trim_end();
    let (e, c) = nu.split_once([',', '.']).unwrap_or((nu, "0"));
    let zeros = |t: &str| !t.is_empty() && t.bytes().all(|b| b == b'0');
    if t.is_empty() || zeros(e) && zeros(c) && c.len() <= 2 {
        return Some(0);
    }
    lire_montant(nombre).map(|v| if sans.is_some() { -v } else { v })
}

/// 1234567 → « 12 345,67 € » (espace fine insécable pour les milliers)
pub fn euros(centimes: i64) -> String {
    let (e, c) = (centimes.unsigned_abs() / 100, centimes.unsigned_abs() % 100);
    let brut = e.to_string();
    let mut s = String::from(if centimes < 0 { "−" } else { "" });
    for (i, ch) in brut.chars().enumerate() {
        if i > 0 && (brut.len() - i).is_multiple_of(3) {
            s.push('\u{202f}');
        }
        s.push(ch);
    }
    s + &format!(",{c:02} €")
}

/// Avec « + » devant un gain
pub fn euros_signe(centimes: i64) -> String {
    if centimes > 0 { "+".to_string() + &euros(centimes) } else { euros(centimes) }
}

/// Graduation d'axe : « 1 500 € », « 250,50 € »
pub fn euros_ronds(centimes: i64) -> String {
    euros(centimes).replace(",00 €", " €")
}

/// Pour un champ de saisie : sans « € »
pub fn euros_nus(centimes: i64) -> String {
    euros(centimes).replace(" €", "")
}

pub fn mois_de(j: Jour) -> String {
    format!("{:04}-{:02}", j.an, j.mois)
}

/// « 2026-12 » dans « 2026-12-08 » ; une date abîmée est rendue telle quelle
fn mois_du_jour(date: &str) -> &str {
    date.char_indices().nth(7).map_or(date, |(i, _)| &date[..i])
}

/// (année, mois) d'une clé « 2026-12 »
pub fn lire_cle(cle: &str) -> Option<(i32, u32)> {
    let (a, m) = cle.split_once('-')?;
    Some((a.parse().ok()?, m.parse().ok().filter(|m| (1..=12).contains(m))?))
}

pub fn mois_long(cle: &str) -> String {
    lire_cle(cle).map_or_else(|| cle.to_string(), |(a, m)| format!("{} {a}", MOIS[m as usize - 1]))
}

pub fn mois_court(cle: &str) -> String {
    lire_cle(cle).map_or_else(|| cle.to_string(), |(a, m)| format!("{} {a}", MOIS_COURTS[m as usize - 1]))
}

pub fn decaler(cle: &str, n: i32) -> String {
    let Some((a, m)) = lire_cle(cle) else { return cle.to_string() };
    let i = a * 12 + m as i32 - 1 + n;
    format!("{:04}-{:02}", i.div_euclid(12), i.rem_euclid(12) + 1)
}

/// « 2027-06 », « 2027-6 », « 06/2027 » → « 2027-06 »
pub fn lire_mois(t: &str) -> Option<String> {
    let t = t.trim();
    let chiffres = |x: &str, l: std::ops::RangeInclusive<usize>| l.contains(&x.len()) && x.bytes().all(|b| b.is_ascii_digit());
    let (a, m) = match (t.split_once('-'), t.split_once('/')) {
        (Some((a, m)), _) | (None, Some((m, a))) if chiffres(a, 4..=4) && chiffres(m, 1..=2) => (a, m),
        _ => return None,
    };
    let (a, m): (i32, u32) = (a.parse().ok()?, m.parse().ok()?);
    (a >= 2000 && (1..=12).contains(&m)).then(|| format!("{a:04}-{m:02}"))
}

/// « 03/12/2026 », « 3/12/26 », « 3.12 » (année donnée) ou « 2026-12-03 »
pub fn lire_jour(t: &str, annee: i32) -> Option<String> {
    let t = t.trim();
    if t.contains('-') {
        return Jour::lire(t).map(|j| j.to_string());
    }
    let p: Vec<&str> = t.split(['/', '.']).collect();
    let n = |x: &str| x.bytes().all(|b| b.is_ascii_digit()).then(|| x.parse::<u32>().ok()).flatten();
    if !(2..=3).contains(&p.len()) || !p[..2].iter().all(|x| (1..=2).contains(&x.len())) {
        return None;
    }
    let an = match p.get(2) {
        None => annee,
        Some(a) if a.len() == 2 => 2000 + n(a)? as i32,
        Some(a) if a.len() == 4 => n(a).map(|a| if a < 100 { a + 2000 } else { a })? as i32,
        _ => return None,
    };
    Jour::nouveau(an, n(p[1])?, n(p[0])?).map(|j| j.to_string())
}

/// « 2026-12-03 » → « 03/12/2026 »
pub fn jour_texte(iso: &str) -> String {
    Jour::lire(iso).map_or_else(|| iso.to_string(), |j| format!("{:02}/{:02}/{:04}", j.jour, j.mois, j.an))
}

/// Parts entières dont la somme fait exactement 100 (plus fort reste) ; total nul : des zéros.
pub fn parts(valeurs: &[i64]) -> Vec<i64> {
    let total: i64 = valeurs.iter().sum();
    if total <= 0 {
        return vec![0; valeurs.len()];
    }
    let exacts: Vec<f64> = valeurs.iter().map(|v| (*v as i128 * 100) as f64 / total as f64).collect();
    let mut parts: Vec<i64> = exacts.iter().map(|e| *e as i64).collect();
    let mut ordre: Vec<usize> = (0..valeurs.len()).collect();
    ordre.sort_by(|a, b| (exacts[*b] - parts[*b] as f64).total_cmp(&(exacts[*a] - parts[*a] as f64)));
    let manque = (100 - parts.iter().sum::<i64>()).max(0) as usize;
    for i in ordre.into_iter().take(manque) {
        parts[i] += 1;
    }
    parts
}

/// Échelle d'un graphique : (haut, pas), le pas étant 1, 2, 2,5 ou 5 × 10ⁿ euros ; 4 graduations au plus, 10 € au moins.
pub fn echelle(haut: i64) -> (i64, i64) {
    let haut = haut.max(1000);
    let mut puissance = 100;
    while puissance * 40 <= haut {
        puissance *= 10;
    }
    let pas = [10, 20, 25, 50, 100].map(|m| m * puissance / 10).into_iter().find(|p| p * 4 >= haut).unwrap_or(puissance * 10);
    ((haut + pas - 1) / pas * pas, pas)
}

/// Mois de `debut` à `fin`, les deux compris ; 0 si `fin` est avant.
fn mois_entre(debut: &str, fin: &str) -> i64 {
    match (lire_cle(debut), lire_cle(fin)) {
        (Some((a, m)), Some((b, n))) => ((b as i64 * 12 + n as i64) - (a as i64 * 12 + m as i64) + 1).max(0),
        _ => 0,
    }
}

// ==================================================================== éléments

type Autres = Map<String, Value>;

#[derive(Clone, Debug, PartialEq)]
pub struct Operation {
    pub id: String,
    pub date: String,
    pub montant: i64,
    pub genre: String,
    pub categorie: String,
    pub libelle: String,
    /// Dépense fixe qui l'a créée
    pub fixe: String,
    /// Clés que cette version ne connaît pas
    pub autres: Autres,
}

impl Operation {
    pub fn revenu(&self) -> bool {
        self.genre == REVENU
    }
    pub fn signe(&self) -> i64 {
        if self.revenu() { self.montant } else { -self.montant }
    }
    pub fn mois(&self) -> &str {
        mois_du_jour(&self.date)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Fixe {
    pub id: String,
    pub libelle: String,
    pub montant: i64,
    pub genre: String,
    pub categorie: String,
    /// Jour du mois, 1 à 28
    pub jour: i64,
    /// Premier et dernier mois ; fin vide : sans fin
    pub debut: String,
    pub fin: String,
    pub autres: Autres,
}

/// Ce qui est mis de côté est la somme des versements ; un retrait est un versement négatif.
#[derive(Clone, Debug, PartialEq)]
pub struct Objectif {
    pub id: String,
    pub nom: String,
    pub vise: i64,
    pub limite: String,
    pub cree: String,
    pub versements: Vec<Versement>,
    pub autres: Autres,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Versement {
    pub id: String,
    pub date: String,
    pub montant: i64,
    pub autres: Autres,
}

impl Objectif {
    pub fn cote(&self) -> i64 {
        self.versements.iter().map(|v| v.montant).sum::<i64>().max(0)
    }
    pub fn atteint(&self) -> bool {
        self.cote() >= self.vise
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Compte {
    pub id: String,
    pub nom: String,
    /// Solde de départ ; négatif : découvert
    pub depart: i64,
    pub cree: String,
    pub autres: Autres,
}

impl Compte {
    fn principal() -> Self {
        Compte { id: PRINCIPAL.into(), nom: PRINCIPAL_NOM.into(), depart: 0, cree: String::new(), autres: Map::new() }
    }
}

/// Ni dépense ni revenu : absent des bilans et des budgets
#[derive(Clone, Debug, PartialEq)]
pub struct Virement {
    pub id: String,
    pub date: String,
    pub montant: i64,
    pub de: String,
    pub vers: String,
    pub libelle: String,
    pub autres: Autres,
}

fn texte(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(s)) => s.clone(),
        None | Some(Value::Null) => String::new(),
        Some(v) => v.to_string(),
    }
}

fn entier(v: &Value) -> Option<i64> {
    match v {
        Value::Number(n) => n.as_i64().or_else(|| n.as_f64().filter(|f| f.abs() < 9e15).map(|f| f as i64)),
        Value::String(s) => s.trim().parse().ok(),
        _ => None,
    }
}

fn plein(s: String) -> Option<String> {
    (!s.is_empty()).then_some(s)
}

fn autres(d: &Autres, connues: &[&str]) -> Autres {
    d.iter().filter(|(k, _)| !connues.contains(&k.as_str())).map(|(k, v)| (k.clone(), v.clone())).collect()
}

fn objet<const N: usize>(paires: [(&str, Value); N], autres: &Autres) -> Value {
    let mut m: Autres = paires.into_iter().map(|(k, v)| (k.to_string(), v)).collect();
    m.extend(autres.iter().map(|(k, v)| (k.clone(), v.clone())));
    Value::Object(m)
}

trait Element: Sized {
    fn lire(v: &Value) -> Option<Self>;
    fn ecrire(&self) -> Value;
}

impl Element for Operation {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Operation {
            id: texte(Some(d.get("id")?)),
            date: texte(Some(d.get("date")?)),
            montant: entier(d.get("amount")?)?,
            genre: texte(Some(d.get("kind")?)),
            categorie: texte(Some(d.get("category")?)),
            libelle: texte(d.get("label")),
            fixe: texte(d.get("recurring")),
            autres: autres(d, &["id", "date", "amount", "kind", "category", "label", "recurring"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("date", json!(self.date)),
                ("amount", json!(self.montant)),
                ("kind", json!(self.genre)),
                ("category", json!(self.categorie)),
                ("label", json!(self.libelle)),
                ("recurring", json!(self.fixe)),
            ],
            &self.autres,
        )
    }
}

impl Element for Fixe {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Fixe {
            id: texte(Some(d.get("id")?)),
            libelle: texte(Some(d.get("label")?)),
            montant: entier(d.get("amount")?)?,
            genre: texte(Some(d.get("kind")?)),
            categorie: texte(Some(d.get("category")?)),
            jour: d.get("day").map_or(Some(1), entier)?,
            debut: texte(d.get("start")),
            fin: texte(d.get("end")),
            autres: autres(d, &["id", "label", "amount", "kind", "category", "day", "start", "end"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("label", json!(self.libelle)),
                ("amount", json!(self.montant)),
                ("kind", json!(self.genre)),
                ("category", json!(self.categorie)),
                ("day", json!(self.jour)),
                ("start", json!(self.debut)),
                ("end", json!(self.fin)),
            ],
            &self.autres,
        )
    }
}

impl Element for Versement {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Versement {
            id: plein(texte(d.get("id"))).unwrap_or_else(identifiant),
            date: texte(d.get("date")),
            montant: entier(d.get("amount")?)?,
            autres: autres(d, &["id", "date", "amount"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet([("id", json!(self.id)), ("date", json!(self.date)), ("amount", json!(self.montant))], &self.autres)
    }
}

impl Element for Objectif {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        let versements = match d.get("deposits") {
            None => vec![],
            Some(l) => l.as_array()?.iter().map(Versement::lire).collect::<Option<_>>()?,
        };
        Some(Objectif {
            id: texte(Some(d.get("id")?)),
            nom: texte(Some(d.get("name")?)),
            vise: entier(d.get("target")?)?,
            limite: texte(d.get("deadline")),
            cree: texte(d.get("created")),
            versements,
            autres: autres(d, &["id", "name", "target", "deadline", "created", "deposits"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("name", json!(self.nom)),
                ("target", json!(self.vise)),
                ("deadline", json!(self.limite)),
                ("created", json!(self.cree)),
                ("deposits", tous(&self.versements)),
            ],
            &self.autres,
        )
    }
}

impl Element for Compte {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Compte {
            id: plein(texte(d.get("id")))?,
            nom: plein(texte(d.get("name")).trim().to_string())?,
            depart: d.get("initial").filter(|v| !v.is_null()).map_or(Some(0), entier)?,
            cree: texte(d.get("created")),
            autres: autres(d, &["id", "name", "initial", "created"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [("id", json!(self.id)), ("name", json!(self.nom)), ("initial", json!(self.depart)), ("created", json!(self.cree))],
            &self.autres,
        )
    }
}

impl Element for Virement {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        let t = Virement {
            id: texte(Some(d.get("id")?)),
            date: texte(Some(d.get("date")?)),
            montant: entier(d.get("amount")?)?,
            de: texte(Some(d.get("source")?)),
            vers: texte(Some(d.get("dest")?)),
            libelle: texte(d.get("label")),
            autres: autres(d, &["id", "date", "amount", "source", "dest", "label"]),
        };
        (Jour::lire(&t.date).is_some() && t.montant > 0 && t.de != t.vers).then_some(t)
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("date", json!(self.date)),
                ("amount", json!(self.montant)),
                ("source", json!(self.de)),
                ("dest", json!(self.vers)),
                ("label", json!(self.libelle)),
            ],
            &self.autres,
        )
    }
}

fn tous<T: Element>(l: &[T]) -> Value {
    Value::Array(l.iter().map(T::ecrire).collect())
}

fn liste<'a>(d: &'a Autres, cle: &str) -> &'a [Value] {
    d.get(cle).and_then(Value::as_array).map_or(&[], |l| l)
}

// ==================================================================== identifiants

/// 48 bits au hasard, comme `uuid4().hex[:12]`
fn identifiant() -> String {
    let mut b = [0u8; 6];
    if rustix::rand::getrandom(&mut b, rustix::rand::GetRandomFlags::empty()) != Ok(6) {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
        b.copy_from_slice(&t.to_le_bytes()[..6]);
    }
    hexa(&b)
}

fn hexa(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// `uuid5(NAMESPACE_OID, "id:mois").hex[:12]` : créée par deux fenêtres à la fois, c'est la même opération
fn identifiant_fixe(fixe: &str, mois: &str) -> String {
    const OID: [u8; 16] = [0x6b, 0xa7, 0xb8, 0x12, 0x9d, 0xad, 0x11, 0xd1, 0x80, 0xb4, 0x00, 0xc0, 0x4f, 0xd4, 0x30, 0xc8];
    let h = Sha1::new().chain_update(OID).chain_update(fixe).chain_update(":").chain_update(mois).finalize();
    hexa(&h[..6])
}

// ==================================================================== fusion

/// Deux écritures croisées : ce que j'ai changé depuis `avant`, reporté sur ce que l'autre a enregistré. Les listes d'éléments
/// à « id » se fusionnent un par un. Changé des deux côtés : le mien ; supprimé d'un côté, changé de l'autre : gardé.
fn fusionner(avant: &Value, moi: &Value, autre: &Value) -> Value {
    if let (Value::Array(a), Value::Array(m), Value::Array(o)) = (avant, moi, autre) {
        let par_id = |l: &[Value]| -> Option<Autres> {
            l.iter().map(|e| Some((e.as_object()?.get("id").map(|i| texte(Some(i)))?, e.clone()))).collect()
        };
        let (Some(a), Some(m), Some(o)) = (par_id(a), par_id(m), par_id(o)) else { return moi.clone() };
        return Value::Array(fusionner_cles(&a, &m, &o).into_iter().map(|(_, v)| v).collect());
    }
    let (Value::Object(a), Value::Object(m), Value::Object(o)) = (avant, moi, autre) else { return moi.clone() };
    if m.contains_key("id") {
        // un élément est pris entier (montant et comptes vont ensemble), sauf ses listes
        let vide = json!([]);
        let champ = |(k, v): (&String, &Value)| {
            let v = if v.is_array() { fusionner(a.get(k).unwrap_or(&vide), v, o.get(k).unwrap_or(&vide)) } else { v.clone() };
            (k.clone(), v)
        };
        return Value::Object(m.iter().map(champ).collect());
    }
    Value::Object(fusionner_cles(a, m, o))
}

fn fusionner_cles(avant: &Autres, moi: &Autres, autre: &Autres) -> Autres {
    let mut out = Map::new();
    let cles = autre.keys().chain(moi.keys().filter(|k| !autre.contains_key(*k)));
    for k in cles {
        let (a, m, o) = (avant.get(k), moi.get(k), autre.get(k));
        let v = match (m, o) {
            _ if m == a => o.cloned(),
            (None, _) if o != a => o.cloned(),
            _ if o == a => m.cloned(),
            (_, None) => m.cloned(),
            (Some(m), Some(o)) => {
                let vide = match m {
                    Value::Array(_) => json!([]),
                    Value::Object(_) => json!({}),
                    _ => Value::Null,
                };
                Some(fusionner(a.unwrap_or(&vide), m, o))
            }
            (None, Some(_)) => None,
        };
        if let Some(v) = v {
            out.insert(k.clone(), v);
        }
    }
    out
}

// ==================================================================== le budget

const EPARGNE: usize = 0;
const COMPTES: usize = 1;
const FIXES: usize = 2;
const BUDGET: usize = 3;
/// Ordre d'écriture. epargne.json d'abord : une migration depuis budget.json n'efface ses objectifs qu'une fois à l'abri.
/// comptes.json avant budget.json : une opération enregistrée a déjà son compte.
const FICHIERS: [&str; 4] = ["epargne.json", "comptes.json", "fixes.json", "budget.json"];

/// (numéro du fichier, taille, date en secondes et nanosecondes) : dit si quelqu'un d'autre l'a réécrit
type Signature = Option<(u64, u64, i64, i64)>;

fn signature(p: &Path) -> Signature {
    fs::metadata(p).ok().map(|m| (m.ino(), m.size(), m.mtime(), m.mtime_nsec()))
}

/// Lu, mais pas compris par cette version : réécrit tel quel, à la fin
#[derive(Clone, Debug, Default)]
struct Inconnus {
    /// Clés de chaque fichier, dans l'ordre de `FICHIERS`
    cles: [Autres; 4],
    objectifs: Vec<Value>,
    comptes: Vec<Value>,
    virements: Vec<Value>,
}

#[derive(Debug, Default)]
pub struct Budget {
    pub operations: Vec<Operation>,
    pub fixes: Vec<Fixe>,
    /// Catégorie → centimes par mois
    pub budgets: Autres,
    pub objectifs: Vec<Objectif>,
    /// Le compte principal en tête
    pub comptes: Vec<Compte>,
    /// Opération → compte ; absente : compte principal
    pub comptes_operations: Autres,
    pub comptes_fixes: Autres,
    pub virements: Vec<Virement>,
    /// Compte proposé à la prochaine saisie
    pub dernier_compte: String,
    /// « dépense fixe:2026-12 » supprimés : jamais recréés
    pub sautes: BTreeSet<String>,
    /// Un fichier et sa copie illisibles : à dire à l'ouverture
    pub perdu: bool,
    /// Tests : date du jour
    pub jour: Option<Jour>,
    dossier: PathBuf,
    abimes: Vec<PathBuf>,
    inconnus: Inconnus,
    vus: [Signature; 4],
    base: Vec<Value>,
    /// Opérations supprimées depuis l'ouverture
    retirees: HashSet<String>,
}

#[derive(Debug, PartialEq)]
pub enum Refus {
    Invalide,
    NomVide,
    NomPris,
    Utilise,
    Principal,
}

#[derive(Debug, PartialEq)]
pub struct Categorie {
    pub nom: &'static str,
    pub couleur: u32,
    pub depense: i64,
    pub budget: i64,
}

#[derive(Debug, PartialEq)]
pub struct Bilan {
    pub revenus: i64,
    pub depenses: i64,
    /// Dépenses fixes pas encore passées ce mois-ci
    pub a_venir: i64,
    pub budget: i64,
    pub reste: i64,
    pub jours: i64,
    pub par_jour: i64,
    pub categories: Vec<Categorie>,
}

#[derive(Debug, PartialEq)]
pub struct Avancement {
    pub cote: i64,
    pub reste: i64,
    pub pourcent: i64,
    pub atteint: bool,
    pub depasse: bool,
    pub mois: i64,
    pub par_mois: i64,
}

#[derive(Debug, PartialEq)]
pub struct Part {
    pub nom: String,
    pub total: i64,
    pub pourcent: i64,
}

/// `~/.local/share/smoky-budget`
pub fn dossier() -> PathBuf {
    let v = |n: &str| std::env::var_os(n).filter(|v| !v.is_empty()).map(PathBuf::from);
    v("SMOKY_BUDGET_DIR").unwrap_or_else(|| {
        v("XDG_DATA_HOME").unwrap_or_else(|| v("HOME").unwrap_or_default().join(".local/share")).join("smoky-budget")
    })
}

struct Lu {
    operations: Vec<Operation>,
    fixes: Vec<Fixe>,
    budgets: Autres,
}

/// budget.json : au moindre élément illisible, c'est le fichier entier qui est abîmé (sa copie de secours prend le relais).
fn lire_budget(d: &Autres) -> Option<Lu> {
    let l = |cle: &str| d.get(cle).map_or(Some(&[] as &[Value]), |v| v.as_array().map(|a| &a[..]));
    let budgets = match d.get("budgets") {
        None => Map::new(),
        Some(b) => b.as_object()?.iter().map(|(k, v)| Some((k.clone(), json!(entier(v)?)))).collect::<Option<_>>()?,
    };
    Some(Lu {
        operations: l("operations")?.iter().map(Operation::lire).collect::<Option<_>>()?,
        fixes: l("recurring")?.iter().map(Fixe::lire).collect::<Option<_>>()?,
        budgets,
    })
}

/// Une liste qui n'en est pas une : fichier abîmé, mis de côté plutôt que vidé.
fn lisible(i: usize, d: &Autres) -> bool {
    let listes = |cles: &[&str]| cles.iter().all(|c| d.get(*c).is_none_or(Value::is_array));
    let tables = |cles: &[&str]| cles.iter().all(|c| d.get(*c).is_none_or(Value::is_object));
    match i {
        EPARGNE => listes(&["goals"]),
        COMPTES => listes(&["accounts", "transfers"]) && tables(&["operations", "recurring"]),
        FIXES => listes(&["sautees"]),
        _ => lire_budget(d).is_some(),
    }
}

fn lire_json(p: &Path) -> io::Result<Option<Autres>> {
    let t = fs::read(p)?;
    Ok(serde_json::from_slice(&t).ok().and_then(|v| if let Value::Object(m) = v { Some(m) } else { None }))
}

fn a_cote(p: &Path, suffixe: &str) -> PathBuf {
    let mut n = p.file_name().unwrap_or_default().to_os_string();
    n.push(suffixe);
    p.with_file_name(n)
}

/// Fichier provisoire mis sur le disque, ancien gardé en `.bak`, puis remplacement. Lisible par soi seul.
fn ecrire_json(p: &Path, v: &Value) -> io::Result<()> {
    let tmp = a_cote(p, ".tmp");
    let mut f = fs::File::options().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
    let mut t = vec![];
    v.serialize(&mut Serializer::with_formatter(&mut t, PrettyFormatter::with_indent(b" ")))?;
    f.write_all(&t)?;
    f.sync_all()?;
    if p.exists() {
        fs::rename(p, a_cote(p, ".bak"))?;
    }
    fs::rename(tmp, p)
}

impl Budget {
    pub fn aujourdhui(&self) -> Jour {
        let faux = || Jour::lire(&std::env::var("SMOKY_BUDGET_TODAY").ok()?);
        self.jour.or_else(faux).unwrap_or_else(Jour::aujourdhui)
    }

    pub fn ce_mois(&self) -> String {
        mois_de(self.aujourdhui())
    }

    // ---------------------------------------------------------------- fichiers

    fn chemins(&self) -> [PathBuf; 4] {
        FICHIERS.map(|f| self.dossier.join(f))
    }

    fn signatures(&self) -> [Signature; 4] {
        self.chemins().map(|p| signature(&p))
    }

    /// Le fichier, ou sa copie s'il est absent ou abîmé. Un fichier abîmé est noté : `enregistrer` le met de côté.
    fn lire_un(&mut self, i: usize) -> Option<Autres> {
        let p = self.dossier.join(FICHIERS[i]);
        let mut abimes = vec![];
        let mut lu = None;
        for candidat in [p.clone(), a_cote(&p, ".bak")] {
            match lire_json(&candidat) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
                Ok(Some(d)) if lisible(i, &d) => {
                    lu = Some(d);
                    break;
                }
                _ => abimes.push(candidat),
            }
        }
        self.perdu |= lu.is_none() && !abimes.is_empty();
        self.abimes.append(&mut abimes);
        lu
    }

    pub fn charger(dossier: PathBuf) -> Self {
        let mut b = Budget { dossier, ..Default::default() };
        b.vus = b.signatures();
        let budget = b.lire_un(BUDGET).unwrap_or_default();
        // sans epargne.json : les objectifs d'une très ancienne version sont encore dans budget.json
        let epargne = b.lire_un(EPARGNE).unwrap_or_else(|| {
            let anciens = budget.get("goals").cloned();
            anciens.map(|g| Map::from_iter([("goals".to_string(), g)])).unwrap_or_default()
        });
        let comptes = b.lire_un(COMPTES).unwrap_or_default();
        let fixes = b.lire_un(FIXES).unwrap_or_default();
        b.remplir([&epargne, &comptes, &fixes, &budget]);
        b.base = b.donnees();
        b
    }

    fn remplir(&mut self, lus: [&Autres; 4]) {
        let connues: [&[&str]; 4] = [
            &["goals"],
            &["accounts", "operations", "recurring", "transfers", "last"],
            &["sautees"],
            &["operations", "recurring", "budgets", "goals"],
        ];
        for i in 0..4 {
            self.inconnus.cles[i] = autres(lus[i], connues[i]);
            // « format » : le nôtre est 1, celui d'une version plus récente est gardé
            if lus[i].get("format").and_then(Value::as_i64).is_none_or(|f| f <= 1) {
                self.inconnus.cles[i].shift_remove("format");
            }
        }
        if let Some(l) = lire_budget(lus[BUDGET]) {
            (self.operations, self.fixes, self.budgets) = (l.operations, l.fixes, l.budgets);
        }
        self.objectifs.clear();
        self.inconnus.objectifs.clear();
        for v in liste(lus[EPARGNE], "goals") {
            match Objectif::lire(v) {
                Some(o) => self.objectifs.push(o),
                None => self.inconnus.objectifs.push(v.clone()),
            }
        }
        self.remplir_comptes(lus[COMPTES]);
        let sautes = liste(lus[FIXES], "sautees").iter().filter_map(|x| plein(texte(x.as_object()?.get("id"))));
        self.sautes = sautes.collect();
    }

    /// Un compte, un lien ou un virement abîmé est laissé de côté, le reste est gardé ; le compte principal existe toujours.
    fn remplir_comptes(&mut self, d: &Autres) {
        self.comptes = vec![Compte::principal()];
        self.virements.clear();
        self.inconnus.comptes.clear();
        self.inconnus.virements.clear();
        let mut principal = false;
        for v in liste(d, "accounts") {
            match Compte::lire(v) {
                Some(c) if c.id == PRINCIPAL && !principal => {
                    principal = true;
                    self.comptes[0] = c;
                }
                Some(c) if self.compte(&c.id).is_none() => self.comptes.push(c),
                _ => self.inconnus.comptes.push(v.clone()),
            }
        }
        for v in liste(d, "transfers") {
            let t = Virement::lire(v).filter(|t| self.compte(&t.de).is_some() && self.compte(&t.vers).is_some());
            match t {
                Some(t) => self.virements.push(t),
                None => self.inconnus.virements.push(v.clone()),
            }
        }
        // un compte abîmé garde ses liens : ils comptent pour le compte principal tant qu'il n'est pas réparé
        let abimes: HashSet<String> = self.inconnus.comptes.iter().map(|c| texte(c.get("id"))).filter(|i| !i.is_empty()).collect();
        let liens = |cle: &str| -> Autres {
            let l = d.get(cle).and_then(Value::as_object).into_iter().flatten();
            l.map(|(k, v)| (k.clone(), texte(Some(v))))
                .filter(|(_, v)| self.compte(v).is_some() || abimes.contains(v))
                .map(|(k, v)| (k, Value::String(v)))
                .collect()
        };
        // un lien vers le principal ne sert qu'à une opération dont la dépense fixe est sur un autre compte
        let mut fixes = liens("recurring");
        fixes.retain(|_, v| v != PRINCIPAL);
        let operations = liens("operations");
        self.comptes_fixes = fixes;
        let utiles = self.liens_utiles();
        self.comptes_operations = operations.into_iter().filter(|(k, v)| v != PRINCIPAL || utiles.contains(k)).collect();
        let dernier = texte(d.get("last"));
        self.dernier_compte = if self.compte(&dernier).is_some() { dernier } else { PRINCIPAL.into() };
    }

    /// Opérations de dépenses fixes rattachées à un autre compte que le principal
    fn liens_utiles(&self) -> HashSet<String> {
        let ailleurs = |o: &&Operation| !o.fixe.is_empty() && self.comptes_fixes.get(&o.fixe).is_some_and(|c| c != PRINCIPAL);
        self.operations.iter().filter(ailleurs).map(|o| o.id.clone()).collect()
    }

    /// Ce que cette version comprend, dans l'ordre de `FICHIERS`
    fn donnees(&self) -> Vec<Value> {
        // le lien d'une opération supprimée n'est oublié qu'à la session suivante : une coupure entre comptes.json et
        // budget.json laisserait sinon l'opération, sans son compte
        let gardes: HashSet<&str> = self.operations.iter().map(|o| o.id.as_str()).chain(self.retirees.iter().map(|r| r.as_str())).collect();
        let utiles = self.liens_utiles();
        let garde = |k: &str, v: &Value| (v != PRINCIPAL || utiles.contains(k)) && (self.perdu || gardes.contains(k));
        let liens: Autres = self.comptes_operations.iter().filter(|(k, v)| garde(k, v)).map(|(k, v)| (k.clone(), v.clone())).collect();
        vec![
            json!({"format": 1, "goals": tous(&self.objectifs)}),
            json!({"format": 1, "accounts": tous(&self.comptes), "operations": liens, "recurring": self.comptes_fixes,
                   "transfers": tous(&self.virements), "last": self.dernier_compte}),
            json!({"format": 1, "sautees": self.sautes.iter().map(|s| json!({"id": s})).collect::<Vec<_>>()}),
            json!({"format": 1, "operations": tous(&self.operations), "recurring": tous(&self.fixes), "budgets": self.budgets}),
        ]
    }

    /// Avec ce qu'elle ne comprend pas
    fn a_ecrire(&self, mut donnees: Vec<Value>) -> Vec<Value> {
        let mut ajouter = |i: usize, cle: &str, v: &[Value]| {
            if let Some(l) = donnees[i][cle].as_array_mut() {
                l.extend_from_slice(v);
            }
        };
        ajouter(EPARGNE, "goals", &self.inconnus.objectifs);
        ajouter(COMPTES, "accounts", &self.inconnus.comptes);
        ajouter(COMPTES, "transfers", &self.inconnus.virements);
        for (d, cles) in donnees.iter_mut().zip(&self.inconnus.cles) {
            if let Some(d) = d.as_object_mut() {
                d.extend(cles.iter().map(|(k, v)| (k.clone(), v.clone())));
            }
        }
        donnees
    }

    /// Une autre fenêtre a enregistré depuis notre lecture : nos changements sont reportés sur sa version. Un fichier devenu
    /// illisible est mis de côté, et notre version reste.
    fn reprendre(&mut self) {
        let chemins = self.chemins();
        let mut disparu = false;
        for (i, p) in chemins.iter().enumerate() {
            let s = signature(p);
            disparu |= s.is_none() && self.vus[i].is_some();
            if s.is_none() || s == self.vus[i] {
                continue;
            }
            if !matches!(lire_json(p), Ok(Some(d)) if lisible(i, &d)) {
                self.abimes.push(p.clone());
            }
        }
        if disparu || !self.abimes.is_empty() {
            return;
        }
        let lui = Budget::charger(self.dossier.clone());
        let (moi, autre) = (self.donnees(), lui.donnees());
        let mut tout: Vec<Value> = (0..4).map(|i| fusionner(&self.base[i], &moi[i], &autre[i])).collect();
        // une opération que l'autre a supprimée et que j'ai corrigée revient avec son compte
        let chez_lui: HashSet<&str> = lui.operations.iter().map(|o| o.id.as_str()).collect();
        if let (Some(liens), Some(miens)) = (tout[COMPTES]["operations"].as_object_mut(), moi[COMPTES]["operations"].as_object()) {
            liens.extend(miens.iter().filter(|(k, _)| !chez_lui.contains(k.as_str())).map(|(k, v)| (k.clone(), v.clone())));
        }
        self.remplir([0, 1, 2, 3].map(|i| tout[i].as_object().expect("fusion d'objets")));
        self.inconnus = lui.inconnus;
    }

    pub fn enregistrer(&mut self) -> io::Result<()> {
        fs::create_dir_all(&self.dossier)?;
        let verrou = fs::File::options().write(true).create(true).truncate(true).mode(0o600).open(self.dossier.join("budget.lock"))?;
        flock(&verrou, FlockOperation::LockExclusive)?; // une seule fenêtre écrit à la fois
        if self.signatures() != self.vus {
            self.reprendre();
        }
        // illisibles : gardés à côté, jamais écrasés ni pris pour la bonne copie
        while let Some(f) = self.abimes.last() {
            if f.exists() {
                // deux dans la même seconde : le premier n'est pas écrasé
                let nom = a_cote(f, &format!(".abime-{}", horodatage()));
                let libre = (2..).map(|n| a_cote(&nom, &format!("-{n}"))).find(|p| !p.exists());
                fs::rename(f, if nom.exists() { libre.unwrap_or(nom) } else { nom })?;
            }
            self.abimes.pop();
        }
        let donnees = self.donnees();
        let ecrits = self.a_ecrire(donnees.clone());
        for (i, p) in self.chemins().iter().enumerate() {
            if i != FIXES || !self.sautes.is_empty() || p.exists() {
                ecrire_json(p, &ecrits[i])?;
            }
        }
        (self.vus, self.base) = (self.signatures(), donnees);
        Ok(())
    }

    // ---------------------------------------------------------------- opérations et virements

    pub fn compte(&self, id: &str) -> Option<&Compte> {
        self.comptes.iter().find(|c| c.id == id)
    }
    pub fn operation(&self, id: &str) -> Option<&Operation> {
        self.operations.iter().find(|o| o.id == id)
    }
    pub fn virement(&self, id: &str) -> Option<&Virement> {
        self.virements.iter().find(|t| t.id == id)
    }
    pub fn objectif(&self, id: &str) -> Option<&Objectif> {
        self.objectifs.iter().find(|g| g.id == id)
    }
    pub fn nom_compte(&self, id: &str) -> &str {
        self.compte(id).map_or(PRINCIPAL_NOM, |c| &c.nom)
    }

    pub fn ajouter(&mut self, genre: &str, montant: i64, categorie: &str, libelle: &str, jour: &str, compte: &str) -> Result<String, Refus> {
        if ![DEPENSE, REVENU].contains(&genre) || montant <= 0 || self.compte(compte).is_none() || Jour::lire(jour).is_none() {
            return Err(Refus::Invalide);
        }
        let id = identifiant();
        self.operations.push(Operation {
            id: id.clone(),
            date: jour.into(),
            montant,
            genre: genre.into(),
            categorie: categorie.into(),
            libelle: libelle.trim().into(),
            fixe: String::new(),
            autres: Map::new(),
        });
        if compte != PRINCIPAL {
            self.comptes_operations.insert(id.clone(), json!(compte));
        }
        Ok(id)
    }

    /// Corrige une opération. Celle d'une dépense fixe reste dans son mois, sinon la dépense fixe la recréerait.
    #[allow(clippy::too_many_arguments)]
    pub fn corriger(&mut self, id: &str, genre: &str, montant: i64, categorie: &str, libelle: &str, jour: &str, compte: &str) -> Result<(), Refus> {
        let valide = [DEPENSE, REVENU].contains(&genre) && montant > 0 && !categorie.is_empty();
        if !valide || self.compte(compte).is_none() || Jour::lire(jour).is_none() {
            return Err(Refus::Invalide);
        }
        let o = self.operations.iter_mut().find(|o| o.id == id).ok_or(Refus::Invalide)?;
        if !o.fixe.is_empty() && mois_du_jour(jour) != o.mois() {
            return Err(Refus::Invalide);
        }
        (o.genre, o.montant, o.categorie) = (genre.into(), montant, categorie.into());
        (o.libelle, o.date) = (libelle.trim().into(), jour.into());
        if compte == PRINCIPAL && !self.liens_utiles().contains(id) {
            self.comptes_operations.shift_remove(id);
        } else {
            self.comptes_operations.insert(id.into(), json!(compte));
        }
        Ok(())
    }

    fn virement_valide(&self, de: &str, vers: &str, montant: i64) -> Result<(), Refus> {
        let valide = montant > 0 && de != vers && self.compte(de).is_some() && self.compte(vers).is_some();
        valide.then_some(()).ok_or(Refus::Invalide)
    }

    pub fn virer(&mut self, de: &str, vers: &str, montant: i64, libelle: &str) -> Result<String, Refus> {
        self.virement_valide(de, vers, montant)?;
        let id = identifiant();
        self.virements.push(Virement {
            id: id.clone(),
            date: self.aujourdhui().to_string(),
            montant,
            de: de.into(),
            vers: vers.into(),
            libelle: libelle.trim().into(),
            autres: Map::new(),
        });
        Ok(id)
    }

    pub fn corriger_virement(&mut self, id: &str, de: &str, vers: &str, montant: i64, libelle: &str) -> Result<(), Refus> {
        self.virement_valide(de, vers, montant)?;
        let t = self.virements.iter_mut().find(|t| t.id == id).ok_or(Refus::Invalide)?;
        (t.de, t.vers, t.montant, t.libelle) = (de.into(), vers.into(), montant, libelle.trim().into());
        Ok(())
    }

    /// Opération ou virement. Celle d'une dépense fixe n'est plus recréée pour ce mois-là.
    pub fn supprimer(&mut self, id: &str) -> bool {
        if let Some(o) = self.operation(id).filter(|o| !o.fixe.is_empty()) {
            let saut = format!("{}:{}", o.fixe, o.mois());
            self.sautes.insert(saut);
        }
        self.retirees.insert(id.into());
        let n = self.operations.len() + self.virements.len();
        self.operations.retain(|o| o.id != id);
        self.virements.retain(|t| t.id != id);
        self.operations.len() + self.virements.len() != n
    }

    /// Son lien ; sinon le compte de sa dépense fixe (créée par une ancienne version) ; sinon le principal.
    pub fn compte_de<'a>(&'a self, o: &Operation) -> &'a str {
        let lien = self.comptes_operations.get(&o.id).or_else(|| self.comptes_fixes.get(&o.fixe).filter(|_| !o.fixe.is_empty()));
        lien.and_then(Value::as_str).filter(|c| self.compte(c).is_some()).unwrap_or(PRINCIPAL)
    }

    pub fn compte_de_fixe<'a>(&'a self, f: &Fixe) -> &'a str {
        self.comptes_fixes.get(&f.id).and_then(Value::as_str).filter(|c| self.compte(c).is_some()).unwrap_or(PRINCIPAL)
    }

    /// Les plus récentes d'abord ; celles d'un compte seulement s'il est donné
    pub fn operations_du_mois(&self, mois: &str, compte: Option<&str>) -> Vec<&Operation> {
        let dedans = |o: &&Operation| o.date.starts_with(mois) && compte.is_none_or(|c| self.compte_de(o) == c);
        let mut l: Vec<&Operation> = self.operations.iter().filter(dedans).collect();
        l.sort_by(|a, b| (&b.date, &b.id).cmp(&(&a.date, &a.id)));
        l
    }

    pub fn virements_du_mois(&self, mois: &str, compte: Option<&str>) -> Vec<&Virement> {
        let dedans = |t: &&Virement| t.date.starts_with(mois) && compte.is_none_or(|c| t.de == c || t.vers == c);
        let mut l: Vec<&Virement> = self.virements.iter().filter(dedans).collect();
        l.sort_by(|a, b| (&b.date, &b.id).cmp(&(&a.date, &a.id)));
        l
    }

    // ---------------------------------------------------------------- comptes

    fn nom_libre(&self, nom: &str, sauf: &str) -> Result<String, Refus> {
        let nom = nom.split_whitespace().collect::<Vec<_>>().join(" ");
        let plat = |n: &str| n.to_uppercase().to_lowercase();
        if nom.is_empty() {
            return Err(Refus::NomVide);
        }
        if self.comptes.iter().any(|c| c.id != sauf && plat(&c.nom) == plat(&nom)) {
            return Err(Refus::NomPris);
        }
        Ok(nom)
    }

    pub fn ajouter_compte(&mut self, nom: &str, depart: i64) -> Result<String, Refus> {
        let nom = self.nom_libre(nom, "")?;
        let c = Compte { id: identifiant(), nom, depart, cree: self.aujourdhui().to_string(), autres: Map::new() };
        self.comptes.push(c);
        Ok(self.comptes[self.comptes.len() - 1].id.clone())
    }

    pub fn corriger_compte(&mut self, id: &str, nom: &str, depart: i64) -> Result<(), Refus> {
        let nom = self.nom_libre(nom, id)?;
        let c = self.comptes.iter_mut().find(|c| c.id == id).ok_or(Refus::Invalide)?;
        (c.nom, c.depart) = (nom, depart);
        Ok(())
    }

    /// (opérations et virements, dépenses fixes encore actives) de ce compte
    pub fn usage(&self, id: &str) -> (usize, usize) {
        let ops = self.operations.iter().filter(|o| self.compte_de(o) == id).count();
        let virements = self.virements.iter().filter(|t| t.de == id || t.vers == id).count();
        (ops + virements, self.fixes_actives().iter().filter(|f| self.compte_de_fixe(f) == id).count())
    }

    /// Seulement un compte vide : jamais d'argent qui disparaît en silence.
    pub fn supprimer_compte(&mut self, id: &str) -> Result<(), Refus> {
        if id == PRINCIPAL {
            return Err(Refus::Principal);
        }
        if self.compte(id).is_none() {
            return Err(Refus::Invalide);
        }
        if self.usage(id) != (0, 0) {
            return Err(Refus::Utilise);
        }
        self.comptes.retain(|c| c.id != id);
        self.comptes_operations.retain(|_, v| v != id);
        self.comptes_fixes.retain(|_, v| v != id);
        if self.dernier_compte == id {
            self.dernier_compte = PRINCIPAL.into();
        }
        Ok(())
    }

    /// Solde aujourd'hui : une opération datée de demain n'y est pas encore.
    pub fn solde(&self, id: &str) -> i64 {
        let fin = self.aujourdhui().to_string();
        let depart = self.compte(id).map_or(0, |c| c.depart);
        let ops: i64 = self.operations.iter().filter(|o| o.date <= fin && self.compte_de(o) == id).map(Operation::signe).sum();
        let virements = self.virements.iter().filter(|t| t.date <= fin);
        let vires: i64 = virements.map(|t| (t.vers == id) as i64 * t.montant - (t.de == id) as i64 * t.montant).sum();
        depart + ops + vires
    }

    pub fn solde_total(&self) -> i64 {
        self.comptes.iter().map(|c| self.solde(&c.id)).sum()
    }

    // ---------------------------------------------------------------- dépenses fixes

    pub fn ajouter_fixe(&mut self, libelle: &str, montant: i64, genre: &str, categorie: &str, jour: i64, compte: &str) -> Result<String, Refus> {
        if self.compte(compte).is_none() || ![DEPENSE, REVENU].contains(&genre) || montant <= 0 {
            return Err(Refus::Invalide);
        }
        let id = identifiant();
        self.fixes.push(Fixe {
            id: id.clone(),
            libelle: plein(libelle.trim().into()).unwrap_or_else(|| categorie.into()),
            montant,
            genre: genre.into(),
            categorie: categorie.into(),
            jour: jour.clamp(1, 28),
            debut: self.ce_mois(),
            fin: String::new(),
            autres: Map::new(),
        });
        if compte != PRINCIPAL {
            self.comptes_fixes.insert(id.clone(), json!(compte));
        }
        Ok(id)
    }

    /// À partir du mois prochain ; les opérations passées restent.
    pub fn arreter_fixe(&mut self, id: &str) -> bool {
        let mois = self.ce_mois();
        self.fixes.iter_mut().find(|f| f.id == id).map(|f| f.fin = mois).is_some()
    }

    /// Crée les opérations échues jusqu'à aujourd'hui, une par mois. Rend leur nombre.
    pub fn appliquer_fixes(&mut self) -> usize {
        let jour = self.aujourdhui();
        let ce_mois = mois_de(jour);
        // horloge fausse (« 2099 ») : plus de deux ans d'un coup, on attend une date croyable au lieu de tout remplir
        let connus = self.fixes.iter().map(|f| f.debut.as_str()).chain(self.operations.iter().map(Operation::mois));
        if connus.filter(|m| lire_cle(m).is_some()).max().is_some_and(|m| ce_mois > decaler(m, 24)) {
            return 0;
        }
        let faits: HashSet<(String, String)> =
            self.operations.iter().filter(|o| !o.fixe.is_empty()).map(|o| (o.fixe.clone(), o.mois().to_string())).collect();
        let mut neuves = vec![];
        for f in &self.fixes {
            let mut mois = f.debut.clone();
            while let Some((a, m)) = lire_cle(&mois).filter(|_| mois <= ce_mois && (f.fin.is_empty() || mois <= f.fin)) {
                let d = Jour::nouveau(a, m, (f.jour.max(1) as u32).min(jours_du_mois(a, m)));
                if let Some(d) = d.filter(|d| *d <= jour)
                    && !faits.contains(&(f.id.clone(), mois.clone()))
                    && !self.sautes.contains(&format!("{}:{mois}", f.id))
                {
                    let o = Operation {
                        id: identifiant_fixe(&f.id, &mois),
                        date: d.to_string(),
                        montant: f.montant,
                        genre: f.genre.clone(),
                        categorie: f.categorie.clone(),
                        libelle: f.libelle.trim().into(),
                        fixe: f.id.clone(),
                        autres: Map::new(),
                    };
                    neuves.push((o, self.compte_de_fixe(f).to_string()));
                }
                mois = decaler(&mois, 1);
            }
        }
        let n = neuves.len();
        for (o, compte) in neuves {
            if compte != PRINCIPAL {
                self.comptes_operations.insert(o.id.clone(), json!(compte));
            }
            self.operations.push(o);
        }
        n
    }

    pub fn fixes_actives(&self) -> Vec<&Fixe> {
        let mois = self.ce_mois();
        self.fixes.iter().filter(|f| f.fin.is_empty() || f.fin >= mois).collect()
    }

    // ---------------------------------------------------------------- bilan du mois

    pub fn budget(&self, categorie: &str) -> i64 {
        self.budgets.get(categorie).and_then(Value::as_i64).unwrap_or(0)
    }

    /// Tous comptes confondus, sans les virements.
    pub fn bilan(&self, mois: &str) -> Bilan {
        let ops = self.operations_du_mois(mois, None);
        let revenus = ops.iter().filter(|o| o.revenu()).map(|o| o.montant).sum();
        let depenses: i64 = ops.iter().filter(|o| o.genre == DEPENSE).map(|o| o.montant).sum();
        let jour = self.aujourdhui();
        let ce_mois = mois_de(jour);
        let mut a_venir = 0;
        if mois == ce_mois {
            let faits: HashSet<&str> = ops.iter().map(|o| o.fixe.as_str()).filter(|f| !f.is_empty()).collect();
            let reste = |f: &&&Fixe| {
                f.genre == DEPENSE
                    && !faits.contains(f.id.as_str())
                    && f.debut.as_str() <= mois
                    && !self.sautes.contains(&format!("{}:{mois}", f.id))
            };
            a_venir = self.fixes_actives().iter().filter(reste).map(|f| f.montant).sum();
        }
        let budget: i64 = self.budgets.values().filter_map(Value::as_i64).sum();
        let duree = lire_cle(mois).map_or(30, |(a, m)| jours_du_mois(a, m)) as i64;
        let jours = match mois.cmp(&ce_mois) {
            std::cmp::Ordering::Equal => duree - jour.jour as i64 + 1,
            std::cmp::Ordering::Greater => duree,
            std::cmp::Ordering::Less => 0,
        };
        // reste à dépenser : selon le budget s'il existe, sinon selon les revenus du mois
        let reste = if budget != 0 { budget } else { revenus } - depenses - a_venir;
        let mut categories: Vec<Categorie> = DEPENSES
            .iter()
            .map(|(nom, couleur)| Categorie {
                nom,
                couleur: *couleur,
                depense: ops.iter().filter(|o| o.genre == DEPENSE && o.categorie == *nom).map(|o| o.montant).sum(),
                budget: self.budget(nom),
            })
            .filter(|c| c.depense != 0 || c.budget != 0)
            .collect();
        categories.sort_by_key(|c| -c.depense);
        let par_jour = if jours > 0 && reste > 0 { reste / jours } else { 0 };
        Bilan { revenus, depenses, a_venir, budget, reste, jours, par_jour, categories }
    }

    // ---------------------------------------------------------------- épargne

    pub fn ajouter_objectif(&mut self, nom: &str, vise: i64, limite: &str, deja: i64) -> Result<String, Refus> {
        if nom.trim().is_empty() || vise <= 0 || deja < 0 {
            return Err(Refus::Invalide);
        }
        let limite = if limite.is_empty() { String::new() } else { lire_mois(limite).ok_or(Refus::Invalide)? };
        let id = identifiant();
        let cree = self.aujourdhui().to_string();
        let o = Objectif { id: id.clone(), nom: nom.trim().into(), vise, limite, cree, versements: vec![], autres: Map::new() };
        self.objectifs.push(o);
        if deja > 0 {
            self.mouvement(&id, deja)?;
        }
        Ok(id)
    }

    fn mouvement(&mut self, id: &str, montant: i64) -> Result<(), Refus> {
        let date = self.aujourdhui().to_string();
        let g = self.objectifs.iter_mut().find(|g| g.id == id).ok_or(Refus::Invalide)?;
        g.versements.push(Versement { id: identifiant(), date, montant, autres: Map::new() });
        Ok(())
    }

    pub fn verser(&mut self, id: &str, montant: i64) -> Result<(), Refus> {
        if montant > 0 { self.mouvement(id, montant) } else { Err(Refus::Invalide) }
    }

    /// Jamais plus que ce qui y est.
    pub fn retirer(&mut self, id: &str, montant: i64) -> Result<(), Refus> {
        let possible = self.objectif(id).is_some_and(|g| (1..=g.cote()).contains(&montant));
        if possible { self.mouvement(id, -montant) } else { Err(Refus::Invalide) }
    }

    pub fn supprimer_objectif(&mut self, id: &str) -> bool {
        let n = self.objectifs.len();
        self.objectifs.retain(|g| g.id != id);
        self.objectifs.len() != n
    }

    pub fn avancement(&self, g: &Objectif) -> Avancement {
        let cote = g.cote();
        let reste = (g.vise - cote).max(0);
        let atteint = reste == 0;
        let ce_mois = self.ce_mois();
        let mois = if g.limite.is_empty() { 0 } else { mois_entre(&ce_mois, &g.limite) };
        Avancement {
            cote,
            reste,
            pourcent: ((cote as i128 * 100 / g.vise.max(1) as i128) as i64).min(100),
            atteint,
            depasse: !g.limite.is_empty() && !atteint && g.limite < ce_mois,
            mois,
            // au centime supérieur
            par_mois: if mois > 0 { (reste + mois - 1) / mois } else { 0 },
        }
    }

    /// En cours d'abord, la date limite la plus proche en tête ; atteints à la fin
    pub fn objectifs_tries(&self) -> Vec<&Objectif> {
        let mut l: Vec<&Objectif> = self.objectifs.iter().collect();
        l.sort_by_cached_key(|g| {
            let limite = if g.limite.is_empty() { "9999-99" } else { &g.limite };
            (g.atteint(), limite.to_string(), g.cree.clone(), g.id.clone())
        });
        l
    }

    // ---------------------------------------------------------------- graphiques

    /// (mois, revenus, dépenses) des `n` mois qui finissent en `fin`, le plus ancien d'abord
    pub fn totaux(&self, fin: &str, n: i32) -> Vec<(String, i64, i64)> {
        let mut l: Vec<(String, i64, i64)> = (0..n).map(|i| (decaler(fin, i - n + 1), 0, 0)).collect();
        let rang: HashMap<String, usize> = l.iter().enumerate().map(|(i, x)| (x.0.clone(), i)).collect();
        for o in &self.operations {
            if let Some(i) = rang.get(o.mois()) {
                *(if o.revenu() { &mut l[*i].1 } else { &mut l[*i].2 }) += o.montant;
            }
        }
        l
    }

    /// Dépenses par catégorie, la plus grosse d'abord. Une catégorie inconnue (fichier d'une autre version) est gardée.
    pub fn repartition(&self, fin: &str, n: i32) -> Vec<Part> {
        let debut = decaler(fin, 1 - n);
        let mut totaux: HashMap<&str, i64> = HashMap::new();
        for o in self.operations.iter().filter(|o| o.genre == DEPENSE && (debut.as_str()..=fin).contains(&o.mois())) {
            *totaux.entry(&o.categorie).or_default() += o.montant;
        }
        let rang = |n: &str| DEPENSES.iter().position(|c| c.0 == n).unwrap_or(DEPENSES.len());
        let mut l: Vec<(&str, i64)> = totaux.into_iter().collect();
        l.sort_by(|a, b| b.1.cmp(&a.1).then(rang(a.0).cmp(&rang(b.0))).then(a.0.cmp(b.0)));
        let p = parts(&l.iter().map(|x| x.1).collect::<Vec<_>>());
        l.into_iter().zip(p).map(|((nom, total), pourcent)| Part { nom: nom.into(), total, pourcent }).collect()
    }

    // ---------------------------------------------------------------- export

    /// Pour un tableur français : « ; », virgule décimale. Un virement, sur demande, tient en deux lignes dont la somme fait 0.
    pub fn csv(&self, mois: Option<&str>, virements: bool) -> String {
        let dedans = |d: &str| mois.is_none_or(|m| d.starts_with(m));
        let mut l = vec![];
        for o in self.operations.iter().filter(|o| dedans(&o.date)) {
            let genre = if o.revenu() { "Revenu" } else { "Dépense" };
            let compte = self.nom_compte(self.compte_de(o));
            l.push((&o.date, &o.id, 0, genre, o.categorie.as_str(), o.libelle.clone(), o.signe(), compte));
        }
        for t in self.virements.iter().filter(|t| virements && dedans(&t.date)) {
            let note = if t.libelle.is_empty() { String::new() } else { format!(" : {}", t.libelle) };
            let (de, vers) = (self.nom_compte(&t.de), self.nom_compte(&t.vers));
            l.push((&t.date, &t.id, 1, "Virement", "", format!("Virement vers {vers}{note}"), -t.montant, de));
            l.push((&t.date, &t.id, 2, "Virement", "", format!("Virement de {de}{note}"), t.montant, vers));
        }
        l.sort_by(|a, b| (a.0, a.1, a.2).cmp(&(b.0, b.1, b.2)));
        let mut s = String::from("Date;Type;Catégorie;Libellé;Montant (€);Compte\r\n");
        for (date, _, _, genre, categorie, libelle, montant, compte) in l {
            let v = format!("{}{},{:02}", if montant < 0 { "-" } else { "" }, montant.unsigned_abs() / 100, montant.unsigned_abs() % 100);
            let c = [guillemets(date), genre.into(), cellule(categorie), cellule(&libelle), v, cellule(compte)];
            s += &(c.join(";") + "\r\n");
        }
        s
    }
}

/// Jamais une formule : une apostrophe devant « =SOMME(…) », « +33… », « @… »
fn cellule(t: &str) -> String {
    if t.starts_with(['=', '+', '-', '@', '\t', '\r']) { guillemets(&format!("'{t}")) } else { guillemets(t) }
}

fn guillemets(t: &str) -> String {
    if t.contains([';', '"', '\r', '\n']) { format!("\"{}\"", t.replace('"', "\"\"")) } else { t.into() }
}
