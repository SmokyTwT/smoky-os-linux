//! Aucune perte : pannes provoquées avant chaque geste, coupure à chaque étape, clé FAT simulée, vrai second disque.

use super::*;
use crate::appels::panne;
use crate::essais::{Bac, arbre};
use std::cell::{Cell, RefCell};
use std::rc::Rc;

struct Lieux {
    _b: Bac,
    src: PathBuf,
    cle: PathBuf,
}

fn lieux() -> Lieux {
    let b = Bac::nouveau();
    for n in ["a.pdf", "b.pdf", "TD/c.pdf"] {
        b.ecrire(&format!("pc/Cours/{n}"), &format!("contenu {n}"));
    }
    std::fs::create_dir(b.chemin("cle")).unwrap();
    Lieux { src: b.chemin("pc/Cours"), cle: b.chemin("cle"), _b: b }
}

fn errno(e: Errno) -> io::Result<()> {
    Err(e.into())
}

/// « cle » est un autre disque : renommer de l'un à l'autre est refusé.
fn autre_disque(cle: &Path, q: &str, p: &Path, de: &Path) -> io::Result<()> {
    if q == "renommer" && p.starts_with(cle) != de.starts_with(cle) { errno(Errno::XDEV) } else { Ok(()) }
}

fn avec(cle: &Path, mut f: impl FnMut(&str, &Path) -> io::Result<()> + 'static) -> panne::Garde {
    let cle = cle.to_path_buf();
    panne::poser(move |q, p, de| autre_disque(&cle, q, p, de).and_then(|_| f(q, p)))
}

fn deplacer_vers(l: &Lieux, quoi: &[&Path]) -> Bilan {
    transferer(&quoi.iter().map(|p| p.to_path_buf()).collect::<Vec<_>>(), &l.cle, true)
}

fn dit(b: &Bilan) -> &str {
    b.erreur.as_ref().map_or("", |e| &e.0)
}

#[test]
fn jamais_d_ecrasement() {
    let b = Bac::nouveau();
    let (d, f) = (b.chemin("ici"), b.ecrire("a.tar.gz", "neuf"));
    b.ecrire("ici/a.tar.gz", "vieux");
    std::os::unix::fs::symlink("/disparu", d.join("a.tar (2).gz")).unwrap();
    let r = transferer(std::slice::from_ref(&f), &d, false);
    assert_eq!(r.arrives, [d.join("a.tar (3).gz")]);
    // copier à côté de soi
    assert_eq!(transferer(std::slice::from_ref(&f), &b.0, false).arrives, [b.chemin("a.tar (2).gz")]);
    assert_eq!(transferer(std::slice::from_ref(&f), &b.0, true).arrives, [f.clone()], "déplacer sur place ne fait rien");
    assert_eq!(arbre(&d)["a.tar.gz"], "vieux");
    // un nom de 255 octets, déjà pris
    let long = format!("{}.pdf", "é".repeat(125));
    b.ecrire(&long, "1");
    let copie = transferer(&[b.chemin(&long)], &b.0, false).arrives.remove(0);
    let n = copie.file_name().unwrap().to_str().unwrap().to_string();
    assert!(n.len() <= 255 && n.ends_with("é (2).pdf"), "{n}");
    for (n, t, e) in [(".bashrc", ".bashrc", ""), ("a.b.c", "a.b", ".c"), ("..x.y", "..x", ".y"), ("a.", "a", "."), ("a", "a", "")] {
        assert_eq!(extension(n.as_bytes()), (t.as_bytes(), e.as_bytes()));
    }
}

#[test]
fn renommer_et_creer() {
    let b = Bac::nouveau();
    let (x, y) = (b.ecrire("x.txt", "x"), b.ecrire("y.txt", "y"));
    assert_eq!(renommer(&x, "y.txt"), refuser("« y.txt » existe déjà"));
    for n in ["", " ", ".", "..", "a/b", "a\0b"] {
        assert_eq!(renommer(&x, n), refuser("Nom impossible : pas de « / », et pas vide"));
    }
    assert_eq!(renommer(&x, &"é".repeat(128)), refuser("Nom trop long"));
    // un lien cassé et un autre nom du même fichier comptent aussi
    std::os::unix::fs::symlink("/disparu", b.chemin("z.txt")).unwrap();
    std::fs::hard_link(&x, b.chemin("X.txt")).unwrap();
    assert!(renommer(&x, "z.txt").is_err() && renommer(&x, "X.txt").is_err());
    std::fs::remove_file(b.chemin("X.txt")).unwrap();
    assert_eq!(renommer(&x, " X.txt ").unwrap(), b.chemin("X.txt"));
    assert_eq!(arbre(&b.0).len(), 3);
    assert_eq!(nouveau_dossier(&b.0, "y.txt"), refuser("« y.txt » existe déjà"));
    assert!(nouveau_dossier(&b.0, "TD 1").unwrap().is_dir());
    assert_eq!(std::fs::read_to_string(y).unwrap(), "y");
}

#[test]
fn renommer_sur_une_cle_sans_majuscules() {
    let b = Bac::nouveau();
    let x = b.ecrire("notes.txt", "x");
    // la clé répond « déjà pris » : c'est le même fichier
    let vu = Rc::new(Cell::new(0));
    let v = vu.clone();
    std::fs::hard_link(&x, b.chemin("Notes.txt")).unwrap();
    let g = panne::poser(move |q, p, _| {
        v.set(v.get() + 1);
        if q == "renommer" && v.get() == 1 {
            // la clé ne montre qu'un nom dans la liste du dossier
            std::fs::remove_file(p).unwrap();
            std::fs::hard_link(p.with_file_name("notes.txt"), p.with_file_name("autre")).unwrap();
            return errno(Errno::EXIST);
        }
        Ok(())
    });
    // « Notes.txt » a disparu : aucun risque, refus simple
    assert!(renommer(&x, "Notes.txt").is_err());
    drop(g);
    assert!(x.exists());
}

#[test]
fn dossier_dans_lui_meme() {
    let l = lieux();
    let r = transferer(std::slice::from_ref(&l.src), &l.src.join("TD"), false);
    assert!(dit(&r).contains("dans lui-même"));
    std::os::unix::fs::symlink(&l.src, l._b.chemin("lien")).unwrap();
    assert!(dit(&transferer(std::slice::from_ref(&l.src), &l._b.chemin("lien/TD"), true)).contains("dans lui-même"));
    assert_eq!(arbre(&l.src).len(), 3);
    assert!(dit(&transferer(&[l._b.chemin("rien")], &l.src, true)).contains("n'existe plus"));
}

/// Coupure juste après « déplacé » : sans écriture forcée, la copie n'est qu'en mémoire.
#[test]
fn original_efface_une_fois_la_copie_ecrite_et_relue() {
    let l = lieux();
    let ordre = Rc::new(RefCell::new(vec![]));
    let (o, cle) = (ordre.clone(), l.cle.clone());
    let g = avec(&l.cle, move |q, p| {
        let q = if q == "lire" && p.starts_with(&cle) { "relire" } else { q };
        if o.borrow().last() != Some(&q.to_string()) {
            o.borrow_mut().push(q.to_string());
        }
        Ok(())
    });
    assert_eq!(deplacer_vers(&l, &[&l.src.join("a.pdf")]).arrives, [l.cle.join("a.pdf")]);
    drop(g);
    let o = ordre.borrow().join(" ");
    assert!(o.ends_with("tout_ecrire lire relire renommer tout_ecrire retirer"), "{o}");
    assert!(!l.src.join("a.pdf").exists());
}

#[test]
fn chaque_geste_peut_echouer() {
    for faute in [Errno::IO, Errno::NOSPC, Errno::NODEV, Errno::ACCESS, Errno::ROFS] {
        for k in 1.. {
            let l = lieux();
            let avant = arbre(&l.src);
            let n = Rc::new(Cell::new(0));
            let c = n.clone();
            let g = avec(&l.cle, move |_, _| {
                c.set(c.get() + 1);
                if c.get() == k { errno(faute) } else { Ok(()) }
            });
            let r = deplacer_vers(&l, &[&l.src]);
            drop(g);
            if n.get() < k {
                assert!(k > 20 && r.erreur.is_none(), "{}", dit(&r));
                break;
            }
            let (reste, copie) = (arbre(&l.src), arbre(&l.cle.join("Cours")));
            for (nom, t) in &avant {
                assert!(reste.get(nom) == Some(t) || copie.get(nom) == Some(t), "{faute:?} au geste {k} : {nom} perdu");
            }
            assert!(copie.iter().all(|(n, t)| avant.get(n) == Some(t) || t == "/"), "{faute:?} au geste {k} : {copie:?}");
            if r.erreur.is_none() {
                assert!(copie == avant && reste.is_empty(), "{faute:?} au geste {k}");
            }
            // clé retirée : le provisoire n'a pas pu être effacé non plus ; la copie suivante s'en charge
            transferer(&[l.cle.join("rien"), l.src.clone()], &l.cle, false);
            transferer(&[l._b.ecrire("x", "x")], &l.cle, false);
            assert!(!arbre(&l.cle).keys().any(|n| n.starts_with(".smoky")), "{faute:?} au geste {k}");
        }
    }
}

/// L'appli meurt juste avant chaque geste. Lancé pour de vrai dans un autre processus, tué net.
#[test]
fn coupure_a_chaque_etape() {
    let attendu = arbre(&lieux().src);
    for k in 1.. {
        let l = lieux();
        let s = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "copie::tests::victime", "--ignored", "--test-threads=1"])
            .env("SRC", &l.src)
            .env("CLE", &l.cle)
            .env("COUPURE", k.to_string())
            .output()
            .unwrap();
        let (reste, copie) = (arbre(&l.src), arbre(&l.cle.join("Cours")));
        for (n, t) in &attendu {
            assert!(reste.get(n) == Some(t) || copie.get(n) == Some(t), "coupure {k} : {n} perdu");
        }
        assert!(copie.is_empty() || copie == attendu, "coupure {k} : {copie:?}");
        transferer(&[l._b.ecrire("x", "x")], &l.cle, false);
        assert!(!arbre(&l.cle).keys().any(|n| n.starts_with(".smoky")), "coupure {k} : provisoire oublié");
        use std::os::unix::process::ExitStatusExt;
        match (s.status.signal(), s.status.code()) {
            (Some(9), _) => {}
            (_, Some(0)) => {
                assert!(k > 20 && !l.src.exists());
                break;
            }
            c => panic!("coupure {k} : {c:?} {}", String::from_utf8_lossy(&s.stdout)),
        }
    }
}

#[test]
#[ignore = "lancé par coupure_a_chaque_etape"]
fn victime() {
    let v = |n| PathBuf::from(std::env::var_os(n).unwrap());
    let (src, cle) = (v("SRC"), v("CLE"));
    let mut reste: u32 = std::env::var("COUPURE").unwrap().parse().unwrap();
    let _g = avec(&cle, move |_, _| {
        reste -= 1;
        if reste == 0 {
            // fin immédiate, sans rien ranger
            rustix::process::kill_process(rustix::process::getpid(), rustix::process::Signal::KILL).unwrap();
        }
        reste = reste.max(1);
        Ok(())
    });
    assert!(transferer(&[src], &cle, true).erreur.is_none());
}

/// Un document enregistré dans le dossier qu'on déplace : effacer l'original le perdrait.
#[test]
fn original_modifie_ou_complete_pendant_la_copie() {
    for (nom, quand) in [("nouveau.pdf", "tout_ecrire"), ("TD/c.pdf", "tout_ecrire")] {
        let l = lieux();
        let mut avant = arbre(&l.src);
        avant.insert(nom.into(), "arrive pendant".into());
        let (p, fait) = (l.src.join(nom), Cell::new(false));
        let g = avec(&l.cle, move |q, _| {
            if q == quand && !fait.replace(true) {
                std::fs::write(&p, "arrive pendant").unwrap();
            }
            Ok(())
        });
        let r = deplacer_vers(&l, &[&l.src]);
        drop(g);
        assert!(dit(&r).contains("a changé pendant la copie"), "{nom} : {}", dit(&r));
        assert_eq!(arbre(&l.src), avant);
        assert!(l.cle.join("Cours/a.pdf").exists());
    }
}

/// Pendant qu'on efface l'original : a.pdf part, b.pdf est enregistré (ou l'inverse).
#[test]
fn original_modifie_pendant_l_effacement() {
    let l = lieux();
    let autre = Rc::new(RefCell::new(None));
    let a = autre.clone();
    let g = avec(&l.cle, move |q, p| {
        if q == "retirer" && a.borrow().is_none() && !p.ends_with("c.pdf") && !p.ends_with("TD") {
            let x = p.with_file_name(if p.ends_with("a.pdf") { "b.pdf" } else { "a.pdf" });
            std::fs::write(&x, "arrive pendant").unwrap();
            *a.borrow_mut() = Some(x);
        }
        Ok(())
    });
    let r = deplacer_vers(&l, &[&l.src]);
    drop(g);
    assert!(dit(&r).contains("n'a pas pu être supprimé"), "{}", dit(&r));
    assert_eq!(std::fs::read_to_string(autre.borrow().as_ref().unwrap()).unwrap(), "arrive pendant");
}

/// Une clé fatiguée rend autre chose que ce qu'on y a écrit.
#[test]
fn copie_relue_differente() {
    let l = lieux();
    let cle = l.cle.clone();
    let g = avec(&l.cle, move |q, p| {
        if q == "lire" && p.starts_with(&cle) && p.ends_with("a.pdf") {
            std::fs::write(p, "contenu a.pdG").unwrap();
        }
        Ok(())
    });
    let r = deplacer_vers(&l, &[&l.src]);
    drop(g);
    assert!(dit(&r).contains("n'est pas identique"), "{}", dit(&r));
    assert_eq!((arbre(&l.src).len(), arbre(&l.cle).len()), (3, 0));
}

#[test]
fn nom_pris_pendant_la_copie() {
    let l = lieux();
    let pris = l.cle.join("a.pdf");
    let g = avec(&l.cle, move |q, _| {
        if q == "tout_ecrire" {
            std::fs::write(&pris, "venu d'ailleurs").unwrap();
        }
        Ok(())
    });
    assert_eq!(deplacer_vers(&l, &[&l.src.join("a.pdf")]).arrives, [l.cle.join("a (2).pdf")]);
    drop(g);
    assert_eq!(arbre(&l.cle).into_iter().collect::<Vec<_>>(), [("a (2).pdf".into(), "contenu a.pdf".into()), ("a.pdf".into(), "venu d'ailleurs".into())]);
}

/// Entre la vérification et le renommage : c'est le noyau qui refuse, pas nous.
#[test]
fn nom_pris_au_dernier_instant() {
    let l = lieux();
    let fait = Cell::new(false);
    let g = panne::poser(move |q, p, _| {
        if q == "renommer" && !fait.replace(true) {
            std::fs::write(p, "à l'instant").unwrap();
        }
        Ok(())
    });
    assert_eq!(deplacer_vers(&l, &[&l.src.join("a.pdf")]).arrives, [l.cle.join("a (2).pdf")]);
    drop(g);
    assert_eq!(std::fs::read_to_string(l.cle.join("a.pdf")).unwrap(), "à l'instant");
}

#[test]
fn provisoire_d_une_copie_en_cours_jamais_nettoye() {
    let l = lieux();
    for n in [".smoky-copie-0123abcd", ".smoky-copie-0123abcd-x", ".smoky-copie-perso", ".smoky-copie-0123abcdef"] {
        std::fs::write(l.cle.join(n), "x").unwrap();
    }
    let fd = ouvrir_lieu(&l.cle).unwrap();
    rustix::fs::flock(&fd, FlockOperation::NonBlockingLockShared).unwrap();
    transferer(&[l.src.join("a.pdf")], &l.cle, false);
    assert_eq!(arbre(&l.cle).len(), 5);
    drop(Reserve(fd));
    transferer(&[l.src.join("b.pdf")], &l.cle, false);
    let noms: Vec<_> = arbre(&l.cle).into_keys().collect();
    assert_eq!(noms, [".smoky-copie-0123abcdef", ".smoky-copie-perso", "a.pdf", "b.pdf"]);
}

/// Ce que font FAT32 et exFAT : majuscules confondues, noms et tailles refusés, ni liens ni droits.
fn fat(l: &Lieux) -> panne::Garde {
    avec(&l.cle, move |q, p| {
        let nom = p.file_name().unwrap().to_string_lossy().into_owned();
        let sur_la_cle = p.components().any(|c| c.as_os_str() == "cle");
        if !sur_la_cle || !matches!(q, "creer" | "dossier" | "lien" | "renommer" | "ecrire") {
            return Ok(());
        }
        if nom.contains([':', '*', '?', '"', '<', '>', '|', '\\']) {
            return errno(Errno::INVAL);
        }
        if matches!(q, "creer" | "dossier") {
            let deja = std::fs::read_dir(p.parent().unwrap())?.flatten();
            if deja.into_iter().any(|e| crate::noms::cle(&e.file_name()) == crate::noms::cle(p.file_name().unwrap())) {
                return errno(Errno::EXIST);
            }
        }
        match q {
            "lien" => errno(Errno::PERM),
            "ecrire" if nom.contains("film") => errno(Errno::FBIG),
            _ => Ok(()),
        }
    })
}

#[test]
fn cle_fat_majuscules_confondues() {
    for noms in [&["notes.txt", "Notes.txt"][..], &["td/x"]] {
        let l = lieux();
        for n in noms {
            l._b.ecrire(&format!("pc/Cours/{n}"), &format!("contenu de {n}"));
        }
        let avant = arbre(&l.src);
        let g = fat(&l);
        let r = deplacer_vers(&l, &[&l.src]);
        drop(g);
        assert!(dit(&r).contains("majuscules"), "{}", dit(&r));
        assert_eq!(arbre(&l.src), avant);
        assert!(arbre(&l.cle.join("Cours")).iter().all(|(n, t)| avant[n] == *t));
    }
}

#[test]
fn cle_fat_refus_expliques() {
    let l = lieux();
    let gros = l._b.ecrire("pc/Cours/film.mkv", "xxxx");
    let interdit = l._b.ecrire("pc/Cours/TD 3 : graphes.pdf", "graphes");
    let lien = l.src.join("lien");
    std::os::unix::fs::symlink("a.pdf", &lien).unwrap();
    let g = fat(&l);
    for (quoi, mot) in [(&gros, "4 Go"), (&interdit, "interdits"), (&lien, "lien")] {
        let r = deplacer_vers(&l, &[quoi]);
        assert!(dit(&r).contains(mot) && a::existe(quoi) && arbre(&l.cle).is_empty(), "{}", dit(&r));
    }
    std::fs::remove_file(&interdit).unwrap();
    std::fs::remove_file(&lien).unwrap();
    let r = deplacer_vers(&l, &[&l.src]);
    assert_eq!(dit(&r), "« Cours » copié sauf 1 élément (film.mkv) : trop gros pour ce disque (4 Go au plus par fichier en FAT32) ; l'original est gardé");
    assert_eq!((arbre(&l.src).len(), arbre(&l.cle.join("Cours")).len()), (4, 3));
    drop(g);
}

#[test]
fn faux_fichiers_et_boucles() {
    let l = lieux();
    rustix::fs::mkfifoat(rustix::fs::CWD, l.src.join("tube"), Mode::RWXU).unwrap();
    std::os::unix::fs::symlink("..", l.src.join("TD/boucle")).unwrap();
    std::os::unix::fs::symlink("/etc", l.src.join("ailleurs")).unwrap();
    let g = avec(&l.cle, |_, _| Ok(()));
    let r = deplacer_vers(&l, &[&l.src]);
    assert!(dit(&r).contains("sauf 1 élément (tube) : ce n'est pas un vrai fichier"), "{}", dit(&r));
    assert_eq!(std::fs::read_link(l.cle.join("Cours/TD/boucle")).unwrap(), Path::new(".."));
    assert!(l.src.join("tube").symlink_metadata().is_ok());
    std::fs::remove_file(l.src.join("tube")).unwrap();
    // les liens partent, jamais ce qu'ils montrent
    assert!(deplacer_vers(&l, &[&l.src]).erreur.is_none() && !l.src.exists());
    assert!(Path::new("/etc/passwd").exists());
    drop(g);
}

#[test]
fn droits_dates_et_dossier_en_lecture_seule() {
    use std::os::unix::fs::PermissionsExt;
    let l = lieux();
    let mode = |p: &Path, m| std::fs::set_permissions(p, PermissionsExt::from_mode(m)).unwrap();
    mode(&l.src.join("a.pdf"), 0o640);
    mode(&l.src.join("TD"), 0o555);
    let vieux = std::time::UNIX_EPOCH + Duration::from_secs(1_000_000_000);
    File::open(l.src.join("a.pdf")).unwrap().set_modified(vieux).unwrap();
    let _ = rustix::fs::setxattr(l.src.join("a.pdf"), "user.note", b"vu", rustix::fs::XattrFlags::empty());
    let c = transferer(std::slice::from_ref(&l.src), &l.cle, false).arrives.remove(0);
    let m = |p: &Path| p.metadata().unwrap();
    assert_eq!((m(&c.join("a.pdf")).mode() & 0o777, m(&c.join("TD")).mode() & 0o777), (0o640, 0o555));
    assert_eq!(m(&c.join("a.pdf")).modified().unwrap(), vieux);
    assert_eq!(m(&c).modified().unwrap(), m(&l.src).modified().unwrap());
    let mut v = [0; 8];
    if rustix::fs::getxattr(l.src.join("a.pdf"), "user.note", &mut v[..]) == Ok(2) {
        assert_eq!(rustix::fs::getxattr(c.join("a.pdf"), "user.note", &mut v[..]), Ok(2));
    }
    mode(&l.cle, 0o755);
    supprimer(&c).unwrap();
    assert!(!c.exists());
    assert_eq!(m(&l.cle).mode() & 0o777, 0o755, "les droits du dossier autour ne changent pas");
}

#[test]
fn arret_en_route() {
    let l = lieux();
    let g = avec(&l.cle, |q, p| if q == "lire" && p.ends_with("b.pdf") { errno(Errno::IO) } else { Ok(()) });
    let (a, b, c) = (l.src.join("a.pdf"), l.src.join("b.pdf"), l.src.join("TD"));
    let r = deplacer_vers(&l, &[&a, &b, &c]);
    assert_eq!(r.arrives, [l.cle.join("a.pdf")]);
    assert_eq!(dit(&r), "« b.pdf » n'a pas été déplacé : erreur de lecture ou d'écriture (disque débranché ?)");
    assert!(!a.exists() && b.exists() && c.exists());
    drop(g);
}

/// /dev/shm est un vrai autre disque : les vrais refus du noyau, les vraies copies.
#[test]
fn vrai_second_disque() {
    let l = lieux();
    let Some(shm) = Path::new("/dev/shm").metadata().ok().filter(|m| m.dev() != l.src.metadata().unwrap().dev()) else { return };
    assert!(shm.is_dir());
    let cle = Bac::dans(Path::new("/dev/shm"));
    let gros: Vec<u8> = (0..5_000_000u32).map(|n| (n * 7 % 251) as u8).collect();
    std::fs::write(l.src.join("gros"), &gros).unwrap();
    std::fs::write(l.src.join(OsStr::from_bytes(b"r\xe9sum\xe9")), "latin").unwrap();
    std::fs::write(l.src.join("vide"), "").unwrap();
    let avant = arbre(&l.src);
    assert!(rustix::fs::rename(&l.src, cle.chemin("x")).is_err());
    let r = transferer(std::slice::from_ref(&l.src), &cle.0, true);
    assert_eq!((dit(&r), r.arrives.len(), l.src.exists()), ("", 1, false));
    assert_eq!(arbre(&cle.chemin("Cours")), avant);
    assert!(std::fs::read(cle.chemin("Cours/gros")).unwrap() == gros);
    // et retour
    transferer(&[cle.chemin("Cours")], l.src.parent().unwrap(), true);
    assert_eq!((arbre(&l.src), arbre(&cle.0).len()), (avant, 0));
}

/// Fichiers de /proc et de /sys : taille annoncée 0, contenu réel.
#[test]
fn fichier_sans_taille() {
    let l = lieux();
    let r = transferer(&["/proc/version".into()], &l.cle, false);
    assert_eq!(std::fs::read(&r.arrives[0]).unwrap(), std::fs::read("/proc/version").unwrap());
}
