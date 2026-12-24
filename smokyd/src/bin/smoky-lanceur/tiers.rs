//! Applis tierces officielles : Epic Games, Horizon, Ounce2NX.
//!
//! Au premier lancement, le fichier officiel est téléchargé pour ce compte dans son dossier personnel, vérifié AVANT d'être
//! rendu exécutable, puis mis en place d'un coup (renommage). Ensuite le lanceur démarre sans réseau.
//! Nouvelle version d'une appli épinglée : changer `version` et `sha256` (somme recoupée avec le SHA256SUMS de la version, et
//! sa signature quand il y en a une).

use crate::commun::*;
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, SystemTime};

pub struct Tiers {
    pub commande: &'static str,
    titre: &'static str,
    icone: &'static str,
    /// Début des variables de réglage : <PREFIXE>_URL, _DIR, _SHA256.
    prefixe: &'static str,
    version: &'static str,
    /// None : l'éditeur ne publie ni version épinglable ni somme.
    sha256: Option<&'static str>,
    url: &'static str,
    octets_max: u64,
    /// Dossier rangé dans ~/.local/share (à nous seuls, 0700), ou None : ~/Applications.
    donnees: Option<&'static str>,
    fichier: &'static str,
    genre: Genre,
    annonce: &'static str,
    inattendu: &'static str,
    /// Variables données au programme.
    variables: &'static [(&'static str, &'static str)],
}

#[derive(PartialEq)]
enum Genre {
    AppImage,
    /// Un seul programme pris dans une archive tar.gz.
    Archive(&'static str),
}

pub const TIERS: [Tiers; 3] = [
    // L'AppImage OFFICIELLE d'Epic, pas le Flatpak. Elle se met à jour toute seule ; Fortnite passe par elle. L'adresse donne
    // toujours la dernière version, sans somme publiée : l'intégrité repose sur HTTPS de bout en bout et l'en-tête ELF.
    Tiers {
        commande: "smoky-epic",
        titre: "Epic Games",
        icone: "com.epicgames.launcher",
        prefixe: "SMOKY_EPIC",
        version: "la dernière (non épinglable)",
        sha256: None,
        url: "https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/download/EpicGamesLauncher-x86_64.AppImage",
        octets_max: 1 << 30,
        donnees: None,
        fichier: "EpicGamesLauncher-x86_64.AppImage",
        genre: Genre::AppImage,
        annonce: "Téléchargement du lanceur officiel d'Epic (première fois, environ 150 Mo)…",
        inattendu: "Le fichier reçu n'est pas le lanceur d'Epic. Réessaie plus tard.",
        // Fenêtre noire puis « WebKitWebProcess » planté (rapports du 16 déc.) : bug connu WebKit + rendu DMA-BUF. Les pages du
        // lanceur sont dessinées sans DMA-BUF ; les jeux gardent la carte graphique. SMOKY_EPIC_DMABUF=1 pour revenir.
        variables: &[("WEBKIT_DISABLE_DMABUF_RENDERER", "1")],
    },
    // Minecraft: Java Edition réécrit en Rust (github.com/horizon-rust/horizon, LGPL 3) ; il faut posséder le jeu. Jetons du
    // compte Microsoft dans le trousseau. v1.03 : SHA256SUMS de la version, signature Ed25519 vérifiée avec une clé de
    // release-keys.txt. Ensuite le lanceur se met à jour seul en vérifiant la signature (docs/security.md de Horizon).
    Tiers {
        commande: "smoky-horizon",
        titre: "Horizon",
        icone: "horizon",
        prefixe: "SMOKY_HORIZON",
        version: "launcher-v0.17.0",
        sha256: Some("693059c7f396026081a1cc8bb0c88eeeaa48c1866a2e58e7823e285b1891ee52"),
        url: "https://github.com/horizon-rust/horizon/releases/download/{version}/horizon-launcher-linux-x86_64.tar.gz",
        octets_max: 100 << 20,
        donnees: Some("smoky/horizon"),
        fichier: "horizon-launcher",
        genre: Genre::Archive("horizon-launcher"),
        annonce: "Téléchargement du lanceur officiel de Horizon (première fois, environ 13 Mo)…",
        inattendu: "L'archive du lanceur est inattendue : rien n'a été installé.",
        variables: &[],
    },
    // Jeux Switch 2 sur une Switch 1, à partir de TES propres copies (github.com/traumzip/Ounce2NX, MIT). Aucun jeu, aucune
    // clé, aucun code Nintendo ; ta clé de console (prod.keys) reste sur ce PC. Somme relevée le 20 déc. 2026, identique au
    // SHA256SUMS publié. L'appli range ses outils dans ~/.local/share/ounce2nx.
    Tiers {
        commande: "smoky-ounce2nx",
        titre: "Ounce2NX",
        icone: "ounce2nx",
        prefixe: "SMOKY_OUNCE2NX",
        version: "v0.1.6.3",
        sha256: Some("6af025076c6de05c22ac28a5dd955719425c3b2066c9368eff42caca2758ac9a"),
        url: "https://github.com/traumzip/Ounce2NX/releases/download/{version}/Ounce2NX-x86_64.AppImage",
        octets_max: 300 << 20,
        donnees: Some("smoky/ounce2nx"),
        fichier: "Ounce2NX-{version}-x86_64.AppImage",
        genre: Genre::AppImage,
        annonce: "Téléchargement de l'AppImage officielle d'Ounce2NX {version} (première fois, environ 110 Mo)…",
        inattendu: "Le fichier reçu n'est pas une AppImage : rien n'a été installé.",
        variables: &[],
    },
];

/// Transferts coupés en route : curl ne les reprend pas seul avec --retry (18 : incomplet, 56 : réception, 92 : HTTP/2).
const COUPURES: [i32; 3] = [18, 56, 92];
const ESSAIS: u32 = 3;

impl Tiers {
    fn texte(&self, t: &str) -> String {
        t.replace("{version}", self.version)
    }

    fn reglage(&self, nom: &str) -> Option<OsString> {
        variable(&format!("{}_{}", self.prefixe, nom))
    }

    fn dire(&self, message: &str, grave: bool) {
        dire(self.titre, self.icone, self.titre, message, grave)
    }

    fn sha256(&self) -> Option<String> {
        let s = self.sha256?;
        Some(self.reglage("SHA256").map_or(s.into(), |r| r.to_string_lossy().into_owned()))
    }

    fn dossier(&self) -> PathBuf {
        if let Some(d) = self.reglage("DIR") {
            return d.into();
        }
        match self.donnees {
            None => maison().join("Applications"),
            // XDG_DATA_HOME relatif = invalide (spécification XDG) : jamais un dossier qui dépend du dossier courant
            Some(d) => variable("XDG_DATA_HOME").map(PathBuf::from).filter(|p| p.is_absolute())
                .unwrap_or_else(|| maison().join(".local/share")).join(d),
        }
    }

    fn prefixe_temporaire(&self) -> &'static str {
        if self.donnees.is_some() { ".telechargement." } else { ".EpicGamesLauncher.telechargement." }
    }
}

/// Lecture seule : ce que chaque lanceur télécharge et vérifie (rapport de diagnostic, contrôle de l'image).
pub fn etat() {
    for t in &TIERS {
        println!("{} : {}", t.commande, t.version);
        println!("  adresse  {}", t.texte(t.url));
        println!("  SHA-256  {}", t.sha256.unwrap_or("aucun publié par l'éditeur (HTTPS et en-tête ELF vérifiés)"));
        for (k, v) in t.variables {
            println!("  variable {}={}", k, v);
        }
    }
}

/// Restes d'un téléchargement coupé net (extinction, kill -9) : jamais exécutés, retirés après un jour. Un plus récent est
/// peut-être celui d'un autre lancement.
fn retirer_les_restes(dossier: &Path, prefixe: &str) {
    for e in fs::read_dir(dossier).into_iter().flatten().flatten() {
        let vieux = e.metadata().and_then(|m| m.modified()).is_ok_and(|m| {
            SystemTime::now().duration_since(m).is_ok_and(|d| d > Duration::from_secs(86_400))
        });
        if vieux && e.file_name().to_string_lossy().starts_with(prefixe) {
            // dossier : v1.24 et avant (Horizon). Un lien n'est jamais suivi.
            let _ = if e.file_type().is_ok_and(|t| t.is_dir()) { fs::remove_dir_all(e.path()) } else { fs::remove_file(e.path()) };
        }
    }
}

const RESEAU: &str = "Téléchargement impossible : vérifie la connexion Internet, puis relance";
const PLACE: &str = "Téléchargement impossible : le fichier n'a pas pu être écrit. Vérifie la place libre, puis relance";

fn telecharger(t: &Tiers, vers: &Path) -> Result<(), String> {
    let url = t.reglage("URL").unwrap_or_else(|| t.texte(t.url).into());
    let mut essai = 1;
    loop {
        let mut c = curl(vers, &url, t.octets_max, t.donnees.is_some());
        // Reprise là où c'était coupé seulement si une somme vérifie l'ensemble ; sans elle, tout est repris du début : deux
        // versions pourraient se mélanger.
        if t.sha256.is_some() && essai > 1 && fs::metadata(vers).is_ok_and(|m| m.len() > 0) {
            c.args(["-C", "-"]);
        }
        let code = executer(&mut c).map_or_else(|e| code_erreur(&e), code);
        match code {
            0 => return Ok(()),
            _ if arrete().is_some() => return Err(String::new()),
            23 => return Err(format!("{} {}.", PLACE, t.titre)),
            33 if essai < ESSAIS => {
                // le serveur ne sait pas reprendre
                File::create(vers).map_err(|_| format!("{} {}.", PLACE, t.titre))?;
            }
            c if COUPURES.contains(&c) && essai < ESSAIS => std::thread::sleep(Duration::from_secs(1)),
            _ => return Err(format!("{} {}.", RESEAU, t.titre)),
        }
        essai += 1;
    }
}

fn somme(p: &Path) -> Option<String> {
    let entree = File::open(p).ok()?;
    let t = String::from_utf8(sortie_de(Command::new("sha256sum").stdin(entree))?).ok()?;
    t.split_whitespace().next().filter(|s| s.len() == 64).map(String::from)
}

/// Sortie d'une commande qui a réussi.
fn sortie_de(c: &mut Command) -> Option<Vec<u8>> {
    c.stderr(Stdio::null()).output().ok().filter(|s| s.status.success()).map(|s| s.stdout)
}

/// AppImage et lanceur sont des exécutables ELF : une page d'erreur HTML ou une archive sont refusées.
fn elf(p: &Path) -> bool {
    let mut t = [0; 4];
    File::open(p).and_then(|mut f| f.read_exact(&mut t)).is_ok() && &t == b"\x7fELF"
}

/// Prend un seul programme dans l'archive, s'il y est une seule fois et en fichier ordinaire (ni lien, ni dossier). Il est
/// écrit par nous dans `vers` : aucun chemin de l'archive n'est suivi.
fn extraire(archive: &Path, nom: &str, vers: File) -> bool {
    let liste = sortie_de(Command::new("tar").arg("-tvzf").arg(archive).args(["--", nom])).unwrap_or_default();
    let lignes: Vec<&[u8]> = liste.split(|b| *b == b'\n').filter(|l| !l.is_empty()).collect();
    lignes.len() == 1
        && lignes[0][0] == b'-'
        && executer(Command::new("tar").arg("-xzOf").arg(archive).args(["--", nom]).stdout(vers)).is_ok_and(|s| s.success())
}

fn installer(t: &Tiers, dossier: &Path, app: &Path) -> Result<(), String> {
    let ecriture = |e: std::io::Error| format!("Impossible d'installer {} dans {} : rien n'a été lancé ({}).", t.titre, dossier.display(), e);
    fs::create_dir_all(dossier).map_err(ecriture)?;
    if t.donnees.is_some() {
        fs::set_permissions(dossier, fs::Permissions::from_mode(0o700)).map_err(ecriture)?;
    }
    retirer_les_restes(dossier, t.prefixe_temporaire());
    // même dossier que l'appli : renommage atomique ; deux lancements n'écrivent jamais dans le même fichier
    let (recu, _) = Temp::creer(dossier, t.prefixe_temporaire()).map_err(ecriture)?;
    t.dire(&t.texte(t.annonce), false);
    telecharger(t, &recu.chemin)?;
    if let Some(voulue) = t.sha256() {
        if somme(&recu.chemin) != Some(voulue) {
            return Err("Le fichier reçu n'est pas la version officielle vérifiée : rien n'a été installé.".into());
        }
    }
    let pret = match t.genre {
        Genre::AppImage => recu,
        Genre::Archive(nom) => {
            let (programme, f) = Temp::creer(dossier, t.prefixe_temporaire()).map_err(ecriture)?;
            if !extraire(&recu.chemin, nom, f) {
                return Err(t.inattendu.into());
            }
            programme
        }
    };
    if !elf(&pret.chemin) {
        return Err(t.inattendu.into());
    }
    if arrete().is_some() {
        return Err(String::new());
    }
    pret.installer(app).map_err(ecriture)
}

/// Versions épinglées précédentes : plus utiles.
fn retirer_les_anciennes(t: &Tiers, dossier: &Path, app: &Path) {
    let Some((avant, apres)) = t.fichier.split_once("{version}") else { return };
    for e in fs::read_dir(dossier).into_iter().flatten().flatten() {
        let n = e.file_name().to_string_lossy().into_owned();
        let ancienne = n.starts_with(avant) && n[avant.len()..].starts_with('v') && n.ends_with(apres);
        if ancienne && e.path() != app && e.file_type().is_ok_and(|f| f.is_file()) {
            let _ = fs::remove_file(e.path());
        }
    }
}

/// Préréglage de jeu choisi dans Helper (v1.22) : règle les jeux Unreal (Fortnite) et donne les variables aux jeux. Lu à
/// l'ouverture : après un changement, quitter Epic et le rouvrir. Ni une erreur ni un dossier qui ne répond plus (10 s au plus)
/// n'empêchent Epic de s'ouvrir.
fn preparer_les_jeux() {
    let jeu = variable("SMOKY_JEU").unwrap_or_else(|| "smoky-jeu".into());
    let t = sortie(Command::new(jeu).arg("epic"), Duration::from_secs(10));
    for (k, v) in affectations(&String::from_utf8_lossy(&t)) {
        std::env::set_var(k, v);
    }
}

/// Lignes « NOM=valeur » entières (une sortie coupée ne donne pas de valeur coupée).
fn affectations(t: &str) -> Vec<(&str, &str)> {
    let nom = |k: &str| !k.is_empty() && !k.as_bytes()[0].is_ascii_digit() && k.bytes().all(|b| b == b'_' || b.is_ascii_alphanumeric());
    t.split_inclusive('\n').filter_map(|l| l.strip_suffix('\n')?.split_once('=')).filter(|(k, v)| nom(k) && !v.contains('\0')).collect()
}

pub fn principal(t: &Tiers, args: &[OsString]) -> i32 {
    let dossier = t.dossier();
    let app = dossier.join(t.texte(t.fichier));
    if !executable(&app) {
        surveiller_l_arret();
        let fait = installer(t, &dossier, &app); // les fichiers temporaires sont effacés ici, quoi qu'il arrive
        match fait {
            Ok(()) => retirer_les_anciennes(t, &dossier, &app),
            Err(m) => {
                if let Some(code) = arrete() {
                    return code;
                }
                t.dire(&m, true);
                return 1;
            }
        }
        ne_plus_surveiller();
        if let Some(code) = arrete() {
            return code;
        }
    }
    if std::env::var_os("SMOKY_EPIC_DMABUF").is_none_or(|v| v != "1") {
        for (k, v) in t.variables {
            std::env::set_var(k, v);
        }
    }
    if t.commande == "smoky-epic" {
        preparer_les_jeux();
    }
    if t.genre != Genre::AppImage {
        remplacer_par_fichier(&app, args)
    }
    let fin = Command::new(&app).args(args).status().map_or_else(|e| code_erreur(&e), code);
    if fin != 126 && fin != 127 {
        return fin;
    }
    // sans FUSE (cas rare), l'AppImage peut quand même se lancer en s'extrayant
    std::env::set_var("APPIMAGE_EXTRACT_AND_RUN", "1");
    remplacer_par_fichier(&app, args)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn epinglage() {
        for t in &TIERS {
            assert!(t.url.starts_with("https://") && !t.texte(t.url).contains('{') && !t.texte(t.fichier).contains(['{', '/']));
            match t.sha256 {
                Some(s) => assert!(s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) && t.url.contains("{version}")),
                None => assert_eq!(t.commande, "smoky-epic"), // seule exception : Epic ne publie rien
            }
        }
    }

    #[test]
    fn variables_du_prereglage() {
        assert_eq!(affectations("A=1\nB_2=x = y=\n=vide\n9A=1\nA-B=1\nsans\nC=\nCOUPE=12"), [("A", "1"), ("B_2", "x = y="), ("C", "")]);
        assert!(affectations("").is_empty());
    }
}
