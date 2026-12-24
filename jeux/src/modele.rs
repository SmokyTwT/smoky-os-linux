//! Un jeu, d'où qu'il vienne, et ce qu'on en montre.

use std::path::PathBuf;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Source {
    Steam,
    Epic,
    /// Appli de jeu du menu (Horizon, Ounce2NX, jeu Flatpak…)
    Menu,
}

impl Source {
    pub fn nom(self) -> &'static str {
        match self {
            Source::Steam => "Steam",
            Source::Epic => "Epic",
            Source::Menu => "Appli",
        }
    }
}

/// Où trouver la jaquette, sans l'ouvrir.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Affiches {
    pub jaquette: Option<PathBuf>,
    pub bandeau: Option<PathBuf>,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Genre {
    Steam {
        /// Numéro du magasin ; `None` pour un jeu ajouté à la main dans Steam
        id: Option<u32>,
        /// Numéro donné à `steam://rungameid/`
        lancement: u64,
        flatpak: bool,
        /// Un environnement Proton existe : le jeu a déjà été ouvert par Proton
        proton: bool,
        /// Option de lancement écrite dans Steam
        option: Option<String>,
    },
    Epic {
        /// Adresse officielle, déjà encodée
        lien: String,
        dossier: PathBuf,
    },
    Menu {
        /// Nom du fichier .desktop, sans l'extension
        bureau: String,
        commande: Vec<String>,
        /// Nom ou chemin d'icône
        icone: String,
    },
}

#[derive(Clone, Debug, PartialEq)]
pub struct Jeu {
    /// Identifiant stable : « steam:1145350 », « epic:… », « menu:… »
    pub cle: String,
    pub nom: String,
    pub genre: Genre,
    /// Octets sur le disque ; 0 : inconnu
    pub taille: u64,
    /// Minutes, si le lanceur les note sur ce PC
    pub temps: Option<u64>,
    /// Date Unix de la dernière partie ; 0 : inconnue
    pub joue: u64,
    pub maj: bool,
    /// Téléchargement ou mise à jour pas finis
    pub incomplet: bool,
    pub affiches: Affiches,
}

impl Jeu {
    pub fn source(&self) -> Source {
        match self.genre {
            Genre::Steam { .. } => Source::Steam,
            Genre::Epic { .. } => Source::Epic,
            Genre::Menu { .. } => Source::Menu,
        }
    }
    /// Numéro de magasin Steam, s'il en a un.
    pub fn id_steam(&self) -> Option<String> {
        if let Genre::Steam { id: Some(n), .. } = &self.genre { Some(n.to_string()) } else { None }
    }
}

/// Texte venu d'ailleurs, montré tel quel : une seule ligne, rien d'invisible ni de renversé, longueur bornée.
pub fn propre(s: &str) -> String {
    let invisible = |c: char| {
        c.is_control() || matches!(c, '\u{200b}'..='\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2060}'..='\u{2069}' | '\u{feff}')
    };
    let s: String = s.chars().map(|c| if c.is_whitespace() { ' ' } else { c }).filter(|c| !invisible(*c)).take(120).collect();
    s.split(' ').filter(|m| !m.is_empty()).collect::<Vec<_>>().join(" ")
}

/// Sans accents ni majuscules ni signes : « Pokémon™ » se trouve avec « pokemon ».
pub fn simple(s: &str) -> String {
    let mut r = String::with_capacity(s.len());
    for c in s.chars().flat_map(char::to_lowercase) {
        match c {
            'à' | 'á' | 'â' | 'ä' | 'ã' | 'å' => r.push('a'),
            'é' | 'è' | 'ê' | 'ë' => r.push('e'),
            'í' | 'ì' | 'î' | 'ï' => r.push('i'),
            'ó' | 'ò' | 'ô' | 'ö' | 'õ' | 'ø' => r.push('o'),
            'ú' | 'ù' | 'û' | 'ü' => r.push('u'),
            'ç' => r.push('c'),
            'ñ' => r.push('n'),
            'œ' => r.push_str("oe"),
            'æ' => r.push_str("ae"),
            c if c.is_alphanumeric() => r.push(c),
            '\'' | '’' | '™' | '®' | '©' => {}
            _ if !r.ends_with(' ') => r.push(' '),
            _ => {}
        }
    }
    r.trim().to_string()
}

/// Tous les mots cherchés sont dans le nom.
pub fn trouve(nom: &str, cherche: &str) -> bool {
    let n = simple(nom);
    simple(cherche).split(' ').all(|m| n.contains(m))
}

pub fn taille(o: u64) -> String {
    let go = o as f64 / 1e9;
    match o {
        0 => String::new(),
        _ if go >= 9.95 => format!("{go:.0} Go"),
        _ if go >= 1.0 => format!("{go:.1} Go").replace('.', ","),
        _ => format!("{} Mo", (o / 1_000_000).max(1)),
    }
}

pub fn duree(minutes: u64) -> String {
    match minutes {
        0 => String::new(),
        1..60 => format!("{minutes} min"),
        60..600 if !minutes.is_multiple_of(60) => format!("{} h {:02}", minutes / 60, minutes % 60),
        _ => format!("{} h", minutes / 60),
    }
}

/// « Aujourd'hui », « Hier », « Il y a 3 jours »… `minuit` : début de la journée, heure du PC.
pub fn quand(date: u64, minuit: u64) -> String {
    const J: u64 = 86_400;
    if date == 0 {
        return String::new();
    }
    if date >= minuit {
        return "Aujourd'hui".into();
    }
    match (minuit - date).div_ceil(J) {
        1 => "Hier".into(),
        n @ 2..=13 => format!("Il y a {n} jours"),
        n @ 14..=60 => format!("Il y a {} semaines", n / 7),
        n @ 61..=729 => format!("Il y a {} mois", n / 30),
        n => format!("Il y a {} ans", n / 365),
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Tri {
    #[default]
    Recents,
    Nom,
    Temps,
    Taille,
}

pub fn trier(jeux: &mut [Jeu], tri: Tri) {
    use std::cmp::Reverse;
    match tri {
        Tri::Recents => jeux.sort_by_cached_key(|j| (Reverse(j.joue), simple(&j.nom))),
        Tri::Nom => jeux.sort_by_cached_key(|j| simple(&j.nom)),
        Tri::Temps => jeux.sort_by_cached_key(|j| (Reverse(j.temps), simple(&j.nom))),
        Tri::Taille => jeux.sort_by_cached_key(|j| (Reverse(j.taille), simple(&j.nom))),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn textes_montres() {
        assert_eq!(propre("  Hades\u{202e}\n II\t\u{0} "), "Hades II");
        assert_eq!(propre(&"a".repeat(5000)).len(), 120);
        assert!(trouve("Pokémon™ Écarlate", "ecar POKE") && !trouve("Hades II", "hades 3") && trouve("Hades", ""));
        assert!(trouve("Baldur's Gate 3", "baldurs"));
        assert_eq!([taille(0), taille(5), taille(1_500_000_000), taille(9_990_000_000), taille(142_000_000_000)], ["", "1 Mo", "1,5 Go", "10 Go", "142 Go"]);
        assert_eq!([duree(0), duree(42), duree(120), duree(125), duree(6001)], ["", "42 min", "2 h", "2 h 05", "100 h"]);
    }

    #[test]
    fn dates() {
        let m = 100 * 86_400;
        let q = |d: u64| quand(d, m);
        assert_eq!([q(0), q(m + 5), q(m - 1), q(m - 86_400), q(m - 86_401)], ["", "Aujourd'hui", "Hier", "Hier", "Il y a 2 jours"]);
        assert_eq!([q(m - 20 * 86_400), q(m - 70 * 86_400), quand(1, 1000 * 86_400)], ["Il y a 2 semaines", "Il y a 2 mois", "Il y a 2 ans"]);
    }
}
