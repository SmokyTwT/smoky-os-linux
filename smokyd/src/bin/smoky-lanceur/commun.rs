//! Ce que les lanceurs partagent : messages, fin de session pendant un travail, fichiers temporaires, commandes bornées.

use std::ffi::{CString, OsStr, OsString};
use std::fs::{self, File, OpenOptions};
use std::hash::{BuildHasher, Hasher};
use std::io::{self, Read};
use std::os::raw::{c_char, c_int};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::path::{Path, PathBuf};
use std::process::{exit, Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicI32, Ordering::SeqCst};
use std::time::Duration;

extern "C" {
    fn signal(sig: c_int, action: usize) -> usize;
    fn kill(pid: c_int, sig: c_int) -> c_int;
    fn wait(statut: *mut c_int) -> c_int;
    fn execv(chemin: *const c_char, args: *const *const c_char) -> c_int;
}

const SIGHUP: c_int = 1;
const SIGINT: c_int = 2;
const SIGPIPE: c_int = 13;
const SIGTERM: c_int = 15;
const SIGCHLD: c_int = 17;
const SIG_DFL: usize = 0;
const SIG_IGN: usize = 1;

static RECU: AtomicI32 = AtomicI32::new(0);
static ENFANTS: [AtomicI32; 2] = [AtomicI32::new(0), AtomicI32::new(0)];

/// « smoky-appli liste | head -1 » s'arrête sans message, et la fin d'une commande nous est toujours donnée.
pub fn signaux_ordinaires() {
    unsafe {
        signal(SIGPIPE, SIG_DFL);
        signal(SIGCHLD, SIG_DFL);
    }
}

/// Seulement des opérations permises dans un gestionnaire de signal : atomiques et kill(2).
extern "C" fn arret_demande(sig: c_int) {
    RECU.store(sig, SeqCst);
    for e in &ENFANTS {
        tuer(e.load(SeqCst));
    }
}

extern "C" fn rien(_: c_int) {}

pub fn tuer(pid: i32) {
    if pid > 0 {
        unsafe { kill(pid, SIGTERM) };
    }
}

/// Fermeture de session, Ctrl+C ou kill pendant un téléchargement : la commande en cours est arrêtée, puis le lanceur nettoie
/// et sort. Un signal ignoré par l'appelant (nohup) le reste.
pub fn surveiller_l_arret() {
    for s in [SIGHUP, SIGINT, SIGTERM] {
        unsafe {
            if signal(s, arret_demande as *const () as usize) == SIG_IGN {
                signal(s, SIG_IGN);
            }
        }
    }
}

pub fn ne_plus_surveiller() {
    for s in [SIGHUP, SIGINT, SIGTERM] {
        unsafe {
            if signal(s, SIG_DFL) == SIG_IGN {
                signal(s, SIG_IGN);
            }
        }
    }
}

/// Ctrl+C dans le terminal : pour le programme lancé, pas pour nous (il le reçoit normalement, lui).
pub fn laisser_ctrl_c_au_programme() {
    unsafe { signal(SIGINT, rien as *const () as usize) };
}

/// Code de sortie si un arrêt a été demandé (128 + signal, comme un shell).
pub fn arrete() -> Option<i32> {
    Some(RECU.load(SeqCst)).filter(|s| *s != 0).map(|s| 128 + s)
}

fn noter(place: usize, pid: i32) {
    ENFANTS[place].store(pid, SeqCst);
    if arrete().is_some() {
        tuer(pid); // signal arrivé entre le lancement et cette ligne
    }
}

/// Lance et attend ; un arrêt demandé pendant ce temps arrête aussi la commande.
pub fn executer(c: &mut Command) -> io::Result<ExitStatus> {
    let mut enfant = c.spawn()?;
    noter(0, enfant.id() as i32);
    let fin = enfant.wait();
    ENFANTS[0].store(0, SeqCst);
    fin
}

/// Deux commandes en même temps : attend l'une ou l'autre, sans réveil.
pub struct Duo(pub [i32; 2]);

impl Duo {
    pub fn nouveau(a: Child, b: Option<Child>) -> Duo {
        let pids = [a.id() as i32, b.map_or(0, |b| b.id() as i32)];
        noter(0, pids[0]);
        noter(1, pids[1]);
        Duo(pids)
    }

    /// Rang de la première finie et son résultat ; None quand il n'y a plus rien à attendre.
    pub fn attendre(&mut self) -> Option<(usize, ExitStatus)> {
        while self.0.iter().any(|p| *p > 0) {
            let mut statut = 0;
            let pid = unsafe { wait(&mut statut) };
            if pid < 0 {
                if io::Error::last_os_error().kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return None;
            }
            if let Some(i) = self.0.iter().position(|p| *p == pid) {
                self.0[i] = 0;
                ENFANTS[i].store(0, SeqCst);
                return Some((i, ExitStatus::from_raw(statut)));
            }
        }
        None
    }

    pub fn arreter(&mut self, rang: usize) {
        if self.0[rang] > 0 {
            tuer(self.0[rang]);
            while self.0[rang] > 0 && self.attendre().is_some() {}
        }
    }
}

/// Code de sortie d'une commande, 128 + signal si elle a été tuée.
pub fn code(s: ExitStatus) -> i32 {
    s.code().unwrap_or_else(|| 128 + s.signal().unwrap_or(0))
}

/// 127 : introuvable ; 126 : là, mais impossible à lancer.
pub fn code_erreur(e: &io::Error) -> i32 {
    if e.kind() == io::ErrorKind::NotFound { 127 } else { 126 }
}

/// Le lanceur devient ce programme : rien ne reste en mémoire.
pub fn remplacer(c: &mut Command) -> ! {
    let e = c.exec();
    eprintln!("{} : {}", c.get_program().to_string_lossy(), e);
    exit(code_erreur(&e))
}

/// Même chose pour un fichier téléchargé. Command::exec passe par execvp, qui donne à lire à /bin/sh un exécutable abîmé : jamais
/// ici.
pub fn remplacer_par_fichier(fichier: &Path, args: &[OsString]) -> ! {
    let c = |s: &OsStr| CString::new(s.as_bytes()).unwrap_or_default(); // un argument reçu n'a jamais d'octet nul
    let chemin = c(fichier.as_os_str());
    let textes: Vec<CString> = args.iter().map(|a| c(a)).collect();
    let mut argv = vec![chemin.as_ptr()];
    argv.extend(textes.iter().map(|t| t.as_ptr()));
    argv.push(std::ptr::null());
    unsafe { execv(chemin.as_ptr(), argv.as_ptr()) };
    let e = io::Error::last_os_error();
    eprintln!("{} : {}", fichier.display(), e);
    exit(code_erreur(&e))
}

/// Sortie d'une commande, attendue `delai` au plus (un réseau ou un disque muet ne bloque jamais le lanceur).
pub fn sortie(c: &mut Command, delai: Duration) -> Vec<u8> {
    let Ok(mut enfant) = c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() else { return vec![] };
    let mut tube = enfant.stdout.take().expect("sortie demandée");
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut t = Vec::new();
        let _ = tube.read_to_end(&mut t);
        let _ = tx.send(t);
    });
    match rx.recv_timeout(delai) {
        Ok(t) => {
            let _ = enfant.wait();
            t
        }
        Err(_) => {
            let _ = enfant.kill();
            let t = rx.recv_timeout(Duration::from_secs(1)).unwrap_or_default();
            let _ = enfant.try_wait(); // bloquée dans le noyau : on n'attend pas
            t
        }
    }
}

pub fn executable(p: &Path) -> bool {
    fs::metadata(p).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

pub fn dans_le_path(nom: &str) -> bool {
    std::env::var_os("PATH").is_some_and(|v| std::env::split_paths(&v).any(|d| executable(&d.join(nom))))
}

/// Variable présente et non vide.
pub fn variable(nom: &str) -> Option<OsString> {
    std::env::var_os(nom).filter(|v| !v.is_empty())
}

pub fn maison() -> PathBuf {
    match variable("HOME") {
        Some(h) => h.into(),
        None => {
            eprintln!("HOME n'est pas défini.");
            exit(1)
        }
    }
}

/// Notification ; sur la sortie d'erreur si elle est impossible, pour ne jamais échouer en silence.
pub fn dire(appli: &str, icone: &str, titre: &str, message: &str, grave: bool) {
    let mut c = Command::new("notify-send");
    c.args(["-a", appli, "-i", icone]);
    if grave {
        c.args(["-u", "critical"]);
    }
    c.args([titre, message]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    if !executer(&mut c).is_ok_and(|s| s.success()) {
        eprintln!("{} : {}", titre, message);
    }
}

/// Fichier temporaire au nom imprévisible, lisible par le compte seul (0600), effacé quand on n'en a plus besoin.
pub struct Temp {
    pub chemin: PathBuf,
}

impl Temp {
    pub fn creer(dossier: &Path, prefixe: &str) -> io::Result<(Temp, File)> {
        for _ in 0..100 {
            // clés tirées au hasard par le noyau pour chaque processus
            let hasard = std::collections::hash_map::RandomState::new().build_hasher().finish();
            let chemin = dossier.join(format!("{}{:016x}", prefixe, hasard));
            match OpenOptions::new().read(true).write(true).create_new(true).mode(0o600).open(&chemin) {
                Ok(f) => return Ok((Temp { chemin }, f)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
        Err(io::ErrorKind::AlreadyExists.into())
    }

    /// Rend le fichier exécutable, l'écrit vraiment sur le disque, puis le met en place d'un coup.
    pub fn installer(&self, cible: &Path) -> io::Result<()> {
        let f = File::open(&self.chemin)?;
        f.set_permissions(fs::Permissions::from_mode(0o755))?;
        f.sync_all()?;
        fs::rename(&self.chemin, cible)
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.chemin);
    }
}

/// curl vers un fichier : HTTPS seulement, redirections comprises, TLS 1.2 au moins, taille bornée.
pub fn curl(vers: &Path, url: &OsStr, octets_max: u64, muet: bool) -> Command {
    let mut c = Command::new("curl");
    c.arg(if muet { "-fsSL" } else { "-fL" });
    c.args(["--proto", "=https", "--proto-redir", "=https", "--tlsv1.2", "--retry", "3", "--connect-timeout", "20", "--max-filesize"]);
    c.arg(octets_max.to_string()).arg("-o").arg(vers).arg(url);
    c
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    #[test]
    fn sortie_bornee() {
        assert_eq!(sortie(Command::new("echo").arg("a"), Duration::from_secs(5)), b"a\n");
        assert_eq!(sortie(&mut Command::new("/nulle-part"), Duration::from_secs(5)), b"");
        let t = Instant::now();
        // ce qui est arrivé avant la limite est rendu, comme avec « timeout »
        assert_eq!(sortie(Command::new("sh").args(["-c", "echo a; exec sleep 20"]), Duration::from_millis(300)), b"a\n");
        assert!(t.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn temporaire_prive_unique_et_efface() {
        let (a, _) = Temp::creer(&std::env::temp_dir(), ".essai-lanceur.").unwrap();
        let (b, _) = Temp::creer(&std::env::temp_dir(), ".essai-lanceur.").unwrap();
        assert_ne!(a.chemin, b.chemin);
        assert_eq!(fs::metadata(&a.chemin).unwrap().permissions().mode() & 0o777, 0o600);
        let p = a.chemin.clone();
        drop(a);
        assert!(!p.exists() && b.chemin.exists());
    }

    #[test]
    fn codes_de_sortie_comme_un_shell() {
        assert_eq!(code(Command::new("sh").args(["-c", "exit 7"]).status().unwrap()), 7);
        assert_eq!(code(Command::new("sh").args(["-c", "kill -9 $$"]).status().unwrap()), 137);
        assert_eq!(code_erreur(&Command::new("/nulle-part").status().unwrap_err()), 127);
        assert_eq!(code_erreur(&Command::new("/").status().unwrap_err()), 126);
    }
}
