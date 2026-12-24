//! Données de Planner : séances, devoirs, emplois du temps suivis. Sans interface.
//!
//! Même fichier que `smoky_planner/model.py`, dans les deux sens (preuve : `tests/croise.rs`) : planner.json, sa copie
//! `.json.bak` et le verrou `planner.lock`, que prennent aussi Campus et la sauvegarde. En plus de l'ancienne appli, les clés que
//! cette version ne connaît pas sont gardées. Heures locales, sans fuseau : « 2026-12-07T08:00 ».

use rustix::fs::{FlockOperation, flock};
use serde::Serialize;
use serde_json::ser::{PrettyFormatter, Serializer};
use serde_json::{Map, Value, json};
use smoky_session::emploi;
use smoky_session::temps::{JOUR, MINUTE, Quand, iso_jour, lire_jour};
use smoky_socle::temps::horodatage;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{self, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub const GENRES: [&str; 5] = ["CM", "TD", "TP", "Examen", "Autre"];
/// Délais proposés pour le rappel avant un cours, en minutes ; 0 : aucun
pub const RAPPELS: [i64; 6] = [0, 5, 10, 15, 30, 60];
pub const MANUEL: &str = "manuel";
/// Une séance plus courte s'affiche sur 15 min dans la grille : on la compte de même pour les chevauchements.
const DUREE_MINI: i64 = 15 * MINUTE;
const FORMAT: i64 = 1;

type Autres = Map<String, Value>;

#[derive(Clone, Debug, PartialEq, Default)]
pub struct Seance {
    pub id: String,
    pub titre: String,
    pub genre: String,
    pub debut: String,
    pub fin: String,
    pub salle: String,
    pub prof: String,
    pub notes: String,
    /// « 2027-01-15 » : se répète chaque semaine jusqu'à cette date ; vide : une seule fois
    pub jusqu_a: String,
    /// Dates où la séance n'a pas lieu
    pub sauf: Vec<String>,
    /// « manuel » ou « ics:<id de la source> »
    pub source: String,
    pub uid: String,
    /// Clés que cette version ne connaît pas
    pub autres: Autres,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct Devoir {
    pub id: String,
    pub titre: String,
    pub cours: String,
    /// « 2026-12-09 », « 2026-12-09T23:59 » ou vide
    pub pour: String,
    pub fait: bool,
    pub autres: Autres,
}

/// Emploi du temps suivi. `url` vaut un mot de passe : jamais affichée, ni dans un journal, ni en argument d'un programme.
#[derive(Clone, PartialEq, Default)]
pub struct Source {
    pub id: String,
    pub nom: String,
    /// Vide : importé depuis un fichier
    pub url: String,
    pub importe: String,
    pub autres: Autres,
}

impl std::fmt::Debug for Source {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        write!(f, "Source({}, {}, {})", self.id, self.nom, self.importe)
    }
}

// ==================================================================== lecture et écriture des éléments

fn texte(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(s)) => s.clone(),
        None | Some(Value::Null) => String::new(),
        Some(v) => v.to_string(),
    }
}

/// « Vrai » au sens de Python
fn plein(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(l)) => !l.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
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
    /// `None` : une clé indispensable manque, le fichier entier est alors refusé
    fn lire(v: &Value) -> Option<Self>;
    fn ecrire(&self) -> Value;
}

impl Element for Seance {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        let t = |c| texte(d.get(c));
        let oblige = |c| Some(texte(Some(d.get(c)?)));
        Some(Seance {
            id: oblige("id")?,
            titre: oblige("title")?,
            genre: oblige("kind")?,
            debut: oblige("start")?,
            fin: oblige("end")?,
            salle: t("room"),
            prof: t("teacher"),
            notes: t("notes"),
            jusqu_a: t("weekly_until"),
            sauf: d.get("exdates").and_then(Value::as_array).into_iter().flatten().map(|x| texte(Some(x))).collect(),
            source: d.get("source").map_or(MANUEL.into(), |s| texte(Some(s))),
            uid: t("uid"),
            autres: autres(
                d,
                &["id", "title", "kind", "start", "end", "room", "teacher", "notes", "weekly_until", "exdates", "source", "uid"],
            ),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("title", json!(self.titre)),
                ("kind", json!(self.genre)),
                ("start", json!(self.debut)),
                ("end", json!(self.fin)),
                ("room", json!(self.salle)),
                ("teacher", json!(self.prof)),
                ("notes", json!(self.notes)),
                ("weekly_until", json!(self.jusqu_a)),
                ("exdates", json!(self.sauf)),
                ("source", json!(self.source)),
                ("uid", json!(self.uid)),
            ],
            &self.autres,
        )
    }
}

impl Element for Devoir {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Devoir {
            id: texte(Some(d.get("id")?)),
            titre: texte(Some(d.get("title")?)),
            cours: texte(d.get("course")),
            pour: texte(d.get("due")),
            fait: plein(d.get("done")),
            autres: autres(d, &["id", "title", "course", "due", "done"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [
                ("id", json!(self.id)),
                ("title", json!(self.titre)),
                ("course", json!(self.cours)),
                ("due", json!(self.pour)),
                ("done", json!(self.fait)),
            ],
            &self.autres,
        )
    }
}

impl Element for Source {
    fn lire(v: &Value) -> Option<Self> {
        let d = v.as_object()?;
        Some(Source {
            id: texte(Some(d.get("id")?)),
            nom: texte(Some(d.get("name")?)),
            url: texte(d.get("url")),
            importe: texte(d.get("last_import")),
            autres: autres(d, &["id", "name", "url", "last_import"]),
        })
    }
    fn ecrire(&self) -> Value {
        objet(
            [("id", json!(self.id)), ("name", json!(self.nom)), ("url", json!(self.url)), ("last_import", json!(self.importe))],
            &self.autres,
        )
    }
}

impl Seance {
    pub fn debut_q(&self) -> Option<Quand> {
        Quand::locale(&self.debut)
    }
    pub fn fin_q(&self) -> Option<Quand> {
        Quand::locale(&self.fin)
    }
    pub fn repetee(&self) -> bool {
        !self.jusqu_a.is_empty()
    }
    /// (début, fin) entre deux jours compris ; rien si une date est illisible
    pub fn occurrences(&self, du: i64, au: i64) -> Vec<(Quand, Quand)> {
        let sautee = |j: &str| self.sauf.iter().any(|x| x == j);
        emploi::occurrences(&self.debut, &self.fin, &self.jusqu_a, sautee, du, au).unwrap_or_default()
    }
}

impl Devoir {
    /// Échéance ; sans heure, la fin du jour
    pub fn pour_q(&self) -> Option<Quand> {
        if self.pour.contains('T') { Quand::locale(&self.pour) } else { lire_jour(&self.pour).map(|j| Quand(j * JOUR + 1439 * MINUTE)) }
    }
}

// ==================================================================== identifiants

/// Tests : identifiants à la suite (« 0000000001 »…) au lieu du hasard, pour comparer deux programmes.
pub static A_LA_SUITE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// `n` chiffres hexadécimaux au hasard
pub fn identifiant(n: usize) -> String {
    use std::sync::atomic::Ordering::Relaxed;
    if A_LA_SUITE.load(Relaxed) > 0 {
        return format!("{:0n$}", A_LA_SUITE.fetch_add(1, Relaxed));
    }
    let mut b = [0u8; 8];
    if rustix::rand::getrandom(&mut b, rustix::rand::GetRandomFlags::empty()) != Ok(8) {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
        b.copy_from_slice(&t.to_le_bytes()[..8]);
    }
    let h: String = b.iter().map(|x| format!("{x:02x}")).collect();
    h[..n.min(16)].to_string()
}

// ==================================================================== fusion

/// Deux écritures croisées (fenêtre, widget, actualisation, Campus) : ce que j'ai changé depuis `avant`, reporté sur ce que
/// l'autre a enregistré. Les listes d'éléments à « id » se fusionnent un par un. Changé des deux côtés : le mien ; supprimé d'un
/// côté, changé de l'autre : gardé.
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
        // un élément est pris entier (début et fin vont ensemble), sauf ses listes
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

// ==================================================================== le fichier

/// (numéro du fichier, taille, date) : dit si quelqu'un d'autre l'a réécrit
type Signature = Option<(u64, u64, i64, i64)>;

fn signature(p: &Path) -> Signature {
    fs::metadata(p).ok().map(|m| (m.ino(), m.size(), m.mtime(), m.mtime_nsec()))
}

#[derive(Default, Clone)]
struct Contenu {
    seances: Vec<Seance>,
    devoirs: Vec<Devoir>,
    sources: Vec<Source>,
    rappel: i64,
    autres: Autres,
}

fn liste<T: Element>(d: &Autres, cle: &str) -> Option<Vec<T>> {
    match d.get(cle) {
        None => Some(vec![]),
        Some(Value::Array(l)) => l.iter().map(T::lire).collect(),
        // vide, comme une liste vide pour l'ancienne appli
        v if !plein(v) && v.is_some_and(|v| v.is_string() || v.is_object()) => Some(vec![]),
        Some(_) => None,
    }
}

/// Entier, comme int() de Python
fn entier(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(i64::from(*b)),
        Value::Number(n) => n.as_i64().or_else(|| n.as_f64().filter(|f| f.abs() < 9e15).map(|f| f as i64)),
        Value::String(s) => s.trim().parse().ok(),
        _ => None,
    }
}

impl Contenu {
    /// Au moindre élément illisible, c'est le fichier entier qui est abîmé (sa copie de secours prend le relais).
    fn comprendre(d: &Autres) -> Option<Contenu> {
        let mut autres = autres(d, &["reminder_minutes", "sessions", "homework", "sources"]);
        // « format » : le nôtre est 1, celui d'une version plus récente est gardé
        if d.get("format").and_then(Value::as_i64).is_none_or(|f| f <= FORMAT) {
            autres.shift_remove("format");
        }
        Some(Contenu {
            seances: liste(d, "sessions")?,
            devoirs: liste(d, "homework")?,
            sources: liste(d, "sources")?,
            rappel: d.get("reminder_minutes").map_or(Some(15), entier)?,
            autres,
        })
    }

    fn lire(p: &Path) -> io::Result<Option<Contenu>> {
        let t = fs::read(p)?;
        Ok(serde_json::from_slice(&t).ok().and_then(|v: Value| Contenu::comprendre(v.as_object()?)))
    }

    fn donnees(&self) -> Value {
        fn l<T: Element>(l: &[T]) -> Value {
            Value::Array(l.iter().map(T::ecrire).collect())
        }
        let mut m = Map::from_iter([("format".to_string(), json!(FORMAT))]);
        m.insert("reminder_minutes".into(), json!(self.rappel));
        m.insert("sessions".into(), l(&self.seances));
        m.insert("homework".into(), l(&self.devoirs));
        m.insert("sources".into(), l(&self.sources));
        m.extend(self.autres.iter().map(|(k, v)| (k.clone(), v.clone())));
        Value::Object(m)
    }
}

fn a_cote(p: &Path, suffixe: &str) -> PathBuf {
    let mut n = p.file_name().unwrap_or_default().to_os_string();
    n.push(suffixe);
    p.with_file_name(n)
}

/// Sur le disque avant de prendre le nom, ancien gardé en `.bak` ; lisible par soi seul (l'adresse d'un agenda privé vaut un mot
/// de passe).
pub fn remplacer(p: &Path, contenu: &[u8]) -> io::Result<()> {
    let tmp = a_cote(p, ".tmp");
    let mut f = fs::File::options().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
    f.write_all(contenu)?;
    f.sync_all()?;
    if p.exists() {
        fs::rename(p, a_cote(p, ".bak"))?;
    }
    fs::rename(tmp, p)
}

/// Le verrou, tenu tant qu'il vit : la fenêtre, le widget, l'actualisation et Campus n'écrivent jamais en même temps.
pub struct Verrou(#[allow(dead_code)] fs::File);

pub struct Planner {
    pub seances: Vec<Seance>,
    pub devoirs: Vec<Devoir>,
    pub sources: Vec<Source>,
    /// Minutes avant un cours où il est rappelé ; 0 : jamais
    pub rappel: i64,
    /// Rien de lisible alors qu'il y avait un fichier : à dire à l'ouverture
    pub perdu: bool,
    chemin: PathBuf,
    autres: Autres,
    abimes: Vec<PathBuf>,
    vu: Signature,
    base: Contenu,
}

impl Planner {
    pub fn ouvrir(chemin: PathBuf) -> Self {
        let mut p = Planner {
            chemin,
            seances: vec![],
            devoirs: vec![],
            sources: vec![],
            rappel: 15,
            perdu: false,
            autres: Map::new(),
            abimes: vec![],
            vu: None,
            base: Contenu { rappel: 15, ..Default::default() },
        };
        p.charger();
        p
    }

    pub fn chemin(&self) -> &Path {
        &self.chemin
    }

    /// Le fichier, ou sa copie s'il est absent ou abîmé. Abîmé : noté, `enregistrer` le met de côté.
    pub fn charger(&mut self) {
        (self.abimes, self.perdu, self.vu) = (vec![], false, signature(&self.chemin));
        for candidat in [self.chemin.clone(), a_cote(&self.chemin, ".bak")] {
            match Contenu::lire(&candidat) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Ok(Some(c)) => {
                    self.base = c.clone();
                    self.prendre(c);
                    return;
                }
                _ => self.abimes.push(candidat),
            }
        }
        self.perdu = !self.abimes.is_empty();
    }

    fn prendre(&mut self, c: Contenu) {
        (self.seances, self.devoirs, self.sources, self.rappel, self.autres) = (c.seances, c.devoirs, c.sources, c.rappel, c.autres);
    }

    fn contenu(&self) -> Contenu {
        Contenu {
            seances: self.seances.clone(),
            devoirs: self.devoirs.clone(),
            sources: self.sources.clone(),
            rappel: self.rappel,
            autres: self.autres.clone(),
        }
    }

    pub fn verrouiller(&self) -> io::Result<Verrou> {
        if let Some(d) = self.chemin.parent() {
            fs::create_dir_all(d)?;
        }
        let f = fs::File::options().write(true).create(true).truncate(true).open(self.chemin.with_extension("lock"))?;
        flock(&f, FlockOperation::LockExclusive)?;
        Ok(Verrou(f))
    }

    /// Quelqu'un d'autre a-t-il écrit depuis notre dernière lecture ? Un fichier absent (remplacement en cours) ne compte pas.
    pub fn change_ailleurs(&self) -> bool {
        let s = signature(&self.chemin);
        s.is_some() && s != self.vu
    }

    /// Reporte nos changements non enregistrés sur ce que l'autre a écrit. Illisible : mis de côté par `enregistrer`, notre
    /// version reste.
    pub fn reprendre(&mut self) {
        let s = signature(&self.chemin);
        let Ok(Some(autre)) = Contenu::lire(&self.chemin) else {
            if !self.abimes.contains(&self.chemin) {
                self.abimes.push(self.chemin.clone());
            }
            self.vu = s;
            return;
        };
        self.abimes.retain(|f| *f != self.chemin); // réparé entre-temps par l'autre
        let mut moi = self.contenu();
        // le même cours importé des deux côtés a reçu deux identifiants : un seul reste
        let cle = |s: &Seance| (s.source.clone(), if s.uid.is_empty() { s.titre.clone() } else { s.uid.clone() }, s.debut.clone());
        let connus: HashSet<&str> = self.base.seances.iter().map(|s| s.id.as_str()).collect();
        let mut ids: HashMap<_, std::collections::VecDeque<String>> = HashMap::new();
        for s in autre.seances.iter().filter(|s| s.source != MANUEL && !connus.contains(s.id.as_str())) {
            ids.entry(cle(s)).or_default().push_back(s.id.clone());
        }
        for s in moi.seances.iter_mut().filter(|s| !connus.contains(s.id.as_str())) {
            if let Some(id) = ids.get_mut(&cle(s)).and_then(|l| l.pop_front()) {
                s.id = id;
            }
        }
        let tout = fusionner(&self.base.donnees(), &moi.donnees(), &autre.donnees());
        if let Some(c) = tout.as_object().and_then(Contenu::comprendre) {
            self.prendre(c);
        }
        (self.vu, self.base) = (s, autre);
    }

    /// À appeler sous le verrou.
    pub fn enregistrer(&mut self) -> io::Result<()> {
        if self.change_ailleurs() {
            self.reprendre();
        }
        let contenu = self.contenu();
        let mut t = vec![];
        contenu.donnees().serialize(&mut Serializer::with_formatter(&mut t, PrettyFormatter::with_indent(b" ")))?;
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
        remplacer(&self.chemin, &t)?;
        (self.vu, self.base, self.perdu) = (signature(&self.chemin), contenu, false);
        Ok(())
    }

    /// Sous le verrou, et seulement si `f` a changé quelque chose.
    pub fn modifier<T>(&mut self, f: impl FnOnce(&mut Self) -> Option<T>) -> io::Result<Option<T>> {
        let _verrou = self.verrouiller()?;
        self.charger(); // la version la plus récente
        let r = f(self);
        if r.is_some() {
            self.enregistrer()?;
        }
        Ok(r)
    }

    // ---------------------------------------------------------------- séances

    pub fn seance(&self, id: &str) -> Option<&Seance> {
        self.seances.iter().find(|s| s.id == id)
    }
    pub fn seance_mut(&mut self, id: &str) -> Option<&mut Seance> {
        self.seances.iter_mut().find(|s| s.id == id)
    }

    /// Rend l'identifiant donné.
    pub fn ajouter_seance(&mut self, s: Seance) -> String {
        let id = identifiant(10);
        self.seances.push(Seance { id: id.clone(), ..s });
        id
    }

    /// Supprime la séance, ou seulement une date d'une séance qui se répète.
    pub fn supprimer_seance(&mut self, id: &str, jour: Option<&str>) {
        let Some(i) = self.seances.iter().position(|s| s.id == id) else { return };
        match jour.filter(|_| self.seances[i].repetee()) {
            Some(j) => self.seances[i].sauf.push(j.into()),
            None => drop(self.seances.remove(i)),
        }
    }

    /// Toutes les séances entre deux jours, triées.
    pub fn occurrences(&self, du: i64, au: i64) -> Vec<(Quand, Quand, &Seance)> {
        let (d, f) = (iso_jour(du), iso_jour(au));
        // un an d'emploi du temps importé : presque tout est hors de la période, inutile de lire ses dates une à une
        let dehors = |s: &Seance| !s.repetee() && s.debut.as_bytes().get(4) == Some(&b'-') && s.debut.get(..10).is_some_and(|j| j < &*d || j > &*f);
        let vues = self.seances.iter().filter(|s| !dehors(s));
        let mut out: Vec<_> = vues.flat_map(|s| s.occurrences(du, au).into_iter().map(move |(b, e)| (b, e, s))).collect();
        out.sort_by(|a, b| (a.0, &a.2.titre).cmp(&(b.0, &b.2.titre)));
        out
    }

    /// Groupes de séances qui se chevauchent le même jour (au moins deux), dans l'ordre du temps.
    pub fn conflits(&self, du: i64, au: i64) -> Vec<Vec<Place<'_>>> {
        let mut groupes: Vec<Vec<Place>> = vec![];
        for p in disposer(&self.occurrences(du, au)) {
            if groupes.len() <= p.groupe {
                groupes.resize_with(p.groupe + 1, Vec::new);
            }
            groupes[p.groupe].push(p);
        }
        groupes.retain(|g| g.len() > 1);
        groupes
    }

    /// Les autres séances qui tombent en même temps qu'une occurrence de celle-ci : (premier jour, séance).
    pub fn chevauchements(&self, s: &Seance) -> Vec<(i64, &Seance)> {
        let Some(premier) = s.debut_q().map(Quand::jour) else { return vec![] };
        let dernier = if s.repetee() { lire_jour(&s.jusqu_a) } else { Some(premier) };
        let occ = s.occurrences(premier, dernier.unwrap_or(premier));
        let (Some(a), Some(b)) = (occ.first(), occ.last()) else { return vec![] };
        let mut vus = HashSet::new();
        let mut autres: Vec<(i64, &Seance)> = vec![];
        for (d, f, x) in self.occurrences(a.0.jour(), b.0.jour()) {
            if x.id == s.id || vus.contains(x.id.as_str()) {
                continue;
            }
            // toutes de même durée : seule la dernière commencée avant la fin de l'autre peut la toucher
            let i = occ.partition_point(|o| o.0.0 < f.0.max(d.0 + DUREE_MINI));
            if i > 0 && d.0 < occ[i - 1].1.0.max(occ[i - 1].0.0 + DUREE_MINI) {
                vus.insert(x.id.as_str());
                autres.push((d.jour(), x));
            }
        }
        autres.sort_by(|a, b| (a.0, &a.1.titre).cmp(&(b.0, &b.1.titre)));
        autres
    }

    // ---------------------------------------------------------------- devoirs

    pub fn devoir(&self, id: &str) -> Option<&Devoir> {
        self.devoirs.iter().find(|d| d.id == id)
    }

    pub fn ajouter_devoir(&mut self, titre: &str, cours: &str, pour: &str) {
        let id = identifiant(10);
        self.devoirs.push(Devoir { id, titre: titre.into(), cours: cours.into(), pour: pour.into(), ..Default::default() });
    }

    /// `pour` : jour, ou vide ; une heure limite déjà enregistrée (« T23:59 ») suit le nouveau jour.
    pub fn corriger_devoir(&mut self, id: &str, titre: &str, cours: &str, pour: &str) -> bool {
        let Some(d) = self.devoirs.iter_mut().find(|d| d.id == id) else { return false };
        let heure = d.pour.get(10..).unwrap_or_default();
        d.pour = if pour.is_empty() { String::new() } else { format!("{pour}{heure}") };
        (d.titre, d.cours) = (titre.into(), cours.into());
        true
    }

    /// Faux : ce devoir n'existe pas.
    pub fn cocher(&mut self, id: &str, fait: bool) -> bool {
        self.devoirs.iter_mut().find(|d| d.id == id).map(|d| d.fait = fait).is_some()
    }

    /// Pas encore faits, le plus urgent d'abord ; sans date, à la fin.
    pub fn a_faire(&self) -> Vec<&Devoir> {
        let mut l: Vec<_> = self.devoirs.iter().filter(|d| !d.fait).collect();
        l.sort_by_key(|d| d.pour_q().map_or(i64::MAX, |q| q.0));
        l
    }

    // ---------------------------------------------------------------- import

    /// Remplace les séances d'une source par celles d'un import (les séances ajoutées à la main restent). Une séance déjà là
    /// (même UID, même heure) garde son identifiant : sa fiche, ouverte pendant l'actualisation, la désigne encore. Déplacée
    /// (même UID, autre heure), elle le garde aussi : ses rappels d'examen déjà envoyés ne sont pas répétés.
    pub fn importer(&mut self, source: &str, neuves: Vec<Seance>) -> usize {
        let tag = format!("ics:{source}");
        let cle = |s: &Seance| (if s.uid.is_empty() { s.titre.clone() } else { s.uid.clone() }, s.debut.clone());
        // identifiants par (UID, heure), dans l'ordre du fichier
        let mut ordre: Vec<(String, String)> = vec![];
        let mut ids: HashMap<(String, String), std::collections::VecDeque<String>> = HashMap::new();
        self.seances.retain(|s| {
            if s.source != tag {
                return true;
            }
            let c = cle(s);
            ids.entry(c.clone()).or_insert_with(|| {
                ordre.push(c);
                Default::default()
            })
            .push_back(s.id.clone());
            false
        });
        let gardes: Vec<Option<String>> = neuves.iter().map(|n| ids.get_mut(&cle(n))?.pop_front()).collect();
        let mut libres: HashMap<String, std::collections::VecDeque<String>> = HashMap::new();
        for c in ordre {
            let restants = ids.remove(&c).unwrap_or_default();
            libres.entry(c.0).or_default().extend(restants);
        }
        let n = neuves.len();
        for (mut s, id) in neuves.into_iter().zip(gardes) {
            let deplacee = |libres: &mut HashMap<String, std::collections::VecDeque<String>>| {
                (!s.uid.is_empty()).then(|| libres.get_mut(&s.uid)?.pop_front()).flatten()
            };
            s.id = id.or_else(|| deplacee(&mut libres)).unwrap_or_else(|| identifiant(10));
            s.source = tag.clone();
            self.seances.push(s);
        }
        if let Some(s) = self.sources.iter_mut().find(|s| s.id == source) {
            s.importe = iso_minute(emploi::heure());
        }
        n
    }

    pub fn nouvelle_source(&mut self, nom: &str, url: &str) -> String {
        let id = identifiant(8);
        self.sources.push(Source { id: id.clone(), nom: nom.into(), url: url.into(), ..Default::default() });
        id
    }

    /// Un fichier .ics ne montre souvent qu'une période : les cours déjà là en dehors sont gardés. Le même calendrier téléchargé
    /// deux fois (« ADECal (1).ics ») ne met pas chaque cours en double. Renvoie le nom de la source.
    pub fn importer_fichier(&mut self, nom: &str, neuves: Vec<Seance>) -> usize {
        let id = self.sources.iter().find(|s| s.nom == nom && s.url.is_empty()).map(|s| s.id.clone());
        let id = id.unwrap_or_else(|| self.nouvelle_source(nom, ""));
        let tag = format!("ics:{id}");
        let uids: HashSet<String> = neuves.iter().filter(|s| !s.uid.is_empty()).map(|s| s.uid.clone()).collect();
        let jour = |t: &str| t.chars().take(10).collect::<String>();
        let bout = |s: &Seance| if s.repetee() { s.jusqu_a.clone() } else { s.debut.clone() };
        let debut = jour(neuves.iter().map(|s| s.debut.as_str()).min().unwrap_or_default());
        let fin = jour(&neuves.iter().map(bout).max().unwrap_or_default());
        let hors: Vec<Seance> = self
            .seances
            .iter()
            .filter(|s| s.source == tag && !uids.contains(&s.uid) && (jour(&bout(s)) < debut || jour(&s.debut) > fin))
            .cloned()
            .collect();
        let n = self.importer(&id, neuves);
        let autres: HashSet<String> = self.sources.iter().filter(|s| s.url.is_empty() && s.id != id).map(|s| format!("ics:{}", s.id)).collect();
        let doubles: HashSet<String> =
            self.seances.iter().filter(|s| autres.contains(&s.source) && uids.contains(&s.uid)).map(|s| s.source.clone()).collect();
        self.seances.retain(|s| !(doubles.contains(&s.source) && uids.contains(&s.uid)));
        self.seances.extend(hors);
        let reste: HashSet<&str> = self.seances.iter().map(|s| s.source.as_str()).collect();
        self.sources.retain(|s| {
            let t = format!("ics:{}", s.id);
            !doubles.contains(&t) || reste.contains(t.as_str())
        });
        n
    }

    /// L'emploi du temps déjà là, sans adresse, auquel elle est maintenant donnée : retirée d'une sauvegarde restaurée, ou venu
    /// d'un fichier. Reconnu à ses cours (même UID), jamais au nom seul. Traité comme nouveau, chaque cours serait en double. Ses
    /// cours passés, que l'adresse ne montre souvent plus, restent dans la semaine.
    pub fn sans_adresse(&mut self, neuves: &[Seance]) -> Option<String> {
        let uids: HashSet<&str> = neuves.iter().map(|s| s.uid.as_str()).filter(|u| !u.is_empty()).collect();
        let connus: HashSet<&str> = self.seances.iter().filter(|s| uids.contains(s.uid.as_str())).map(|s| s.source.as_str()).collect();
        let id = self.sources.iter().find(|s| s.url.is_empty() && connus.contains(format!("ics:{}", s.id).as_str()))?.id.clone();
        let tag = format!("ics:{id}");
        let jour = |t: &str| t.chars().take(10).collect::<String>();
        let debut = jour(neuves.iter().map(|s| s.debut.as_str()).min().unwrap_or_default());
        for s in self.seances.iter_mut().filter(|s| s.source == tag && !uids.contains(s.uid.as_str())) {
            if jour(if s.jusqu_a.is_empty() { &s.debut } else { &s.jusqu_a }) < debut {
                s.source = MANUEL.into();
            }
        }
        Some(id)
    }
}

/// « 2026-12-07T08:00 »
pub fn iso_minute(q: Quand) -> String {
    q.iso().chars().take(16).collect()
}

// ==================================================================== cours en même temps

/// Place d'une séance dans la grille : couloir (colonne) parmi `couloirs`, partagés par son groupe de chevauchement.
#[derive(Clone, Debug)]
pub struct Place<'a> {
    pub debut: Quand,
    pub fin: Quand,
    pub seance: &'a Seance,
    pub couloir: usize,
    pub couloirs: usize,
    pub groupe: usize,
    /// Rangs, dans la liste rendue, des séances qui la chevauchent
    pub voisins: Vec<usize>,
}

/// Range côte à côte les séances qui se chevauchent. Dans un groupe, chaque séance prend le premier couloir libre à son début, et
/// toutes ont la même largeur. Une séance qui finit quand l'autre commence ne la chevauche pas.
pub fn disposer<'a>(occ: &[(Quand, Quand, &'a Seance)]) -> Vec<Place<'a>> {
    let mut places: Vec<Place> = occ
        .iter()
        .map(|(b, e, s)| Place { debut: *b, fin: Quand(e.0.max(b.0 + DUREE_MINI)), seance: s, couloir: 0, couloirs: 1, groupe: 0, voisins: vec![] })
        .collect();
    let mut ordre: Vec<usize> = (0..places.len()).collect();
    ordre.sort_by(|a, b| {
        let cle = |i: usize| (places[i].debut, std::cmp::Reverse(places[i].fin), &places[i].seance.titre);
        cle(*a).cmp(&cle(*b))
    });
    let mut groupes: Vec<Vec<usize>> = vec![];
    let mut fins: Vec<Quand> = vec![];
    let mut fin_groupe = None;
    let clore = |places: &mut Vec<Place>, membres: &[usize], fins: &[Quand]| membres.iter().for_each(|i| places[*i].couloirs = fins.len());
    for i in ordre {
        let (debut, fin) = (places[i].debut, places[i].fin);
        if fin_groupe.is_none_or(|(f, jour): (Quand, i64)| debut.jour() != jour || debut >= f) {
            clore(&mut places, groupes.last().map_or(&[], |g| g), &fins);
            groupes.push(vec![]);
            fins.clear();
            fin_groupe = Some((fin, debut.jour()));
        }
        let couloir = fins.iter().position(|f| *f <= debut).unwrap_or(fins.len());
        if couloir == fins.len() { fins.push(fin) } else { fins[couloir] = fin }
        (places[i].couloir, places[i].groupe) = (couloir, groupes.len() - 1);
        fin_groupe = fin_groupe.map(|(f, j)| (f.max(fin), j));
        groupes.last_mut().expect("un groupe est ouvert").push(i);
    }
    clore(&mut places, groupes.last().map_or(&[], |g| g), &fins);
    for g in &mut groupes {
        g.sort_unstable();
        for (n, &a) in g.iter().enumerate() {
            for &b in &g[n + 1..] {
                if places[a].debut < places[b].fin && places[b].debut < places[a].fin {
                    places[a].voisins.push(b);
                    places[b].voisins.push(a);
                }
            }
        }
    }
    places
}

/// Lundi de cette semaine
pub fn lundi(jour: i64) -> i64 {
    jour - Quand(jour * JOUR).jour_semaine() as i64
}
