//! Fichiers de Steam : texte (`"clé" "valeur"`, `"clé" { … }`) et binaire (jeux ajoutés à la main, `shortcuts.vdf`).
//! Steam peut être en train de les écrire : un fichier coupé rend ce qui a été lu, sans erreur ni boucle.

/// Au-delà, le reste est ignoré : un fichier abîmé ne doit pas épuiser la pile.
const PROFONDEUR_MAX: usize = 32;
const NOEUDS_MAX: usize = 400_000;

#[derive(Debug, Clone, PartialEq)]
pub enum Valeur {
    Texte(String),
    Entier(u32),
    Bloc(Bloc),
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Bloc(pub Vec<(String, Valeur)>);

impl Bloc {
    /// Steam ne s'accorde pas avec lui-même sur les majuscules.
    pub fn get(&self, cle: &str) -> Option<&Valeur> {
        self.0.iter().find(|(k, _)| k.eq_ignore_ascii_case(cle)).map(|(_, v)| v)
    }
    pub fn bloc(&self, cle: &str) -> Option<&Bloc> {
        if let Some(Valeur::Bloc(b)) = self.get(cle) { Some(b) } else { None }
    }
    pub fn chemin(&self, cles: &[&str]) -> Option<&Bloc> {
        cles.iter().try_fold(self, |b, c| b.bloc(c))
    }
    pub fn texte(&self, cle: &str) -> Option<&str> {
        if let Some(Valeur::Texte(t)) = self.get(cle) { Some(t) } else { None }
    }
    pub fn nombre(&self, cle: &str) -> Option<u64> {
        match self.get(cle)? {
            Valeur::Texte(t) => t.trim().parse().ok(),
            Valeur::Entier(n) => Some(*n as u64),
            Valeur::Bloc(_) => None,
        }
    }
    pub fn blocs(&self) -> impl Iterator<Item = (&str, &Bloc)> {
        self.0.iter().filter_map(|(k, v)| if let Valeur::Bloc(b) = v { Some((k.as_str(), b)) } else { None })
    }
}

/// Blocs ouverts, du plus grand au plus petit.
struct Pile {
    ouverts: Vec<(String, Bloc)>,
    noeuds: usize,
}

impl Pile {
    fn nouvelle() -> Pile {
        Pile { ouverts: vec![(String::new(), Bloc::default())], noeuds: 0 }
    }
    fn poser(&mut self, cle: String, v: Valeur) -> bool {
        self.noeuds += 1;
        if let Some((_, b)) = self.ouverts.last_mut() {
            b.0.push((cle, v));
        }
        self.noeuds < NOEUDS_MAX
    }
    fn ouvrir(&mut self, cle: String) -> bool {
        self.ouverts.push((cle, Bloc::default()));
        self.ouverts.len() <= PROFONDEUR_MAX
    }
    /// Faux : rien à fermer.
    fn fermer(&mut self) -> bool {
        if self.ouverts.len() < 2 {
            return false;
        }
        let (cle, b) = self.ouverts.pop().unwrap();
        self.poser(cle, Valeur::Bloc(b))
    }
    fn finir(mut self) -> Bloc {
        while self.fermer() {}
        self.ouverts.swap_remove(0).1
    }
}

enum Jeton {
    Texte(String),
    Ouvre,
    Ferme,
}

struct Jetons<'a>(std::iter::Peekable<std::str::Chars<'a>>);

impl Iterator for Jetons<'_> {
    type Item = Jeton;
    fn next(&mut self) -> Option<Jeton> {
        loop {
            match self.0.next()? {
                '{' => return Some(Jeton::Ouvre),
                '}' => return Some(Jeton::Ferme),
                '"' => {
                    let mut s = String::new();
                    loop {
                        match self.0.next()? {
                            '"' => return Some(Jeton::Texte(s)),
                            '\\' => s.push(match self.0.next()? {
                                'n' => '\n',
                                't' => '\t',
                                c => c,
                            }),
                            c => s.push(c),
                        }
                    }
                }
                '/' if self.0.peek() == Some(&'/') => while self.0.next()? != '\n' {},
                '[' => while self.0.next()? != ']' {}, // condition de plateforme
                c if c.is_whitespace() => {}
                c => {
                    // mot sans guillemets
                    let mut s = String::from(c);
                    while let Some(c) = self.0.next_if(|c| !c.is_whitespace() && !matches!(c, '{' | '}' | '"')) {
                        s.push(c);
                    }
                    return Some(Jeton::Texte(s));
                }
            }
        }
    }
}

pub fn lire(texte: &str) -> Bloc {
    let mut pile = Pile::nouvelle();
    let mut cle: Option<String> = None;
    for j in Jetons(texte.chars().peekable()) {
        let suite = match j {
            Jeton::Texte(t) => match cle.take() {
                None => {
                    cle = Some(t);
                    true
                }
                Some(k) => pile.poser(k, Valeur::Texte(t)),
            },
            Jeton::Ouvre => pile.ouvrir(cle.take().unwrap_or_default()),
            Jeton::Ferme => {
                cle = None;
                pile.fermer()
            }
        };
        if !suite {
            break;
        }
    }
    pile.finir()
}

pub fn lire_binaire(octets: &[u8]) -> Bloc {
    fn texte<'a>(r: &mut &'a [u8]) -> Option<&'a [u8]> {
        let n = r.iter().position(|b| *b == 0)?;
        let t = &r[..n];
        *r = &r[n + 1..];
        Some(t)
    }
    let propre = |t: &[u8]| String::from_utf8_lossy(t).into_owned();
    let mut pile = Pile::nouvelle();
    let mut r = octets;
    while let Some((genre, reste)) = r.split_first() {
        r = reste;
        if *genre == 8 {
            if !pile.fermer() {
                break;
            }
            continue;
        }
        let Some(cle) = texte(&mut r).map(propre) else { break };
        let suite = match genre {
            0 => pile.ouvrir(cle),
            1 => match texte(&mut r) {
                Some(t) => pile.poser(cle, Valeur::Texte(propre(t))),
                None => false,
            },
            2 => match r.split_first_chunk::<4>() {
                Some((n, reste)) => {
                    r = reste;
                    pile.poser(cle, Valeur::Entier(u32::from_le_bytes(*n)))
                }
                None => false,
            },
            _ => false, // genre inconnu : sa longueur aussi
        };
        if !suite {
            break;
        }
    }
    pile.finir()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn texte_ordinaire() {
        let b = lire("// note\n\"AppState\"\n{\n\t\"appid\"\t\t\"10\"\n\t\"name\"\t\t\"L\\\"été\\\\2\"\n\tSizeOnDisk 5 [$LINUX]\n\t\"vide\"\n\t{\n\t}\n}\n");
        let a = b.bloc("appstate").unwrap();
        assert_eq!((a.texte("name"), a.nombre("sizeondisk"), a.nombre("appid")), (Some("L\"été\\2"), Some(5), Some(10)));
        assert_eq!(b.chemin(&["AppState", "vide"]), Some(&Bloc::default()));
        assert_eq!(a.nombre("name"), None);
    }

    #[test]
    fn coupe_n_importe_ou_ou_hostile() {
        let t = "\"a\"\n{\n\t\"b\"\t\t\"1\"\n\t\"c\"\n\t{\n\t\t\"d\"\t\t\"é\\\\\"\n\t}\n}\n";
        for n in (0..t.len()).filter(|n| t.is_char_boundary(*n)) {
            lire(&t[..n]);
        }
        assert_eq!(lire(&t[..20]).bloc("a").unwrap().texte("b"), Some("1"), "ce qui est lu est gardé");
        lire(&"{".repeat(1_000_000));
        lire(&"\"a\"{".repeat(100_000));
        lire(&"}".repeat(1000));
        lire("\"a\" \"b\" }}} { \"c\" }");
        lire("\u{0}\u{fffd}");
    }

    #[test]
    fn binaire() {
        let mut o = b"\0shortcuts\0\x000\0\x02appid\0\x01\x02\x03\x84\x01AppName\0Mon jeu\0\x00tags\0\x08\x08\x08\x08".to_vec();
        let b = lire_binaire(&o);
        let j = b.chemin(&["shortcuts", "0"]).unwrap();
        assert_eq!((j.texte("appname"), j.nombre("appid")), (Some("Mon jeu"), Some(0x84030201)));
        for n in 0..o.len() {
            lire_binaire(&o[..n]);
        }
        o[0] = 9;
        assert_eq!(lire_binaire(&o), Bloc::default());
        lire_binaire(&b"\0a\0".repeat(100_000));
    }
}
