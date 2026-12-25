//! Boîte « Propriétés » : type, emplacement, taille, dates, droits. Rien ici n'écrit sur le disque.

use crate::liste::FAUX_DISQUES;
use crate::noms::{date_longue, milliers, pluriel, taille, visible};
use crate::types;
use std::collections::HashSet;
use std::fs::Metadata;
use std::io;
use std::os::unix::fs::{FileTypeExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};

#[derive(Clone, Debug, PartialEq)]
pub struct Ligne {
    pub nom: String,
    pub valeur: String,
    /// Texte exact que le bouton « Copier » met dans le presse-papiers
    pub copie: String,
}

fn ligne(nom: impl Into<String>, valeur: impl AsRef<std::ffi::OsStr>) -> Ligne {
    Ligne { nom: nom.into(), valeur: visible(valeur), copie: String::new() }
}

pub fn taille_exacte(n: u64) -> String {
    if n < 1024 { taille(n) } else { format!("{} ({} octets)", taille(n), milliers(n)) }
}

/// Droits en toutes lettres : « lire et modifier »
pub fn droits(mode: u32, dossier: bool) -> [(&'static str, String); 3] {
    [("Propriétaire", 6), ("Groupe", 3), ("Les autres", 0)].map(|(qui, d)| {
        let (r, w, x) = (mode >> d & 4 != 0, mode >> d & 2 != 0, mode >> d & 1 != 0);
        let mots = if dossier {
            // sans « x », un dossier ne s'ouvre pas, même si on peut en lire la liste
            vec![(r && x, "voir le contenu"), (x && !r, "traverser sans voir"), (r && !x, "voir les noms seulement"), (w && x, "ajouter"), (w && x, "supprimer")]
        } else {
            vec![(r, "lire"), (w, "modifier"), (x, "exécuter")]
        };
        let mots: Vec<&str> = mots.into_iter().filter(|m| m.0).map(|m| m.1).collect();
        let t = match &mots[..] {
            [] => "aucun accès".into(),
            [seul] => seul.to_string(),
            [debut @ .., fin] => format!("{} et {fin}", debut.join(", ")),
        };
        (qui, t)
    })
}

/// Nom d'un compte (/etc/passwd) ou d'un groupe (/etc/group)
fn nom_de(fichier: &str, n: u32) -> String {
    let t = std::fs::read_to_string(fichier).unwrap_or_default();
    let nom = t.lines().find_map(|l| {
        let mut c = l.split(':');
        let nom = c.next()?;
        (c.nth(1)?.parse() == Ok(n)).then(|| nom.to_string())
    });
    nom.unwrap_or_else(|| format!("n° {n}"))
}

fn genre(p: &Path, m: &Metadata) -> String {
    let t = m.file_type();
    let special = [(t.is_dir(), "Dossier"), (t.is_fifo(), "Tube nommé"), (t.is_socket(), "Socket"), (t.is_block_device(), "Périphérique (disque)"), (t.is_char_device(), "Périphérique")];
    if let Some((_, n)) = special.iter().find(|s| s.0) {
        return n.to_string();
    }
    let b = types::base();
    let t = b.de(p);
    match b.commentaire(&t) {
        c if c.is_empty() || c == t => t,
        c => format!("{c} ({t})"),
    }
}

/// Tout ce qu'on sait d'un élément. Erreur : il n'existe plus.
pub fn proprietes(p: &Path) -> io::Result<Vec<Ligne>> {
    let l = p.symlink_metadata()?;
    let cible = p.metadata().ok();
    let genre = cible.as_ref().map_or("Lien cassé".into(), |m| genre(p, m));
    let mut v = vec![ligne("Type", if l.is_symlink() && cible.is_some() { format!("Lien vers : {genre}") } else { genre })];
    v.push(Ligne { copie: p.to_string_lossy().into(), ..ligne("Emplacement", p) });
    if l.is_symlink() {
        v.push(ligne("Cible du lien", std::fs::read_link(p)?));
    }
    let Some(m) = cible else {
        v.push(ligne("Modifié", date_longue(l.mtime())));
        return Ok(v);
    };
    if m.is_file() {
        v.push(ligne("Taille", taille_exacte(m.len())));
    }
    v.push(ligne("Modifié", date_longue(m.mtime())));
    // la date de création n'est pas donnée par tous les disques
    if let Some(d) = m.created().ok().and_then(|d| d.duration_since(std::time::UNIX_EPOCH).ok()) {
        v.push(ligne("Créé", date_longue(d.as_secs() as i64)));
    }
    v.push(ligne("Consulté", date_longue(m.atime())));
    for (qui, quoi) in droits(m.mode(), m.is_dir()) {
        let qui = match qui {
            "Propriétaire" => format!("{qui} ({})", nom_de("/etc/passwd", m.uid())),
            "Groupe" => format!("{qui} ({})", nom_de("/etc/group", m.gid())),
            _ => qui.into(),
        };
        v.push(ligne(qui, quoi));
    }
    use rustix::fs::{Access, access};
    if access(p, Access::WRITE_OK).is_err() {
        v.push(ligne("Pour toi", if access(p, Access::READ_OK).is_ok() { "lecture seule" } else { "aucun accès" }));
    }
    Ok(v)
}

/// Résumé de plusieurs éléments
pub fn selection(v: &[PathBuf]) -> Vec<Ligne> {
    let d = v.iter().filter(|p| p.is_dir()).count() as u64;
    let f = v.len() as u64 - d;
    let mots: Vec<String> = [(d, "dossier", "dossiers"), (f, "fichier", "fichiers")].iter().filter(|x| x.0 > 0).map(|(n, a, b)| pluriel(*n, a, b)).collect();
    let mut l = vec![ligne("Sélection", mots.join(", "))];
    let parents: HashSet<_> = v.iter().filter_map(|p| p.parent()).collect();
    if let (Some(p), 1) = (parents.iter().next(), parents.len()) {
        l.push(Ligne { copie: p.to_string_lossy().into(), ..ligne("Emplacement", p) });
    }
    l
}

/// Le compte en cours, lu par l'interface pendant que le fil avance
#[derive(Default)]
pub struct Compte {
    pub octets: AtomicU64,
    pub fichiers: AtomicU64,
    pub dossiers: AtomicU64,
    refuses: AtomicU64,
    ailleurs: AtomicU64,
    pub arret: AtomicBool,
    pub fini: AtomicBool,
}

impl Compte {
    /// « 12 fichiers, 3 sous-dossiers ; 1 élément illisible, non compté »
    pub fn contenu(&self) -> String {
        let n = |a: &AtomicU64| a.load(Relaxed);
        let mut t = pluriel(n(&self.fichiers), "fichier", "fichiers");
        if n(&self.dossiers) > 0 {
            t += &format!(", {}", pluriel(n(&self.dossiers), "sous-dossier", "sous-dossiers"));
        }
        if n(&self.refuses) > 0 {
            t += &format!(" ; {}", pluriel(n(&self.refuses), "élément illisible, non compté", "éléments illisibles, non comptés"));
        }
        if n(&self.ailleurs) > 0 {
            t += &format!(" ; {}", pluriel(n(&self.ailleurs), "autre disque monté dedans, non compté", "autres disques montés dedans, non comptés"));
        }
        t
    }

    pub fn taille(&self) -> String {
        let t = taille_exacte(self.octets.load(Relaxed));
        if self.fini.load(Relaxed) {
            t
        } else if self.arret.load(Relaxed) {
            format!("Au moins {t}")
        } else {
            format!("Calcul… {t}")
        }
    }

    /// Additionne tout ce que contiennent `chemins`. Ne suit pas les liens, ne compte qu'une fois un fichier à plusieurs noms,
    /// n'entre pas dans un autre disque.
    pub fn compter(&self, chemins: &[PathBuf], montages: &HashSet<PathBuf>) {
        let mut vus = HashSet::new();
        let mut fichier = |m: &Metadata| {
            if m.nlink() < 2 || vus.insert((m.dev(), m.ino())) {
                self.fichiers.fetch_add(1, Relaxed);
                self.octets.fetch_add(m.len(), Relaxed);
            }
        };
        let mut pile = vec![];
        for p in chemins {
            match p.symlink_metadata() {
                Ok(m) if m.is_dir() => pile.push((p.clone(), true)),
                Ok(m) => fichier(&m),
                Err(_) => _ = self.refuses.fetch_add(1, Relaxed),
            }
        }
        while let Some((d, racine)) = pile.pop() {
            let Ok(lire) = std::fs::read_dir(&d) else {
                self.refuses.fetch_add(1, Relaxed);
                continue;
            };
            if !racine {
                self.dossiers.fetch_add(1, Relaxed);
            }
            for e in lire {
                if self.arret.load(Relaxed) {
                    return;
                }
                let Ok((e, m)) = e.and_then(|e| e.metadata().map(|m| (e, m))) else {
                    self.refuses.fetch_add(1, Relaxed);
                    continue;
                };
                let p = e.path();
                if !m.is_dir() {
                    fichier(&m);
                } else if montages.contains(&p) || FAUX_DISQUES.iter().any(|f| p == Path::new(f)) {
                    self.ailleurs.fetch_add(1, Relaxed);
                } else {
                    pile.push((p, false));
                }
            }
        }
        self.fini.store(!self.arret.load(Relaxed), Relaxed);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::essais::Bac;

    #[test]
    fn droits_en_mots() {
        let t = |m, d| droits(m, d).map(|x| x.1);
        assert_eq!(t(0o640, false), ["lire et modifier", "lire", "aucun accès"]);
        assert_eq!(t(0o741, true), ["voir le contenu, ajouter et supprimer", "voir les noms seulement", "traverser sans voir"]);
    }

    #[test]
    fn compte_borne() {
        let b = Bac::nouveau();
        b.ecrire("d/a", "12345");
        b.ecrire("d/e/b", "123");
        b.ecrire("d/cle/c", "1234567");
        std::fs::hard_link(b.chemin("d/a"), b.chemin("d/a2")).unwrap();
        std::os::unix::fs::symlink("..", b.chemin("d/boucle")).unwrap();
        let c = Compte::default();
        c.compter(&[b.chemin("d"), b.chemin("rien")], &HashSet::from([b.chemin("d/cle")]));
        // le lien compte pour sa propre taille (« .. » : 2 octets)
        assert_eq!(c.taille(), "10 o");
        assert_eq!(c.contenu(), "3 fichiers, 1 sous-dossier ; 1 élément illisible, non compté ; 1 autre disque monté dedans, non compté");
        let c = Compte::default();
        c.arret.store(true, Relaxed);
        c.compter(&[b.chemin("d")], &HashSet::new());
        assert_eq!((c.taille().as_str(), c.contenu().as_str()), ("Au moins 0 o", "0 fichier"));
    }

    #[test]
    fn lignes() {
        let b = Bac::nouveau();
        let p = b.ecrire("a\u{202e}b.txt", "bonjour");
        std::os::unix::fs::symlink("disparu", b.chemin("casse")).unwrap();
        let v = proprietes(&p).unwrap();
        let lire = |v: &[Ligne], n: &str| v.iter().find(|l| l.nom.starts_with(n)).map(|l| l.valeur.clone()).unwrap_or_default();
        assert!(lire(&v, "Emplacement").ends_with("a‹U+202E›b.txt") && v[1].copie.ends_with("a\u{202e}b.txt"));
        assert_eq!(lire(&v, "Taille"), "7 o");
        let c = proprietes(&b.chemin("casse")).unwrap();
        assert_eq!((lire(&c, "Type").as_str(), lire(&c, "Cible").as_str(), c.len()), ("Lien cassé", "disparu", 4));
        assert!(proprietes(&b.chemin("rien")).is_err());
        let s = selection(&[b.0.clone(), p, b.chemin("casse")]);
        assert_eq!((s[0].valeur.as_str(), s.len()), ("1 dossier, 2 fichiers", 1));
    }
}
