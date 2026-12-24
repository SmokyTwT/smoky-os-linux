//! Dates du calendrier et heure du PC, sans bibliothèque de plus.

use std::fmt;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Jour {
    pub an: i32,
    pub mois: u32,
    pub jour: u32,
}

/// « 2026-12-08 »
impl fmt::Display for Jour {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{:04}-{:02}-{:02}", self.an, self.mois, self.jour)
    }
}

pub fn jours_du_mois(an: i32, mois: u32) -> u32 {
    match mois {
        4 | 6 | 9 | 11 => 30,
        2 if an % 4 == 0 && (an % 100 != 0 || an % 400 == 0) => 29,
        2 => 28,
        _ => 31,
    }
}

impl Jour {
    /// `None` si ce jour n'existe pas (31/02).
    pub fn nouveau(an: i32, mois: u32, jour: u32) -> Option<Self> {
        let existe = (1..=9999).contains(&an) && (1..=12).contains(&mois) && (1..=jours_du_mois(an, mois)).contains(&jour);
        existe.then_some(Jour { an, mois, jour })
    }

    /// « 2026-12-08 » exactement
    pub fn lire(t: &str) -> Option<Self> {
        let b = t.as_bytes();
        if b.len() != 10 || b[4] != b'-' || b[7] != b'-' || !b.iter().enumerate().all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit()) {
            return None;
        }
        Self::nouveau(t[..4].parse().ok()?, t[5..7].parse().ok()?, t[8..].parse().ok()?)
    }

    /// Jours depuis le 1er janvier 1970 (H. Hinnant, « chrono-compatible low-level date algorithms »).
    pub fn depuis_1970(self) -> i64 {
        let an = self.an as i64 - (self.mois <= 2) as i64;
        let siecle = an.div_euclid(400);
        let reste = an.rem_euclid(400);
        let rang = (153 * ((self.mois as i64 + 9) % 12) + 2) / 5 + self.jour as i64 - 1;
        siecle * 146_097 + reste * 365 + reste / 4 - reste / 100 + rang - 719_468
    }

    pub fn de_1970(jours: i64) -> Self {
        let z = jours + 719_468;
        let siecle = z.div_euclid(146_097);
        let j = z.rem_euclid(146_097);
        let reste = (j - j / 1460 + j / 36_524 - j / 146_096) / 365;
        let rang = j - (365 * reste + reste / 4 - reste / 100);
        let m = (5 * rang + 2) / 153;
        let mois = if m < 10 { m + 3 } else { m - 9 };
        let an = reste + siecle * 400 + (mois <= 2) as i64;
        Jour { an: an as i32, mois: mois as u32, jour: (rang - (153 * m + 2) / 5 + 1) as u32 }
    }

    /// 0 : lundi
    pub fn semaine(self) -> usize {
        (self.depuis_1970() + 3).rem_euclid(7) as usize
    }

    /// Aujourd'hui, à l'heure du PC.
    pub fn aujourdhui() -> Self {
        let m = maintenant();
        Self::de_1970((m as i64 + decalage_local(m).unwrap_or(0)).div_euclid(86_400))
    }
}

/// Secondes depuis 1970
pub fn maintenant() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs())
}

/// « 20261224-153002 », à l'heure du PC : nom d'un fichier mis de côté
pub fn horodatage() -> String {
    let m = maintenant();
    let local = m as i64 + decalage_local(m).unwrap_or(0);
    let (j, s) = (Jour::de_1970(local.div_euclid(86_400)), local.rem_euclid(86_400));
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}", j.an, j.mois, j.jour, s / 3600, s / 60 % 60, s % 60)
}

/// Décalage de l'heure locale, lu dans `/etc/localtime` (format TZif, partie 64 bits).
pub fn decalage_local(m: u64) -> Option<i64> {
    let f = std::fs::read("/etc/localtime").ok()?;
    let n = |d: usize| Some(u32::from_be_bytes(f.get(d..d + 4)?.try_into().ok()?) as usize);
    if f.get(..4)? != b"TZif" || *f.get(4)? < b'2' {
        return None;
    }
    let tailles = |d: usize| Some([n(d + 20)?, n(d + 24)?, n(d + 28)?, n(d + 32)?, n(d + 36)?, n(d + 40)?]);
    let [isut, isstd, secondes, transitions, genres, noms] = tailles(0)?;
    let d = 44 + transitions * 5 + genres * 6 + noms + secondes * 8 + isstd + isut;
    let [_, _, _, transitions, ..] = tailles(d)?;
    let dates = d + 44;
    let date = |i: usize| Some(i64::from_be_bytes(f.get(dates + i * 8..dates + i * 8 + 8)?.try_into().ok()?));
    let i = (0..transitions).take_while(|i| date(*i).is_some_and(|t| t <= m as i64)).last();
    let genre = i.and_then(|i| f.get(dates + transitions * 8 + i)).copied().unwrap_or(0) as usize;
    n(dates + transitions * 9 + genre * 6).map(|v| v as u32 as i32 as i64)
}

#[test]
fn calendrier() {
    let mut j = Jour { an: 1899, mois: 12, jour: 31 };
    for n in j.depuis_1970()..80_000 {
        assert_eq!((Jour::de_1970(n), j.depuis_1970()), (j, n));
        j = Jour::nouveau(j.an, j.mois, j.jour + 1)
            .or(Jour::nouveau(j.an, j.mois + 1, 1))
            .unwrap_or(Jour { an: j.an + 1, mois: 1, jour: 1 });
    }
    assert_eq!(Jour::lire("2026-12-24").unwrap().semaine(), 3); // jeudi
    for faux in ["2026-02-29", "2026-13-01", "2026-1-01", "20261224", "2026-12-24T", "+026-12-24", "é026-12-4", ""] {
        assert_eq!(Jour::lire(faux), None, "{faux}");
    }
}
