//! Fichiers d'état et de réglage : emplacements, lecture prudente, écriture atomique. Les formats sont ceux des versions
//! d'avant (Python) : après un retour arrière, elles les relisent tels quels.

use smokyd::json::{self, Val};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::{env, fs, io};

pub type Objet = BTreeMap<String, Val>;

/// Variable d'environnement, si elle est là et pas vide.
pub fn var(nom: &str) -> Option<String> {
    env::var(nom).ok().filter(|v| !v.is_empty())
}

/// Variable numérique (délais raccourcis par les tests).
pub fn nombre(nom: &str, defaut: f64) -> f64 {
    var(nom).and_then(|v| v.parse().ok()).unwrap_or(defaut)
}

fn maison(variable: &str, defaut: &str) -> PathBuf {
    var(variable).map_or_else(|| PathBuf::from(var("HOME").unwrap_or_else(|| "/".into())).join(defaut), PathBuf::from)
}

/// ~/.config
pub fn config() -> PathBuf {
    maison("XDG_CONFIG_HOME", ".config")
}
/// ~/.local/state/smoky
pub fn etat() -> PathBuf {
    maison("XDG_STATE_HOME", ".local/state").join("smoky")
}
/// ~/.local/share
pub fn donnees() -> PathBuf {
    maison("XDG_DATA_HOME", ".local/share")
}
/// /run/user/<compte> : effacé à la fin de la session
pub fn session() -> PathBuf {
    // SAFETY : getuid ne peut pas échouer.
    var("XDG_RUNTIME_DIR").map_or_else(|| format!("/run/user/{}", unsafe { libc::getuid() }).into(), PathBuf::from)
}
/// /run/smoky : fichiers publiés par smokyd et les mises à jour
pub fn run() -> PathBuf {
    var("SMOKY_RUN_DIR").unwrap_or_else(|| "/run/smoky".into()).into()
}
/// Racine de /sys (dossier d'essai dans les tests)
pub fn sys(chemin: &str) -> PathBuf {
    PathBuf::from(var("SMOKY_SYSFS_ROOT").unwrap_or_default() + "/sys").join(chemin)
}

/// Fichier JSON qui contient un objet ; vide s'il est absent, illisible, ou autre chose.
pub fn objet(f: &Path) -> Objet {
    match fs::read_to_string(f).ok().and_then(|t| json::lire(&t)) {
        Some(Val::Objet(o)) => o,
        _ => Objet::new(),
    }
}

pub fn date(f: &Path) -> Option<i128> {
    use std::os::unix::fs::MetadataExt;
    fs::metadata(f).ok().map(|m| i128::from(m.mtime()) * 1_000_000_000 + i128::from(m.mtime_nsec()))
}

/// « Vrai » au sens de Python : ni absent, ni null, ni faux, ni zéro, ni vide.
pub fn plein(v: Option<&Val>) -> bool {
    match v {
        None | Some(Val::Nul) => false,
        Some(Val::Bool(b)) => *b,
        Some(Val::Nombre(_)) => v.and_then(Val::nombre) != Some(0.0),
        Some(Val::Texte(t)) => !t.is_empty(),
        Some(Val::Liste(l)) => !l.is_empty(),
        Some(Val::Objet(o)) => !o.is_empty(),
    }
}

/// Un texte ou un nombre, en texte ; vide pour le reste.
pub fn texte(v: Option<&Val>) -> String {
    match v {
        Some(Val::Texte(t)) | Some(Val::Nombre(t)) => t.clone(),
        _ => String::new(),
    }
}

/// Une valeur en JSON.
pub fn json(v: &Val) -> String {
    let mut s = String::new();
    ecrire_val(v, &mut s);
    s
}

/// Comme `json.dumps(…, ensure_ascii=False, indent=1)` : la forme des fichiers de réglage écrits par les versions en Python.
pub fn json_indente(v: &Val) -> String {
    fn poser(v: &Val, marge: usize, s: &mut String) {
        let ligne = |s: &mut String, i: usize| {
            s.push_str(if i > 0 { ",\n" } else { "\n" });
            s.push_str(&" ".repeat(marge + 1));
        };
        let fin = |s: &mut String, c: char| {
            s.push('\n');
            s.push_str(&" ".repeat(marge));
            s.push(c);
        };
        match v {
            Val::Liste(l) if !l.is_empty() => {
                s.push('[');
                for (i, v) in l.iter().enumerate() {
                    ligne(s, i);
                    poser(v, marge + 1, s);
                }
                fin(s, ']');
            }
            Val::Objet(o) if !o.is_empty() => {
                s.push('{');
                for (i, (c, v)) in o.iter().enumerate() {
                    ligne(s, i);
                    ecrire_chaine(c, s);
                    s.push_str(": ");
                    poser(v, marge + 1, s);
                }
                fin(s, '}');
            }
            _ => ecrire_val(v, s),
        }
    }
    let mut s = String::new();
    poser(v, 0, &mut s);
    s
}

fn ecrire_chaine(t: &str, s: &mut String) {
    s.push('"');
    for c in t.chars() {
        match c {
            '"' | '\\' => {
                s.push('\\');
                s.push(c);
            }
            '\n' => s.push_str("\\n"),
            c if (c as u32) < 0x20 => s.push_str(&format!("\\u{:04x}", c as u32)),
            c => s.push(c),
        }
    }
    s.push('"');
}

fn ecrire_val(v: &Val, s: &mut String) {
    match v {
        Val::Nul => s.push_str("null"),
        Val::Bool(b) => s.push_str(if *b { "true" } else { "false" }),
        Val::Nombre(n) => s.push_str(n),
        Val::Texte(t) => ecrire_chaine(t, s),
        Val::Liste(l) => {
            s.push('[');
            for (i, v) in l.iter().enumerate() {
                s.push_str(if i > 0 { ", " } else { "" });
                ecrire_val(v, s);
            }
            s.push(']');
        }
        Val::Objet(o) => {
            s.push('{');
            for (i, (c, v)) in o.iter().enumerate() {
                s.push_str(if i > 0 { ", " } else { "" });
                ecrire_chaine(c, s);
                s.push_str(": ");
                ecrire_val(v, s);
            }
            s.push('}');
        }
    }
}

/// Écrit à côté puis remplace : jamais de fichier à moitié écrit. Crée le dossier (0700) s'il manque.
pub fn remplacer(f: &Path, contenu: &str) -> io::Result<()> {
    use std::os::unix::fs::DirBuilderExt;
    if let Some(d) = f.parent().filter(|d| !d.is_dir()) {
        fs::DirBuilder::new().recursive(true).mode(0o700).create(d)?;
    }
    let nom = f.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let t = f.with_file_name(format!(".{nom}.{}.tmp", std::process::id()));
    // sur le disque avant de prendre le nom : une coupure laisse l'ancien ou le nouveau, jamais un fichier vide (btrfs)
    let ecrire = || {
        let mut x = fs::File::create(&t)?;
        io::Write::write_all(&mut x, contenu.as_bytes())?;
        x.sync_all()?;
        fs::rename(&t, f)
    };
    ecrire().inspect_err(|_| {
        let _ = fs::remove_file(&t);
    })
}

pub fn t(x: impl Into<String>) -> Val {
    Val::Texte(x.into())
}

/// objet([("cle", valeur)…])
pub fn faire<const N: usize>(paires: [(&str, Val); N]) -> Val {
    Val::Objet(paires.into_iter().map(|(c, v)| (c.to_string(), v)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ecrit_puis_relu() {
        let brut = "{\"a\": [1, -2.5, true, null, \"é\\\"\\\\\\n\\u0001\"], \"b\": {}}";
        let v = json::lire(brut).unwrap();
        assert_eq!(json(&v), brut);
        assert_eq!(json_indente(&v), "{\n \"a\": [\n  1,\n  -2.5,\n  true,\n  null,\n  \"é\\\"\\\\\\n\\u0001\"\n ],\n \"b\": {}\n}");
        assert_eq!(json::lire(&json(&v)), Some(v));
    }

    #[test]
    fn plein_comme_python() {
        for (t, attendu) in [("0", false), ("0.0", false), ("\"\"", false), ("[]", false), ("{}", false), ("null", false), ("2", true), ("\"0\"", true)] {
            assert_eq!(plein(json::lire(t).as_ref()), attendu, "{t}");
        }
    }
}
