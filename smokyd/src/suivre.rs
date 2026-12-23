//! « smokyctl suivre » : donne l'état aux widgets de la barre et du bureau QUAND il change, au lieu d'être relu.
//!
//! Avant, chaque widget lançait un « cat » toutes les 5 ou 10 s et un script Python toutes les 30 s, écran éteint ou
//! session verrouillée compris. Ici une seule commande attend, endormie (inotify, aucun réveil), et se termine quand il
//! y a quelque chose de nouveau à montrer :
//!   - mode, chargeur, pourcentage, réglage, avis de smokyd : tout de suite ;
//!   - mesures (°C, MHz, W, temps restant) : au plus toutes les 15 s sur batterie, 5 s sur secteur, et jamais écran
//!     éteint ni session verrouillée (`pause`).
//! Le widget relance alors la commande avec le « jeton » reçu : un changement arrivé entre les deux n'est pas perdu.
//!
//! Sortie : le jeton sur la première ligne, puis l'objet JSON. Aucune écriture, sauf le relevé des applis (`top`).

use crate::top;
use std::ffi::CString;
use std::fs;
use std::os::raw::{c_char, c_int, c_ulong};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

pub const MESURES_BATTERIE: Duration = Duration::from_secs(15);
pub const MESURES_SECTEUR: Duration = Duration::from_secs(5);
/// Sans fichier à surveiller (smokyd arrêté, Planner jamais ouvert) : nouvelle tentative à cette cadence.
const SANS_FICHIER: Duration = Duration::from_secs(5);
const SANS_PLANNER: Duration = Duration::from_secs(60);
/// Jeton d'un état absent.
const ABSENT: &str = "absent";

#[repr(C)]
struct PollFd {
    fd: c_int,
    events: i16,
    revents: i16,
}

extern "C" {
    fn inotify_init1(flags: c_int) -> c_int;
    fn inotify_add_watch(fd: c_int, path: *const c_char, mask: u32) -> c_int;
    fn poll(fds: *mut PollFd, n: c_ulong, timeout_ms: c_int) -> c_int;
    fn read(fd: c_int, buf: *mut u8, n: usize) -> isize;
}

const POLLIN: i16 = 0x1;
const POLLERR_HUP: i16 = 0x8 | 0x10;
/// Fichier remplacé (lien retiré), écrit ou supprimé ; une seule fois par surveillance.
const FICHIER: u32 = 0x4 | 0x8 | 0x400 | 0x8000_0000;
/// Dossier : fichier écrit, créé, arrivé, parti ou supprimé.
const DOSSIER: u32 = 0x8 | 0x40 | 0x80 | 0x100 | 0x200;

/// Attente d'un changement de fichier, sans réveil. La fin du lecteur (plasmashell fermé) l'écourte aussi.
struct Guet(c_int);

impl Guet {
    fn nouveau() -> Guet {
        // IN_NONBLOCK | IN_CLOEXEC (valeurs communes à x86-64 et aarch64)
        Guet(unsafe { inotify_init1(0o4000 | 0o2000000) })
    }

    /// À appeler avant de lire le fichier : une écriture pendant la lecture n'est alors pas perdue.
    fn armer(&self, chemin: &Path, masque: u32) -> bool {
        let Ok(c) = CString::new(chemin.as_os_str().as_bytes()) else { return false };
        self.0 >= 0 && unsafe { inotify_add_watch(self.0, c.as_ptr(), masque) } >= 0
    }

    /// Faux : plus personne ne lit notre sortie, il faut s'arrêter. `duree` None : sans limite.
    fn attendre(&self, duree: Option<Duration>) -> bool {
        // + 1 ms : poll arrondit vers le bas, on se réveillerait juste avant l'heure
        let ms = duree.map_or(-1, |d| (d.as_millis() + 1).min(c_int::MAX as u128) as c_int);
        let mut f = [PollFd { fd: self.0, events: POLLIN, revents: 0 }, PollFd { fd: 1, events: 0, revents: 0 }];
        let n = unsafe { poll(f.as_mut_ptr(), 2, ms) };
        if n > 0 && f[1].revents & POLLERR_HUP != 0 {
            return false;
        }
        if n > 0 && f[0].revents != 0 {
            let mut tampon = [0u8; 4096];
            while unsafe { read(self.0, tampon.as_mut_ptr(), tampon.len()) } > 0 {}
        }
        true
    }
}

/// Un écran est-il allumé ? `dpms` de chaque sortie, gardé en mémoire par le noyau (drm_atomic_helper.c) : aucune
/// carte graphique n'est réveillée. Dans le doute (aucun fichier) : oui.
pub fn ecran_allume(root: &Path) -> bool {
    let mut vus = 0;
    for e in fs::read_dir(root.join("sys/class/drm")).into_iter().flatten().flatten() {
        if let Ok(t) = fs::read_to_string(e.path().join("dpms")) {
            if t.trim() == "On" {
                return true;
            }
            vus += 1;
        }
    }
    vus == 0
}

/// Empreinte de la partie de state.env à montrer tout de suite. Les mesures n'y sont pas ; seule leur présence compte
/// pour le temps restant (il apparaît au débranchement).
pub fn jeton(env: &str) -> String {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325; // FNV-1a
    for l in env.lines() {
        let (k, v) = l.split_once('=').unwrap_or((l, ""));
        let v = match k {
            "CPU_TEMP_C" | "CPU_MHZ" | "BATTERY_WATTS" => continue,
            "MINUTES_LEFT" if !v.is_empty() => "oui",
            _ => v,
        };
        for b in k.bytes().chain([b'=']).chain(v.bytes()).chain([b'\n']) {
            h = (h ^ b as u64).wrapping_mul(0x100_0000_01b3);
        }
    }
    format!("{:016x}", h)
}

pub struct Demande {
    pub jeton: String,
    /// joindre les applis les plus gourmandes (panneau Énergie)
    pub top: bool,
    /// session verrouillée : les mesures attendent
    pub pause: bool,
}

/// État de smokyd, quand il y a du nouveau. None : plus de lecteur.
pub fn etat(run_dir: &Path, root: &Path, d: &Demande) -> Option<String> {
    let (json, env) = (run_dir.join("state.json"), run_dir.join("state.env"));
    let guet = Guet::nouveau();
    let debut = Instant::now();
    let mut premier: Option<String> = None;
    loop {
        // state.env est écrit en dernier : quand il change, state.json est déjà à jour
        let arme = guet.armer(&env, FICHIER);
        let Ok(texte) = fs::read_to_string(&env) else {
            if d.jeton != ABSENT {
                return Some(format!("{}\n{{\"etat\":{{}}}}\n", ABSENT));
            }
            if !guet.attendre(Some(SANS_FICHIER)) {
                return None;
            }
            continue;
        };
        let j = jeton(&texte);
        let mut attente = if arme { None } else { Some(SANS_FICHIER) };
        let mut dire = j != d.jeton;
        if !dire && !d.pause && premier.as_ref().is_some_and(|p| *p != texte) {
            let periode = if texte.lines().any(|l| l == "ON_AC=1") { MESURES_SECTEUR } else { MESURES_BATTERIE };
            let reste = periode.saturating_sub(debut.elapsed());
            if !reste.is_zero() {
                attente = Some(reste);
            } else if ecran_allume(root) {
                dire = true;
            } // écran éteint : on se rendort jusqu'à la prochaine écriture de smokyd
        }
        if dire {
            let corps = fs::read_to_string(&json).unwrap_or_default();
            let corps = corps.trim();
            let corps = if corps.starts_with('{') && corps.ends_with('}') { corps } else { "{}" };
            let secteur = texte.lines().any(|l| l == "ON_AC=1");
            let applis = if d.top { top::si_du(secteur) } else { None };
            let applis = applis.map(|t| format!(",\"top\":{}", t)).unwrap_or_default();
            return Some(format!("{}\n{{\"etat\":{}{}}}\n", j, corps, applis));
        }
        premier.get_or_insert(texte);
        if !guet.attendre(attente) {
            return None;
        }
    }
}

/// Emploi du temps de SMOKY PLANNER (~/.local/share/smoky-planner/planner.json).
pub fn planner_json() -> PathBuf {
    let donnees = std::env::var_os("XDG_DATA_HOME").filter(|v| !v.is_empty()).map(PathBuf::from);
    donnees
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/share"))
        .join("smoky-planner/planner.json")
}

/// Contenu du fichier, quand il n'est plus celui du jeton (date, taille, numéro). None : plus de lecteur.
pub fn fichier(chemin: &Path, vu: &str) -> Option<String> {
    let guet = Guet::nouveau();
    loop {
        let arme = chemin.parent().is_some_and(|d| guet.armer(d, DOSSIER));
        let j = fs::metadata(chemin)
            .map(|m| format!("{}.{}-{}-{}", m.mtime(), m.mtime_nsec(), m.size(), m.ino()))
            .unwrap_or_else(|_| ABSENT.to_string());
        if j != vu {
            let corps = fs::read_to_string(chemin).ok().filter(|t| !t.trim().is_empty());
            return Some(format!("{}\n{}", j, corps.unwrap_or_else(|| "{}\n".into())));
        }
        if !guet.attendre(if arme { None } else { Some(SANS_PLANNER) }) {
            return None;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const ENV: &str = "MODE=SILENT\nON_AC=0\nBATTERY_PERCENT=78\nBATTERY_WATTS=8.0\nMINUTES_LEFT=300\nCPU_TEMP_C=46\nCPU_MHZ=900\n";

    #[test]
    fn jeton_ignore_les_mesures_et_suit_le_reste() {
        let j = jeton(ENV);
        assert_eq!(j, jeton(&ENV.replace("8.0", "9.1").replace("=300", "=250").replace("=46", "=61").replace("=900", "=4000")));
        for (a, b) in [("SILENT", "SECTEUR"), ("ON_AC=0", "ON_AC=1"), ("=78", "=77"), ("=300", "=")] {
            assert_ne!(j, jeton(&ENV.replace(a, b)), "{}", b);
        }
    }

    #[test]
    fn ecran_allume_ou_eteint() {
        let d = std::env::temp_dir().join(format!("smokyd-ecran-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        assert!(ecran_allume(&d)); // inconnu : on fait comme s'il était allumé
        for (nom, v) in [("card1-eDP-1", "Off\n"), ("card1-DP-1", "Off\n")] {
            fs::create_dir_all(d.join("sys/class/drm").join(nom)).unwrap();
            fs::write(d.join("sys/class/drm").join(nom).join("dpms"), v).unwrap();
        }
        fs::create_dir_all(d.join("sys/class/drm/card1")).unwrap();
        assert!(!ecran_allume(&d));
        fs::write(d.join("sys/class/drm/card1-DP-1/dpms"), "On\n").unwrap(); // écran externe seul
        assert!(ecran_allume(&d));
        let _ = fs::remove_dir_all(&d);
    }
}
