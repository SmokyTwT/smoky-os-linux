//! Lancer un jeu, ou ouvrir la bonne page du lanceur officiel. Les commandes sont des listes d'arguments, jamais un shell.
//!
//! Chaque lancement a son propre groupe (`systemd-run --scope`), nommé d'après le lanceur : c'est à ce nom que smokyd
//! reconnaît un lanceur, donc le mode jeu ; et SMOKY Jeux peut se fermer sans rien emporter.

use crate::Lieux;
use crate::modele::{Genre, Jeu};
use std::ffi::OsString;
use std::io::Read;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};

#[derive(Debug, Clone, PartialEq)]
pub struct Ordre {
    pub commande: Vec<String>,
    /// Nom du groupe, sans `app-` ni `.scope`
    pub groupe: String,
    /// Le groupe porte toujours le même nom : systemd refuse alors d'ouvrir deux fois la même appli
    pub unique: bool,
}

fn mots(v: &[&str]) -> Vec<String> {
    v.iter().map(|s| s.to_string()).collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PageSteam {
    Bibliotheque,
    Magasin,
    /// Fiche du jeu dans la bibliothèque de Steam : mise à jour, installation, options
    Fiche(u32),
    MagasinDuJeu(u32),
    Verifier(u32),
    /// Steam demande confirmation lui-même
    Desinstaller(u32),
}

impl PageSteam {
    fn adresse(self) -> String {
        match self {
            PageSteam::Bibliotheque => "steam://open/games".into(),
            PageSteam::Magasin => "steam://store".into(),
            PageSteam::Fiche(n) => format!("steam://nav/games/details/{n}"),
            PageSteam::MagasinDuJeu(n) => format!("steam://store/{n}"),
            PageSteam::Verifier(n) => format!("steam://validate/{n}"),
            PageSteam::Desinstaller(n) => format!("steam://uninstall/{n}"),
        }
    }
}

/// `smoky-jeu steam` pose le préréglage puis ouvre le Steam de l'image ; le Flatpak s'ouvre directement.
fn steam(flatpak: bool, args: &[&str]) -> Ordre {
    let mut c = if flatpak { mots(&["flatpak", "run", "com.valvesoftware.Steam"]) } else { mots(&["smoky-jeu", "steam"]) };
    c.extend(mots(args));
    Ordre { commande: c, groupe: "steam-smokyjeux".into(), unique: false }
}

pub fn page_steam(p: PageSteam, flatpak: bool) -> Ordre {
    steam(flatpak, &[&p.adresse()])
}

pub fn ouvrir_epic() -> Ordre {
    Ordre { commande: mots(&["smoky-epic"]), groupe: "epic-smokyjeux".into(), unique: false }
}

/// `steam_ouvert` : Steam fermé démarre réduit (`-silent`), sans sa grande fenêtre devant le jeu.
pub fn jouer(j: &Jeu, steam_ouvert: bool) -> Ordre {
    match &j.genre {
        Genre::Steam { lancement, flatpak, .. } => {
            let adresse = format!("steam://rungameid/{lancement}");
            if steam_ouvert { steam(*flatpak, &[&adresse]) } else { steam(*flatpak, &["-silent", &adresse]) }
        }
        Genre::Epic { lien, .. } => Ordre { commande: mots(&["smoky-epic", lien]), ..ouvrir_epic() },
        Genre::Menu { bureau, commande, .. } => {
            let sur: String = bureau.chars().map(|c| if c.is_ascii_alphanumeric() || c == '.' { c } else { '_' }).take(100).collect();
            Ordre { commande: commande.clone(), groupe: format!("{sur}-smokyjeux"), unique: true }
        }
    }
}

/// Où chercher les programmes : `PATH` d'un test, sinon celui de l'appli.
#[derive(Clone, Default)]
pub struct Essai {
    pub path: Option<OsString>,
    pub systemd: Option<bool>,
}

pub fn executer(o: &Ordre, essai: &Essai) -> std::io::Result<Child> {
    let systemd = essai.systemd.unwrap_or_else(|| {
        std::env::var_os("XDG_RUNTIME_DIR").is_some_and(|d| Path::new(&d).join("systemd/private").exists())
    });
    let mut c;
    if systemd {
        let numero = if o.unique { String::new() } else { format!("-{}", std::time::UNIX_EPOCH.elapsed().map_or(0, |d| d.as_millis())) };
        c = Command::new("systemd-run");
        c.args(["--user", "--scope", "--quiet", "--collect", "--slice=app.slice"]);
        c.arg(format!("--unit=app-{}{numero}.scope", o.groupe)).arg("--").args(&o.commande);
    } else {
        c = Command::new(&o.commande[0]);
        c.args(&o.commande[1..]);
    }
    if let Some(p) = &essai.path {
        c.env("PATH", p);
    }
    // un seul jeton d'ouverture, déjà utilisé par cette fenêtre
    c.env_remove("XDG_ACTIVATION_TOKEN").env_remove("DESKTOP_STARTUP_ID");
    c.stdin(Stdio::null()).stdout(Stdio::null()).spawn()
}

/// Lignes de commande des jeux ouverts par ce compte, à cet instant.
#[derive(Default, Debug)]
pub struct Ouverts(Vec<String>);

/// Un passage sur les processus du compte : au clic et pendant un lancement seulement, jamais en fond.
pub fn ouverts(proc: &Path) -> Ouverts {
    let moi = rustix::process::getuid().as_raw();
    let mut v = Vec::new();
    for e in std::fs::read_dir(proc).into_iter().flatten().flatten() {
        if !e.file_name().as_encoded_bytes().iter().all(u8::is_ascii_digit) || !e.metadata().is_ok_and(|m| m.uid() == moi) {
            continue;
        }
        let mut ligne = Vec::new();
        let Ok(f) = std::fs::File::open(e.path().join("cmdline")) else { continue };
        if f.take(16 * 1024).read_to_end(&mut ligne).is_ok() && smokyd::jeu::jeu(&ligne).is_some() {
            v.push(String::from_utf8_lossy(&ligne).replace('\\', "/"));
        }
    }
    Ouverts(v)
}

impl Ouverts {
    pub fn aucun(&self) -> bool {
        self.0.is_empty()
    }

    pub fn contient(&self, j: &Jeu) -> bool {
        match &j.genre {
            Genre::Steam { id, lancement, .. } => {
                let app = format!("AppId={}", id.map_or(lancement >> 32, u64::from));
                self.0.iter().any(|l| {
                    let mut a = l.split('\0');
                    a.any(|x| x == "SteamLaunch") && a.next() == Some(&app)
                })
            }
            Genre::Epic { dossier, .. } => {
                let d = format!("{}/", dossier.display());
                self.0.iter().any(|l| l.contains(&d))
            }
            Genre::Menu { .. } => false,
        }
    }
}

/// Le Steam de l'image est-il ouvert ? Inconnu pour le Flatpak : ses numéros de processus ne sont pas les nôtres.
pub fn steam_ouvert(l: &Lieux) -> bool {
    smokyd::steam::ouvert(&l.maison, &l.proc)
}
