//! Les applis du menu (.desktop) : lues à l'ouverture du lanceur, jamais surveillées. La commande est découpée selon la spécification et
//! lancée telle quelle, jamais par un shell.

use crate::avis::propre;
use std::collections::HashSet;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq)]
pub struct Appli {
    pub id: String,
    pub nom: String,
    pub commande: Vec<String>,
    pub icone: String,
    /// `StartupWMClass` : nom que ses fenêtres se donnent quand ce n'est pas celui du fichier
    classe: String,
    /// nom, autres mots-clés : sans accents ni majuscules
    mots: String,
}

/// En tête du lanceur : le dock de la session Plasma.
const EPINGLEES: [&str; 8] = ["smoky-notes", "smoky-planner", "smoky-budget", "smoky-campus", "smoky-fichiers", "org.mozilla.firefox", "org.kde.konsole", "systemsettings"];

/// ~/.local/share d'abord, puis Flatpak et le système.
pub fn donnees() -> Vec<PathBuf> {
    let maison = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
    let perso = std::env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|p| p.is_absolute()).unwrap_or_else(|| maison.join(".local/share"));
    let mut v = vec![perso.clone(), perso.join("flatpak/exports/share")];
    let systeme = std::env::var("XDG_DATA_DIRS").ok().filter(|s| !s.is_empty()).unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    v.extend(systeme.split(':').map(PathBuf::from).filter(|p| p.is_absolute()));
    v.push("/var/lib/flatpak/exports/share".into());
    let mut vus = HashSet::new();
    v.retain(|p| vus.insert(p.clone()));
    v
}

pub fn simple(t: &str) -> String {
    t.chars().flat_map(char::to_lowercase).map(|c| match c {
        'à' | 'â' | 'ä' => 'a',
        'é' | 'è' | 'ê' | 'ë' => 'e',
        'î' | 'ï' => 'i',
        'ô' | 'ö' => 'o',
        'ù' | 'û' | 'ü' => 'u',
        'ç' => 'c',
        c => c,
    }).collect()
}

/// `Exec=` découpé ; les codes `%f %U…` retirés. `None` : forme invalide.
fn commande(exec: &str) -> Option<Vec<String>> {
    let mut v = Vec::new();
    let mut c = exec.chars().peekable();
    loop {
        while c.next_if(|c| *c == ' ' || *c == '\t').is_some() {}
        let Some(premier) = c.peek().copied() else { break };
        let (mut m, mut code) = (String::new(), false);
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
                    '%' if c.next() != Some('%') => code = true,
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

fn lire(id: &str, texte: &str) -> Option<Appli> {
    let mut section = false;
    let (mut nom, mut nom_fr, mut exec, mut icone, mut mots) = (String::new(), String::new(), None, String::new(), String::new());
    let mut classe = String::new();
    let (mut appli, mut montree) = (false, true);
    for l in texte.lines() {
        if l.starts_with('[') {
            section = l.trim() == "[Desktop Entry]";
            continue;
        }
        let Some((k, v)) = l.split_once('=').filter(|_| section) else { continue };
        let v = v.trim();
        let kde = || v.split(';').any(|x| x == "KDE");
        match k.trim() {
            "Name" => nom = v.into(),
            "Name[fr]" => nom_fr = v.into(),
            "Exec" => exec = commande(&v.replace("\\\\", "\\")),
            "Icon" => icone = v.into(),
            "StartupWMClass" => classe = v.to_lowercase(),
            "Type" => appli = v == "Application",
            "NoDisplay" | "Hidden" | "Terminal" => montree &= v != "true",
            "OnlyShowIn" => montree &= kde(),
            "NotShowIn" => montree &= !kde(),
            "GenericName" | "GenericName[fr]" | "Keywords" | "Keywords[fr]" => mots.extend([" ", v]),
            _ => {}
        }
    }
    let nom = propre(if nom_fr.is_empty() { &nom } else { &nom_fr }, 60);
    let mots = simple(&format!("{nom} {}", propre(&mots, 400)));
    Some(Appli { id: id.into(), commande: exec.filter(|_| appli && montree && !nom.is_empty())?, nom, icone, classe, mots })
}

pub fn toutes(donnees: &[PathBuf]) -> Vec<Appli> {
    let mut vus = HashSet::new();
    let mut v: Vec<Appli> = Vec::new();
    for d in donnees {
        for e in std::fs::read_dir(d.join("applications")).into_iter().flatten().flatten().take(3000) {
            let nom = e.file_name().to_string_lossy().into_owned();
            // le premier dossier l'emporte, même pour cacher
            let Some(id) = nom.strip_suffix(".desktop").filter(|n| !n.is_empty() && vus.insert(n.to_string())) else { continue };
            if e.metadata().is_ok_and(|m| m.len() > 256 << 10) {
                continue;
            }
            v.extend(std::fs::read_to_string(e.path()).ok().and_then(|t| lire(id, &t)));
        }
    }
    let rang = |a: &Appli| EPINGLEES.iter().position(|e| *e == a.id).unwrap_or(EPINGLEES.len());
    v.sort_by_cached_key(|a| (rang(a), simple(&a.nom)));
    v
}

pub fn epinglees(v: &[Appli]) -> impl Iterator<Item = usize> {
    v.iter().enumerate().filter(|(_, a)| EPINGLEES.contains(&a.id.as_str())).map(|(i, _)| i)
}

/// L'appli à qui appartient une fenêtre.
pub fn de_fenetre(v: &[Appli], id: &str) -> Option<usize> {
    let id = id.to_lowercase();
    v.iter().position(|a| a.id.to_lowercase() == id).or_else(|| v.iter().position(|a| !id.is_empty() && a.classe == id))
}

/// Indices des applis qui contiennent tous les mots ; celles dont le nom commence ainsi d'abord.
pub fn chercher(v: &[Appli], demande: &str) -> Vec<usize> {
    let d = simple(demande.trim());
    let mut r: Vec<usize> = (0..v.len()).filter(|i| d.split_whitespace().all(|m| v[*i].mots.contains(m))).collect();
    if !d.is_empty() {
        r.sort_by_key(|i| {
            let n = simple(&v[*i].nom);
            if n.starts_with(&d) { 0 } else if n.split(' ').any(|m| m.starts_with(&d)) { 1 } else if n.contains(&d) { 2 } else { 3 }
        });
    }
    r
}

pub fn icone(donnees: &[PathBuf], nom: &str) -> Option<PathBuf> {
    if Path::new(nom).is_absolute() {
        return Some(PathBuf::from(nom)).filter(|p| p.is_file());
    }
    if nom.is_empty() || nom.contains('/') {
        return None;
    }
    ["Smoky/apps/scalable", "hicolor/scalable/apps", "hicolor/128x128/apps", "hicolor/64x64/apps", "hicolor/48x48/apps", "breeze-dark/apps/48", "breeze/apps/48"].iter()
        .find_map(|f| donnees.iter().find_map(|b| ["svg", "png"].iter().map(|x| b.join("icons").join(f).join(format!("{nom}.{x}"))).find(|p| p.is_file())))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn menu_et_recherche() {
        let e = |id: &str, t: &str| lire(id, &format!("[Desktop Entry]\nType=Application\n{t}\n[Desktop Action x]\nExec=non\n"));
        assert_eq!(e("a", "Name=A\nExec=\"/opt/mon jeu/x\" --a %U 100%% ; $(x)").unwrap().commande, ["/opt/mon jeu/x", "--a", "100%", ";", "$(x)"]);
        for t in ["Exec=x", "Name=X", "Name=X\nExec=%U", "Name=X\nExec=x\nNoDisplay=true", "Name=X\nExec=x\nOnlyShowIn=GNOME;"] {
            assert_eq!(e("x", t), None, "{t}");
        }
        let v = [e("k", "Name=Kate\nName[fr]=Éditeur de texte\nExec=kate").unwrap(), e("t", "Name=Texte\nExec=t").unwrap(),
                 e("f", "Name=Firefox\nKeywords=web;texte;\nExec=f").unwrap()];
        assert_eq!(chercher(&v, "texte"), [1, 0, 2]);
        assert_eq!(chercher(&v, "EDITEUR tex"), [0]);
        assert_eq!(chercher(&v, " ").len(), 3);
    }
}
