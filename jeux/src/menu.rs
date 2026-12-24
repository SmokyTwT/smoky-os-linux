//! Applis de jeu du menu (.desktop) : Horizon, Ounce2NX, jeux installés autrement. La commande est découpée comme le veut la
//! spécification et lancée telle quelle, jamais par un shell.

use crate::modele::{Affiches, Genre, Jeu, propre};
use crate::{Lieux, lire_texte};
use std::collections::HashSet;
use std::path::PathBuf;

/// Lanceurs qui ont déjà leur place dans l'appli, et outils qui se rangent dans « Jeux ».
const PAS_DES_JEUX: [&str; 11] = [
    "smoky-jeux", "smoky-epic", "steam", "com.valvesoftware.Steam", "com.epicgames.launcher", "com.epicgames.eglv2", "smoky-omnircm",
    "EpicGamesLauncher", "steamtinkerlaunch", "protontricks", "com.github.Matoking.protontricks",
];

pub struct Appli {
    pub jeu: Jeu,
    /// Rangée dans « Jeux » par son auteur
    pub de_jeu: bool,
}

fn dossiers(l: &Lieux) -> Vec<PathBuf> {
    let mut v = vec![l.donnees.join("applications"), l.donnees.join("flatpak/exports/share/applications")];
    v.extend(l.applications.iter().cloned());
    v.push("/var/lib/flatpak/exports/share/applications".into());
    v
}

/// `Exec=` découpé ; les codes `%f %U…` retirés. `None` : forme invalide.
pub fn commande(exec: &str) -> Option<Vec<String>> {
    let mut v = Vec::new();
    let mut c = exec.chars().peekable();
    loop {
        while c.next_if(|c| *c == ' ' || *c == '\t').is_some() {}
        let Some(premier) = c.peek().copied() else { break };
        let mut m = String::new();
        let mut code = false;
        if premier == '"' {
            c.next();
            loop {
                match c.next()? {
                    '"' => break,
                    '\\' => m.push(c.next()?),
                    x => m.push(x),
                }
            }
        } else {
            while let Some(x) = c.next_if(|c| *c != ' ' && *c != '\t') {
                match x {
                    '%' => match c.next() {
                        Some('%') => m.push('%'),
                        _ => code = true,
                    },
                    x => m.push(x),
                }
            }
        }
        if !(code && m.is_empty()) {
            v.push(m);
        }
    }
    (v.first().is_some_and(|p| !p.is_empty()) && v.len() <= 64).then_some(v)
}

/// Retraits de la spécification dans une valeur : `\s`, `\\`…
fn valeur(s: &str) -> String {
    let mut r = String::new();
    let mut c = s.chars();
    while let Some(x) = c.next() {
        if x != '\\' {
            r.push(x);
            continue;
        }
        match c.next() {
            Some('s') => r.push(' '),
            Some('n') => r.push('\n'),
            Some('t') => r.push('\t'),
            Some('r') | None => {}
            Some(x) => r.push(x),
        }
    }
    r
}

/// `Err(true)` : cette entrée en cache une autre du même nom (`Hidden`, `NoDisplay`).
fn lire_bureau(id: &str, texte: &str) -> Result<Appli, bool> {
    let mut section = false;
    let (mut nom, mut nom_fr, mut exec, mut icone, mut genre) = (None, None, None, String::new(), String::new());
    let (mut appli, mut cache, mut terminal) = (false, false, false);
    for l in texte.lines() {
        if l.starts_with('[') {
            section = l.trim() == "[Desktop Entry]";
            continue;
        }
        let Some((k, v)) = l.split_once('=').filter(|_| section) else { continue };
        let v = valeur(v.trim());
        match k.trim() {
            "Name" => nom = Some(v),
            "Name[fr]" | "Name[fr_FR]" => nom_fr = Some(v),
            "Exec" => exec = Some(v),
            "Icon" => icone = v,
            "Categories" => genre = v,
            "Type" => appli = v == "Application",
            "NoDisplay" | "Hidden" => cache |= v == "true",
            "Terminal" => terminal = v == "true",
            _ => {}
        }
    }
    if cache {
        return Err(true);
    }
    let nom = propre(&nom_fr.or(nom).unwrap_or_default());
    let commande = exec.as_deref().and_then(commande).filter(|_| appli && !terminal && !nom.is_empty()).ok_or(false)?;
    // raccourci créé par Steam ou Epic pour un de leurs jeux : déjà dans la bibliothèque
    if commande.iter().any(|a| a.starts_with("steam://") || a.starts_with("com.epicgames.launcher://")) {
        return Err(false);
    }
    let de_jeu = genre.split(';').any(|g| g == "Game") && !genre.split(';').any(|g| g == "PackageManager") && !PAS_DES_JEUX.contains(&id);
    let genre = Genre::Menu { bureau: id.into(), commande, icone };
    let affiches = Affiches::default();
    Ok(Appli { jeu: Jeu { cle: format!("menu:{id}"), nom, genre, taille: 0, temps: None, joue: 0, maj: false, incomplet: false, affiches }, de_jeu })
}

/// Toutes les applis du menu ; la première place où un nom est trouvé l'emporte.
pub fn applis(l: &Lieux) -> Vec<Appli> {
    let mut vus = HashSet::new();
    let mut v = Vec::new();
    for d in dossiers(l) {
        for e in std::fs::read_dir(d).into_iter().flatten().flatten().take(3000) {
            let nom = e.file_name().to_string_lossy().into_owned();
            let Some(id) = nom.strip_suffix(".desktop").filter(|n| !n.is_empty() && !vus.contains(*n)) else { continue };
            let Some(t) = lire_texte(&e.path(), 256 * 1024) else { continue };
            match lire_bureau(id, &t) {
                Ok(a) => v.push(a),
                Err(false) => continue,
                Err(true) => {}
            }
            vus.insert(id.to_string());
        }
    }
    v
}

/// Icône d'une appli : chemin donné, ou thème SMOKY puis icônes communes.
pub fn icone(l: &Lieux, nom: &str) -> Option<PathBuf> {
    let p = PathBuf::from(nom);
    if p.is_absolute() {
        return p.is_file().then_some(p);
    }
    if nom.is_empty() || nom.contains('/') {
        return None;
    }
    let mut bases: Vec<PathBuf> = vec![l.donnees.join("icons"), l.donnees.join("flatpak/exports/share/icons")];
    bases.extend(l.applications.iter().filter_map(|a| Some(a.parent()?.join("icons"))));
    bases.push("/var/lib/flatpak/exports/share/icons".into());
    let formes = ["Smoky/apps/scalable", "hicolor/scalable/apps", "hicolor/512x512/apps", "hicolor/256x256/apps", "hicolor/128x128/apps"];
    formes.iter().find_map(|f| {
        bases.iter().find_map(|b| ["svg", "png"].iter().map(|x| b.join(f).join(format!("{nom}.{x}"))).find(|p| p.is_file()))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn commandes() {
        let c = |s: &str| commande(s).map(|v| v.join("|"));
        assert_eq!(c("smoky-epic %U").as_deref(), Some("smoky-epic"));
        assert_eq!(c("\"/opt/mon jeu/x\" --a=\"b\" %f 100%%").as_deref(), Some("/opt/mon jeu/x|--a=\"b\"|100%"));
        assert_eq!(c("jeu ; rm -rf ~ $(x)").as_deref(), Some("jeu|;|rm|-rf|~|$(x)"), "des arguments, jamais un shell");
        for s in ["", "  ", "%U", "\"\"", "\"abc"] {
            assert_eq!(c(s), None, "{s:?}");
        }
    }

    #[test]
    fn entrees() {
        let e = |id: &str, t: &str| lire_bureau(id, &format!("[Desktop Entry]\nType=Application\n{t}\n[Desktop Action x]\nExec=non\n"));
        let a = e("horizon-launcher", "Name=Horizon\nExec=smoky-horizon\nCategories=Game;").ok().unwrap();
        assert!(a.de_jeu && a.jeu.nom == "Horizon");
        assert!(!e("steam", "Name=Steam\nExec=steam\nCategories=Game;").ok().unwrap().de_jeu);
        assert!(!e("okular", "Name=Okular\nExec=okular\nCategories=Office;").ok().unwrap().de_jeu);
        assert!(e("Hades", "Name=Hades\nExec=steam steam://rungameid/1\nCategories=Game;").is_err());
        assert!(e("x", "Name=X\nExec=x\nNoDisplay=true").is_err_and(|c| c));
        assert!(e("x", "Name=X\nExec=x\nTerminal=true").is_err());
        assert!(e("x", "Exec=x").is_err());
    }
}
