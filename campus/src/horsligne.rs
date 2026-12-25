//! Où est rangé chaque fichier de cours, et dans quelle version.
//!
//! telechargements.json garde, pour chaque fichier de la Moodle, son nom sur le PC et la version reçue :
//! - deux fichiers du même nom dans un cours : le premier garde son nom, les suivants « sujet (2).pdf », pour toujours, même si
//!   l'enseignant change l'ordre. Un fichier déjà téléchargé n'est ni déplacé ni retéléchargé ;
//! - l'enseignant remplace un fichier : la date ou la taille annoncées ne sont plus celles de la version reçue ;
//! - un fichier annoté n'est jamais écrasé : gardé à côté si la version de l'enseignant a vraiment changé, laissé en place sinon.
//!
//! Gardé à la déconnexion, comme les fichiers. Ni jeton, ni adresse complète.

use crate::depot::{Lieux, ecrire_sur, lire_sur, nom_sur};
use crate::moodle::{coder, decoder, garder_ancien, partiels};
use crate::valeurs::{Objet, entier, plein, texte};
use serde_json::{Value, json as j};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{self, Read};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};

/// Un fichier d'un cours, avec sa place sur le PC
#[derive(Clone, Debug, PartialEq)]
pub struct Fichier {
    pub id: String,
    pub url: String,
    pub nom: String,
    pub taille: i64,
    pub modifie: i64,
    dossier: String,
    pub dest: PathBuf,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Etat {
    Absent,
    Present,
    /// Remplacé par l'enseignant depuis le téléchargement
    Nouvelle,
    /// D'avant la v1.21, d'une autre taille : incomplet, annoté ou dépassé, on ne peut pas savoir
    Differe,
}

/// « a=1&b=é » → paires décodées, sans les valeurs vides, comme parse_qsl() de Python
fn parametres(q: &str) -> Vec<(String, String)> {
    let lu = |t: &str| decoder(&t.replace('+', " "));
    q.split('&').filter_map(|p| p.split_once('=')).filter(|(_, v)| !v.is_empty()).map(|(k, v)| (lu(k), lu(v))).collect()
}

/// Ce qui suit « /pluginfile.php » ou « /tokenpluginfile.php/<clé> »
fn apres_pluginfile(chemin: &str) -> Option<&str> {
    chemin.match_indices('/').find_map(|(i, _)| {
        let t = &chemin[i + 1..];
        let suite = match t.strip_prefix("tokenpluginfile.php/") {
            Some(r) => r.find('/').filter(|i| *i > 0).map(|i| &r[i..]),
            None => t.strip_prefix("pluginfile.php"),
        };
        suite.filter(|s| s.len() > 1 && s.starts_with('/'))
    })
}

/// « /mod_folder/content/3/td1.pdf » → sans « 3/ », le numéro de révision : il change à chaque modification.
fn sans_revision(t: &str) -> String {
    let (mut out, mut reste) = (String::new(), t);
    while let Some(i) = reste.find("/mod_") {
        let (avant, ici) = reste.split_at(i);
        out += avant;
        let nom = ici[5..].bytes().take_while(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_').count();
        let numero = ici[5 + nom..].strip_prefix("/content/").map(|r| r.bytes().take_while(u8::is_ascii_digit).count());
        let garde = 5 + nom + "/content/".len();
        match numero {
            Some(n) if nom > 0 && n > 0 && ici[garde + n..].starts_with('/') => {
                out += &ici[..garde];
                reste = &ici[garde + n + 1..];
            }
            _ => {
                out += &ici[..1];
                reste = &ici[1..];
            }
        }
    }
    out + reste
}

/// Ce qui désigne un fichier sur la Moodle, quels que soient l'ordre, le numéro de révision et le jeton :
/// « 14/mod_folder/content/td1.pdf ». Écrit dans telechargements.json : ne jamais changer sa forme.
pub fn identite(url: &str) -> String {
    let url: String = url.trim_start_matches(|c| c <= ' ').chars().filter(|c| !"\t\r\n".contains(*c)).collect();
    let schema = |s: &str| s.starts_with(|c: char| c.is_ascii_alphabetic()) && s.bytes().all(|c| c.is_ascii_alphanumeric() || b"+-.".contains(&c));
    let reste = url.split_once(':').filter(|(s, _)| schema(s)).map_or(url.as_str(), |(_, r)| r);
    let (hote, reste) = match reste.strip_prefix("//") {
        Some(r) => r.split_at(r.find(['/', '?', '#']).unwrap_or(r.len())),
        None => ("", reste),
    };
    let reste = reste.split('#').next().unwrap_or_default();
    let (chemin, q) = reste.split_once('?').unwrap_or((reste, ""));
    let mut q: Vec<_> = parametres(q).into_iter().filter(|(k, _)| k != "token" && k != "forcedownload").collect();
    let fichier = match apres_pluginfile(chemin) {
        Some(c) => c.to_string(),
        None if chemin.ends_with("pluginfile.php") => q.iter().rfind(|(k, _)| k == "file").map(|(_, v)| v.clone()).unwrap_or_default(),
        None => String::new(),
    };
    if !fichier.is_empty() {
        return sans_revision(&decoder(&fichier)).trim_start_matches('/').into();
    }
    q.sort();
    let suite = q.iter().map(|(k, v)| format!("{}={}", coder(k), coder(v))).collect::<Vec<_>>().join("&");
    let hote = hote.rsplit('@').next().unwrap_or_default();
    decoder(&format!("{hote}{chemin}")) + &if suite.is_empty() { suite } else { format!("?{suite}") }
}

fn un_seul_nom(n: &str) -> bool {
    !matches!(n, "" | "." | "..") && !n.contains(['/', '\0'])
}

/// Un nom trafiqué dans le fichier (« ../.bashrc ») ne fait jamais écrire ailleurs.
fn valide(d: &Objet) -> bool {
    let place = |e: &Value| e.get("nom").and_then(Value::as_str).is_some_and(un_seul_nom);
    d.get("dossiers").and_then(Value::as_object).is_some_and(|l| l.values().all(|x| x.as_object().is_some_and(|x| x.values().all(place))))
}

fn empreinte(p: &Path) -> io::Result<String> {
    let (mut f, mut h, mut tampon) = (File::open(p)?, Sha256::new(), vec![0; 64 << 10]);
    loop {
        match f.read(&mut tampon)? {
            0 => break,
            n => h.update(&tampon[..n]),
        }
    }
    Ok(h.finalize().iter().map(|o| format!("{o:02x}")).collect())
}

/// Date et taille du fichier tel que nous l'avons rangé : elles changent dès qu'il est annoté.
fn sur_disque(m: &fs::Metadata) -> Value {
    j!([m.mtime() * 1_000_000_000 + m.mtime_nsec(), m.size()])
}

/// « sujet.pdf » → (« sujet », « .pdf »)
pub fn couper(nom: &str) -> (&str, &str) {
    match nom.rfind('.').filter(|i| nom[..*i].contains(|c| c != '.')) {
        Some(i) => nom.split_at(i),
        None => (nom, ""),
    }
}

struct Places {
    d: Objet,
    change: bool,
}

/// Partagé : deux téléchargements à la fois, et la fenêtre
pub struct Emplacements {
    chemin: PathBuf,
    fichiers: PathBuf,
    places: Mutex<Places>,
}

impl Places {
    /// Les places d'un dossier, ajoutées au besoin
    fn dossier(&mut self, nom: &str) -> &mut Objet {
        let d = self.d.entry("dossiers").or_insert_with(|| j!({})).as_object_mut().expect("contrôlé à la lecture");
        d.entry(nom).or_insert_with(|| j!({})).as_object_mut().expect("contrôlé à la lecture")
    }

    fn placer(&mut self, rep: &Path, dossier: &str, neufs: &[&Fichier]) {
        self.change |= !neufs.is_empty();
        let places = self.dossier(dossier);
        let mut pris: HashSet<String> = places.values().map(|e| texte(e, "nom")).collect();
        let mut groupes: Vec<(String, Vec<&Fichier>)> = vec![];
        for f in neufs {
            let nom = nom_sur(&f.nom);
            match groupes.iter_mut().find(|(n, _)| *n == nom) {
                Some((_, l)) => l.push(f),
                None => groupes.push((nom, vec![f])),
            }
        }
        let mut suivants = vec![];
        for (nom, mut l) in groupes {
            if !pris.contains(&nom) {
                // déjà sur le PC : à celui dont c'est la taille, sinon au premier (ce que faisait Campus avant la v1.21)
                let taille = fs::metadata(rep.join(&nom)).map_or(-1, |m| m.size() as i64);
                let premier = l.remove(l.iter().position(|f| f.taille == taille).unwrap_or(0));
                places.insert(premier.id.clone(), j!({"nom": nom}));
                pris.insert(nom.clone());
            }
            suivants.extend(l.into_iter().map(|f| (f.id.clone(), nom.clone())));
        }
        for (id, nom) in suivants {
            let (base, ext) = couper(&nom);
            let base: String = base.chars().take(110).collect();
            let libre = (2..).map(|n| format!("{base} ({n}){ext}")).find(|l| !pris.contains(l) && !rep.join(l).exists());
            let libre = libre.expect("il y a toujours un numéro libre");
            places.insert(id, j!({"nom": libre}));
            pris.insert(libre);
        }
    }

    /// Fichier téléchargé avant la v1.21, de la taille annoncée : c'est cette version-là.
    fn adopter(&mut self, f: &Fichier) {
        let e = &mut self.dossier(&f.dossier)[&f.id];
        if e.get("taille").is_none() && f.taille > 0 && fs::metadata(&f.dest).is_ok_and(|m| m.size() as i64 == f.taille) {
            (e["taille"], e["modifie"]) = (j!(f.taille), j!(f.modifie));
            self.change = true;
        }
    }

    fn enregistrer(&mut self, chemin: &Path) {
        // disque plein : réessayé au prochain changement
        if self.change && ecrire_sur(chemin, &self.d, valide).is_ok() {
            self.change = false;
        }
    }
}

impl Emplacements {
    pub fn ouvrir(l: &Lieux) -> Self {
        let chemin = l.donnees.join("telechargements.json");
        let d = lire_sur(&chemin, valide).unwrap_or_else(|| Objet::from_iter([("version".into(), j!(1)), ("dossiers".into(), j!({}))]));
        Emplacements { chemin, fichiers: l.fichiers.clone(), places: Mutex::new(Places { d, change: false }) }
    }

    fn tenir(&self) -> MutexGuard<'_, Places> {
        self.places.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn enregistrer(&self) {
        self.tenir().enregistrer(&self.chemin);
    }

    /// Fichiers d'un cours (contenus de la Moodle, dans l'ordre), une fois chacun, avec leur place
    pub fn fichiers<'a>(&self, cours: &str, contenus: impl Iterator<Item = &'a Value>) -> Vec<Fichier> {
        let dossier = nom_sur(cours);
        let rep = self.fichiers.join(&dossier);
        let (mut l, mut vus): (Vec<Fichier>, HashSet<String>) = Default::default();
        for f in contenus {
            let url = texte(f, "fileurl");
            if texte(f, "type") != "file" || url.is_empty() {
                continue;
            }
            let id = identite(&url);
            if vus.insert(id.clone()) {
                let nom = Some(texte(f, "filename")).filter(|n| !n.is_empty()).unwrap_or("fichier".into());
                let (taille, modifie) = (entier(f.get("filesize")), entier(f.get("timemodified")));
                l.push(Fichier { id, url, nom, taille, modifie, dossier: dossier.clone(), dest: PathBuf::new() });
            }
        }
        if l.is_empty() {
            return l;
        }
        // une lecture du dossier, au lieu d'une question par fichier
        let presents: HashSet<OsString> = fs::read_dir(&rep).map(|d| d.flatten().map(|e| e.file_name()).collect()).unwrap_or_default();
        let mut p = self.tenir();
        let neufs: Vec<&Fichier> = {
            let places = p.dossier(&dossier);
            l.iter().filter(|f| !places.contains_key(&f.id)).collect()
        };
        p.placer(&rep, &dossier, &neufs);
        for f in &mut l {
            let nom = texte(&p.dossier(&dossier)[&f.id], "nom");
            f.dest = rep.join(&nom);
            if presents.contains(&OsString::from(nom)) {
                p.adopter(f);
            }
        }
        l
    }

    pub fn etat(&self, f: &Fichier) -> Etat {
        let Ok(m) = fs::metadata(&f.dest) else { return Etat::Absent };
        let mut p = self.tenir();
        let e = &p.dossier(&f.dossier)[&f.id];
        if e.get("taille").is_some() {
            // version connue : le fichier du PC peut avoir été annoté
            let autre_taille = f.taille > 0 && f.taille != entier(e.get("taille"));
            let autre_date = plein(e.get("modifie")) && f.modifie != 0 && f.modifie != entier(e.get("modifie"));
            return if autre_taille || autre_date { Etat::Nouvelle } else { Etat::Present };
        }
        if f.taille == 0 || f.taille == m.size() as i64 { Etat::Present } else { Etat::Differe }
    }

    /// Met le fichier reçu à sa place et note sa version. Vrai si un fichier modifié sur le PC a été gardé à côté.
    pub fn ranger(&self, f: &Fichier, recu: &Path) -> io::Result<bool> {
        let neuf = empreinte(recu)?;
        let mut garde = false;
        let mut p = self.tenir();
        let e = &mut p.dossier(&f.dossier)[&f.id];
        let intact = fs::metadata(&f.dest).map_or(true, |m| e.get("disque") == Some(&sur_disque(&m)));
        if !intact && e.get("sha256").and_then(Value::as_str) == Some(&neuf) {
            fs::remove_file(recu)?; // annoté, et l'enseignant n'a pas changé le contenu : rien ne bouge
        } else {
            garde = !intact && garder_ancien(&f.dest, recu)?;
            fs::rename(recu, &f.dest)?;
            e["disque"] = sur_disque(&fs::metadata(&f.dest)?);
        }
        e["taille"] = if f.taille > 0 { j!(f.taille) } else { j!(fs::metadata(&f.dest)?.size()) };
        (e["modifie"], e["sha256"]) = (j!(f.modifie), j!(neuf));
        p.change = true;
        p.enregistrer(&self.chemin);
        Ok(garde)
    }
}

/// Octets d'un téléchargement coupé, qui n'auront pas à être repris
pub fn deja_recu(f: &Fichier) -> i64 {
    let (part, info) = partiels(&f.dest);
    if info.exists() { fs::metadata(part).map_or(0, |m| m.size() as i64) } else { 0 }
}

/// Téléchargements coupés de fichiers retirés depuis : ils sont cachés, personne ne les effacerait.
pub fn oublier_partiels(rep: &Path, sauf: &[Fichier]) {
    let garder: HashSet<PathBuf> = sauf.iter().flat_map(|f| <[PathBuf; 2]>::from(partiels(&f.dest))).collect();
    for e in fs::read_dir(rep).into_iter().flatten().flatten() {
        let n = e.file_name();
        let n = n.to_string_lossy();
        if n.starts_with('.') && n.ends_with(".tmp") && n.contains(".part") && !garder.contains(&e.path()) {
            let _ = fs::remove_file(e.path());
        }
    }
}
