//! Agendas en ligne et écritures simultanées, avec le vrai programme.

use smoky_planner::modele::Planner;
use smoky_planner::telecharger::telecharger;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant};

/// Propre à ce lancement : une commande qui citerait ce fichier de test ne le contient pas
fn secret() -> String {
    format!("prive-{}-agenda", std::process::id())
}

fn agenda(salle: &str) -> String {
    format!("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a1\r\nSUMMARY:CM Histoire\r\nLOCATION:{salle}\r\nDTSTART:20261210T140000\r\nDTEND:20261210T160000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
}

fn ok(corps: &str) -> String {
    format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{corps}", corps.len())
}

/// Une réponse par connexion, puis `garde` : la connexion reste ouverte, muette
fn serveur(reponses: Vec<String>, garde: u64) -> String {
    let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}/{}.ics", l.local_addr().unwrap(), secret());
    std::thread::spawn(move || {
        for r in reponses {
            let (mut c, _) = l.accept().unwrap();
            let _ = c.read(&mut [0; 4096]);
            let _ = c.write_all(r.as_bytes());
            std::thread::sleep(Duration::from_secs(garde));
        }
    });
    url
}

struct Banc(PathBuf);
impl Drop for Banc {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn banc(nom: &str) -> Banc {
    let d = std::env::temp_dir().join(format!("smoky-planner-reseau-{nom}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    Banc(d)
}

impl Banc {
    fn fichier(&self) -> PathBuf {
        self.0.join("planner.json")
    }
    fn lancer(&self, args: &[&str]) -> Output {
        let mut c = Command::new(env!("CARGO_BIN_EXE_smoky-planner"));
        c.args(args).env("SMOKY_PLANNER_DIR", &self.0).env("SMOKY_PLANNER_NOW", "2026-12-09T10:20:00").env("SMOKY_NOTIFY_ENCORE", "0");
        c.stdin(Stdio::null()).output().unwrap()
    }
}

fn avec_source(b: &Banc, url: &str) {
    let mut p = Planner::ouvrir(b.fichier());
    p.nouvelle_source("Fac", url);
    p.enregistrer().unwrap();
}

/// La ligne de commande de chaque programme lancé
fn arguments() -> String {
    let lignes = std::fs::read_dir("/proc").unwrap().flatten().filter_map(|d| std::fs::read(d.path().join("cmdline")).ok());
    lignes.map(|l| String::from_utf8_lossy(&l).into_owned()).collect()
}

#[test]
fn refus_clairs_et_adresse_jamais_montree() {
    let coupe = "HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\nBEGIN:VCALENDAR\r\n".to_string();
    let sans_fin = ok("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n");
    let enorme = ok(&format!("BEGIN:VCALENDAR\r\n{}", "X".repeat(smoky_planner::ics::TAILLE_MAX + 10)));
    let enorme_sans_taille = enorme.replacen("Content-Length", "X-Taille", 1);
    for (reponse, attendu) in [
        ("HTTP/1.1 503 Non\r\nContent-Length: 0\r\n\r\n".to_string(), "le serveur a répondu 503"),
        (coupe, "calendrier reçu incomplet"),
        (sans_fin, "calendrier reçu incomplet"),
        (ok("<html>Connexion</html>"), "ce lien ne renvoie pas un calendrier .ics"),
        (enorme, "calendrier trop gros"),
        (enorme_sans_taille, "calendrier trop gros"),
    ] {
        assert_eq!(telecharger(&serveur(vec![reponse], 0)).unwrap_err(), attendu);
    }
    assert_eq!(telecharger("http://127.0.0.1:1/x.ics").unwrap_err(), "serveur injoignable");
    assert_eq!(telecharger("fichier").unwrap_err(), "adresse attendue en https://");
    assert!(telecharger(&serveur(vec![ok(&agenda("A"))], 0)).unwrap().contains("CM Histoire"));
}

/// Un serveur muet ne retient pas plus de 20 s, et l'adresse n'est lisible dans aucune ligne de commande pendant ce temps.
#[test]
fn serveur_muet() {
    let url = serveur(vec!["HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\nBEGIN".into()], 90);
    let debut = Instant::now();
    let fil = std::thread::spawn(move || telecharger(&url));
    let mut vu = false;
    while !fil.is_finished() {
        let a = arguments();
        vu |= a.contains("curl\0-q\0--config");
        assert!(!a.contains(&secret()), "adresse privée dans une ligne de commande");
        std::thread::sleep(Duration::from_millis(300));
    }
    assert!(vu, "curl jamais vu");
    assert_eq!(fil.join().unwrap().unwrap_err(), "le serveur répond trop lentement");
    assert!(debut.elapsed() < Duration::from_secs(40), "{:?}", debut.elapsed());
}

#[test]
fn certificat_inconnu_refuse() {
    let b = banc("tls");
    let (cle, cert) = (b.0.join("cle"), b.0.join("cert"));
    let openssl = |args: &[&str]| {
        let mut c = Command::new("openssl");
        c.args(args).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        c
    };
    let t = |p: &Path| p.to_str().unwrap().to_string();
    let fait = openssl(&["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=127.0.0.1", "-keyout", &t(&cle), "-out", &t(&cert)]).status();
    if !fait.is_ok_and(|s| s.success()) {
        return eprintln!("openssl absent : essai sauté");
    }
    let port = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port().to_string();
    let mut s = openssl(&["s_server", "-accept", &port, "-key", &t(&cle), "-cert", &t(&cert), "-www"]).spawn().unwrap();
    std::thread::sleep(Duration::from_millis(500));
    let r = telecharger(&format!("https://127.0.0.1:{port}/a.ics"));
    let _ = s.kill();
    let _ = s.wait();
    assert_eq!(r.unwrap_err(), "certificat du serveur refusé");
}

#[test]
fn passe_en_fond() {
    let b = banc("passe");
    let url = serveur(vec![ok(&agenda("Amphi A")), "HTTP/1.1 500 Non\r\nContent-Length: 0\r\n\r\n".into()], 0);
    avec_source(&b, &url);
    assert!(b.lancer(&["--actualiser"]).status.success());
    let p = Planner::ouvrir(b.fichier());
    assert_eq!((p.seances.len(), p.seances[0].salle.as_str(), p.sources[0].importe.as_str()), (1, "Amphi A", "2026-12-09T10:20"));
    // à jour : aucune connexion (la réponse 500 attend toujours) ; vieillie : la panne ne change rien, et le journal ne cite pas l'adresse
    assert!(b.lancer(&["--actualiser"]).stderr.is_empty());
    let vieux = std::fs::read_to_string(b.fichier()).unwrap().replace("2026-12-09T10:20", "2026-12-01T10:20");
    std::fs::write(b.fichier(), &vieux).unwrap();
    let s = b.lancer(&["--actualiser"]);
    let journal = String::from_utf8_lossy(&s.stderr).into_owned() + &String::from_utf8_lossy(&s.stdout);
    assert!(s.status.success() && journal.contains("« Fac » non actualisé : le serveur a répondu 500"), "{journal}");
    assert!(!journal.contains(&secret()));
    assert_eq!(std::fs::read_to_string(b.fichier()).unwrap(), vieux);
}

/// La fenêtre, le widget, l'actualisation et Campus (toujours en Python) écrivent en même temps : rien ne se perd.
#[test]
fn ecritures_simultanees() {
    let b = banc("ensemble");
    let url = serveur(vec![ok(&agenda("Amphi A"))], 0);
    avec_source(&b, &url);
    const N: usize = 25;
    let ancien = Path::new(env!("CARGO_MANIFEST_DIR")).join("../tests/planner/ancien");
    let campus = format!(
        "import sys; sys.path.insert(0, {:?})\nfrom pathlib import Path\nfrom smoky_planner.model import Planner\n\
         for i in range({N}):\n    p = Planner(Path({:?}))\n    with p.locked():\n        p.load()\n        p.add_homework(f'campus {{i}}', '', '')\n        p.save()\n",
        ancien.to_str().unwrap(), b.fichier().to_str().unwrap()
    );
    std::thread::scope(|s| {
        s.spawn(|| (0..N).for_each(|i| assert!(b.lancer(&["devoir", &format!("widget {i}"), "2026-12-10"]).status.success())));
        s.spawn(|| assert!(Command::new("python3").args(["-c", &campus]).status().unwrap().success()));
        s.spawn(|| assert!(b.lancer(&["--actualiser"]).status.success()));
        s.spawn(|| {
            // comme la fenêtre : un seul modèle gardé ouvert, fusionné à chaque écriture
            let mut p = Planner::ouvrir(b.fichier());
            for i in 0..N {
                p.ajouter_devoir(&format!("fenêtre {i}"), "", "");
                let _verrou = p.verrouiller().unwrap();
                p.enregistrer().unwrap();
            }
        });
    });
    let p = Planner::ouvrir(b.fichier());
    let titres: std::collections::HashSet<&str> = p.devoirs.iter().map(|d| d.titre.as_str()).collect();
    for i in 0..N {
        for qui in ["widget", "campus", "fenêtre"] {
            assert!(titres.contains(format!("{qui} {i}").as_str()), "{qui} {i} perdu");
        }
    }
    assert_eq!((titres.len(), p.devoirs.len(), p.seances.len()), (3 * N, 3 * N, 1));
}
