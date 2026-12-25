//! La corbeille quand tout va mal : chaque élément est toujours chez lui, ou dans la corbeille avec de quoi le remettre.

use super::*;
use crate::appels::panne;
use crate::essais::{Bac, arbre};
use crate::etat::tests::{Compte, compte};
use rustix::io::Errno;
use std::cell::Cell;
use std::collections::BTreeMap;
use std::rc::Rc;

const FAUTES: [Errno; 4] = [Errno::IO, Errno::NOSPC, Errno::ACCESS, Errno::ROFS];

/// Ce que la corbeille `base` sait remettre à sa place : chemin d'origine et contenu
fn restaurable(base: &Path) -> BTreeMap<PathBuf, BTreeMap<String, String>> {
    let mut m = BTreeMap::new();
    for e in std::fs::read_dir(base.join("files")).into_iter().flatten().flatten() {
        let Ok(t) = std::fs::read(fiche(base, &e.file_name())) else { continue };
        let Some(o) = t.split(|o| *o == b'\n').find_map(|l| l.strip_prefix(b"Path=")) else { continue };
        m.insert(base.parent().unwrap().join(lire_protege(o)), arbre(&e.path()));
    }
    m
}

/// `disque` : la corbeille est sur un autre disque que le compte (renommer d'un côté à l'autre est refusé)
fn a_chaque_geste(disque: bool, geste: impl Fn(&Path, &Path) -> bool, prepare: impl Fn(&Compte, &Path) -> PathBuf, permis: impl Fn(&str) -> bool) {
    for faute in FAUTES {
        for k in 1.. {
            let c = compte();
            let base = c.b.chemin(&nom_de_disque());
            preparer(&base).unwrap();
            let quoi = prepare(&c, &base);
            let avant = arbre(&c.m("Cours"));
            let avant = if avant.is_empty() { restaurable(&base).remove(&c.m("Cours")).unwrap() } else { avant };
            let (n, b2, lui) = (Rc::new(Cell::new(0)), base.clone(), Rc::new(Cell::new(String::new())));
            let (compte, qui) = (n.clone(), lui.clone());
            let g = panne::poser(move |q, p, de| {
                if disque && q == "renommer" && p.starts_with(&b2) != de.starts_with(&b2) {
                    return Err(Errno::XDEV.into());
                }
                compte.set(compte.get() + 1);
                if compte.get() == k {
                    qui.set(q.into());
                    return Err(faute.into());
                }
                Ok(())
            });
            let ok = geste(&quoi, &base);
            drop(g);
            if n.get() < k {
                assert!(ok);
                break;
            }
            let (ici, la) = (arbre(&c.m("Cours")), restaurable(&base).remove(&c.m("Cours")).unwrap_or_default());
            for (nom, t) in &avant {
                assert!(ici.get(nom) == Some(t) || la.get(nom) == Some(t), "{faute:?} au geste {k} : {nom} perdu ; chez lui {ici:?}, jeté {la:?}");
            }
            // jamais de fiche sans élément, sauf si c'est son effacement qui a échoué
            for e in std::fs::read_dir(base.join("info")).unwrap().flatten() {
                let nom = e.file_name().to_string_lossy().replace(".trashinfo", "");
                assert!(existe(&base.join("files").join(&nom)) || permis(&lui.take()), "{faute:?} au geste {k} : fiche seule {nom}");
            }
        }
    }
}

fn jeter_ici(q: &Path, base: &Path) -> bool {
    jeter_dans(q, q.file_name().unwrap(), base).is_ok()
}

#[test]
fn jeter_chaque_geste_peut_echouer() {
    for disque in [false, true] {
        a_chaque_geste(disque, jeter_ici, |c, _| c.m("Cours"), |_| false);
    }
}

#[test]
fn restaurer_chaque_geste_peut_echouer() {
    let jete = |c: &Compte, base: &Path| jeter_dans(&c.m("Cours"), OsStr::new("Cours"), base).ok().unwrap();
    for disque in [false, true] {
        a_chaque_geste(disque, |t, _| restaurer(t).is_ok(), jete, |q| q == "effacer");
    }
}

/// Un élément qui résiste au vidage garde sa fiche ; les autres partent.
#[test]
fn vider_chaque_geste_peut_echouer() {
    for k in 1.. {
        let c = compte();
        for n in ["Cours", "a.txt", "Zoo"] {
            jeter(&c.m(n)).unwrap();
        }
        let base = donnees().join("Trash");
        let n = Rc::new(Cell::new(0));
        let compte = n.clone();
        let g = panne::poser(move |_, _, _| {
            compte.set(compte.get() + 1);
            if compte.get() == k { Err(Errno::IO.into()) } else { Ok(()) }
        });
        let (faits, rates) = vider(&du_compte()).unwrap();
        drop(g);
        let reste = std::fs::read_dir(du_compte()).unwrap().count() as u64;
        assert_eq!((faits + rates, rates), (3, reste), "geste {k}");
        assert_eq!(restaurable(&base).len() as u64, reste, "geste {k} : un élément sans fiche");
        if n.get() < k {
            break;
        }
    }
}

/// Corbeille d'un autre disque, et coupure juste avant chaque geste, dans un vrai processus tué net.
#[test]
fn coupure_a_chaque_etape() {
    for quoi in ["jeter", "restaurer"] {
        for k in 1.. {
            let b = Bac::nouveau();
            for n in ["a.pdf", "b.pdf", "TD/c.pdf"] {
                b.ecrire(&format!("Cours/{n}"), n);
            }
            let base = b.chemin(&nom_de_disque());
            preparer(&base).unwrap();
            let attendu = arbre(&b.chemin("Cours"));
            if quoi == "restaurer" {
                assert!(jeter_ici(&b.chemin("Cours"), &base));
            }
            let s = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--exact", "corbeille::tests::victime", "--ignored", "--test-threads=1"])
                .env("LIEU", &b.0)
                .env("QUOI", quoi)
                .env("COUPURE", k.to_string())
                .output()
                .unwrap();
            let (ici, la) = (arbre(&b.chemin("Cours")), restaurable(&base).remove(&b.chemin("Cours")).unwrap_or_default());
            for (n, t) in &attendu {
                assert!(ici.get(n) == Some(t) || la.get(n) == Some(t), "{quoi}, coupure {k} : {n} perdu");
            }
            use std::os::unix::process::ExitStatusExt;
            match (s.status.signal(), s.status.code()) {
                (Some(9), _) => {}
                (_, Some(0)) => {
                    assert!(k > 15, "{k}");
                    break;
                }
                c => panic!("{quoi}, coupure {k} : {c:?} {}", String::from_utf8_lossy(&s.stdout)),
            }
        }
    }
}

#[test]
#[ignore = "lancé par coupure_a_chaque_etape"]
fn victime() {
    let b = PathBuf::from(std::env::var_os("LIEU").unwrap());
    let mut reste: u32 = std::env::var("COUPURE").unwrap().parse().unwrap();
    let (base, cours) = (b.join(nom_de_disque()), b.join("Cours"));
    let b2 = base.clone();
    let _g = panne::poser(move |q, p, de| {
        if q == "renommer" && p.starts_with(&b2) != de.starts_with(&b2) {
            return Err(Errno::XDEV.into());
        }
        reste -= 1;
        if reste == 0 {
            rustix::process::kill_process(rustix::process::getpid(), rustix::process::Signal::KILL).unwrap();
        }
        reste = reste.max(1);
        Ok(())
    });
    if std::env::var("QUOI").unwrap() == "jeter" { assert!(jeter_ici(&cours, &base)) } else { assert!(restaurer(&base.join("files/Cours")).is_ok()) }
}

#[test]
fn fausses_corbeilles() {
    let c = compte();
    let base = c.b.chemin("cle").join(nom_de_disque());
    preparer(&base).unwrap();
    // une fiche piégée ne dépose rien hors de la clé
    for piege in ["/etc/x", "../../maison/x", "lien/x"] {
        std::os::unix::fs::symlink(c.m(""), c.b.chemin("cle/lien")).ok();
        std::fs::write(base.join("files/x"), "piège").unwrap();
        std::fs::write(base.join("info/x.trashinfo"), format!("[Trash Info]\nPath={piege}\n")).unwrap();
        assert!(restaurer(&base.join("files/x")).unwrap_err().0.contains("hors de ce disque"), "{piege}");
        assert!(existe(&base.join("files/x")) && !c.m("x").exists());
    }
    // une corbeille qui est un lien vers des documents n'est jamais vidée
    let faux = c.b.chemin("autre");
    std::fs::create_dir(&faux).unwrap();
    std::os::unix::fs::symlink(c.m(""), faux.join(nom_de_disque())).unwrap();
    std::fs::create_dir(c.m("files")).unwrap();
    std::fs::write(c.m("files/cher"), "").unwrap();
    assert!(vider(&faux.join(nom_de_disque()).join("files")).is_err());
    assert!(c.m("files/cher").exists() && du_disque(&faux).is_none());
    // un lien jeté puis vidé : sa cible reste
    std::os::unix::fs::symlink(c.m("Cours"), c.m("vers")).unwrap();
    let t = jeter(&c.m("vers")).unwrap();
    assert_eq!(restaurer(&t).unwrap(), c.m("vers"));
    jeter(&c.m("vers")).unwrap();
    assert_eq!(vider(&du_compte()).unwrap(), (1, 0));
    assert_eq!(arbre(&c.m("Cours")).len(), 3);
    // deux du même nom, l'emplacement d'origine repris
    let (a, x) = (jeter(&c.m("a.txt")).unwrap(), c.b.ecrire("maison/a.txt", "neuf"));
    let b = jeter(&x).unwrap();
    assert_ne!(a, b);
    c.b.ecrire("maison/a.txt", "encore");
    assert_eq!(restaurer(&b).unwrap(), c.m("a (2).txt"));
    assert_eq!((std::fs::read_to_string(c.m("a.txt")).unwrap(), std::fs::read_to_string(c.m("a (2).txt")).unwrap()), ("encore".into(), "neuf".into()));
}
