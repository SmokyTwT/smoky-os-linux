//! Type d'un fichier d'après la base partagée du système (shared-mime-info), avec les règles de Qt, celles de l'ancienne
//! appli : le nom d'abord, le contenu quand le nom ne suffit pas.

use std::collections::HashMap;
use std::io::Read;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{FileTypeExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

#[derive(Debug)]
struct Motif {
    poids: u32,
    genre: String,
    motif: String,
    /// Majuscules et minuscules comptent
    exact: bool,
}

/// Une ligne du fichier « magic » : ces octets, entre `debut` et `debut + etendue`
#[derive(Debug)]
struct Regle {
    niveau: usize,
    debut: usize,
    etendue: usize,
    valeur: Vec<u8>,
    masque: Option<Vec<u8>>,
}

#[derive(Default)]
pub struct Types {
    dossiers: Vec<PathBuf>,
    /// Nom entier ou extension simple (« .pdf »), en minuscules : le cas courant, sans tout parcourir
    simples: HashMap<Vec<u8>, Vec<Motif>>,
    motifs: Vec<Motif>,
    contenus: Vec<(u32, String, Vec<Regle>)>,
    alias: HashMap<String, String>,
    parents: HashMap<String, Vec<String>>,
    icones: HashMap<String, String>,
    icones_generiques: HashMap<String, String>,
    commentaires: std::sync::Mutex<HashMap<String, String>>,
}

pub const INCONNU: &str = "application/octet-stream";
const TEXTE: &str = "text/plain";
const VIDE: &str = "application/x-zerosize";
/// Ce que Qt lit d'un fichier
const LU: u64 = 16 * 1024;

/// La base du système, lue une fois
pub fn base() -> &'static Types {
    static T: OnceLock<Types> = OnceLock::new();
    T.get_or_init(|| Types::lire(&crate::applis::dossiers_donnees().iter().map(|d| d.join("mime")).collect::<Vec<_>>()))
}

fn joker(o: &[u8]) -> bool {
    o.iter().any(|o| matches!(o, b'*' | b'?' | b'['))
}

impl Types {
    /// `dossiers` : du plus fort (compte) au plus faible (système)
    pub fn lire(dossiers: &[PathBuf]) -> Types {
        let mut t = Types { dossiers: dossiers.to_vec(), ..Default::default() };
        for d in dossiers {
            let lire = |n: &str| std::fs::read(d.join(n)).unwrap_or_default();
            for l in String::from_utf8_lossy(&lire("globs2")).lines().filter(|l| !l.starts_with('#')) {
                let mut m = l.splitn(4, ':');
                let (Some(p), Some(genre), Some(motif)) = (m.next().and_then(|p| p.parse().ok()), m.next(), m.next()) else { continue };
                let exact = m.next().is_some_and(|o| o.split(',').any(|o| o == "cs"));
                let nouveau = Motif { poids: p, genre: genre.into(), motif: if exact { motif.into() } else { motif.to_lowercase() }, exact };
                let o = nouveau.motif.as_bytes();
                match o.strip_prefix(b"*").filter(|r| r.starts_with(b".") && !joker(r)).or_else(|| (!joker(o)).then_some(o)) {
                    Some(c) => t.simples.entry(c.to_ascii_lowercase()).or_default().push(nouveau),
                    None => t.motifs.push(nouveau),
                }
            }
            t.lire_contenus(&lire("magic"));
            for l in String::from_utf8_lossy(&lire("aliases")).lines() {
                if let Some((a, vrai)) = l.split_once(' ') {
                    t.alias.entry(a.into()).or_insert(vrai.trim().into());
                }
            }
            for l in String::from_utf8_lossy(&lire("subclasses")).lines() {
                if let Some((fils, parent)) = l.split_once(' ') {
                    t.parents.entry(fils.into()).or_default().push(parent.trim().into());
                }
            }
            for (n, m) in [("icons", &mut t.icones), ("generic-icons", &mut t.icones_generiques)] {
                for l in String::from_utf8_lossy(&lire(n)).lines() {
                    if let Some((g, i)) = l.split_once(':') {
                        m.entry(g.into()).or_insert(i.trim().into());
                    }
                }
            }
        }
        // les plus sûrs d'abord ; à égalité, l'ordre de la base
        t.contenus.sort_by_key(|(p, ..)| std::cmp::Reverse(*p));
        t
    }

    fn lire_contenus(&mut self, o: &[u8]) {
        let Some(mut o) = o.strip_prefix(b"MIME-Magic\0\n") else { return };
        while let Some(r) = o.strip_prefix(b"[") {
            let Some(fin) = r.iter().position(|o| *o == b'\n') else { return };
            let tete = String::from_utf8_lossy(&r[..fin]).trim_end_matches(']').to_string();
            o = &r[fin + 1..];
            let mut regles = vec![];
            while !o.is_empty() && o[0] != b'[' {
                let Some((r, reste)) = regle(o) else { return };
                regles.push(r);
                o = reste;
            }
            if let Some((p, genre)) = tete.split_once(':') {
                self.contenus.push((p.parse().unwrap_or(50), genre.into(), regles));
            }
        }
    }

    fn vrai_nom<'a>(&'a self, t: &'a str) -> &'a str {
        self.alias.get(t).map_or(t, |a| a)
    }

    /// Types possibles d'après le nom : (les plus probables, tous)
    fn par_nom(&self, nom: &[u8]) -> (Vec<&str>, Vec<&str>) {
        let bas = String::from_utf8_lossy(nom).to_lowercase().into_bytes();
        // comme Qt : le nom entier d'abord (« todo.txt »), sinon la plus longue fin connue (« .tar.gz »), sinon les motifs composés
        let suffixes = (0..bas.len()).filter(|i| *i == 0 || bas[*i] == b'.').map(|i| &bas[i..]);
        let mut trouves: Vec<&Motif> = suffixes
            .map(|s| {
                let convient = |m: &&Motif| {
                    let (n, o) = (if m.exact { nom } else { &bas }, m.motif.as_bytes());
                    o.strip_prefix(b"*").map_or(n == o, |s| n.len() > s.len() && n.ends_with(s))
                };
                self.simples.get(s).into_iter().flatten().filter(convient).collect::<Vec<_>>()
            })
            .find(|v| !v.is_empty())
            .unwrap_or_default();
        if trouves.is_empty() {
            trouves.extend(self.motifs.iter().filter(|m| correspond(m.motif.as_bytes(), if m.exact { nom } else { &bas })));
        }
        // les motifs exacts l'emportent (« *.C » est du C++)
        if trouves.iter().any(|m| m.exact) {
            trouves.retain(|m| m.exact);
        }
        trouves.sort_by(|a, b| (b.poids, b.motif.len(), &a.genre).cmp(&(a.poids, a.motif.len(), &b.genre)));
        let mieux = |m: &Motif| (m.poids, m.motif.len());
        let Some(max) = trouves.first().map(|m| mieux(m)) else { return (vec![], vec![]) };
        let tous: Vec<&str> = trouves.iter().map(|m| m.genre.as_str()).collect();
        (trouves.iter().filter(|m| mieux(m) == max).map(|m| m.genre.as_str()).collect(), tous)
    }

    fn par_contenu(&self, o: &[u8]) -> Option<(&str, u32)> {
        if o.is_empty() {
            return Some((VIDE, 100));
        }
        if let Some((p, t, _)) = self.contenus.iter().find(|(_, _, r)| convient(r, o)) {
            return Some((t, *p));
        }
        texte(o).then_some((TEXTE, 5))
    }

    /// D'après le nom seul : rapide, pour montrer une liste
    pub fn du_nom(&self, nom: &[u8]) -> &str {
        self.par_nom(nom).0.first().map_or(INCONNU, |t| self.vrai_nom(t))
    }

    /// Le type d'un fichier réel ; son début est lu si le nom ne suffit pas.
    pub fn de(&self, p: &Path) -> String {
        let Ok(m) = p.metadata() else { return INCONNU.into() };
        let t = m.file_type();
        for (vrai, nom) in [
            (t.is_dir(), "inode/directory"),
            (t.is_char_device(), "inode/chardevice"),
            (t.is_block_device(), "inode/blockdevice"),
            (t.is_fifo(), "inode/fifo"),
            (t.is_socket(), "inode/socket"),
        ] {
            if vrai {
                return nom.into();
            }
        }
        let (probables, tous) = self.par_nom(p.file_name().unwrap_or_default().as_bytes());
        if let ([seul], 1) = (&tous[..], tous.len()) {
            return self.vrai_nom(seul).into();
        }
        let mut debut = vec![];
        let ouvert = std::fs::File::options().read(true).custom_flags(rustix::fs::OFlags::NONBLOCK.bits() as i32).open(p);
        let lu = ouvert.and_then(|f| f.take(LU).read_to_end(&mut debut)).is_ok();
        if lu && let Some((vu, _)) = self.par_contenu(&debut) {
            let vu = self.vrai_nom(vu);
            if tous.is_empty() || probables.contains(&vu) {
                return vu.into();
            }
            if let Some(t) = tous.iter().find(|t| self.herite(t, vu)) {
                return self.vrai_nom(t).into();
            }
        }
        probables.first().map_or(INCONNU, |t| self.vrai_nom(t)).into()
    }

    fn parents_de(&self, t: &str) -> Vec<String> {
        let mut v = self.parents.get(t).cloned().unwrap_or_default();
        if v.is_empty() && t.starts_with("text/") && t != TEXTE {
            v.push(TEXTE.into());
        }
        if v.is_empty() && !t.starts_with("inode/") && t != INCONNU {
            v.push(INCONNU.into());
        }
        v
    }

    fn herite(&self, t: &str, de: &str) -> bool {
        self.vrai_nom(t) == de || self.ancetres(t).iter().any(|a| a == de)
    }

    fn ancetres(&self, t: &str) -> Vec<String> {
        let mut v: Vec<String> = vec![];
        let mut a_voir = std::collections::VecDeque::from(self.parents_de(self.vrai_nom(t)));
        while let Some(p) = a_voir.pop_front() {
            let p = self.vrai_nom(&p).to_string();
            if v.contains(&p) || v.len() > 50 {
                continue;
            }
            a_voir.extend(self.parents_de(&p));
            v.push(p);
        }
        if t.starts_with("text/") && t != TEXTE && !v.iter().any(|p| p == TEXTE) {
            v.push(TEXTE.into());
        }
        v
    }

    /// Le type, ses autres noms, puis ses parents, du plus précis au plus général. « octet-stream » seulement s'il est seul.
    pub fn famille(&self, t: &str) -> Vec<String> {
        let mut autres: Vec<&String> = self.alias.iter().filter(|(_, v)| *v == t).map(|(a, _)| a).collect();
        autres.sort();
        let mut v = vec![t.to_string()];
        for x in autres.into_iter().cloned().chain(self.ancetres(t)) {
            if x != INCONNU && !v.contains(&x) {
                v.push(x);
            }
        }
        v
    }

    /// Noms d'icônes à essayer, du plus précis au plus général
    pub fn icones(&self, t: &str) -> Vec<String> {
        let mut v = vec![self.icones.get(t).cloned().unwrap_or_else(|| t.replace('/', "-"))];
        if let Some(g) = self.icones_generiques.get(t) {
            v.push(g.clone());
        }
        v.push(format!("{}-x-generic", t.split('/').next().unwrap_or("")));
        v
    }

    /// « Document PDF », en français quand la base le sait
    pub fn commentaire(&self, t: &str) -> String {
        let mut c = self.commentaires.lock().unwrap();
        if let Some(x) = c.get(t) {
            return x.clone();
        }
        let x = self.dossiers.iter().find_map(|d| std::fs::read_to_string(d.join(format!("{t}.xml"))).ok()).map_or_else(String::new, |x| commentaire_de(&x));
        c.insert(t.into(), x.clone());
        x
    }
}

fn commentaire_de(xml: &str) -> String {
    let lire = |balise: &str| {
        let r = &xml[xml.find(balise)? + balise.len()..];
        let t = &r[..r.find("</comment>")?];
        Some(t.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&apos;", "'").replace("&amp;", "&"))
    };
    let mut t = lire("<comment xml:lang=\"fr\">").or_else(|| lire("<comment>")).unwrap_or_default();
    // « document PDF » → « Document PDF »
    if let Some(c) = t.chars().next() {
        t.replace_range(..c.len_utf8(), &c.to_uppercase().to_string());
    }
    t
}

fn nombre(o: &mut &[u8]) -> Option<usize> {
    let n = o.iter().take_while(|c| c.is_ascii_digit()).count();
    let v = std::str::from_utf8(&o[..n]).ok()?.parse().ok()?;
    *o = &o[n..];
    Some(v)
}

fn regle(mut o: &[u8]) -> Option<(Regle, &[u8])> {
    let niveau = if o[0] == b'>' { 0 } else { nombre(&mut o)? };
    o = o.strip_prefix(b">")?;
    let debut = nombre(&mut o)?;
    o = o.strip_prefix(b"=")?;
    let n = u16::from_be_bytes([*o.first()?, *o.get(1)?]) as usize;
    let mut valeur = o.get(2..2 + n)?.to_vec();
    o = &o[2 + n..];
    let (mut masque, mut mot, mut etendue) = (None, 1, 1);
    loop {
        let c = *o.first()?;
        o = &o[1..];
        match c {
            b'\n' => break,
            b'&' => {
                masque = Some(o.get(..n)?.to_vec());
                o = &o[n..];
            }
            b'~' => mot = nombre(&mut o)?,
            b'+' => etendue = nombre(&mut o)?,
            _ => {
                // extension future du format : la ligne est ignorée
                let fin = o.iter().position(|o| *o == b'\n')?;
                o = &o[fin + 1..];
                break;
            }
        }
    }
    if cfg!(target_endian = "little") && mot > 1 && n.is_multiple_of(mot) {
        let retourner = |v: &mut Vec<u8>| v.chunks_exact_mut(mot).for_each(|c| c.reverse());
        retourner(&mut valeur);
        masque.iter_mut().for_each(retourner);
    }
    Some((Regle { niveau, debut, etendue, valeur, masque }, o))
}

impl Regle {
    fn vraie(&self, o: &[u8]) -> bool {
        let n = self.valeur.len();
        (self.debut..self.debut + self.etendue).map_while(|d| o.get(d..d + n)).any(|f| match &self.masque {
            None => f == self.valeur,
            Some(m) => (0..n).all(|i| f[i] & m[i] == self.valeur[i] & m[i]),
        })
    }
}

/// Une règle de premier niveau vraie, et, si elle en a, une de ses sous-règles
fn convient(r: &[Regle], o: &[u8]) -> bool {
    fn voir(r: &[Regle], niveau: usize, o: &[u8]) -> bool {
        let mut i = 0;
        while i < r.len() {
            let fin = (i + 1..r.len()).find(|j| r[*j].niveau <= niveau).unwrap_or(r.len());
            if r[i].niveau == niveau && r[i].vraie(o) && (fin == i + 1 || voir(&r[i + 1..fin], niveau + 1, o)) {
                return true;
            }
            i = fin;
        }
        false
    }
    voir(r, 0, o)
}

/// Comme Qt : du texte si les 128 premiers octets n'ont aucun caractère de contrôle, ou s'il commence par une marque Unicode
fn texte(o: &[u8]) -> bool {
    let bon = |o: &u8| *o >= 32 || matches!(o, 9 | 10 | 12 | 13);
    o.starts_with(&[0xFE, 0xFF]) || o.starts_with(&[0xFF, 0xFE]) || o.iter().take(128).all(bon)
}

/// Motif avec « * », « ? » et « [abc] »
fn correspond(m: &[u8], n: &[u8]) -> bool {
    match (m.first(), n.first()) {
        (None, None) => true,
        (Some(b'*'), _) => (0..=n.len()).any(|i| correspond(&m[1..], &n[i..])),
        (Some(b'?'), Some(_)) => correspond(&m[1..], &n[1..]),
        (Some(b'['), Some(c)) => {
            let Some(fin) = m.iter().skip(2).position(|o| *o == b']').map(|i| i + 2) else { return false };
            let dans = |v: &[u8]| {
                let mut i = 0;
                while i < v.len() {
                    if v.get(i + 1) == Some(&b'-') && i + 2 < v.len() {
                        if (v[i]..=v[i + 2]).contains(c) {
                            return true;
                        }
                        i += 3;
                    } else if v[i] == *c {
                        return true;
                    } else {
                        i += 1;
                    }
                }
                false
            };
            let v = &m[1..fin];
            (if matches!(v[0], b'!' | b'^') { !dans(&v[1..]) } else { dans(v) }) && correspond(&m[fin + 1..], &n[1..])
        }
        (Some(a), Some(b)) => a == b && correspond(&m[1..], &n[1..]),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn motifs() {
        for (m, n, v) in [("*.tar.gz", "a.tar.gz", true), ("readme*", "readme.fr", true), ("*.[1-9]", "a.3", true), ("*.[1-9]", "a.x", false), ("[!a]?", "bc", true), ("[a", "a", false)] {
            assert_eq!(correspond(m.as_bytes(), n.as_bytes()), v, "{m} {n}");
        }
        assert_eq!(commentaire_de("<comment>PDF</comment><comment xml:lang=\"fr\">écrit &amp; dit</comment>"), "Écrit & dit");
    }

    #[test]
    fn base_abimee() {
        let mut t = Types::default();
        for m in [&b"MIME-Magic\0\n[50:a/b]\n>0=\xff\xffx"[..], b"MIME-Magic\0\n[50:a/b\n>", b"x", b"MIME-Magic\0\n[9:a/b]\n>0=\0\x02PK&\xff\xff~2+4\n1>4=\0\x01z\n"] {
            t.lire_contenus(m);
        }
        assert_eq!(t.contenus.len(), 1);
        assert_eq!(t.par_contenu(b"\0KP\0z").map(|x| x.0), Some("a/b"));
        assert_eq!(t.par_contenu(b"\0KP\0y"), None);
        assert_eq!(t.par_contenu("été\n".as_bytes()), Some((TEXTE, 5)));
    }
}
