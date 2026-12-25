//! Dates et heures locales sans fuseau, comme SMOKY PLANNER les enregistre (« 2026-12-07T08:00 »), et horloges du système.

use std::fmt::Write;

pub const SECONDE: i64 = 1_000_000;
pub const MINUTE: i64 = 60 * SECONDE;
pub const HEURE: i64 = 60 * MINUTE;
pub const JOUR: i64 = 24 * HEURE;
/// Du 1er janvier de l'an 1 au 31 décembre 9999 : au-delà, une date est une erreur de saisie ou d'import.
const JOUR_MIN: i64 = -719_162;
const JOUR_MAX: i64 = 2_932_896;

/// Date et heure murales, en microsecondes depuis le 1er janvier 1970 (heure locale, sans fuseau).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Quand(pub i64);

/// Jours depuis le 1er janvier 1970 (calendrier grégorien, algorithme « days_from_civil » de Howard Hinnant).
fn jours(a: i64, m: i64, j: i64) -> i64 {
    let a = if m <= 2 { a - 1 } else { a };
    let ere = a.div_euclid(400);
    let an = a - ere * 400;
    let jour_an = (153 * (m + if m > 2 { -3 } else { 9 }) + 2) / 5 + j - 1;
    ere * 146_097 + an * 365 + an / 4 - an / 100 + jour_an - 719_468
}

/// (année, mois, jour) d'un nombre de jours : l'inverse de `jours`.
pub fn civil(z: i64) -> (i64, i64, i64) {
    let z = z + 719_468;
    let ere = z.div_euclid(146_097);
    let r = z - ere * 146_097;
    let an = (r - r / 1460 + r / 36_524 - r / 146_096) / 365;
    let jour_an = r - (365 * an + an / 4 - an / 100);
    let mp = (5 * jour_an + 2) / 153;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (ere * 400 + an + i64::from(m <= 2), m, jour_an - (153 * mp + 2) / 5 + 1)
}

fn chiffres(t: &str, n: usize) -> Option<i64> {
    (t.len() == n && t.bytes().all(|c| c.is_ascii_digit())).then(|| t.parse().ok()).flatten()
}

/// « 2026-12-07 » ou « 20261207 » → jours depuis 1970.
pub fn lire_jour(t: &str) -> Option<i64> {
    let (a, m, j) = match t.len() {
        10 if t.is_ascii() && &t[4..5] == "-" && &t[7..8] == "-" => (&t[..4], &t[5..7], &t[8..]),
        8 if t.is_ascii() => (&t[..4], &t[4..6], &t[6..]),
        _ => return None,
    };
    let (a, m, j) = (chiffres(a, 4)?, chiffres(m, 2)?, chiffres(j, 2)?);
    if a < 1 || !(1..=12).contains(&m) || j < 1 {
        return None;
    }
    let z = jours(a, m, j);
    (civil(z) == (a, m, j)).then_some(z)        // 30 février
}

/// « 08:00 », « 08:00:30 », « 08:00:30.250000 » (ou sans « : ») → microsecondes depuis minuit.
fn lire_heure(t: &str) -> Option<i64> {
    if !t.is_ascii() {
        return None;
    }
    let (hms, fraction) = match t.find(['.', ',']) {
        Some(i) => (&t[..i], Some(&t[i + 1..])),
        None => (t, None),
    };
    let parties: Vec<&str> = if hms.contains(':') {
        hms.split(':').collect()
    } else {
        (hms.len() % 2 == 0).then(|| (0..hms.len()).step_by(2).map(|i| &hms[i..i + 2]).collect())?
    };
    if parties.is_empty() || parties.len() > 3 || (fraction.is_some() && parties.len() != 3) {
        return None;
    }
    let mut v = [0; 3];
    for (x, p) in v.iter_mut().zip(&parties) {
        *x = chiffres(p, 2)?;
    }
    let micro = match fraction {
        Some(f) if !f.is_empty() && f.bytes().all(|c| c.is_ascii_digit()) => format!("{f:0<6}")[..6].parse().ok()?,
        Some(_) => return None,
        None => 0,
    };
    (v[0] < 24 && v[1] < 60 && v[2] < 60).then_some(v[0] * HEURE + v[1] * MINUTE + v[2] * SECONDE + micro)
}

impl Quand {
    /// Date ISO : l'heure murale, et le décalage avec UTC (µs) s'il est écrit. None si ce n'est pas une date.
    pub fn lire(t: &str) -> Option<(Quand, Option<i64>)> {
        let n = if t.as_bytes().get(4) == Some(&b'-') { 10 } else { 8 };
        let jour = lire_jour(t.get(..n)?)?;
        let reste = &t[n..];
        if reste.is_empty() {
            return Some((Quand(jour * JOUR), None));
        }
        let mut c = reste.chars();
        c.next()?;                               // « T » ou une espace
        let heure = c.as_str();
        let (heure, decalage) = match heure.find(['Z', '+', '-']) {
            None => (heure, None),
            Some(i) if heure[i..].starts_with('Z') => (&heure[..i], (heure.len() == i + 1).then_some(0).map(Some)?),
            Some(i) => {
                let d = lire_heure(&heure[i + 1..])?;
                (&heure[..i], Some(if heure[i..].starts_with('-') { -d } else { d }))
            }
        };
        Some((Quand(jour * JOUR + lire_heure(heure)?), decalage))
    }

    /// Date ISO sans fuseau, comme Planner les écrit ; None avec un fuseau.
    pub fn locale(t: &str) -> Option<Quand> {
        Quand::lire(t).and_then(|(q, d)| d.is_none().then_some(q))
    }

    pub fn du_jour(jour: i64, heure: i64) -> Quand {
        Quand(jour * JOUR + heure * HEURE)
    }

    /// Décalée ; None hors du calendrier.
    pub fn plus(self, micro: i64) -> Option<Quand> {
        let q = Quand(self.0.checked_add(micro)?);
        (JOUR_MIN..=JOUR_MAX).contains(&q.jour()).then_some(q)
    }

    pub fn jour(self) -> i64 {
        self.0.div_euclid(JOUR)
    }
    pub fn heure(self) -> i64 {
        self.0.rem_euclid(JOUR) / HEURE
    }
    pub fn minute(self) -> i64 {
        self.0.rem_euclid(HEURE) / MINUTE
    }
    /// 0 = lundi
    pub fn jour_semaine(self) -> usize {
        (self.jour() + 3).rem_euclid(7) as usize
    }

    /// « 2026-12-07T08:00:00 » ; les microsecondes seulement s'il y en a.
    pub fn iso(self) -> String {
        let r = self.0.rem_euclid(MINUTE);
        let mut t = format!("{}T{:02}:{:02}:{:02}", iso_jour(self.jour()), self.heure(), self.minute(), r / SECONDE);
        if r % SECONDE != 0 {
            let _ = write!(t, ".{:06}", r % SECONDE);
        }
        t
    }

    /// L'instant (secondes depuis 1970, UTC) de cette heure murale, changement d'heure compris.
    pub fn instant(self) -> f64 {
        let (a, m, j) = civil(self.jour());
        // SAFETY : tm est une structure de nombres (zéros valides), mktime la lit et la complète.
        let s = unsafe {
            let mut tm: libc::tm = std::mem::zeroed();
            tm.tm_year = (a - 1900) as i32;
            tm.tm_mon = (m - 1) as i32;
            tm.tm_mday = j as i32;
            tm.tm_hour = self.heure() as i32;
            tm.tm_min = self.minute() as i32;
            tm.tm_sec = (self.0.rem_euclid(MINUTE) / SECONDE) as i32;
            tm.tm_isdst = -1;
            libc::mktime(&mut tm)
        };
        s as f64 + self.0.rem_euclid(SECONDE) as f64 / 1e6
    }
}

/// « 2026-12-07 »
pub fn iso_jour(jour: i64) -> String {
    let (a, m, j) = civil(jour);
    format!("{a:04}-{m:02}-{j:02}")
}

unsafe extern "C" {
    fn tzset();
}

/// Heure locale d'un instant, et son décalage avec UTC (s). Le fuseau est relu : un service déjà lancé garderait sinon celui
/// de son démarrage.
fn decomposer(unix: i64) -> (Quand, i64, String) {
    // SAFETY : tzset ne prend rien ; localtime_r écrit dans tm ; tm_zone est une chaîne du système, lue tout de suite.
    unsafe {
        tzset();
        let mut tm: libc::tm = std::mem::zeroed();
        libc::localtime_r(&unix, &mut tm);
        let nom = if tm.tm_zone.is_null() { String::new() } else { std::ffi::CStr::from_ptr(tm.tm_zone).to_string_lossy().into_owned() };
        (Quand((unix + tm.tm_gmtoff) * SECONDE), tm.tm_gmtoff, nom)
    }
}

/// Heure locale d'un instant (secondes depuis 1970), changement d'heure compris.
pub fn locale_de(unix: i64) -> Quand {
    decomposer(unix).0
}

fn horloge(laquelle: libc::clockid_t) -> f64 {
    let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY : t est une structure valide, écrite par l'appel.
    unsafe { libc::clock_gettime(laquelle, &mut t) };
    t.tv_sec as f64 + t.tv_nsec as f64 / 1e9
}

/// Secondes depuis le démarrage, sans compter la veille.
pub fn monotone() -> f64 {
    horloge(libc::CLOCK_MONOTONIC)
}

/// Secondes depuis 1970.
pub fn unix() -> f64 {
    horloge(libc::CLOCK_REALTIME)
}

/// Heure locale, à la microseconde.
pub fn maintenant() -> Quand {
    let t = unix();
    Quand(decomposer(t.floor() as i64).0.0 + ((t - t.floor()) * 1e6) as i64)
}

/// Instant présent avec son décalage : « 2026-12-24T10:00:00+01:00 ».
pub fn iso_avec_fuseau() -> String {
    let (q, d, _) = decomposer(unix() as i64);
    let (signe, a) = (if d < 0 { '-' } else { '+' }, d.abs());
    format!("{}{signe}{:02}:{:02}", q.iso(), a / 3600, a % 3600 / 60)
}

/// Heure locale d'une date ISO ; sans fuseau, elle est déjà locale.
pub fn heure_locale(iso: &str) -> Option<Quand> {
    let (q, d) = Quand::lire(iso)?;
    Some(d.map_or(q, |d| decomposer((q.0 - d).div_euclid(SECONDE)).0))
}

/// Jour local d'une date ISO.
pub fn jour_local(iso: &str) -> Option<i64> {
    heure_locale(iso).map(Quand::jour)
}

/// Fuseau du PC sans l'heure d'été, tel qu'il est gardé dans semaine.json : « -3600 CET/CEST » (toute l'année).
pub fn fuseau() -> String {
    const AN: i64 = (365 * 24 + 6) * 3600;
    let t = (unix() as i64) / AN * AN;
    let (hiver, ete) = (decomposer(t), decomposer(t + AN / 2));
    let (a, b) = if -hiver.1 < -ete.1 { (ete, hiver) } else { (hiver, ete) };        // hémisphère sud : l'été est en janvier
    format!("{} {}/{}", -a.1, a.2, b.2)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn calendrier() {
        for z in (JOUR_MIN..=JOUR_MAX).step_by(97) {
            let (a, m, j) = civil(z);
            assert_eq!(jours(a, m, j), z);
        }
        assert_eq!((civil(JOUR_MIN), civil(JOUR_MAX)), ((1, 1, 1), (9999, 12, 31)));
        assert_eq!(Quand::locale("2026-12-24").unwrap().jour_semaine(), 3);
    }

    #[test]
    fn lecture_et_ecriture() {
        for t in ["2026-12-07T08:00:00", "2026-02-28T23:59:59.000250"] {
            assert_eq!(Quand::locale(t).unwrap().iso(), t);
        }
        assert_eq!(Quand::locale("2026-12-07T08:00"), Quand::locale("20261207T080000"));
        assert_eq!(Quand::lire("2026-12-07T08:00:00+01:00").unwrap().1, Some(HEURE));
        assert_eq!(Quand::lire("2026-12-07 08:00Z").unwrap().1, Some(0));
        for t in ["", "?", "2026-02-30", "2026-12-07T24:00", "2026-12-07T8:00", "2026-12-07T", "0000-01-01", "2026-12-07T08:00+", "é026-12-07"] {
            assert_eq!(Quand::lire(t), None, "{t}");
        }
        assert_eq!(Quand::locale("9999-12-31T23:59").unwrap().plus(MINUTE), None);
    }
}
