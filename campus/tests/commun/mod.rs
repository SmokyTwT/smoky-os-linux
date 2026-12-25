//! Commun aux tests : le faux serveur Moodle et l'ancien Campus (`croise.py`), un dossier provisoire, un faux trousseau.
#![allow(dead_code)]

use serde_json::{Value, json};
use smoky_campus::depot::Lieux;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};

/// Le jeton que donne le faux serveur
pub const JETON: &str = "tok123";

pub struct Python {
    enfant: Child,
    entree: ChildStdin,
    sortie: BufReader<ChildStdout>,
    pub url: String,
}

impl Python {
    pub fn nouveau() -> Self {
        let ici = Path::new(env!("CARGO_MANIFEST_DIR"));
        let mut c = Command::new("python3");
        c.args(["-P", "-B"]).arg(ici.join("tests/croise.py")).arg(ici.join(".."));
        // un serveur local : jamais par le relais de la machine
        c.env("no_proxy", "*").stdin(Stdio::piped()).stdout(Stdio::piped());
        let mut enfant = c.spawn().expect("python3");
        let (entree, sortie) = (enfant.stdin.take().unwrap(), BufReader::new(enfant.stdout.take().unwrap()));
        let mut p = Python { enfant, entree, sortie, url: String::new() };
        p.url = p.demander(json!({"quoi": "url"})).as_str().unwrap().into();
        p
    }

    pub fn demander(&mut self, d: Value) -> Value {
        writeln!(self.entree, "{d}").unwrap();
        let mut l = String::new();
        self.sortie.read_line(&mut l).unwrap();
        serde_json::from_str(&l).unwrap_or_else(|_| panic!("l'ancien Campus s'est arrêté sur {d}"))
    }

    /// Règle le faux serveur : pannes, refus, coupes, lenteur, corps, reprise, etag, `etat` (réponses changées)…
    pub fn poser(&mut self, valeurs: Value) {
        self.demander(json!({"quoi": "poser", "valeurs": valeurs}));
    }

    pub fn lire(&mut self, nom: &str) -> Value {
        self.demander(json!({"quoi": "lire", "nom": nom}))
    }

    pub fn dans(&mut self, quoi: &str, b: &Banc, suite: Value) -> Value {
        let l = &b.lieux;
        let mut d = json!({"quoi": quoi, "donnees": l.donnees, "fichiers": l.fichiers, "planner": l.planner.parent()});
        for (k, v) in suite.as_object().into_iter().flatten() {
            d[k] = v.clone();
        }
        self.demander(d)
    }
}

impl Drop for Python {
    fn drop(&mut self) {
        let _ = self.enfant.kill();
        let _ = self.enfant.wait();
    }
}

/// Dossier provisoire, effacé avec lui
pub struct Banc {
    pub d: PathBuf,
    pub lieux: Lieux,
}

impl Banc {
    pub fn nouveau() -> Self {
        static N: AtomicU32 = AtomicU32::new(0);
        let d = std::env::temp_dir().join(format!("smoky-campus-essai-{}-{}", std::process::id(), N.fetch_add(1, Ordering::Relaxed)));
        let _ = fs::remove_dir_all(&d);
        let lieux = Lieux { donnees: d.join("campus"), fichiers: d.join("docs"), planner: d.join("planner/planner.json") };
        [&lieux.donnees, &lieux.fichiers, &d.join("planner")].iter().for_each(|d| fs::create_dir_all(d).unwrap());
        Banc { d, lieux }
    }

    /// Un programme d'une ligne de shell ; chaque appel (arguments) est noté dans « <nom>.appels ».
    pub fn outil(&self, nom: &str, corps: &str) -> PathBuf {
        let p = self.d.join(nom);
        // écrit à côté puis renommé : un autre fil qui lance un programme ne garde pas ce fichier ouvert en écriture
        let tmp = self.d.join(format!("{nom}.neuf"));
        fs::write(&tmp, format!("#!/bin/sh\necho \"$*\" >> '{}.appels'\n{corps}\n", p.display())).unwrap();
        fs::set_permissions(&tmp, fs::Permissions::from_mode(0o755)).unwrap();
        fs::rename(&tmp, &p).unwrap();
        p
    }

    pub fn appels(&self, nom: &str) -> Vec<String> {
        fs::read_to_string(self.d.join(format!("{nom}.appels"))).unwrap_or_default().lines().map(Into::into).collect()
    }

    /// Un faux `secret-tool` : le jeton est dans « coffre »
    pub fn trousseau(&self) -> PathBuf {
        let c = self.d.join("coffre");
        let c = c.display();
        self.outil("secret-tool", &format!("case \"$1\" in store) cat > '{c}';; lookup) [ -f '{c}' ] && cat '{c}';; clear) rm -f '{c}';; esac"))
    }

    pub fn coffre(&self) -> Option<String> {
        fs::read_to_string(self.d.join("coffre")).ok()
    }

    pub fn json(&self, nom: &str) -> Value {
        serde_json::from_slice(&fs::read(self.lieux.donnees.join(nom)).unwrap()).unwrap()
    }

    /// Tout ce qui est écrit sous le dossier provisoire : (chemin, contenu)
    pub fn tout(&self) -> Vec<(PathBuf, Vec<u8>)> {
        fn voir(d: &Path, l: &mut Vec<(PathBuf, Vec<u8>)>) {
            for e in fs::read_dir(d).unwrap().map(|e| e.unwrap().path()) {
                if e.is_dir() { voir(&e, l) } else { l.push((e.clone(), fs::read(&e).unwrap())) }
            }
        }
        let mut l = vec![];
        voir(&self.d, &mut l);
        l.sort();
        l
    }
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.d);
    }
}

/// Le faux serveur est sur cette machine : curl ne passe pas par le relais
pub fn sans_relais() {
    static UNE_FOIS: std::sync::Once = std::sync::Once::new();
    // SAFETY : premier geste de chaque essai
    UNE_FOIS.call_once(|| unsafe { std::env::set_var("no_proxy", "*") });
}
