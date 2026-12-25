//! Noms, tailles et dates tels qu'ils sont montrés. Un nom de fichier est une suite d'octets : rien ici ne sert à agir sur lui.

use smoky_socle::temps::{Jour, decalage_local, maintenant};
use std::ffi::OsStr;
use std::fmt::Write;
use std::os::unix::ffi::OsStrExt;

const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

/// Un caractère, ou un octet qui n'est pas de l'UTF-8
pub enum Signe {
    Lettre(char),
    Octet(u8),
}

pub fn signes(nom: &OsStr) -> impl Iterator<Item = Signe> + '_ {
    nom.as_bytes().utf8_chunks().flat_map(|m| m.valid().chars().map(Signe::Lettre).chain(m.invalid().iter().map(|o| Signe::Octet(*o))))
}

/// Caractères de contrôle, invisibles, ou qui changent le sens d'écriture (catégories Cc, Cf, Zl, Zp d'Unicode).
pub fn trompeur(c: char) -> bool {
    matches!(c as u32,
        0..=0x1F | 0x7F..=0x9F | 0xAD | 0x600..=0x605 | 0x61C | 0x6DD | 0x70F | 0x890..=0x891 | 0x8E2 | 0x180E | 0x200B..=0x200F
        | 0x2028..=0x202E | 0x2060..=0x2064 | 0x2066..=0x206F | 0xFEFF | 0xFFF9..=0xFFFB | 0x110BD | 0x110CD | 0x13430..=0x1343F
        | 0x1BCA0..=0x1BCA3 | 0x1D173..=0x1D17A | 0xE0001 | 0xE0020..=0xE007F)
}

/// Le nom à montrer. Ce qui trompe l'œil est écrit en clair : « photo‹U+202E›gpj.exe » au lieu de « photoexe.jpg ».
pub fn visible(nom: impl AsRef<OsStr>) -> String {
    let mut t = String::new();
    for s in signes(nom.as_ref()) {
        let _ = match s {
            Signe::Octet(o) => write!(t, "‹octet {o:02X}›"),
            Signe::Lettre('\n') => write!(t, "⏎"),
            // liants : persan, émojis composés
            Signe::Lettre(c) if trompeur(c) && !matches!(c, '\u{200c}' | '\u{200d}') => write!(t, "‹U+{:04X}›", c as u32),
            Signe::Lettre(c) => t.write_char(c),
        };
    }
    t
}

/// Sans majuscules, comme `str.casefold` : « STRASSE » et « straße » se valent.
pub fn plier(c: char) -> impl Iterator<Item = char> {
    let c = if c == 'ẞ' { 'ß' } else { c };
    let seul = matches!(c, 'ı' | '\u{13A0}'..='\u{13F5}' | '\u{13F8}'..='\u{13FD}' | '\u{AB70}'..='\u{ABBF}');
    let (a, b) = if seul { (Some(cherokee(c)), None) } else { (None, Some(c.to_uppercase().flat_map(char::to_lowercase))) };
    a.into_iter().chain(b.into_iter().flatten())
}

/// Le cherokee se plie vers les majuscules.
fn cherokee(c: char) -> char {
    match c {
        '\u{13F8}'..='\u{13FD}' => char::from_u32(c as u32 - 8).unwrap_or(c),
        '\u{AB70}'..='\u{ABBF}' => char::from_u32(c as u32 - 0xAB70 + 0x13A0).unwrap_or(c),
        _ => c,
    }
}

/// Clé de tri et de recherche. Un octet étranger garde sa place (U+DC80…, comme Python) : l'ordre est celui de l'ancienne appli.
pub fn cle(nom: &OsStr) -> Vec<u8> {
    let o = nom.as_bytes();
    if o.is_ascii() {
        return o.to_ascii_lowercase();
    }
    let mut v = Vec::with_capacity(o.len() + 8);
    for s in signes(nom) {
        match s {
            Signe::Lettre(c) => plier(c).for_each(|c| v.extend(c.encode_utf8(&mut [0; 4]).bytes())),
            Signe::Octet(o) => v.extend([0xED, 0xB0 | o >> 6, 0x80 | o & 0x3F]),
        }
    }
    v
}

/// « Éléments » → « elements » : pour trouver un nom en tapant ses premières lettres.
pub fn simplifier(t: &str) -> String {
    let plie: String = t.chars().flat_map(plier).collect::<String>().replace('œ', "oe").replace('æ', "ae");
    let nfkd = icu_normalizer::DecomposingNormalizerBorrowed::new_nfkd().normalize(&plie).into_owned();
    nfkd.chars().filter(|c| !trompeur(*c) && icu_normalizer::properties::CanonicalCombiningClassMapBorrowed::new().get_u8(*c) == 0).collect()
}

/// « 1,5 Mo »
pub fn taille(n: u64) -> String {
    if n < 1024 {
        return format!("{n} o");
    }
    let mut v = n as f64;
    for unite in ["Ko", "Mo", "Go", "To"] {
        v /= 1024.0;
        if v < 1024.0 || unite == "To" {
            return format!("{v:.1} {unite}").replace('.', ",").replace(",0 ", " ");
        }
    }
    unreachable!()
}

/// 1234567 → « 1 234 567 », espaces fines insécables
pub fn milliers(n: u64) -> String {
    let t = n.to_string();
    let mut r = String::new();
    for (i, c) in t.chars().enumerate() {
        if i > 0 && (t.len() - i).is_multiple_of(3) {
            r.push('\u{202f}');
        }
        r.push(c);
    }
    r
}

pub fn pluriel(n: u64, un: &str, plusieurs: &str) -> String {
    format!("{} {}", milliers(n), if n > 1 { plusieurs } else { un })
}

/// Le jour et les minutes depuis minuit, à l'heure du PC
pub fn heure_locale(secondes: i64) -> (Jour, i64) {
    let l = secondes + decalage_local(secondes.max(0) as u64).unwrap_or(0);
    (Jour::de_1970(l.div_euclid(86_400)), l.rem_euclid(86_400) / 60)
}

/// « aujourd'hui 14:05 », « hier 9:00 », « 3 déc. », « 3 déc. 2024 »
pub fn date(secondes: i64) -> String {
    date_vue_de(secondes, heure_locale(maintenant() as i64).0)
}

pub fn date_vue_de(secondes: i64, aujourdhui: Jour) -> String {
    let (j, m) = heure_locale(secondes);
    let mois = MOIS[j.mois as usize - 1];
    match aujourdhui.depuis_1970() - j.depuis_1970() {
        0 => format!("aujourd'hui {:02}:{:02}", m / 60, m % 60),
        1 => format!("hier {:02}:{:02}", m / 60, m % 60),
        _ if j.an == aujourdhui.an => format!("{} {mois}", j.jour),
        _ => format!("{} {mois} {}", j.jour, j.an),
    }
}

/// « jeudi 24 décembre 2026 à 14:05 »
pub fn date_longue(secondes: i64) -> String {
    const JOURS: [&str; 7] = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
    const MOIS: [&str; 12] =
        ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
    let (j, m) = heure_locale(secondes);
    let jour = if j.jour == 1 { "1er".into() } else { j.jour.to_string() };
    format!("{} {jour} {} {} à {:02}:{:02}", JOURS[j.semaine()], MOIS[j.mois as usize - 1], j.an, m / 60, m % 60)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn noms_montres() {
        assert_eq!(visible("Été ✓ مرحبا.pdf"), "Été ✓ مرحبا.pdf");
        assert_eq!(visible("photo\u{202e}gpj.exe"), "photo‹U+202E›gpj.exe");
        assert_eq!(visible("a\nb\u{1b}\u{ad}"), "a⏎b‹U+001B›‹U+00AD›");
        assert_eq!(visible(OsStr::from_bytes(b"r\xe9sum\xe9.pdf")), "r‹octet E9›sum‹octet E9›.pdf");
        assert_eq!(visible("👨\u{200d}👩"), "👨\u{200d}👩");
    }

    #[test]
    fn tailles_et_lettres() {
        for (n, t) in [(0, "0 o"), (1023, "1023 o"), (1024, "1 Ko"), (1536, "1,5 Ko"), (5 << 30, "5 Go"), (3 << 50, "3072 To")] {
            assert_eq!(taille(n), t);
        }
        assert_eq!(milliers(1_234_567), "1\u{202f}234\u{202f}567");
        assert_eq!((milliers(12).as_str(), milliers(123).as_str()), ("12", "123"));
        assert_eq!(simplifier("Éléments Œuvre ﬁn"), "elements oeuvre fin");
        assert_eq!(cle(OsStr::new("Straße ÉTÉ")), "strasse été".as_bytes());
    }
}
