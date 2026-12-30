//! Le jeton ne quitte jamais la Moodle, les téléchargements se reprennent sans mélange, et rien de ce que la personne a écrit n'est
//! perdu. Le vrai client, le vrai programme (`--actualiser`), la fausse Moodle locale.

mod commun;
use commun::{Banc, JETON, Python, sans_relais};
use serde_json::{Value, json};
use smoky_campus::depot::{self, Cache};
use smoky_campus::echeances::{self, Echeances};
use smoky_campus::horsligne::{Emplacements, Etat, Fichier};
use smoky_campus::moodle::{Erreur, Moodle};
use smoky_campus::reseau::Arret;
use smoky_campus::versplanner;
use smoky_planner::modele::Planner;
use std::collections::HashSet;
use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;

/// Répond à chaque connexion par `f(chemin demandé)` ; retient les chemins demandés.
fn serveur(f: impl Fn(&str, &mut TcpStream) + Send + 'static) -> (String, Arc<Mutex<Vec<String>>>) {
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    let (url, vues) = (format!("http://{}", l.local_addr().unwrap()), Arc::new(Mutex::new(vec![])));
    let v = vues.clone();
    std::thread::spawn(move || {
        for c in l.incoming() {
            let mut c = c.unwrap();
            let mut recu = vec![];
            let mut tampon = [0; 4096];
            while !recu.windows(4).any(|w| w == b"\r\n\r\n") {
                match c.read(&mut tampon) {
                    Ok(n) if n > 0 => recu.extend_from_slice(&tampon[..n]),
                    _ => break,
                }
            }
            let chemin = String::from_utf8_lossy(&recu).split(' ').nth(1).unwrap_or_default().to_string();
            v.lock().unwrap().push(chemin.clone());
            f(&chemin, &mut c);
        }
    });
    (url, vues)
}

fn envoyer(c: &mut TcpStream, tete: &str, corps: &str) {
    let _ = write!(c, "HTTP/1.1 {tete}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{corps}", corps.len());
}

fn vide(d: &Path) -> bool {
    fs::read_dir(d).unwrap().next().is_none()
}

#[test]
fn redirections() {
    sans_relais();
    let b = Banc::nouveau();
    let dest = b.d.join("recu/cours.pdf");
    let (autre, ailleurs) = serveur(|_, c| envoyer(c, "200 OK", "cours"));
    let code: String = JETON.bytes().map(|o| format!("%{o:02x}")).collect();
    let deux_fois = code.replace('%', "%25");
    for (vers, attendu) in [
        (format!("{autre}{{ADRESSE}}"), Err("hors de la Moodle")),
        (format!("{autre}/?retour={code}"), Err("hors de la Moodle")),
        (format!("{autre}/?retour={deux_fois}"), Err("hors de la Moodle")),
        ("file:///etc/passwd".into(), Err("refusée")),
        ("{ADRESSE}".into(), Ok(())),
        // Moodle peut ranger ses fichiers chez un hébergeur (adresse signée, sans le jeton)
        (format!("{autre}/objet?signature=abc"), Ok(())),
    ] {
        let premiere = Mutex::new(true);
        let redirige = vers.clone();
        let (site, _) = serveur(move |chemin, c| {
            if std::mem::take(&mut *premiere.lock().unwrap()) {
                envoyer(c, &format!("302 X\r\nLocation: {}", redirige.replace("{ADRESSE}", chemin)), "");
            } else {
                envoyer(c, "200 OK", "cours");
            }
        });
        ailleurs.lock().unwrap().clear();
        let m = Moodle::nouvelle(&site, JETON).unwrap();
        let r = m.telecharger(&format!("{site}/pluginfile.php/1/cours.pdf"), &dest, None, None);
        match attendu {
            Err(t) => {
                let e = r.unwrap_err().to_string();
                assert!(e.contains(t) && !e.contains(JETON), "{vers} : {e}");
                assert!(ailleurs.lock().unwrap().is_empty() && vide(dest.parent().unwrap()), "{vers}");
            }
            Ok(()) => {
                r.unwrap();
                assert_eq!(fs::read(&dest).unwrap(), b"cours", "{vers}");
                fs::remove_file(&dest).unwrap();
            }
        }
        assert!(!ailleurs.lock().unwrap().iter().any(|v| v.contains(JETON)));
    }
    assert_eq!(*ailleurs.lock().unwrap(), ["/objet?signature=abc"]);
}

#[test]
fn redirection_sans_fin_et_reponse_sans_fin() {
    sans_relais();
    let b = Banc::nouveau();
    let (site, vues) = serveur(|chemin, c| envoyer(c, &format!("302 X\r\nLocation: {chemin}"), ""));
    let m = Moodle::nouvelle(&site, JETON).unwrap();
    assert!(m.telecharger(&format!("{site}/x"), &b.d.join("x"), None, None).is_err());
    assert!(vues.lock().unwrap().len() < 30);
    // la réponse d'un service : lue jusqu'à une limite, puis coupée
    let (site, _) = serveur(|_, c| {
        let _ = c.write_all(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n[");
        while c.write_all(&[b' '; 65536]).is_ok() {}
    });
    let e = Moodle::nouvelle(&site, JETON).unwrap().infos().unwrap_err().to_string();
    assert!(e.contains("trop grosse"), "{e}");
}

/// Ni dans la liste des programmes, ni dans leur environnement : les autres comptes la voient.
#[test]
fn jeton_absent_des_commandes() {
    sans_relais();
    let b = Banc::nouveau();
    // propre à ce lancement : rien d'autre ne le contient
    let secret = format!("prive{}jeton", std::process::id());
    let (dit, demandes) = channel::<()>();
    let (libere, attend): (_, Receiver<()>) = channel();
    let attend = Mutex::new(attend);
    let (site, _) = serveur(move |_, c| {
        dit.send(()).unwrap();
        attend.lock().unwrap().recv().unwrap();
        envoyer(c, "200 OK", "{}");
    });
    let m = Moodle::nouvelle(&site, &secret).unwrap();
    std::thread::scope(|s| {
        s.spawn(|| m.telecharger(&format!("{site}/a.pdf"), &b.d.join("a.pdf"), None, None).unwrap());
        demandes.recv().unwrap();
        let mut lus = 0;
        for p in fs::read_dir("/proc").unwrap().flatten() {
            for f in ["cmdline", "environ"] {
                if let Ok(t) = fs::read(p.path().join(f)) {
                    lus += 1;
                    assert!(!t.windows(secret.len()).any(|w| w == secret.as_bytes()), "{} : {}", p.path().join(f).display(), String::from_utf8_lossy(&t));
                }
            }
        }
        assert!(lus > 1);
        libere.send(()).unwrap();
    });
}

const GROS: usize = 1 << 20;

/// Des octets qui passent dans du JSON
fn gros(graine: usize) -> String {
    (0..GROS).map(|i| char::from(b'a' + ((i / 7 + i * i / 91 + graine) % 26) as u8)).collect()
}

#[test]
fn reprise_apres_une_coupure() {
    sans_relais();
    let mut py = Python::nouveau();
    let b = Banc::nouveau();
    let (dest, un, autre) = (b.d.join("recu/td1.pdf"), gros(0), gros(3));
    let ici = "/14/mod_folder/content/0/td1.pdf";
    let adresse = format!("{}/webservice/pluginfile.php{ici}", py.url);
    let m = Moodle::nouvelle(&py.url, JETON).unwrap();
    let essai = |m: &Moodle| {
        m.telecharger(&adresse, &dest, None, None).map(|()| fs::read_to_string(&dest).unwrap()).map_err(|e| {
            assert!(!e.to_string().contains(JETON), "{e}");
            e.to_string()
        })
    };
    let noms = || fs::read_dir(dest.parent().unwrap()).unwrap().map(|f| f.unwrap().file_name().into_string().unwrap()).collect::<Vec<_>>();

    // la suite seulement, même coupé deux fois
    py.poser(json!({"corps": {ici: un}, "coupes": ["td1.pdf"]}));
    for _ in 0..2 {
        assert!(essai(&m).unwrap_err().contains("reprendra la suite"));
        assert!(!dest.exists() && noms().iter().all(|n| n.starts_with('.') && n.ends_with(".tmp")));
    }
    // jeton périmé entre-temps : ce qui est reçu reste
    assert_eq!(essai(&Moodle::nouvelle(&py.url, "perime").unwrap()).unwrap_err(), "Invalid token");
    py.poser(json!({"coupes": [], "plages": []}));
    assert_eq!(essai(&m).unwrap(), un);
    assert_eq!(py.lire("plages"), json!([["td1.pdf", format!("bytes={}-", GROS * 3 / 4)]]));
    assert_eq!(noms(), ["td1.pdf"]);

    // recommence quand la suite n'est pas sûre
    for (cas, reglage, voulu) in [
        ("Range ignoré", json!({"reprise": false}), &un),
        ("fichier remplacé, même taille", json!({"corps": {ici: autre}}), &autre),
        ("fichier raccourci", json!({"corps": {ici: "%PDF court"}}), &"%PDF court".to_string()),
        ("ETag disparu", json!({"etag": false}), &un),
    ] {
        fs::remove_file(&dest).unwrap();
        py.poser(json!({"corps": {ici: un}, "coupes": ["td1.pdf"], "reprise": true, "etag": true}));
        assert!(essai(&m).unwrap_err().contains("reprendra"), "{cas}");
        py.poser(json!({"coupes": []}));
        py.poser(reglage);
        assert!(essai(&m).as_ref() == Ok(voulu), "{cas}");
        assert_eq!(noms(), ["td1.pdf"], "{cas}");
    }

    // sans repère, rien n'est gardé, et rien n'est pris pour un fichier complet
    fs::remove_file(&dest).unwrap();
    py.poser(json!({"corps": {ici: un}, "coupes": ["td1.pdf"], "etag": false}));
    assert!(essai(&m).unwrap_err().contains("incomplet"));
    assert!(noms().is_empty());

    // annulé pendant l'attente : tout de suite, sans reste
    py.poser(json!({"coupes": [], "lenteur": {"td1.pdf": 60}}));
    let arret = Arret::default();
    std::thread::scope(|s| {
        let t = s.spawn(|| m.telecharger(&adresse, &dest, Some(&arret), None));
        std::thread::sleep(Duration::from_millis(200));
        arret.demander();
        assert_eq!(t.join().unwrap().unwrap_err().to_string(), "téléchargement annulé");
    });
    assert!(noms().is_empty());

    // jeton refusé : c'est dit, et la réponse n'est pas prise pour le fichier
    py.poser(json!({"lenteur": {}}));
    let e = Moodle::nouvelle(&py.url, "mauvais").unwrap();
    assert!(matches!(e.infos(), Err(Erreur::Jeton(_))));
    assert!(essai(&e).is_err() && noms().is_empty());
    // panne du serveur
    assert!(m.telecharger(&format!("{}/autre/x.pdf", py.url), &dest, None, None).unwrap_err().to_string().contains("404"));
}

/// Un cours d'un seul fichier, à une date et d'une taille données
fn module(py: &Python, taille: usize, date: i64) -> Vec<Value> {
    vec![json!({"type": "file", "filename": "td1.pdf", "filesize": taille, "timemodified": date,
        "fileurl": format!("{}/webservice/pluginfile.php/14/mod_folder/content/0/td1.pdf", py.url)})]
}

fn gardes(d: &Path) -> Vec<String> {
    let mut l: Vec<PathBuf> = fs::read_dir(d).unwrap().map(|f| f.unwrap().path()).filter(|p| p.to_string_lossy().contains("gardé du")).collect();
    assert!(l.iter().all(|p| p.extension().is_some_and(|e| e == "pdf")), "{l:?}");
    l.sort();
    l.into_iter().map(|p| fs::read_to_string(p).unwrap()).collect()
}

#[test]
fn fichier_annote_puis_remplace_par_l_enseignant() {
    sans_relais();
    let mut py = Python::nouveau();
    let b = Banc::nouveau();
    let ici = "/14/mod_folder/content/0/td1.pdf";
    let m = Moodle::nouvelle(&py.url, JETON).unwrap();
    let e = Emplacements::ouvrir(&b.lieux);
    let (vieux, neuf) = ("A".repeat(5000), "B".repeat(5000)); // même taille : la date le dit
    let place = |py: &Python, date| -> Fichier { e.fichiers("Automatique L1", module(py, 5000, date).iter()).remove(0) };
    let recevoir = |f: &Fichier| m.telecharger(&f.url, &f.dest, None, Some(&|recu| e.ranger(f, recu))).unwrap();
    let lu = |f: &Fichier| fs::read_to_string(&f.dest).unwrap();

    py.poser(json!({"corps": {ici: vieux}}));
    let f = place(&py, 1000);
    let d = f.dest.parent().unwrap().to_path_buf();
    recevoir(&f);
    assert!(e.etat(&f) == Etat::Present && lu(&f) == vieux);

    // annoté, l'enseignant n'a rien changé : toujours présent
    let annote = vieux.clone() + " annoté";
    fs::write(&f.dest, &annote).unwrap();
    assert!(e.etat(&place(&py, 1000)) == Etat::Present);
    // date changée, même contenu : la version annotée reste à sa place, sans double
    let f = place(&py, 3000);
    assert!(e.etat(&f) == Etat::Nouvelle);
    recevoir(&f);
    assert!(e.etat(&f) == Etat::Present && lu(&f) == annote && gardes(&d).is_empty());
    // vraiment remplacé : la version annotée est gardée à côté
    py.poser(json!({"corps": {ici: neuf}}));
    let f = place(&py, 4000);
    recevoir(&f);
    assert_eq!((lu(&f), gardes(&d)), (neuf.clone(), vec![annote.clone()]));
    // jamais annoté : simplement remplacé
    py.poser(json!({"corps": {ici: vieux}}));
    let f = place(&py, 5000);
    recevoir(&f);
    assert_eq!((lu(&f), gardes(&d).len()), (vieux.clone(), 1));
    // annoté pendant le téléchargement
    py.poser(json!({"corps": {ici: neuf}}));
    let f = place(&py, 6000);
    let pendant = |recu: &Path| {
        fs::write(&f.dest, "entre-temps").unwrap();
        e.ranger(&f, recu)
    };
    m.telecharger(&f.url, &f.dest, None, Some(&pendant)).unwrap();
    let mut g = gardes(&d);
    g.sort();
    assert_eq!((lu(&f), g), (neuf, vec![annote, "entre-temps".into()]));

    // la liste des places : ni jeton, ni adresse, lisible par la personne seule
    e.enregistrer();
    let p = b.lieux.donnees.join("telechargements.json");
    let t = fs::read_to_string(&p).unwrap();
    assert!(!t.contains(JETON) && !t.contains("127.0.0.1"));
    assert_eq!(fs::metadata(&p).unwrap().permissions().mode() & 0o777, 0o600);
    // restaurée d'ailleurs : aucun nom n'y fait sortir du dossier du cours
    for piege in ["../../x", "/etc/passwd", "..", ".cache", "a/b"] {
        fs::write(&p, json!({"dossiers": {"Automatique L1": {"14/mod_folder/content/td1.pdf": {"nom": piege}}}}).to_string()).unwrap();
        let _ = fs::remove_file(b.lieux.donnees.join("telechargements.json.bak"));
        let l = Emplacements::ouvrir(&b.lieux).fichiers("Automatique L1", module(&py, 5000, 1).iter());
        assert_eq!(l[0].dest.parent().unwrap(), d, "{piege}");
    }
}

#[test]
fn copies_abimees_et_droits() {
    let b = Banc::nouveau();
    let f = b.lieux.donnees.join("cache.json");
    let mut c = Cache::ouvrir(&b.lieux);
    assert!(c.site().is_empty() && c.cours().is_empty(), "rien : une copie vide");
    for site in ["https://un.example", "https://deux.example"] {
        c.d.insert("site".into(), json!(site));
        c.enregistrer().unwrap();
    }
    // coupure de courant pendant l'écriture : la version d'avant
    for abime in [&b""[..], b"{\"site\": \"https://de", b"\0\0\0", b"[]"] {
        fs::write(&f, abime).unwrap();
        assert_eq!(Cache::ouvrir(&b.lieux).site(), "https://un.example", "{abime:?}");
    }
    for n in ["cache.json", "cache.json.bak"] {
        fs::write(b.lieux.donnees.join(n), "x").unwrap();
    }
    assert!(Cache::ouvrir(&b.lieux).site().is_empty());
    // les états d'une autre Moodle ne servent jamais
    fs::write(b.lieux.donnees.join("echeances.json"), json!({"version": 1, "site": "https://un.example", "etats": {"1": {"etat": "rendu"}}, "autres": []}).to_string()).unwrap();
    let e = Echeances::ouvrir(&b.lieux);
    assert!(!e.pour("https://un.example").is_empty() && e.pour("https://deux.example").is_empty());
    // écriture impossible : une erreur, pas un arrêt
    fs::create_dir_all(b.lieux.donnees.join("cache.json.tmp/x")).unwrap();
    assert!(c.enregistrer().is_err());
}

#[test]
fn planner_reste_celui_de_la_personne() {
    let b = Banc::nouveau();
    let now = 1_796_808_000.0;
    let liste = |l: &[Value]| echeances::liste(l, &Default::default(), "https://m.example", &HashSet::new(), now);
    // une Moodle déréglée ou hostile ne remplit pas Planner
    let l: Vec<Value> = (0..20_000).map(|i| json!({"id": i, "name": format!("D{i}"), "course": "", "due": now + 86_400.0 + i as f64})).collect();
    let l = liste(&l);
    for _ in 0..3 {
        versplanner::reporter(&b.lieux, "https://m.example", &l, now).unwrap();
    }
    let n = Planner::ouvrir(b.lieux.planner.clone()).devoirs.len();
    assert!(n > 100 && n <= 1000, "{n}");
    // illisible : jamais écrasé
    fs::remove_file(b.lieux.donnees.join("liens-planner.json")).unwrap();
    let _ = fs::remove_file(b.lieux.planner.with_extension("json.bak"));
    fs::write(&b.lieux.planner, "{\"sessions\": [{\"id\"").unwrap();
    let _ = versplanner::reporter(&b.lieux, "https://m.example", &l[..1], now);
    assert_eq!(fs::read_to_string(&b.lieux.planner).unwrap(), "{\"sessions\": [{\"id\"");
}

/// Planner est en train d'écrire : Campus attend son tour, aucune des deux écritures n'est perdue.
#[test]
fn devoir_ajoute_sous_le_verrou() {
    let b = Banc::nouveau();
    let now = 1_796_808_000.0;
    let l = echeances::liste(&[json!({"id": 1, "name": "De Campus", "course": "", "due": now})], &Default::default(), "https://m.example", &HashSet::new(), now);
    let mut p = Planner::ouvrir(b.lieux.planner.clone());
    std::thread::scope(|s| {
        let verrou = p.verrouiller();
        let t = s.spawn(|| versplanner::ajouter(&b.lieux, "https://m.example", &l[0]).unwrap());
        std::thread::sleep(Duration::from_millis(300));
        assert!(!t.is_finished(), "Campus a écrit sans attendre");
        p.ajouter_devoir("Autre devoir", "", "2026-12-20");
        p.enregistrer().unwrap();
        drop(verrou);
    });
    let mut titres: Vec<String> = Planner::ouvrir(b.lieux.planner.clone()).devoirs.into_iter().map(|d| d.titre).collect();
    titres.sort();
    assert_eq!(titres, ["Autre devoir", "De Campus"]);
}

// ==================================================================== le programme

fn lancer(b: &Banc, args: &[&str]) -> Output {
    let mut c = Command::new(env!("CARGO_BIN_EXE_smoky-campus"));
    c.args(args).env("SMOKY_CAMPUS_DIR", &b.lieux.donnees).env("SMOKY_CAMPUS_FILES", &b.lieux.fichiers).env("SMOKY_PLANNER_DIR", b.d.join("planner"));
    c.env("SMOKY_SECRET_TOOL", b.d.join("secret-tool")).env("SMOKY_BUSCTL", b.d.join("busctl")).env("no_proxy", "*").env_remove("SMOKY_CAMPUS_NOW");
    c.stdin(Stdio::null()).output().unwrap()
}

#[test]
fn echeances_sans_fenetre() {
    let mut py = Python::nouveau();
    let b = Banc::nouveau();
    let ancien = json!({"site": py.url, "fetched": 5, "userid": 42, "courses": [{"id": 7}, {"id": 9}], "contents": {"7": ["garde"]}, "assignments": []});
    let cache = b.lieux.donnees.join("cache.json");
    let titres = || {
        let mut l: Vec<String> = Planner::ouvrir(b.lieux.planner.clone()).devoirs.into_iter().map(|d| d.titre).collect();
        l.sort();
        l
    };
    // jamais connecté
    b.outil("busctl", "echo 'aoao 1 \"/org/freedesktop/secrets/collection/kdewallet/1\" 0'");
    b.outil("secret-tool", &format!("echo {JETON}"));
    assert_eq!(lancer(&b, &["--actualiser"]).status.code(), Some(3));
    fs::write(&cache, ancien.to_string()).unwrap();

    // trousseau fermé : « secret-tool lookup » ferait surgir la demande de mot de passe
    for corps in ["echo 'aoao 0 1 \"/org/x/1\"'", "exit 1"] {
        b.outil("busctl", corps);
        assert_eq!(lancer(&b, &["--actualiser"]).status.code(), Some(4));
    }
    assert!(b.appels("secret-tool").is_empty() && py.lire("appels") == json!([]));

    // jeton refusé : trousseau et copie intacts
    b.outil("busctl", "echo 'aoao 1 \"/org/freedesktop/secrets/collection/kdewallet/1\" 0'");
    b.outil("secret-tool", "echo perime");
    assert_eq!(lancer(&b, &["--actualiser"]).status.code(), Some(3));
    assert_eq!((b.appels("secret-tool").len(), b.json("cache.json")), (1, ancien));

    b.outil("secret-tool", &format!("echo {JETON}"));
    let r = lancer(&b, &["--actualiser"]);
    assert_eq!((r.status.code(), r.stdout.len(), String::from_utf8_lossy(&r.stderr).as_ref()), (Some(0), 0, ""));
    assert_eq!(titres(), ["Leçon piégée", "Quiz 1", "TD 1 à rendre"]);
    let c = b.json("cache.json");
    assert_eq!((c["assignments"].as_array().unwrap().len(), &c["contents"], &c["fetched"]), (2, &json!({"7": ["garde"]}), &json!(5)));
    // léger : ni contenus ni notes
    let appels = py.lire("appels").to_string();
    assert!(!appels.contains("core_course_get_contents") && !appels.contains("gradereport") && appels.contains("mod_assign_get_assignments"));

    // hors ligne : rien ne change, rien d'indiscret
    let avant = b.tout();
    let donnees = |l: Vec<(PathBuf, Vec<u8>)>| l.into_iter().filter(|(p, _)| p.extension().is_some_and(|e| e == "json")).collect::<Vec<_>>();
    py.poser(json!({"pannes": ["core_enrol_get_users_courses", "mod_assign_get_assignments"]}));
    let r = lancer(&b, &["--actualiser"]);
    let dit = String::from_utf8_lossy(&r.stderr).into_owned();
    assert_eq!(r.status.code(), Some(1));
    assert!(dit.contains("échéances de Campus non actualisées") && !dit.contains("127.0.0.1") && !dit.contains(JETON), "{dit}");
    assert_eq!(donnees(b.tout()), donnees(avant));
    for (p, t) in b.tout() {
        assert!(p.file_name().unwrap() == "secret-tool" || !String::from_utf8_lossy(&t).contains(JETON), "{}", p.display());
    }
}

#[test]
fn commande() {
    let b = Banc::nouveau();
    let r = lancer(&b, &["--version"]);
    assert!(r.status.success() && String::from_utf8_lossy(&r.stdout).starts_with("smoky-campus "));
    for args in [&["--inconnu"][..], &["fichier.pdf"], &["https://moodle.example"], &["--actualiser", "x"]] {
        assert_eq!(lancer(&b, args).status.code(), Some(64), "{args:?}");
    }
    let png = b.d.join("vue.png");
    let r = lancer(&b, &["--capture", png.to_str().unwrap(), "cours", "768x900"]);
    assert!(r.status.success() && fs::read(&png).unwrap().starts_with(b"\x89PNG"), "{}", String::from_utf8_lossy(&r.stderr));
    assert!(vide(&b.lieux.donnees), "la démonstration n'écrit rien chez la personne");
    assert_eq!(lancer(&b, &["--capture", png.to_str().unwrap(), "inconnu"]).status.code(), Some(2));
}

#[test]
fn noms_distants() {
    for (n, bon) in [("../../etc/passwd", false), (".bashrc", false), ("a/b\\c", false), ("", false), ("..", false), ("cours.pdf", true)] {
        let s = depot::nom_sur(n);
        assert!(!s.contains('/') && !s.starts_with('.') && !s.is_empty() && s.len() < 256, "{n:?} → {s:?}");
        assert!(!bon || s == n);
    }
    // le cours et le fichier portent des noms piégés : un dossier, un fichier, jamais exécutable
    let b = Banc::nouveau();
    sans_relais();
    let (site, _) = serveur(|_, c| envoyer(c, "200 OK", "#!/bin/sh"));
    let m = Moodle::nouvelle(&site, JETON).unwrap();
    for n in ["../../.bashrc", "/etc/passwd", "..", "a/../../b.pdf", "cours\u{202e}fdp.desktop", "x\0.pdf", ""] {
        let contenu = [json!({"type": "file", "filename": n, "fileurl": format!("{site}/f")})];
        let f = Emplacements::ouvrir(&b.lieux).fichiers(&format!("../{n}"), contenu.iter()).remove(0);
        m.telecharger(&f.url, &f.dest, None, None).unwrap();
        let vrai = fs::canonicalize(&f.dest).unwrap();
        assert_eq!(vrai.strip_prefix(fs::canonicalize(&b.lieux.fichiers).unwrap()).unwrap().components().count(), 2, "{n:?}");
        assert_eq!(fs::metadata(&vrai).unwrap().permissions().mode() & 0o111, 0, "{n:?}");
        // l'extension se lit telle qu'elle est
        assert!(!n.contains("fdp") || vrai.file_name().unwrap() == "coursfdp.desktop");
    }
}
