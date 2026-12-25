//! L'ancien moteur Python et le nouveau, sur les mêmes arbres de fichiers tirés au hasard : mêmes listes, mêmes messages, mêmes
//! fichiers à l'arrivée (contenu, droits, dates, liens), et une corbeille que chacun sait restaurer pour l'autre.
//! `SMOKY_FICHIERS_TOURS` : nombre d'arbres (40 d'ordinaire).

use serde_json::{Value, json};
use smoky_fichiers::{copie, corbeille, liste, noms, types};
use std::collections::{BTreeMap, HashSet};
use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{MetadataExt, PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

struct Ancien(Child, ChildStdin, BufReader<ChildStdout>);

impl Ancien {
    fn nouveau() -> Self {
        let ici = Path::new(env!("CARGO_MANIFEST_DIR"));
        let mut e = Command::new("python3")
            .arg(ici.join("tests/croise.py"))
            .arg(ici.join("../system/usr/lib/smoky-fichiers"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("python3");
        let (i, o) = (e.stdin.take().unwrap(), BufReader::new(e.stdout.take().unwrap()));
        Ancien(e, i, o)
    }
    fn demander(&mut self, d: Value) -> Value {
        writeln!(self.1, "{d}").unwrap();
        let mut l = String::new();
        self.2.read_line(&mut l).unwrap();
        serde_json::from_str(&l).unwrap_or_else(|_| panic!("l'ancien moteur s'est arrêté sur {d}"))
    }
}

impl Drop for Ancien {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

struct Hasard(u64);

impl Hasard {
    fn n(&mut self, max: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 % max as u64) as usize
    }
    fn nom(&mut self) -> OsString {
        const NOMS: [&[u8]; 26] = [
            b"a.txt", b"A.txt", b"rapport.pdf", b"rapport (2).pdf", b"archive.tar.gz", b".bashrc", b".cache", "Été".as_bytes(), "été.PNG".as_bytes(),
            "straße".as_bytes(), b"STRASSE", b"r\xe9sum\xe9.txt", b"\xff\xfe", b"a\nb", b"-rf", b"$(x) `y`.sh", b"%41 %.txt", b"a;b=c", b"..x", b"x.", b" x",
            "photo\u{202e}gpj.exe".as_bytes(), b"TD", b"td", "Œuvres 🎓".as_bytes(), b"notes.md",
        ];
        if self.n(12) == 0 {
            let n = 120 + self.n(6);
            return OsString::from_vec([&"é".repeat(n).as_bytes()[..], b".pdf"].concat());
        }
        OsString::from_vec(NOMS[self.n(NOMS.len())].to_vec())
    }
    fn arbre(&mut self, d: &Path, profondeur: usize) {
        for _ in 0..2 + self.n(6) {
            let p = d.join(self.nom());
            if p.symlink_metadata().is_ok() {
                continue;
            }
            match self.n(9) {
                0..=2 if profondeur > 0 => {
                    fs::create_dir(&p).unwrap();
                    self.arbre(&p, profondeur - 1);
                }
                3 => symlink(["..", "/etc/passwd", "disparu", "a.txt", "../y"][self.n(5)], &p).unwrap(),
                4 => fs::write(&p, "").unwrap(),
                _ => {
                    let n = [3, 700, 70_000][self.n(3)] + self.n(50);
                    fs::write(&p, (0..n).map(|i| (i * 31 % 253) as u8).collect::<Vec<_>>()).unwrap();
                    fs::set_permissions(&p, PermissionsExt::from_mode([0o644, 0o600, 0o444, 0o755][self.n(4)])).unwrap();
                    let t = std::time::UNIX_EPOCH + std::time::Duration::from_nanos(1_500_000_000_123_456_789 + self.n(1 << 40) as u64 * 1000);
                    let _ = fs::File::open(&p).unwrap().set_modified(t);
                }
            }
        }
    }
}

fn hexa(p: impl AsRef<OsStr>) -> String {
    p.as_ref().as_bytes().iter().map(|o| format!("{o:02x}")).collect()
}

fn ch(p: &Path) -> Value {
    format!("#{}", hexa(p)).into()
}

/// Tout ce qu'il y a sous `d` : genre, droits, contenu ou cible, date des fichiers
fn photo(d: &Path) -> BTreeMap<String, String> {
    fn voir(d: &Path, r: &Path, v: &mut BTreeMap<String, String>) {
        for e in fs::read_dir(d).into_iter().flatten().flatten() {
            let (p, m) = (e.path(), e.metadata().unwrap());
            let t = if m.is_symlink() {
                format!("-> {:?}", fs::read_link(&p).unwrap())
            } else if m.is_dir() {
                voir(&p, r, v);
                format!("d {:o}", m.mode())
            } else {
                let o = fs::read(&p).unwrap();
                // la date de suppression n'est pas la même à une seconde près
                let o = if p.extension().is_some_and(|e| e == "trashinfo") { o.split(|o| *o == b'\n').take(2).flatten().copied().collect() } else { o };
                let somme = o.iter().fold(0u64, |a, o| a.wrapping_mul(1_000_003) ^ *o as u64);
                let date = if p.extension().is_some_and(|e| e == "trashinfo") { 0 } else { m.mtime_nsec() + m.mtime() };
                format!("f {:o} {} {somme} {date}", m.mode(), o.len())
            };
            v.insert(noms::visible(p.strip_prefix(r).unwrap()), t);
        }
    }
    let mut v = BTreeMap::new();
    voir(d, d, &mut v);
    v
}

fn sans_fiches(mut v: BTreeMap<String, String>) -> BTreeMap<String, String> {
    v.iter_mut().filter(|(k, _)| k.ends_with(".trashinfo")).for_each(|(_, t)| t.clear());
    v
}

fn resultat<T>(r: Result<T, copie::Refus>, f: impl Fn(T) -> Value) -> Value {
    r.map_or_else(|e| json!({ "non": e.0 }), |x| json!({ "ok": f(x) }))
}

fn racine() -> PathBuf {
    std::env::temp_dir().canonicalize().unwrap().join(format!("smoky-croise-{}", std::process::id()))
}

/// Les deux moteurs, chacun à son tour, au même endroit : mêmes chemins, donc mêmes messages et mêmes fiches.
#[test]
fn ancien_et_nouveau() {
    let base = racine();
    let _ = fs::remove_dir_all(&base);
    let (ici, reserve, autre) = (base.join("ici"), base.join("reserve"), base.join("ancien"));
    fs::create_dir_all(base.join("maison/.local/share")).unwrap();
    // SAFETY : seul essai de ce processus à toucher l'environnement, avant tout fil
    unsafe {
        std::env::set_var("HOME", base.join("maison"));
        std::env::set_var("XDG_DATA_HOME", ici.join("donnees"));
    }
    let mut a = Ancien::nouveau();
    let copier = |de: &Path, vers: &Path| {
        let _ = Command::new("rm").arg("-rf").arg(vers).status();
        assert!(Command::new("cp").arg("-a").arg(de).arg(vers).status().unwrap().success());
    };
    let tours = std::env::var("SMOKY_FICHIERS_TOURS").ok().and_then(|t| t.parse().ok()).unwrap_or(40);
    let (mut gestes, mut raccourcis) = (0, 0);
    for tour in 0..tours {
        let mut h = Hasard(0x9E37_79B9_7F4A_7C15 ^ (tour * 7919 + 1));
        let _ = Command::new("rm").arg("-rf").arg(&reserve).status();
        fs::create_dir_all(reserve.join("x")).unwrap();
        fs::create_dir_all(reserve.join("y")).unwrap();
        // le nouveau les crée privés (0700) : déjà là, ils sont pareils
        fs::create_dir_all(reserve.join("donnees/Trash/files")).unwrap();
        fs::create_dir_all(reserve.join("donnees/Trash/info")).unwrap();
        h.arbre(&reserve.join("x"), 3);
        h.arbre(&reserve.join("y"), 1);
        copier(&reserve, &ici);
        for (tri, nom) in [(liste::Tri::Nom, "nom"), (liste::Tri::Date, "date"), (liste::Tri::Taille, "taille")] {
            let mut v: Vec<Value> = liste::lister(&ici.join("x"), tour % 2 == 0, tri).unwrap().iter().map(|e| json!([hexa(e.nom()), e.dossier, e.taille])).collect();
            let mut w = a.demander(json!(["lister", ch(&ici.join("x")), tour % 2 == 0, nom]))["ok"].as_array().unwrap().clone();
            // à égalité de clé, l'ancien gardait l'ordre du disque : on ne compare alors que le contenu
            let cles: HashSet<Vec<u8>> = v.iter().map(|x| noms::cle(&OsString::from_vec(dehexa(x[0].as_str().unwrap())))).collect();
            if tri != liste::Tri::Nom || cles.len() < v.len() {
                v.sort_by_key(|x| x.to_string());
                w.sort_by_key(|x| x.to_string());
            }
            assert_eq!(v, w, "tour {tour}, {nom}");
        }
        for t in ["TD", "é", "ss", "a.", "x"] {
            let mut v = vec![];
            liste::chercher(&ici, t, tour % 2 == 1, &liste::montages(), || false, |e| {
                v.push(hexa(&e.chemin));
                true
            });
            v.sort();
            assert_eq!(json!(v), a.demander(json!(["chercher", ch(&ici), t, tour % 2 == 1])), "tour {tour}, {t}");
        }
        // une suite de gestes, chacun fait par l'un puis par l'autre depuis le même état
        for _ in 0..12 {
            let etat = base.join("etat");
            copier(&ici, &etat);
            let dedans: Vec<PathBuf> = ["x", "y"].iter().flat_map(|d| fs::read_dir(ici.join(d)).into_iter().flatten().flatten().map(|e| e.path())).collect();
            if dedans.is_empty() {
                break;
            }
            let p = dedans[h.n(dedans.len())].clone();
            let q = dedans[h.n(dedans.len())].clone();
            // un lien peut mener hors de l'essai : jamais comme destination
            let dest = if h.n(4) == 0 && q.is_dir() && q.canonicalize().unwrap().starts_with(&ici) { q.clone() } else { ici.join(["x", "y"][h.n(2)]) };
            let corbeille = ici.join("donnees/Trash/files");
            let jetes: Vec<PathBuf> = fs::read_dir(&corbeille).into_iter().flatten().flatten().map(|e| e.path()).collect();
            let deplace = h.n(2) == 0;
            let nom = h.nom().to_string_lossy().into_owned();
            let geste = h.n(8);
            let demande = match geste {
                0..=2 => json!(["transferer", [hexa(&p), hexa(&q)], ch(&dest), deplace]),
                3 => json!(["renommer", ch(&p), nom]),
                4 => json!(["creer", ch(&dest), nom]),
                5 | 6 if jetes.is_empty() || geste == 5 => json!(["jeter", ch(&p)]),
                6 => json!(["restaurer", ch(&jetes[0])]),
                _ => json!(["vider", ch(&corbeille)]),
            };
            let etait_un_lien = p.is_symlink();
            let vieux = a.demander(demande.clone());
            copier(&ici, &autre);
            copier(&etat, &ici);
            let un = |p: PathBuf| Value::from(hexa(&p));
            let neuf = match demande[0].as_str().unwrap() {
                "transferer" => {
                    let b = copie::transferer(&[p, q], &dest, deplace);
                    b.erreur.map_or_else(|| json!({ "ok": b.arrives.iter().map(hexa).collect::<Vec<_>>() }), |e| json!({ "non": e.0 }))
                }
                "renommer" => resultat(copie::renommer(&p, &nom), un),
                "creer" => resultat(copie::nouveau_dossier(&dest, &nom), un),
                "jeter" => resultat(corbeille::jeter(&p), un),
                "restaurer" => resultat(corbeille::restaurer(&jetes[0]), un),
                _ => resultat(corbeille::vider(&corbeille), |(n, k)| json!([n, k])),
            };
            // seule différence voulue : « nom (2) » trop long, que le nouveau raccourcit au lieu de refuser
            if vieux["non"].as_str().is_some_and(|m| m.contains("nom trop long")) {
                raccourcis += 1;
                continue;
            }
            // un lien brisé porte déjà ce nom : l'ancien parlait de majuscules, le nouveau dit ce qu'il en est
            let deja = |x: &Value, fin: &str| x["non"].as_str().is_some_and(|m| m.ends_with(fin));
            if deja(&vieux, "existe déjà sur ce disque") && deja(&neuf, "existe déjà") {
                continue;
            }
            assert_eq!(neuf, vieux, "tour {tour} : {demande}");
            let (n, v) = (photo(&ici), photo(&autre));
            // un lien jeté : l'ancien notait le dossier de sa cible, et le restaurait donc ailleurs
            let lien = demande[0] == "jeter" && etait_un_lien;
            let (n, v) = if lien { (sans_fiches(n), sans_fiches(v)) } else { (n, v) };
            let ecart: Vec<_> = n.iter().filter(|(k, t)| v.get(*k) != Some(t)).chain(v.iter().filter(|(k, _)| !n.contains_key(*k))).take(4).collect();
            assert!(ecart.is_empty(), "tour {tour} : {demande} : {ecart:#?}\nancien : {:?}", ecart.iter().map(|(k, _)| v.get(*k)).collect::<Vec<_>>());
            gestes += 1;
        }
    }
    assert!(gestes > tours * 8 && raccourcis < gestes / 10, "{gestes}, {raccourcis}");
    let _ = Command::new("rm").arg("-rf").arg(&base).status();
}

fn dehexa(t: &str) -> Vec<u8> {
    (0..t.len() / 2).map(|i| u8::from_str_radix(&t[2 * i..2 * i + 2], 16).unwrap()).collect()
}

/// Tout Unicode : majuscules, caractères trompeurs. Tailles et dates.
#[test]
fn textes() {
    let mut a = Ancien::nouveau();
    let mut ecarts = vec![];
    for bloc in 0..0x11_0u32 {
        let t: Vec<char> = (bloc * 4096..(bloc + 1) * 4096).filter_map(char::from_u32).filter(|c| !matches!(c, '\n' | '⏎')).collect();
        if t.is_empty() {
            continue;
        }
        let vieux = a.demander(json!(["plier", t.iter().collect::<String>()]));
        for (y, c) in vieux.as_array().unwrap().iter().zip(&t) {
            let x: String = noms::plier(*c).collect();
            if *y != x && y != "?" {
                ecarts.push(format!("{c} U+{:04X} : {x} / {y}", *c as u32));
            }
        }
        let l: String = t.iter().flat_map(|c| [*c, '\n']).collect();
        let vus = a.demander(json!(["nom", l]));
        for ((c, y), x) in t.iter().zip(vus.as_str().unwrap().split('⏎')).zip(t.iter().map(|c| noms::visible(c.to_string()))) {
            if x != y {
                ecarts.push(format!("nom U+{:04X} : {x} / {y}", *c as u32));
            }
        }
    }
    assert!(ecarts.is_empty(), "{} : {:?}", ecarts.len(), &ecarts[..ecarts.len().min(40)]);
    let mut h = Hasard(77);
    let maintenant = std::time::UNIX_EPOCH.elapsed().unwrap().as_secs() as i64;
    for i in 0..400 {
        let n = h.n(1 << (1 + i % 50)) as u64;
        assert_eq!(a.demander(json!(["taille", n])), noms::taille(n), "{n}");
        let d = maintenant - h.n(1 << (8 + i % 24)) as i64;
        assert_eq!(a.demander(json!(["date", d])), noms::date(d), "{d}");
    }
}

/// Le type d'un fichier, d'après Qt (sauté sans PySide6 ou sans base de types)
#[test]
fn types_comme_qt() {
    let mut a = Ancien::nouveau();
    let d = racine().with_extension("types");
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    let globs = fs::read_to_string("/usr/share/mime/globs2").unwrap_or_default();
    if globs.is_empty() || a.demander(json!(["types", ch(&d), false])).is_null() {
        return;
    }
    let mut noms: Vec<String> = globs.lines().filter_map(|l| l.split(':').nth(2)).map(|m| m.replace('*', "essai").replace("[0-9]", "3")).collect();
    noms.extend(["sans", "x.TXT", "x.C", "x.c", "x.tar.gz", "x.PDF.exe", "README", "Makefile", "x.xyz", "été.pdf", "core", "x.pdf ", ".pdf", "x.desktop"].map(String::from));
    noms.sort();
    noms.dedup();
    let b = types::base();
    let mut ecarts = vec![];
    let contenus: [&[u8]; 14] = [
        b"", b"bonjour\n", b"\0\x01\x02\xff", b"%PDF-1.4\n%", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", b"\xff\xd8\xff\xe0\0\x10JFIF\0", b"PK\x03\x04\x14\0\0\0", b"#!/bin/sh\n",
        b"#!/usr/bin/python3\n", b"\x7fELF\x02\x01\x01", b"<?xml version=\"1.0\"?><svg xmlns=\"http://www.w3.org/2000/svg\"/>", b"<!DOCTYPE html><html>", b"MZ\x90\0", b"\x1f\x8b\x08\0",
    ];
    for (i, n) in noms.iter().filter(|n| !n.contains('/')).enumerate() {
        let p = d.join(n);
        for (k, c) in contenus.iter().enumerate().filter(|(k, _)| i % 7 == 0 || k % 7 == i % 7 || n.len() < 7) {
            fs::write(&p, c).unwrap();
            let q = a.demander(json!(["types", ch(&p), false]));
            let t = b.de(&p);
            let mut f: HashSet<String> = b.famille(&t).into_iter().collect();
            f.insert("application/octet-stream".into());
            let g: HashSet<String> = q[1].as_array().unwrap().iter().chain(q[2].as_array().unwrap()).chain([&q[0]]).map(|x| x.as_str().unwrap().to_string()).chain(["application/octet-stream".into()]).collect();
            // deux types à égalité et un contenu qui n'est ni l'un ni l'autre : Qt suit l'ordre de son cache, sans importance
            let egalite = ["sdp", "vhd", "wks"].iter().any(|e| n.ends_with(e)) && ![0, 1].contains(&k);
            if (q[0] != t || f != g) && !egalite {
                ecarts.push(format!("{n}, contenu {k} : {t} / {} {:?}", q[0], f.symmetric_difference(&g).collect::<Vec<_>>()));
            }
        }
        let q = a.demander(json!(["types", ch(&p), true]));
        if q[0] != b.du_nom(n.as_bytes()) {
            ecarts.push(format!("{n} (nom seul) : {} / {}", b.du_nom(n.as_bytes()), q[0]));
        }
        let _ = fs::remove_file(&p);
    }
    fs::remove_dir_all(&d).unwrap();
    assert!(ecarts.is_empty(), "{} : {:#?}", ecarts.len(), &ecarts[..ecarts.len().min(30)]);
}
