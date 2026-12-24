//! Lecture de JSON (sortie de kscreen-doctor, state.json) : juste ce qu'il faut aux commandes des widgets, sans dépendance.
//! Un nombre garde son texte d'origine : une date en nanosecondes ne tient pas exactement dans un f64.

use std::collections::BTreeMap;

/// Au-delà, le texte est refusé : un fichier abîmé ne doit pas épuiser la pile.
const PROFONDEUR_MAX: u32 = 64;

#[derive(Debug, Clone, PartialEq)]
pub enum Val {
    Nul,
    Bool(bool),
    Nombre(String),
    Texte(String),
    Liste(Vec<Val>),
    Objet(BTreeMap<String, Val>),
}

impl Val {
    /// Valeur d'une clé ; None si elle manque, si elle vaut null, ou si ce n'est pas un objet.
    pub fn get(&self, cle: &str) -> Option<&Val> {
        match self {
            Val::Objet(o) => o.get(cle).filter(|v| **v != Val::Nul),
            _ => None,
        }
    }
    pub fn texte(&self) -> Option<&str> {
        if let Val::Texte(t) = self { Some(t) } else { None }
    }
    pub fn nombre(&self) -> Option<f64> {
        if let Val::Nombre(n) = self { n.parse().ok().filter(|v: &f64| v.is_finite()) } else { None }
    }
    pub fn vrai(&self) -> bool {
        *self == Val::Bool(true)
    }
    pub fn liste(&self) -> &[Val] {
        if let Val::Liste(l) = self { l } else { &[] }
    }
}

/// Le texte entier en une valeur ; None au moindre écart.
pub fn lire(texte: &str) -> Option<Val> {
    let mut l = Lecteur { t: texte, i: 0 };
    let v = l.valeur(0)?;
    l.blancs();
    (l.i == texte.len()).then_some(v)
}

struct Lecteur<'a> {
    t: &'a str,
    i: usize,
}

impl Lecteur<'_> {
    fn octet(&self) -> Option<u8> {
        self.t.as_bytes().get(self.i).copied()
    }
    fn blancs(&mut self) {
        while matches!(self.octet(), Some(b' ' | b'\n' | b'\r' | b'\t')) {
            self.i += 1;
        }
    }
    fn prend(&mut self, mot: &str) -> bool {
        let oui = self.t.as_bytes()[self.i..].starts_with(mot.as_bytes());
        if oui {
            self.i += mot.len();
        }
        oui
    }
    /// Après un élément : true s'il y en a un autre, false à la fin.
    fn suite(&mut self, fin: &str) -> Option<bool> {
        self.blancs();
        if self.prend(",") { Some(true) } else if self.prend(fin) { Some(false) } else { None }
    }

    fn valeur(&mut self, profondeur: u32) -> Option<Val> {
        if profondeur > PROFONDEUR_MAX {
            return None;
        }
        self.blancs();
        match self.octet()? {
            b'{' => {
                self.i += 1;
                let mut o = BTreeMap::new();
                self.blancs();
                if self.prend("}") {
                    return Some(Val::Objet(o));
                }
                loop {
                    self.blancs();
                    let cle = self.chaine()?;
                    self.blancs();
                    if !self.prend(":") {
                        return None;
                    }
                    o.insert(cle, self.valeur(profondeur + 1)?);
                    if !self.suite("}")? {
                        return Some(Val::Objet(o));
                    }
                }
            }
            b'[' => {
                self.i += 1;
                let mut l = Vec::new();
                self.blancs();
                if self.prend("]") {
                    return Some(Val::Liste(l));
                }
                loop {
                    l.push(self.valeur(profondeur + 1)?);
                    if !self.suite("]")? {
                        return Some(Val::Liste(l));
                    }
                }
            }
            b'"' => self.chaine().map(Val::Texte),
            b't' => self.prend("true").then_some(Val::Bool(true)),
            b'f' => self.prend("false").then_some(Val::Bool(false)),
            b'n' => self.prend("null").then_some(Val::Nul),
            _ => {
                let debut = self.i;
                while matches!(self.octet(), Some(b'0'..=b'9' | b'-' | b'+' | b'.' | b'e' | b'E')) {
                    self.i += 1;
                }
                let n = &self.t[debut..self.i];
                (!n.starts_with('+') && n.parse::<f64>().is_ok()).then(|| Val::Nombre(n.to_string()))
            }
        }
    }

    fn hexa(&mut self) -> Option<u32> {
        let h = self.t.get(self.i..self.i + 4).filter(|h| h.bytes().all(|c| c.is_ascii_hexdigit()))?;
        self.i += 4;
        u32::from_str_radix(h, 16).ok()
    }

    fn chaine(&mut self) -> Option<String> {
        if !self.prend("\"") {
            return None;
        }
        let mut s = String::new();
        loop {
            let c = self.t[self.i..].chars().next()?;
            self.i += c.len_utf8();
            match c {
                '"' => return Some(s),
                '\\' => {
                    let e = self.octet()?;
                    self.i += 1;
                    s.push(match e {
                        b'"' | b'\\' | b'/' => e as char,
                        b'n' => '\n',
                        b'r' => '\r',
                        b't' => '\t',
                        b'b' => '\u{8}',
                        b'f' => '\u{c}',
                        b'u' => {
                            let mut n = self.hexa()?;
                            if (0xD800..0xDC00).contains(&n) && self.prend("\\u") {
                                let bas = self.hexa()?;
                                n = 0x10000 + ((n - 0xD800) << 10) + bas.checked_sub(0xDC00).filter(|b| *b < 0x400)?;
                            }
                            char::from_u32(n).unwrap_or('\u{FFFD}')
                        }
                        _ => return None,
                    });
                }
                c if (c as u32) < 0x20 => return None,
                c => s.push(c),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn valeurs() {
        let v = lire(" {\"a\": [1, -2.5e1, true, null, {}, []], \"é\\n\\u00e9\\ud83d\\ude00\\/\" : \"x\\\"y\", \"d\": 1766500000123456789} ").unwrap();
        let a = v.get("a").unwrap().liste();
        assert_eq!((a.len(), a[1].nombre(), a[2].vrai()), (6, Some(-25.0), true));
        assert_eq!(v.get("é\né😀/").unwrap().texte(), Some("x\"y"));
        assert_eq!(v.get("d"), Some(&Val::Nombre("1766500000123456789".into())));
        assert_eq!(lire("{\"a\":null}").unwrap().get("a"), None);
        assert_eq!(v.get("absent"), None);
    }

    #[test]
    fn texte_abime_refuse_sans_planter() {
        let entier = "{\"é\":[1,\"\\u00e9\\ud83d\\ude00\",{\"b\":false}]}";
        for n in (0..entier.len()).filter(|n| entier.is_char_boundary(*n)) {
            assert_eq!(lire(&entier[..n]), None, "coupé à {n}");
        }
        for mauvais in ["{} x", "[1,]", "{\"a\" 1}", "\"\\x\"", "\"\\u12é4\"", "nul", "+1", "-", "\"\\ud83d\\u0041\"", "\"a\nb\"", "é"] {
            assert_eq!(lire(mauvais), None, "{mauvais}");
        }
        assert_eq!(lire(&"[".repeat(100_000)), None);
    }
}
