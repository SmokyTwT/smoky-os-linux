//! « Ouvrir avec », et lancement des programmes.
//!
//! Les applis viennent des fichiers .desktop installés (système, Flatpak, compte), jamais d'un .desktop croisé dans un
//! dossier. Leur ligne Exec est découpée ici et lancée comme une liste d'arguments : aucun shell ne la voit, donc un nom de
//! fichier avec « $(…) », guillemets ou retour à la ligne reste un nom ; et un chemin toujours absolu ne passe jamais pour une
//! option. Un programme n'est jamais lancé sans confirmation : `nature` le reconnaît, l'interface demande.

use crate::corbeille::proteger;
use crate::types;
use std::collections::{BTreeMap, HashSet};
use std::ffi::{OsStr, OsString};
use std::io::{self, Read};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

pub type Groupes = Vec<(String, Vec<(String, String)>)>;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Appli {
    /// « org.kde.kate.desktop »
    pub id: String,
    pub nom: String,
    pub icone: String,
    exec: String,
    terminal: bool,
    pub types: Vec<String>,
    cachee: bool,
    dossier: String,
    fichier: PathBuf,
}

/// Une valeur d'un fichier .desktop : « \s \n \t \r \\ », les autres telles quelles
fn valeur(v: &str) -> String {
    let mut t = String::new();
    let mut c = v.chars();
    while let Some(x) = c.next() {
        match (x == '\\').then(|| c.next()).flatten() {
            None => t.push(x),
            Some('s') => t.push(' '),
            Some('n') => t.push('\n'),
            Some('t') => t.push('\t'),
            Some('r') => t.push('\r'),
            Some('\\') => t.push('\\'),
            Some(autre) => t.extend(['\\', autre]),
        }
    }
    t
}

/// Groupes d'un fichier .desktop ou mimeapps.list. La première valeur d'une clé gagne.
pub fn groupes(p: &Path) -> Groupes {
    let mut v: Groupes = vec![];
    let mut courant = None;
    for l in String::from_utf8_lossy(&std::fs::read(p).unwrap_or_default()).split('\n').map(str::trim) {
        if l.is_empty() || l.starts_with('#') {
        } else if let Some(g) = l.strip_prefix('[').and_then(|l| l.strip_suffix(']')) {
            courant = Some(v.iter().position(|(n, _)| n == g).unwrap_or_else(|| {
                v.push((g.into(), vec![]));
                v.len() - 1
            }));
        } else if let (Some(i), Some((k, x))) = (courant, l.split_once('=')) {
            v[i].1.push((k.trim().into(), x.trim().into()));
        }
    }
    v
}

fn lire<'a>(g: &'a Groupes, groupe: &str, cle: &str) -> &'a str {
    let g = g.iter().find(|(n, _)| n == groupe);
    g.and_then(|(_, v)| v.iter().find(|(k, _)| k == cle)).map_or("", |(_, v)| v)
}

/// Une clé d'un fichier de ce format, vide si elle manque
pub fn lire_cle(p: &Path, groupe: &str, cle: &str) -> String {
    lire(&groupes(p), groupe, cle).into()
}

fn liste(v: &str) -> impl Iterator<Item = &str> {
    v.split(';').map(str::trim).filter(|x| !x.is_empty())
}

fn dossiers(seul: &str, repli: &str, plusieurs: &str, defaut: &str) -> Vec<PathBuf> {
    let var = |n| std::env::var_os(n).filter(|v| !v.is_empty());
    let premier = var(seul).map_or_else(|| PathBuf::from(var("HOME").unwrap_or_default()).join(repli), PathBuf::from);
    let autres = var(plusieurs).unwrap_or_else(|| defaut.into());
    let mut v: Vec<PathBuf> = vec![];
    for d in std::iter::once(premier).chain(std::env::split_paths(&autres)) {
        if d.is_absolute() && !v.contains(&d) {
            v.push(d);
        }
    }
    v
}

pub fn dossiers_donnees() -> Vec<PathBuf> {
    dossiers("XDG_DATA_HOME", ".local/share", "XDG_DATA_DIRS", "/usr/local/share:/usr/share")
}

/// Associations, de la plus forte (choix de Smoky) à la plus faible (système)
fn associations() -> Vec<Groupes> {
    let config = dossiers("XDG_CONFIG_HOME", ".config", "XDG_CONFIG_DIRS", "/etc/xdg");
    let lieux = config.into_iter().chain(dossiers_donnees().into_iter().map(|d| d.join("applications")));
    lieux.flat_map(|d| ["kde-mimeapps.list", "mimeapps.list"].map(|n| groupes(&d.join(n)))).collect()
}

/// Découpe une ligne Exec. Guillemets doubles seulement ; dedans, « \ » protège " ` $ et \ . Rien n'est interprété.
fn decouper(ligne: &str) -> Result<Vec<String>, String> {
    let (mut mots, mut mot, mut dedans, mut commence) = (vec![], String::new(), false, false);
    let mut c = ligne.chars().peekable();
    while let Some(x) = c.next() {
        match x {
            '\\' if dedans && matches!(c.peek(), Some('"' | '`' | '$' | '\\')) => mot.extend(c.next()),
            '"' => {
                dedans = !dedans;
                commence = true;
            }
            ' ' | '\t' | '\n' if !dedans => {
                if std::mem::take(&mut commence) {
                    mots.push(std::mem::take(&mut mot));
                }
            }
            _ => {
                mot.push(x);
                commence = true;
            }
        }
    }
    if dedans {
        return Err("Guillemet non fermé dans la commande de cette appli".into());
    }
    if commence {
        mots.push(mot);
    }
    if mots.is_empty() { Err("Cette appli n'a pas de commande".into()) } else { Ok(mots) }
}

/// `file://…`, octets d'origine même si le nom n'est pas de l'UTF-8
pub fn adresse(p: &Path) -> String {
    format!("file://{}", proteger(p.as_os_str().as_bytes()))
}

/// Le nom du fichier finirait-il dans le code d'un shell ? Où que soit le shell (« nice sh », « --command=sh »), même avec
/// des options regroupées (« bash -lc »). Donné en paramètre à part, après le code, il est sans danger.
fn code_de_shell(mots: &[String]) -> bool {
    let est_shell = |a: &str| {
        let a = a.rsplit('=').next().unwrap_or(a);
        matches!(a.rsplit('/').next(), Some("sh" | "bash" | "dash" | "zsh" | "ksh" | "fish"))
    };
    let est_code = |a: &str| a.strip_prefix('-').is_some_and(|o| o.contains('c') && o.bytes().all(|o| o.is_ascii_alphabetic()));
    (0..mots.len()).filter(|i| est_shell(&mots[*i])).any(|i| {
        let Some(k) = (i + 1..mots.len()).find(|k| est_code(&mots[*k])) else { return false };
        mots.iter().enumerate().any(|(j, x)| (x.chars().count() > 2 || j == k + 1) && ["%f", "%F", "%u", "%U"].iter().any(|c| x.contains(c)))
    })
}

fn codes(mots: &[String]) -> HashSet<char> {
    let mut v = HashSet::new();
    for m in mots {
        let c: Vec<char> = m.chars().collect();
        v.extend((0..c.len().saturating_sub(1)).filter(|i| c[*i] == '%' && (*i == 0 || c[i - 1] != '%')).map(|i| c[i + 1]));
    }
    v
}

/// Commandes pour ouvrir `chemins` : une seule si l'appli en accepte plusieurs (%F, %U), sinon une par fichier. Sans code de
/// fichier, le chemin est ajouté à la fin (comme Plasma).
pub fn commandes(a: &Appli, chemins: &[PathBuf]) -> Result<Vec<Vec<OsString>>, String> {
    let mut mots = decouper(&a.exec)?;
    if code_de_shell(&mots) {
        return Err("Cette appli passe le nom du fichier à un shell : refusé par sécurité".into());
    }
    let mut c = codes(&mots);
    if !chemins.is_empty() && !['f', 'F', 'u', 'U'].iter().any(|x| c.contains(x)) {
        mots.push("%F".into());
        c.insert('F');
    }
    let ensemble = chemins.is_empty() || c.contains(&'F') || c.contains(&'U');
    let lots: Vec<&[PathBuf]> = if ensemble { vec![chemins] } else { chemins.chunks(1).collect() };
    Ok(lots.into_iter().map(|lot| commande(a, &mots, lot)).collect())
}

fn commande(a: &Appli, mots: &[String], lot: &[PathBuf]) -> Vec<OsString> {
    let mut v: Vec<OsString> = vec![];
    for m in mots {
        match m.as_str() {
            "%F" => v.extend(lot.iter().map(|p| p.into())),
            "%U" => v.extend(lot.iter().map(|p| adresse(p).into())),
            "%i" if !a.icone.is_empty() => v.extend(["--icon".into(), a.icone.clone().into()]),
            "%i" => {}
            "%f" | "%u" if lot.is_empty() => {}
            _ => {
                let mut t = OsString::new();
                let mut c = m.chars();
                while let Some(x) = c.next() {
                    match (x == '%').then(|| c.next()).flatten() {
                        None => t.push(x.encode_utf8(&mut [0; 4])),
                        Some('%') => t.push("%"),
                        Some('f' | 'F') => t.push(lot.first().map_or(OsStr::new(""), |p| p.as_os_str())),
                        Some('u' | 'U') => t.push(lot.first().map_or(String::new(), |p| adresse(p))),
                        Some('c') => t.push(&a.nom),
                        Some('k') => t.push(&a.fichier),
                        Some(_) => {} // codes abandonnés par la spécification
                    }
                }
                if !t.is_empty() || m.is_empty() || !m.contains('%') {
                    v.push(t);
                }
            }
        }
    }
    v
}

fn dans_path(nom: &str) -> bool {
    use rustix::fs::{Access, access};
    let bon = |p: PathBuf| p.is_file() && access(&p, Access::EXEC_OK).is_ok();
    if nom.contains('/') {
        return bon(nom.into());
    }
    std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default()).any(|d| bon(d.join(nom)))
}

/// Rien si ce n'est pas une appli, si elle est retirée, d'un autre bureau, ou si son programme est absent.
fn lire_appli(p: &Path, id: &str) -> Option<Appli> {
    let g = groupes(p);
    let v = |c: &str| lire(&g, "Desktop Entry", c);
    let vrai = |c: &str| v(c).eq_ignore_ascii_case("true");
    if v("Type") != "Application" || vrai("Hidden") || v("Exec").is_empty() {
        return None;
    }
    if !v("OnlyShowIn").is_empty() && !liste(v("OnlyShowIn")).any(|b| b == "KDE") || liste(v("NotShowIn")).any(|b| b == "KDE") {
        return None;
    }
    if !v("TryExec").is_empty() && !dans_path(&valeur(v("TryExec"))) {
        return None;
    }
    let nom = ["Name[fr_FR]", "Name[fr]", "Name"].iter().map(|c| v(c)).find(|n| !n.is_empty()).unwrap_or(id);
    Some(Appli {
        id: id.into(),
        nom: valeur(nom),
        icone: valeur(v("Icon")),
        exec: valeur(v("Exec")),
        terminal: vrai("Terminal"),
        types: liste(v("MimeType")).map(Into::into).collect(),
        cachee: vrai("NoDisplay"),
        dossier: valeur(v("Path")),
        fichier: p.into(),
    })
}

/// Applis installées, par identifiant. Le premier dossier qui porte un identifiant gagne : une appli masquée dans le compte
/// (Hidden=true) reste masquée.
fn installees() -> BTreeMap<String, Appli> {
    fn voir(d: &Path, prefixe: &str, vus: &mut HashSet<String>, v: &mut BTreeMap<String, Appli>, profondeur: u32) {
        let mut noms: Vec<_> = std::fs::read_dir(d).into_iter().flatten().flatten().map(|e| e.file_name()).collect();
        noms.sort();
        for n in noms.iter().filter_map(|n| n.to_str()) {
            let (p, id) = (d.join(n), format!("{prefixe}{n}"));
            if n.ends_with(".desktop") {
                if vus.insert(id.clone())
                    && let Some(a) = lire_appli(&p, &id)
                {
                    v.insert(id, a);
                }
            } else if profondeur < 5 && p.symlink_metadata().is_ok_and(|m| m.is_dir()) {
                voir(&p, &format!("{id}-"), vus, v, profondeur + 1);
            }
        }
    }
    let (mut vus, mut v) = (HashSet::new(), BTreeMap::new());
    for d in dossiers_donnees() {
        voir(&d.join("applications"), "", &mut vus, &mut v, 0);
    }
    v
}

pub fn trouver(id: &str) -> Option<Appli> {
    installees().remove(id)
}

pub fn types_de(p: &Path) -> Vec<String> {
    let b = types::base();
    b.famille(&b.de(p))
}

/// Applis qui savent ouvrir ce fichier, celle par défaut d'abord (`true`) ; `toutes` : ensuite les autres, par nom.
pub fn pour(p: &Path, toutes: bool) -> Vec<(Appli, bool)> {
    let mut connues = installees();
    let assoc = associations();
    let mut ordre: Vec<String> = vec![];
    let mut defaut = None;
    for t in types_de(p) {
        let mut retires: HashSet<&str> = HashSet::new();
        for g in &assoc {
            for i in liste(lire(g, "Default Applications", &t)).filter(|i| connues.contains_key(*i) && !retires.contains(i)) {
                defaut.get_or_insert_with(|| i.to_string());
                ordre.push(i.into());
            }
            ordre.extend(liste(lire(g, "Added Associations", &t)).filter(|i| !retires.contains(i)).map(String::from));
            retires.extend(liste(lire(g, "Removed Associations", &t)));
        }
        ordre.extend(connues.values().filter(|a| a.types.contains(&t) && !retires.contains(a.id.as_str())).map(|a| a.id.clone()));
    }
    let mut v = vec![];
    if let Some(a) = defaut.and_then(|d| connues.remove(&d)) {
        v.push((a, true));
    }
    for i in ordre {
        if connues.get(&i).is_some_and(|a| !a.cachee) {
            v.extend(connues.remove(&i).map(|a| (a, false)));
        }
    }
    if toutes {
        let mut reste: Vec<Appli> = connues.into_values().filter(|a| !a.cachee).collect();
        reste.sort_by_cached_key(|a| crate::noms::cle(OsStr::new(&a.nom)));
        v.extend(reste.into_iter().map(|a| (a, false)));
    }
    v
}

// -------------------------------------------------------------------- programmes

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Nature {
    Document,
    Programme,
    /// Un .desktop croisé dans un dossier
    Raccourci,
    Windows,
    Java,
}

/// Ce qu'ouvrir ce fichier lancerait. Sur une clé exFAT ou NTFS tous les fichiers sont « exécutables » : le droit seul ne
/// suffit pas, le début du fichier compte aussi (ELF ou « #! »).
pub fn nature(p: &Path) -> Nature {
    if !p.metadata().is_ok_and(|m| m.is_file()) {
        return Nature::Document;
    }
    let reel = p.canonicalize().unwrap_or_else(|_| p.into()); // un lien « photo.jpg » vers un programme reste un programme
    let bas = reel.as_os_str().as_bytes().to_ascii_lowercase();
    let types = types_de(&reel);
    let est = |ext: &[&str], t: &[&str]| ext.iter().any(|e| bas.ends_with(e.as_bytes())) || types.iter().any(|x| t.contains(&x.as_str()));
    if est(&[".desktop", ".kdelnk"], &["application/x-desktop"]) {
        return Nature::Raccourci;
    }
    const WINDOWS: [&str; 7] = [
        "application/x-ms-dos-executable",
        "application/x-msdownload",
        "application/x-msi",
        "application/x-bat",
        "application/vnd.microsoft.portable-executable",
        "application/x-ms-shortcut",
        "application/x-mswinurl",
    ];
    if est(&[".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk"], &WINDOWS) {
        return Nature::Windows;
    }
    if est(&[".jar"], &["application/x-java-archive", "application/java-archive"]) {
        return Nature::Java;
    }
    if rustix::fs::access(p, rustix::fs::Access::EXEC_OK).is_err() {
        return Nature::Document;
    }
    let mut debut = vec![];
    let lu = std::fs::File::open(p).and_then(|f| f.take(4).read_to_end(&mut debut));
    if lu.is_err() || debut.starts_with(b"#!") || debut == b"\x7fELF" { Nature::Programme } else { Nature::Document }
}

/// La commande, son dossier et le nom à montrer pour lancer un programme ou un raccourci
#[derive(Clone, Debug, PartialEq)]
pub struct Lancement {
    pub commande: Vec<OsString>,
    dossier: PathBuf,
    pub nom: String,
}

fn au_terminal(terminal: bool, mut c: Vec<OsString>) -> Vec<OsString> {
    if terminal {
        c.splice(0..0, ["konsole".into(), "-e".into()]);
    }
    c
}

pub fn preparer(p: &Path) -> Result<Lancement, String> {
    match nature(p) {
        Nature::Programme => Ok(Lancement {
            commande: vec![p.into()],
            dossier: p.parent().unwrap_or(p).into(),
            nom: crate::noms::visible(p.file_name().unwrap_or_default()),
        }),
        Nature::Raccourci => {
            let id = p.file_name().unwrap_or_default().to_string_lossy();
            let a = p.canonicalize().ok().and_then(|r| lire_appli(&r, &id)).ok_or("Ce raccourci ne lance aucune appli installée")?;
            let c = commandes(&a, &[])?.remove(0);
            Ok(Lancement { commande: au_terminal(a.terminal, c), dossier: a.dossier.into(), nom: a.nom })
        }
        _ => Err("Ce fichier n'est pas un programme de SMOKY OS".into()),
    }
}

/// Lance un programme ou un raccourci, APRÈS confirmation. `montre` : ce qui a été lu dans la boîte ; si le raccourci a
/// changé depuis, rien n'est lancé.
pub fn lancer(p: &Path, montre: &Lancement) -> Result<String, String> {
    let l = preparer(p)?;
    if l != *montre {
        return Err("Ce raccourci vient de changer : rien n'a été lancé".into());
    }
    demarrer(&l.commande, &l.dossier)?;
    Ok(l.nom)
}

/// Ouvre `chemins` avec l'appli installée `id` ; rend son nom.
pub fn ouvrir_avec(id: &str, chemins: &[PathBuf]) -> Result<String, String> {
    let a = trouver(id).ok_or("Cette appli n'est plus installée")?;
    for c in commandes(&a, chemins)? {
        let dossier = if a.dossier.is_empty() { chemins.first().and_then(|p| p.parent()).unwrap_or(Path::new("/")) } else { Path::new(&a.dossier) };
        demarrer(&au_terminal(a.terminal, c), dossier)?;
    }
    Ok(a.nom)
}

/// Liste d'arguments : rien n'est réinterprété. L'appli garde sa vie à elle quand Fichiers se ferme.
pub fn demarrer(c: &[OsString], dossier: &Path) -> Result<(), String> {
    let mut p = Command::new(&c[0]);
    p.args(&c[1..]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).process_group(0);
    // celui qui a ouvert Fichiers : déjà utilisé, refusé par KWin
    p.env_remove("XDG_ACTIVATION_TOKEN").env_remove("DESKTOP_STARTUP_ID");
    if dossier.is_dir() {
        p.current_dir(dossier);
    }
    match p.spawn() {
        Ok(mut e) => {
            std::thread::spawn(move || e.wait()); // pas de zombie
            Ok(())
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Err(format!("Programme introuvable : {}", crate::noms::visible(&c[0]))),
        Err(e) if e.kind() == io::ErrorKind::PermissionDenied => {
            Err("Ce fichier ne peut pas être exécuté d'ici (droits, ou disque qui l'interdit)".into())
        }
        Err(e) => Err(format!("Lancement impossible : {}", crate::copie::raison(&e))),
    }
}

/// Ouvre un document avec l'appli par défaut.
pub fn ouvrir(p: &Path) -> Result<(), String> {
    if pour(p, false).is_empty() {
        return Err("Aucune appli ne sait ouvrir ce fichier".into());
    }
    demarrer(&["xdg-open".into(), adresse(p).into()], Path::new("/"))
}

/// PDF que SMOKY Notes, s'il est installé, peut ouvrir comme cahier
pub fn annotable(p: &Path) -> bool {
    types::base().famille(types::base().du_nom(p.file_name().unwrap_or_default().as_bytes())).iter().any(|t| t == "application/pdf")
        && dossiers_donnees().iter().any(|d| d.join("applications/smoky-notes.desktop").is_file())
}

/// Écrite comme on la taperait : pour la montrer, jamais pour la lancer
pub fn montrer(c: &[OsString]) -> String {
    let mots = c.iter().map(|m| {
        let o = m.as_bytes();
        let simple = !o.is_empty() && o.iter().all(|o| o.is_ascii_alphanumeric() || b"@%+=:,./-_".contains(o));
        let m = if simple { o.to_vec() } else { [b"'", o.split(|o| *o == b'\'').collect::<Vec<_>>().join(&b"'\"'\"'"[..]).as_slice(), b"'"].concat() };
        crate::noms::visible(OsString::from_vec(m))
    });
    mots.collect::<Vec<_>>().join(" ")
}
