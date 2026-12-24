//! Jeux de Steam, lus dans ses fichiers : bibliothèques de tous les disques, temps de jeu, jaquettes déjà téléchargées.
//! Aucun fichier de connexion (`config.vdf`, `loginusers.vdf`) n'est ouvert.

use crate::modele::{Affiches, Genre, Jeu, propre};
use crate::vdf::{self, Bloc};
use crate::{Lieux, lire, lire_texte};
use std::collections::{HashMap, HashSet};
use std::path::{Component, Path, PathBuf};

const PETIT: u64 = 1024 * 1024;
const LOCALCONFIG_MAX: u64 = 32 * 1024 * 1024;
const JEUX_MAX: usize = 5000;

pub struct Racine {
    pub dossier: PathBuf,
    pub flatpak: bool,
}

/// Dossiers de Steam de ce compte : natif et Flatpak, chacun une seule fois (`~/.steam/steam` est un lien vers l'autre).
pub fn racines(l: &Lieux) -> Vec<Racine> {
    let flatpak = l.maison.join(".var/app/com.valvesoftware.Steam");
    let places = [
        (l.donnees.join("Steam"), false),
        (l.maison.join(".local/share/Steam"), false),
        (l.maison.join(".steam/steam"), false),
        (l.maison.join(".steam/root"), false),
        (flatpak.join(".local/share/Steam"), true),
        (flatpak.join("data/Steam"), true),
    ];
    let mut vus = HashSet::new();
    let mut v = Vec::new();
    for (d, flatpak) in places {
        let Ok(vrai) = d.canonicalize() else { continue };
        if vrai.join("steamapps").is_dir() && vus.insert(vrai.clone()) {
            v.push(Racine { dossier: vrai, flatpak });
        }
    }
    v
}

fn bibliotheques(steam: &Path) -> Vec<PathBuf> {
    let mut v = vec![steam.to_path_buf()];
    // Steam garde deux copies de cette liste
    for f in ["steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"] {
        let b = vdf::lire(&lire_texte(&steam.join(f), PETIT).unwrap_or_default());
        let Some(liste) = b.bloc("libraryfolders") else { continue };
        for (cle, valeur) in &liste.0 {
            if !cle.bytes().all(|c| c.is_ascii_digit()) {
                continue;
            }
            let chemin = match valeur {
                vdf::Valeur::Bloc(b) => b.texte("path"),
                vdf::Valeur::Texte(t) => Some(t.as_str()), // ancienne forme
                vdf::Valeur::Entier(_) => None,
            };
            // disque débranché : le dossier n'existe pas, ses jeux ne sont pas montrés
            if let Some(d) = chemin.map(Path::new).filter(|p| p.is_absolute()).and_then(|p| p.canonicalize().ok()) {
                v.push(d);
            }
        }
    }
    let mut vus = HashSet::new();
    v.retain(|d| vus.insert(d.clone()));
    v.truncate(64);
    v
}

/// Proton, ses environnements et les paquets communs de Steam ne sont pas des jeux.
fn outil(id: u32, nom: &str, dossier: Option<&Path>) -> bool {
    let proton = nom.strip_prefix("Proton ").is_some_and(|r| {
        r.starts_with(|c: char| c.is_ascii_digit())
            || ["Experimental", "Hotfix", "Next", "BattlEye", "EasyAntiCheat", "Voice"].iter().any(|m| r.starts_with(m))
    });
    id == 228_980
        || proton
        || nom.starts_with("Steam Linux Runtime")
        || nom.starts_with("Steamworks Common")
        || dossier.is_some_and(|d| d.join("toolmanifest.vdf").exists())
}

#[derive(Clone, Default)]
struct Compte {
    temps: Option<u64>,
    joue: u64,
    option: Option<String>,
}

/// Temps, dernière partie et option de lancement de chaque jeu, tous comptes de ce PC confondus (le plus récent l'emporte).
fn comptes(steam: &Path) -> (HashMap<u32, Compte>, Vec<PathBuf>) {
    let mut m: HashMap<u32, Compte> = HashMap::new();
    let mut dossiers = Vec::new();
    for u in std::fs::read_dir(steam.join("userdata")).into_iter().flatten().flatten().take(64) {
        if !u.file_name().to_string_lossy().bytes().all(|b| b.is_ascii_digit()) {
            continue;
        }
        let config = u.path().join("config");
        if let Some(t) = lire_texte(&config.join("localconfig.vdf"), LOCALCONFIG_MAX) {
            let b = vdf::lire(&t);
            for (id, a) in b.chemin(&["UserLocalConfigStore", "Software", "Valve", "Steam", "apps"]).into_iter().flat_map(Bloc::blocs) {
                let Ok(id) = id.parse::<u32>() else { continue };
                let joue = a.nombre("LastPlayed").unwrap_or(0);
                let c = m.entry(id).or_default();
                if joue >= c.joue {
                    *c = Compte {
                        temps: a.nombre("Playtime"),
                        joue,
                        option: a.texte("LaunchOptions").map(str::trim).filter(|o| !o.is_empty()).map(String::from),
                    };
                }
            }
        }
        dossiers.push(config);
    }
    (m, dossiers)
}

/// Jaquettes choisies à la main dans Steam (`grid`), puis celles que Steam a téléchargées. Rien n'est demandé à Internet.
struct Cache {
    steam: PathBuf,
    grilles: Vec<HashMap<String, PathBuf>>,
}

impl Cache {
    fn nouveau(steam: &Path, comptes: &[PathBuf]) -> Cache {
        let grille = |c: &PathBuf| {
            std::fs::read_dir(c.join("grid"))
                .into_iter()
                .flatten()
                .flatten()
                .take(20_000)
                .map(|e| (e.file_name().to_string_lossy().to_lowercase(), e.path()))
                .collect()
        };
        Cache { steam: steam.join("appcache/librarycache"), grilles: comptes.iter().map(grille).collect() }
    }

    fn a_la_main(&self, nom: &str) -> Option<PathBuf> {
        let formes = ["png", "jpg", "jpeg"];
        self.grilles.iter().find_map(|g| formes.iter().find_map(|f| g.get(&format!("{nom}.{f}")).cloned()))
    }

    /// Steam range les images dans `<numéro>/`, parfois un cran plus bas, dans un dossier au nom variable ; avant, toutes
    /// ensemble sous `<numéro>_<nom>`.
    fn de_steam(&self, id: u32, noms: &[&str]) -> Option<PathBuf> {
        let d = self.steam.join(id.to_string());
        let sous: Vec<PathBuf> = std::fs::read_dir(&d)
            .into_iter()
            .flatten()
            .flatten()
            .take(200)
            .filter(|e| e.file_type().is_ok_and(|t| t.is_dir()))
            .map(|e| e.path())
            .collect();
        noms.iter().find_map(|n| {
            let mut places = vec![d.join(n), self.steam.join(format!("{id}_{n}"))];
            places.extend(sous.iter().map(|s| s.join(n)));
            places.into_iter().find(|p| p.is_file())
        })
    }

    fn affiches(&self, id: u32, du_magasin: bool) -> Affiches {
        let steam = |noms: &[&str]| if du_magasin { self.de_steam(id, noms) } else { None };
        Affiches {
            jaquette: self.a_la_main(&format!("{id}p")).or_else(|| steam(&["library_600x900.jpg", "library_capsule.jpg"])),
            bandeau: self.a_la_main(&format!("{id}_hero")).or_else(|| steam(&["library_hero.jpg", "library_header.jpg", "header.jpg"])),
        }
    }
}

fn manifeste(f: &Path, biblio: &Path) -> Option<(u32, Jeu)> {
    let id: u32 = f.file_name()?.to_str()?.strip_prefix("appmanifest_")?.strip_suffix(".acf")?.parse().ok()?;
    let b = vdf::lire(&lire_texte(f, PETIT)?);
    let a = b.bloc("AppState")?;
    // un seul nom de dossier, jamais un chemin
    let dossier = a.texte("installdir").map(Path::new).filter(|p| {
        let mut c = p.components();
        matches!((c.next(), c.next()), (Some(Component::Normal(_)), None))
    });
    let dossier = dossier.map(|d| biblio.join("common").join(d));
    let nom = propre(a.texte("name").unwrap_or_default());
    if outil(id, &nom, dossier.as_deref()) {
        return None;
    }
    let etat = a.nombre("StateFlags").unwrap_or(4);
    let genre = Genre::Steam {
        id: Some(id),
        lancement: id as u64,
        flatpak: false,
        proton: biblio.join("compatdata").join(id.to_string()).is_dir(),
        option: None,
    };
    Some((
        id,
        Jeu {
            cle: format!("steam:{id}"),
            nom: if nom.is_empty() { format!("Jeu Steam {id}") } else { nom },
            genre,
            taille: a.nombre("SizeOnDisk").unwrap_or(0),
            temps: None,
            joue: a.nombre("LastPlayed").unwrap_or(0),
            maj: etat & 2 != 0 && etat & 4 != 0,
            incomplet: etat & 4 == 0,
            affiches: Affiches::default(),
        },
    ))
}

/// Jeux ajoutés à la main dans Steam (« Ajouter un jeu non-Steam »).
fn ajoutes(config: &Path, cache: &Cache, flatpak: bool) -> Vec<Jeu> {
    let b = vdf::lire_binaire(&lire(&config.join("shortcuts.vdf"), 8 * PETIT).unwrap_or_default());
    let liste = b.bloc("shortcuts").into_iter().flat_map(Bloc::blocs);
    liste
        .filter(|(_, s)| s.nombre("IsHidden").unwrap_or(0) == 0)
        .filter_map(|(_, s)| {
            let id = s.nombre("appid").and_then(|n| u32::try_from(n).ok()).filter(|n| *n != 0)?;
            let nom = propre(s.texte("AppName")?);
            (!nom.is_empty()).then(|| Jeu {
                cle: format!("steam-ajout:{id}"),
                nom,
                genre: Genre::Steam {
                    id: None,
                    // forme attendue par Steam pour ces jeux-là
                    lancement: ((id as u64) << 32) | 0x0200_0000,
                    flatpak,
                    proton: false,
                    option: s.texte("LaunchOptions").map(str::trim).filter(|o| !o.is_empty()).map(String::from),
                },
                taille: 0,
                temps: None,
                joue: s.nombre("LastPlayTime").unwrap_or(0),
                maj: false,
                incomplet: false,
                affiches: cache.affiches(id, false),
            })
        })
        .take(500)
        .collect()
}

pub fn jeux(l: &Lieux) -> Vec<Jeu> {
    let mut v: Vec<Jeu> = Vec::new();
    let mut vus = HashSet::new();
    for r in racines(l) {
        let (compte, dossiers) = comptes(&r.dossier);
        let cache = Cache::nouveau(&r.dossier, &dossiers);
        for b in bibliotheques(&r.dossier) {
            let apps = b.join("steamapps");
            for e in std::fs::read_dir(&apps).into_iter().flatten().flatten() {
                if v.len() >= JEUX_MAX {
                    break;
                }
                let Some((id, mut j)) = manifeste(&e.path(), &apps) else { continue };
                if !vus.insert(j.cle.clone()) {
                    continue;
                }
                if let Genre::Steam { flatpak, option, .. } = &mut j.genre {
                    *flatpak = r.flatpak;
                    if let Some(c) = compte.get(&id) {
                        *option = c.option.clone();
                        j.temps = c.temps;
                        j.joue = j.joue.max(c.joue);
                    }
                }
                j.affiches = cache.affiches(id, true);
                v.push(j);
            }
        }
        for c in &dossiers {
            v.extend(ajoutes(c, &cache, r.flatpak).into_iter().filter(|j| vus.insert(j.cle.clone())));
        }
    }
    v
}
