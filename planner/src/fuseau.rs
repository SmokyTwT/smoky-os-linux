//! Fuseau nommé d'un calendrier (« TZID=Europe/Paris ») : heure murale de là-bas → secondes depuis 1970. Lit les fichiers du système
//! (/usr/share/zoneinfo, RFC 8536), avec les mêmes choix que `zoneinfo` de Python quand l'heure est changée : une heure qui existe
//! deux fois est la première, une heure qui n'existe pas garde le décalage d'avant.

use smoky_session::temps::{civil, lire_jour};
use std::fs;
use std::path::Path;

const DOSSIER: &str = "/usr/share/zoneinfo";

pub struct Fuseau {
    /// (heure murale à partir de laquelle il s'applique, décalage)
    passages: Vec<(i64, i64)>,
    /// avant le premier passage
    avant: i64,
    apres: Apres,
}

enum Apres {
    Fixe(i64),
    /// Heure d'été chaque année : (hiver, été, début, fin)
    Regle(i64, i64, Regle, Regle),
}

struct Regle {
    jour: Jour,
    heure: i64,
}

enum Jour {
    /// mois, semaine (5 : la dernière), jour (0 : dimanche)
    Mois(i64, i64, i64),
    /// rang dans l'année ; vrai : sans jamais compter le 29 février
    Rang(i64, bool),
}

fn premier(annee: i64, mois: i64) -> Option<i64> {
    lire_jour(&format!("{annee:04}-{mois:02}-01"))
}

impl Regle {
    fn lire(t: &str) -> Option<Regle> {
        let (jour, heure) = t.split_once('/').map_or((t, "2"), |(j, h)| (j, h));
        let jour = if let Some(m) = jour.strip_prefix('M') {
            let v: Vec<i64> = m.split('.').map(|x| x.parse().ok()).collect::<Option<_>>()?;
            let [mois @ 1..=12, semaine @ 1..=5, j @ 0..=6] = v[..] else { return None };
            Jour::Mois(mois, semaine, j)
        } else {
            let sans_bissextile = jour.starts_with('J');
            Jour::Rang(jour.trim_start_matches('J').parse().ok().filter(|r| (0..=365).contains(r))?, sans_bissextile)
        };
        Some(Regle { jour, heure: delta(heure, 167)? })
    }

    fn en(&self, annee: i64) -> Option<i64> {
        let jour = match self.jour {
            Jour::Mois(m, semaine, voulu) => {
                let debut = premier(annee, m)?;
                // 1970-01-01 : un jeudi ; ici 0 = dimanche
                let mut j = debut + (voulu - (debut + 4)).rem_euclid(7) + (semaine - 1) * 7;
                if civil(j).1 != m {
                    j -= 7;
                }
                j
            }
            Jour::Rang(r, sans_bissextile) => {
                let debut = premier(annee, 1)?;
                let bissextile = civil(debut + 59).1 == 2;
                if sans_bissextile { debut + r - 1 + i64::from(r > 59 && bissextile) } else { debut + r }
            }
        };
        Some(jour * 86_400 + self.heure)
    }
}

/// « [+-]h[:mm[:ss]] » → secondes
fn delta(t: &str, max: i64) -> Option<i64> {
    let (signe, t) = match t.strip_prefix('-') {
        Some(t) => (-1, t),
        None => (1, t.strip_prefix('+').unwrap_or(t)),
    };
    let v: Vec<i64> = t.split(':').map(|x| x.parse().ok().filter(|v| *v >= 0)).collect::<Option<_>>()?;
    let (h, m, s) = (*v.first()?, v.get(1).copied().unwrap_or(0), v.get(2).copied().unwrap_or(0));
    (v.len() <= 3 && h <= max && m < 60 && s < 60).then_some(signe * (h * 3600 + m * 60 + s))
}

/// Règle POSIX de la fin du fichier : « CET-1CEST,M3.5.0,M10.5.0/3 ».
fn posix(t: &str) -> Option<Apres> {
    let mut parts = t.split(',');
    let noms = parts.next()?;
    let nom = |t: &str| -> usize {
        if t.starts_with('<') { t.find('>').map_or(0, |i| i + 1) } else { t.find(|c: char| !c.is_ascii_alphabetic()).unwrap_or(t.len()) }
    };
    let reste = &noms[nom(noms)..];
    let i = reste.find(|c: char| c.is_ascii_alphabetic() || c == '<').unwrap_or(reste.len());
    let hiver = -delta(&reste[..i], 24)?;
    let reste = &reste[i..];
    if reste.is_empty() {
        return Some(Apres::Fixe(hiver));
    }
    let ete = &reste[nom(reste)..];
    let ete = if ete.is_empty() { hiver + 3600 } else { -delta(ete, 24)? };
    Some(Apres::Regle(hiver, ete, Regle::lire(parts.next()?)?, Regle::lire(parts.next()?)?))
}

fn entier(b: &[u8]) -> i64 {
    let signe = if b[0] & 0x80 != 0 { -1i64 } else { 0 };
    b.iter().fold(signe, |v, x| (v << 8) | i64::from(*x))
}

impl Fuseau {
    /// None : nom inconnu, ou qui sortirait du dossier.
    pub fn nomme(nom: &str) -> Option<Fuseau> {
        if nom.split('/').any(|p| p.is_empty() || p == "." || p == "..") {
            return None;
        }
        Fuseau::lire(&fs::read(Path::new(DOSSIER).join(nom)).ok()?)
    }

    fn lire(d: &[u8]) -> Option<Fuseau> {
        // en-tête : « TZif », version, puis six nombres (isutcnt, isstdcnt, leapcnt, timecnt, typecnt, charcnt)
        let entete = |d: &[u8]| -> Option<[usize; 6]> {
            let e = d.get(..44)?;
            e.starts_with(b"TZif").then(|| std::array::from_fn(|i| entier(&e[20 + 4 * i..24 + 4 * i]).max(0) as usize))
        };
        let n = entete(d)?;
        let (d, n, mot) = if d[4] == 0 {
            (&d[44..], n, 4)
        } else {
            // la première partie, en 32 bits, est là pour les vieux programmes
            let suite = d.get(44 + n[3] * 5 + n[4] * 6 + n[5] + n[2] * 8 + n[1] + n[0]..)?;
            (suite.get(44..)?, entete(suite)?, 8)
        };
        let [_, _, _, passages, types, lettres] = n;
        let dates = d.get(..passages * mot)?;
        let genres = d.get(passages * mot..passages * (mot + 1))?;
        let types: Vec<(i64, bool)> =
            d.get(passages * (mot + 1)..passages * (mot + 1) + types * 6)?.chunks(6).map(|t| (entier(&t[..4]), t[4] != 0)).collect();
        let decalage = |g: u8| types.get(usize::from(g)).map(|t| t.0);
        let mut avant = types.first()?.0;
        let mut liste = Vec::with_capacity(passages);
        for (t, g) in dates.chunks(mot).zip(genres) {
            let nouveau = decalage(*g)?;
            liste.push((entier(t) + nouveau.max(avant), nouveau));
            avant = nouveau;
        }
        let apres = if mot == 8 {
            let pied = d.get(passages * (mot + 1) + types.len() * 6 + lettres + n[2] * 12 + n[1] + n[0]..)?;
            std::str::from_utf8(pied).ok()?.trim_matches('\n')
        } else {
            ""
        };
        let dernier = liste.last().map_or(types.last()?.0, |p| p.1);
        Some(Fuseau {
            avant: types.iter().find(|t| !t.1).map(|t| t.0).or(liste.first().map(|p| p.1))?,
            passages: liste,
            apres: if apres.is_empty() { Apres::Fixe(dernier) } else { posix(apres)? },
        })
    }

    /// `mur` : secondes de l'heure affichée là-bas, comme si elle était en UTC.
    pub fn instant(&self, mur: i64) -> i64 {
        let i = self.passages.partition_point(|p| p.0 <= mur);
        let decalage = match (i, self.passages.last()) {
            (0, Some(_)) => self.avant,
            (i, Some(d)) if i < self.passages.len() || mur == d.0 => self.passages[i - 1].1,
            _ => self.apres(mur),
        };
        mur - decalage
    }

    fn apres(&self, mur: i64) -> i64 {
        let (hiver, ete, debut, fin) = match &self.apres {
            Apres::Fixe(d) => return *d,
            Apres::Regle(h, e, d, f) => (*h, *e, d, f),
        };
        let annee = civil(mur.div_euclid(86_400)).0;
        let (Some(mut debut), Some(fin)) = (debut.en(annee), fin.en(annee)) else { return hiver };
        let mut fin = fin;
        // heure murale : le passage à l'heure d'été la fait sauter, celui à l'heure d'hiver la répète
        if ete < hiver { fin -= ete - hiver } else { debut += ete - hiver }
        let en_ete = if debut < fin { debut <= mur && mur < fin } else { !(fin <= mur && mur < debut) };
        if en_ete { ete } else { hiver }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smoky_session::temps::{Quand, SECONDE};

    #[test]
    fn heure_changee() {
        let p = Fuseau::nomme("Europe/Paris").unwrap();
        let s = |t: &str| Quand::locale(t).unwrap().0 / SECONDE;
        for (mur, utc) in [
            ("2026-01-15T08:00", "2026-01-15T07:00"),
            ("2026-07-15T08:00", "2026-07-15T06:00"),
            ("2026-03-29T02:30", "2026-03-29T01:30"), // n'existe pas : décalage d'avant
            ("2026-10-25T02:30", "2026-10-25T00:30"), // existe deux fois : la première
            ("2060-07-15T08:00", "2060-07-15T06:00"), // règle de fin de fichier
        ] {
            assert_eq!(p.instant(s(mur)), s(utc), "{mur}");
        }
        for faux in ["", "Paris", "../zoneinfo/Europe/Paris", "/etc/passwd", "Europe//Paris", "Europe", "tzdata.zi", "a\0b"] {
            assert!(Fuseau::nomme(faux).is_none(), "{faux}");
        }
    }
}
