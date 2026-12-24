//! Manette : pilote de jeu du noyau (`/dev/input/js*`), sans bibliothèque. Un fil qui dort dans `poll` ; il n'existe que
//! lorsque la fenêtre est devant.

use rustix::event::{PollFd, PollFlags, Timespec, poll};
use rustix::fs::{Mode, OFlags, inotify};
use rustix::fd::OwnedFd;
use std::collections::HashMap;
use std::path::PathBuf;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Geste {
    Haut,
    Bas,
    Gauche,
    Droite,
    Valider,
    Retour,
    PagePrecedente,
    PageSuivante,
}

/// Croix ou manche tenu : premier délai, puis répétition.
const TENU: Duration = Duration::from_millis(420);
const REPETE: Duration = Duration::from_millis(130);
/// Steam ajoute une manette virtuelle qui répète la vraie : le même geste venu d'ailleurs aussitôt après ne compte pas.
const DOUBLE: Duration = Duration::from_millis(70);
const SEUIL: i16 = 20_000;

/// Ce que dit une manette. Numéros du pilote `js`, les mêmes pour les manettes Xbox et PlayStation.
#[derive(Default)]
pub struct Lecteur {
    axes: HashMap<(usize, u8), Geste>,
    dernier: Option<(usize, Geste, Instant)>,
    tenu: Option<(Geste, Instant)>,
}

impl Lecteur {
    /// Un évènement de 8 octets : temps, valeur, genre, numéro.
    pub fn lire(&mut self, manette: usize, e: &[u8; 8], t: Instant) -> Option<Geste> {
        let valeur = i16::from_le_bytes([e[4], e[5]]);
        let g = match (e[6], e[7]) {
            (1, n) if valeur == 1 => match n {
                0 => Geste::Valider,
                1 => Geste::Retour,
                4 => Geste::PagePrecedente,
                5 => Geste::PageSuivante,
                _ => return None,
            },
            (2, n @ (0 | 1 | 6 | 7)) => {
                let g = match (n % 2 == 0, valeur) {
                    (true, v) if v < -SEUIL => Some(Geste::Gauche),
                    (true, v) if v > SEUIL => Some(Geste::Droite),
                    (false, v) if v < -SEUIL => Some(Geste::Haut),
                    (false, v) if v > SEUIL => Some(Geste::Bas),
                    _ => None,
                };
                let avant = match g {
                    Some(g) => self.axes.insert((manette, n), g),
                    None => self.axes.remove(&(manette, n)),
                };
                if g == avant {
                    return None;
                }
                self.tenu = g.map(|g| (g, t + TENU));
                g?
            }
            _ => return None, // état de départ (0x80), boutons sans usage
        };
        if self.dernier.is_some_and(|(m, d, quand)| m != manette && d == g && t.saturating_duration_since(quand) < DOUBLE) {
            return None;
        }
        self.dernier = Some((manette, g, t));
        Some(g)
    }

    /// Prochain réveil utile ; `None` : dormir jusqu'au prochain geste.
    fn attente(&self, t: Instant) -> Option<Duration> {
        self.tenu.map(|(_, quand)| quand.saturating_duration_since(t))
    }

    fn repeter(&mut self, t: Instant) -> Option<Geste> {
        let (g, quand) = self.tenu?;
        (t >= quand).then(|| {
            self.tenu = Some((g, t + REPETE));
            g
        })
    }

    fn debranchee(&mut self, manette: usize) {
        self.axes.retain(|(m, _), _| *m != manette);
        self.tenu = None;
    }
}

fn ouvrir(p: &str) -> Option<OwnedFd> {
    rustix::fs::open(p, OFlags::RDONLY | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty()).ok()
}

/// Écoute tant que cette valeur existe.
pub struct Manette(#[allow(dead_code)] OwnedFd);

impl Manette {
    pub fn ecouter(dossier: PathBuf, dire: impl Fn(Geste) + Send + 'static) -> Option<Manette> {
        let (fin, garde) = rustix::pipe::pipe_with(rustix::pipe::PipeFlags::CLOEXEC).ok()?;
        let veille = inotify::init(inotify::CreateFlags::CLOEXEC | inotify::CreateFlags::NONBLOCK).ok()?;
        // ATTRIB : l'accès n'est donné au compte qu'un instant après le branchement
        inotify::add_watch(&veille, &dossier, inotify::WatchFlags::CREATE | inotify::WatchFlags::ATTRIB).ok()?;
        std::thread::spawn(move || boucle(&dossier.to_string_lossy(), &fin, &veille, dire));
        Some(Manette(garde))
    }
}

fn boucle(dossier: &str, fin: &OwnedFd, veille: &OwnedFd, dire: impl Fn(Geste)) {
    let mut lecteur = Lecteur::default();
    let mut manettes: Vec<(usize, OwnedFd)> = Vec::new();
    let chercher = |m: &mut Vec<(usize, OwnedFd)>| {
        for n in 0..8 {
            if !m.iter().any(|(i, _)| *i == n)
                && let Some(f) = ouvrir(&format!("{dossier}/js{n}"))
            {
                m.push((n, f));
            }
        }
    };
    chercher(&mut manettes);
    loop {
        let (mut nouveau, mut parties) = (false, Vec::new());
        {
            let mut fds = vec![PollFd::new(fin, PollFlags::IN), PollFd::new(veille, PollFlags::IN)];
            fds.extend(manettes.iter().map(|(_, f)| PollFd::new(f, PollFlags::IN)));
            let delai = lecteur.attente(Instant::now()).and_then(|d| Timespec::try_from(d + Duration::from_millis(1)).ok());
            match poll(&mut fds, delai.as_ref()) {
                Err(rustix::io::Errno::INTR) => continue,
                Err(_) => return,
                Ok(_) => {}
            }
            if !fds[0].revents().is_empty() {
                return; // la fenêtre n'écoute plus
            }
            if !fds[1].revents().is_empty() {
                let mut b = [0u8; 4096];
                while rustix::io::read(veille, &mut b).is_ok_and(|n| n > 0) {}
                nouveau = true;
            }
            for (i, (n, f)) in manettes.iter().enumerate().filter(|(i, _)| !fds[i + 2].revents().is_empty()) {
                let mut e = [0u8; 8];
                loop {
                    match rustix::io::read(f, &mut e) {
                        Ok(8) => {
                            if let Some(g) = lecteur.lire(*n, &e, Instant::now()) {
                                dire(g);
                            }
                        }
                        Err(rustix::io::Errno::AGAIN | rustix::io::Errno::INTR) => break,
                        _ => {
                            parties.push(i); // débranchée
                            break;
                        }
                    }
                }
            }
        }
        for i in parties.into_iter().rev() {
            lecteur.debranchee(manettes.remove(i).0);
        }
        if nouveau {
            chercher(&mut manettes);
        }
        if let Some(g) = lecteur.repeter(Instant::now()) {
            dire(g);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn e(genre: u8, n: u8, v: i16) -> [u8; 8] {
        let v = v.to_le_bytes();
        [0, 0, 0, 0, v[0], v[1], genre, n]
    }

    #[test]
    fn gestes() {
        let t = Instant::now();
        let ms = |n| t + Duration::from_millis(n);
        let mut l = Lecteur::default();
        assert_eq!(l.lire(0, &e(1, 0, 1), t), Some(Geste::Valider));
        assert_eq!(l.lire(1, &e(1, 0, 1), ms(5)), None, "copie virtuelle de Steam");
        assert_eq!(l.lire(0, &e(1, 0, 0), ms(9)), None);
        assert_eq!(l.lire(0, &e(1, 0, 1), ms(30)), Some(Geste::Valider), "vrai double appui");
        assert_eq!(l.lire(0, &e(0x81, 0, 1), ms(40)), None, "état de départ");
        assert_eq!(l.lire(0, &e(2, 0, 9000), ms(50)), None);
        assert_eq!(l.attente(ms(50)), None, "manche au repos : aucun réveil");
        assert_eq!(l.lire(0, &e(2, 1, 32000), ms(60)), Some(Geste::Bas));
        assert_eq!(l.lire(0, &e(2, 1, 30000), ms(70)), None);
        assert_eq!(l.repeter(ms(100)), None);
        assert_eq!(l.repeter(ms(490)), Some(Geste::Bas));
        assert_eq!(l.repeter(ms(500)), None);
        assert_eq!(l.lire(0, &e(2, 1, 0), ms(510)), None);
        assert_eq!(l.attente(ms(510)), None);
        l.lire(0, &e(2, 6, -32767), ms(600));
        l.debranchee(0);
        assert_eq!(l.attente(ms(600)), None, "débranchée croix tenue : rien ne se répète");
    }
}
