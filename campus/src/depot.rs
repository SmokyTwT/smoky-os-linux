//! Ce qui est gardé sur le PC :
//! - la copie hors ligne des cours, devoirs et notes : ~/.local/share/smoky-campus/cache.json ;
//! - l'état des devoirs et les autres échéances : echeances.json, à part (`echeances.rs`) ;
//! - la place et la version de chaque fichier téléchargé : telechargements.json, à part aussi (`horsligne.rs`) ;
//! - les fichiers : ~/Documents/SMOKY Campus/<cours>/.
//!
//! Mêmes fichiers que l'ancienne appli en Python, dans les deux sens (preuve : `tests/croise.rs`). Jamais le jeton : `trousseau.rs`.

use crate::moodle::{Erreur, Fait, Moodle, numero};
use crate::valeurs::{Objet, date_sure, entier, json, liste, nom, texte};
use serde_json::{Value, json as j};
use smoky_session::ecrit::{donnees, var};
use smoky_socle::temps::maintenant;
use std::fs::{self, File};
use std::io::{self, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

/// Où Campus lit et écrit
#[derive(Clone, Debug)]
pub struct Lieux {
    /// cache.json, echeances.json, telechargements.json, liens-planner.json, sso.json
    pub donnees: PathBuf,
    /// Un dossier par cours
    pub fichiers: PathBuf,
    /// planner.json de SMOKY Planner
    pub planner: PathBuf,
}

impl Lieux {
    pub fn habituels() -> Self {
        let maison = || PathBuf::from(var("HOME").unwrap_or("/".into())).join("Documents/SMOKY Campus");
        Lieux {
            donnees: var("SMOKY_CAMPUS_DIR").map_or_else(|| donnees().join("smoky-campus"), PathBuf::from),
            fichiers: var("SMOKY_CAMPUS_FILES").map_or_else(maison, PathBuf::from),
            planner: smoky_session::emploi::fichier(),
        }
    }
}

/// Sans les caractères invisibles qui retournent le sens de lecture : « cours[U+202E]fdp.desktop » s'afficherait
/// « courspotksed.pdf ».
pub fn sans_inversion(t: &str) -> String {
    t.replace(|c| matches!(c, '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}'), "")
}

/// Un nom donné par la Moodle, utilisable sur le disque : ni dossier, ni fichier caché, ni caractère de contrôle.
pub fn nom_sur(t: &str) -> String {
    let t = sans_inversion(t).replace(|c: char| "\\/:*?\"<>|".contains(c) || c < ' ', " ");
    let t = t.split_whitespace().collect::<Vec<_>>().join(" ");
    let t: String = t.trim_matches([' ', '.']).chars().take(120).collect();
    if t.is_empty() { "fichier".into() } else { t }
}

// ==================================================================== écriture sûre

fn a_cote(p: &Path, suffixe: &str) -> PathBuf {
    let mut n = p.file_name().unwrap_or_default().to_os_string();
    n.push(suffixe);
    p.with_file_name(n)
}

/// En entier ou pas du tout : à côté (0600 dès la création), sur le disque, puis renommé.
pub fn ecrire(p: &Path, v: &impl serde::Serialize) -> io::Result<()> {
    let tmp = a_cote(p, ".tmp");
    let essai = || {
        let mut f = File::options().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
        f.write_all(&json(v))?;
        f.sync_all()?;
        fs::rename(&tmp, p)
    };
    essai().inspect_err(|_| {
        let _ = fs::remove_file(&tmp);
    })
}

fn lire(p: &Path, valide: fn(&Objet) -> bool) -> Option<Objet> {
    serde_json::from_slice(&fs::read(p).ok()?).ok().filter(valide)
}

/// Le fichier, ou sa copie `.bak` s'il est absent ou abîmé.
pub fn lire_sur(p: &Path, valide: fn(&Objet) -> bool) -> Option<Objet> {
    lire(p, valide).or_else(|| lire(&a_cote(p, ".bak"), valide))
}

/// La version précédente, si elle est lisible, devient `.bak` : une coupure de courant n'emporte jamais les deux.
pub fn ecrire_sur(p: &Path, v: &Objet, valide: fn(&Objet) -> bool) -> io::Result<()> {
    if let Some(d) = p.parent() {
        fs::create_dir_all(d)?;
    }
    if let Some(ancien) = lire(p, valide) {
        ecrire(&a_cote(p, ".bak"), &ancien)?;
    }
    ecrire(p, v)
}

pub fn effacer_sur(p: &Path) {
    for f in [p.to_path_buf(), a_cote(p, ".bak"), a_cote(p, ".tmp")] {
        let _ = fs::remove_file(f);
    }
}

pub fn quelconque(_: &Objet) -> bool {
    true
}

// ==================================================================== copie hors ligne

/// cache.json
#[derive(Clone, Default)]
pub struct Cache {
    chemin: PathBuf,
    pub d: Objet,
}

impl Cache {
    pub fn ouvrir(l: &Lieux) -> Self {
        let chemin = l.donnees.join("cache.json");
        Cache { d: lire_sur(&chemin, quelconque).unwrap_or_default(), chemin }
    }

    pub fn enregistrer(&self) -> io::Result<()> {
        ecrire_sur(&self.chemin, &self.d, quelconque)
    }

    pub fn effacer(&mut self) {
        self.d.clear();
        effacer_sur(&self.chemin);
        let _ = fs::remove_file(self.chemin.with_extension("tmp")); // fichier temporaire de la v1.11
    }

    pub fn site(&self) -> String {
        self.d.get("site").and_then(Value::as_str).unwrap_or_default().into()
    }

    pub fn cours(&self) -> &[Value] {
        self.liste("courses")
    }

    pub fn devoirs(&self) -> &[Value] {
        self.liste("assignments")
    }

    fn liste(&self, cle: &str) -> &[Value] {
        self.d.get(cle).and_then(Value::as_array).map_or(&[], Vec::as_slice)
    }

    /// Ce qui est rangé par cours (`contents`, `grades`)
    pub fn du_cours(&self, quoi: &str, cours: i64) -> &[Value] {
        self.d.get(quoi).map_or(&[], |v| liste(v, &cours.to_string()))
    }

    pub fn nom_du_cours(&self, cours: i64) -> String {
        self.cours().iter().find(|c| numero(c) == cours).map(|c| texte(c, "fullname")).unwrap_or_default()
    }
}

/// Devoirs de ces cours, au format de cache.json, du plus proche au plus lointain (sans date à la fin).
pub fn devoirs(m: &Moodle, cours: &[Value]) -> Fait<Vec<Value>> {
    let ids: Vec<Value> = cours.iter().filter_map(|c| c.get("id").cloned()).collect();
    let mut l = vec![];
    for c in if ids.is_empty() { vec![] } else { m.devoirs(ids)? } {
        for a in liste(&c, "assignments") {
            let Some(id) = a.get("id") else { return Err(Erreur::Moodle("devoir sans numéro".into())) };
            l.push(j!({"id": id, "course": texte(&c, "fullname"), "courseid": c.get("id"), "name": texte(a, "name"),
                "due": date_sure(a.get("duedate")), "cmid": a.get("cmid"), "intro": texte(a, "intro")}));
        }
    }
    l.sort_by_key(|a| Some(entier(a.get("due"))).filter(|d| *d != 0).unwrap_or(1 << 40));
    Ok(l)
}

/// Un cours en échec garde sa copie précédente ; un jeton refusé arrête tout.
fn ou_avant<T>(r: Fait<T>, avant: impl FnOnce() -> T) -> Fait<T> {
    match r {
        Err(Erreur::Moodle(_)) => Ok(avant()),
        r => r,
    }
}

/// Récupère tout ce qu'il faut pour travailler hors ligne, sans l'enregistrer. `Erreur::Jeton` si le jeton est refusé.
pub fn synchroniser(m: &Moodle, avant: &Cache) -> Fait<Cache> {
    let infos = m.infos()?;
    let Some(utilisateur) = infos.get("userid").cloned() else { return Err(Erreur::Moodle("réponse inattendue".into())) };
    let mut cours = m.cours(&utilisateur)?;
    if cours.iter().any(|c| c.get("id").is_none()) {
        return Err(Erreur::Moodle("cours sans numéro".into()));
    }
    cours.sort_by_cached_key(|c| (-entier(c.get("lastaccess")), texte(c, "fullname")));
    let (mut contenus, mut notes) = (Objet::new(), Objet::new());
    for c in &cours {
        let cle = nom(c.get("id"));
        let copie = |quoi: &str| avant.d.get(quoi).map_or(vec![], |v| liste(v, &cle).to_vec());
        contenus.insert(cle.clone(), ou_avant(m.contenus(&c["id"]), || copie("contents"))?.into());
        notes.insert(cle.clone(), ou_avant(m.notes(&c["id"], &utilisateur), || copie("grades"))?.into());
    }
    let devoirs = ou_avant(devoirs(m, &cours), || avant.devoirs().to_vec())?;
    let d = j!({"site": m.site, "fetched": maintenant(), "user": texte(&infos, "fullname"), "userid": utilisateur,
        "sitename": texte(&infos, "sitename"), "courses": cours, "contents": contenus, "grades": notes, "assignments": devoirs});
    let Value::Object(d) = d else { unreachable!("un objet") };
    Ok(Cache { chemin: avant.chemin.clone(), d })
}

/// Octets libres sur le disque qui recevra `p` (premier dossier existant en remontant)
pub fn espace_libre(p: &Path) -> u64 {
    let d = p.ancestors().find(|d| d.exists()).unwrap_or(Path::new("/"));
    rustix::fs::statvfs(d).map_or(0, |s| s.f_bavail * s.f_frsize)
}

#[test]
fn noms() {
    for (t, sur) in [
        ("Cours: \"chap/1\"?.pdf", "Cours chap 1 .pdf"),
        ("../..", "fichier"),
        ("..\\..\\.bashrc", "bashrc"),
        ("cours\u{202e}fdp.desktop", "coursfdp.desktop"),
        ("a\0b\nc", "a b c"),
        ("", "fichier"),
    ] {
        assert_eq!(nom_sur(t), sur, "{t:?}");
    }
    assert_eq!(nom_sur(&"é".repeat(300)).chars().count(), 120);
}
