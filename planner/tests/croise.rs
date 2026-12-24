//! L'ancien Planner en Python (figé dans tests/planner/ancien) et le nouveau : mêmes fichiers, octet pour octet, mêmes calculs, mêmes
//! fusions, mêmes calendriers compris ou refusés, sur des données au hasard.
//! `SMOKY_PLANNER_TOURS` : nombre de jeux de données (150 d'ordinaire).

use serde_json::{Value, json};
use smoky_planner::changements::{messages, poser};
use smoky_planner::ics;
use smoky_planner::modele::*;
use smoky_session::temps::{Quand, iso_jour, lire_jour};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::Mutex;
use std::sync::atomic::Ordering::Relaxed;

/// L'heure, le fuseau et le dossier sont des variables du programme : un seul essai à la fois.
static SEUL: Mutex<()> = Mutex::new(());

struct Ancien {
    enfant: Child,
    entree: ChildStdin,
    sortie: BufReader<ChildStdout>,
}

impl Ancien {
    fn nouveau() -> Self {
        let ici = Path::new(env!("CARGO_MANIFEST_DIR"));
        let mut c = Command::new("python3");
        c.args(["-P", "-B"]).arg(ici.join("tests/croise.py")).arg(ici.join("../tests/planner/ancien"));
        let mut enfant = c.stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().expect("python3");
        let (entree, sortie) = (enfant.stdin.take().unwrap(), BufReader::new(enfant.stdout.take().unwrap()));
        Ancien { enfant, entree, sortie }
    }

    /// La même heure, le même fuseau et le même dossier des deux côtés
    fn demander(&mut self, d: Value) -> Value {
        let v = |c: &str, defaut: &str| d.get(c).and_then(Value::as_str).unwrap_or(defaut).to_string();
        // SAFETY : un seul essai à la fois (SEUL), aucun autre fil.
        unsafe {
            std::env::set_var("SMOKY_PLANNER_NOW", v("now", "2026-12-08T10:40"));
            std::env::set_var("TZ", v("tz", "Europe/Paris"));
            std::env::set_var("SMOKY_PLANNER_DIR", v("dossier", "/nulle/part"));
        }
        A_LA_SUITE.store(d.get("suite").and_then(Value::as_u64).unwrap_or(1), Relaxed);
        writeln!(self.entree, "{d}").unwrap();
        let mut l = String::new();
        self.sortie.read_line(&mut l).unwrap();
        serde_json::from_str(&l).unwrap_or_else(|_| panic!("l'ancien modèle s'est arrêté sur {d}"))
    }
}

impl Drop for Ancien {
    fn drop(&mut self) {
        let _ = self.enfant.kill();
        let _ = self.enfant.wait();
    }
}

struct Hasard(u64);

impl Hasard {
    fn n(&mut self, max: u64) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 % max
    }
    fn un<'a, T>(&mut self, l: &'a [T]) -> &'a T {
        &l[self.n(l.len() as u64) as usize]
    }
}

struct Dossier(PathBuf);

impl Dossier {
    fn nouveau(nom: &str) -> Self {
        let d = std::env::temp_dir().join(format!("smoky-planner-croise-{}-{nom}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        Dossier(d)
    }
    fn copie(&self, nom: &str) -> Self {
        let d = Dossier::nouveau(nom);
        for f in fs::read_dir(&self.0).unwrap().map(|f| f.unwrap().path()) {
            fs::copy(&f, d.0.join(f.file_name().unwrap())).unwrap();
        }
        d
    }
    fn ouvrir(&self) -> Planner {
        Planner::ouvrir(self.0.join("planner.json"))
    }
    /// Comme `fichiers` en Python
    fn contenu(&self) -> Value {
        let mut l: Vec<(String, String)> = fs::read_dir(&self.0)
            .unwrap()
            .map(|f| f.unwrap().path())
            .filter(|p| p.extension().is_none_or(|e| e != "lock"))
            .map(|p| {
                let nom = p.file_name().unwrap().to_string_lossy().into_owned();
                let nom = nom.split_once(".abime").map_or(nom.clone(), |(n, _)| format!("{n}.abime"));
                (nom, fs::read_to_string(&p).unwrap())
            })
            .collect();
        l.sort();
        json!(l)
    }
}

impl Drop for Dossier {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn tours() -> u64 {
    std::env::var("SMOKY_PLANNER_TOURS").ok().and_then(|t| t.parse().ok()).unwrap_or(150)
}

fn t(v: &Value, c: &str) -> String {
    v[c].as_str().unwrap_or_default().into()
}

fn textes(v: &Value) -> Vec<String> {
    v.as_array().into_iter().flatten().map(|x| x.as_str().unwrap().into()).collect()
}

fn seance(v: &Value) -> Seance {
    Seance {
        titre: t(v, "title"),
        genre: v["kind"].as_str().unwrap_or("CM").into(),
        debut: t(v, "start"),
        fin: t(v, "end"),
        salle: t(v, "room"),
        prof: t(v, "teacher"),
        notes: t(v, "notes"),
        jusqu_a: t(v, "weekly_until"),
        sauf: textes(&v["exdates"]),
        uid: t(v, "uid"),
        source: MANUEL.into(),
        ..Default::default()
    }
}

fn seances(v: &Value) -> Vec<Seance> {
    v.as_array().unwrap().iter().map(seance).collect()
}

fn calculs(p: &Planner, du: &str, au: &str, abimes: &Value) -> Value {
    let (du, au) = (lire_jour(du).unwrap(), lire_jour(au).unwrap());
    let i = |q: Quand| iso_minute(q);
    let occ = p.occurrences(du, au);
    let places: Vec<Value> = disposer(&occ)
        .iter()
        .map(|x| json!([i(x.debut), i(x.fin), x.seance.id, x.couloir, x.couloirs, x.groupe, x.voisins]))
        .collect();
    let conflits: Vec<Vec<&str>> = p.conflits(du, au).iter().map(|g| g.iter().map(|x| x.seance.id.as_str()).collect()).collect();
    let chevauchements: Vec<Vec<(String, &str)>> =
        p.seances.iter().map(|s| p.chevauchements(s).into_iter().map(|(j, x)| (iso_jour(j), x.id.as_str())).collect()).collect();
    json!({"perdu": p.perdu, "rappel": p.rappel, "abimes": abimes,
        "occurrences": occ.iter().map(|(b, e, s)| json!([i(*b), i(*e), s.id])).collect::<Vec<_>>(),
        "places": places, "conflits": conflits, "chevauchements": chevauchements,
        "a_faire": p.a_faire().iter().map(|h| &h.id).collect::<Vec<_>>()})
}

fn actions(h: &mut Hasard, graine: u64) -> Value {
    let quoi = ["ajouter", "changer", "supprimer", "sauter", "devoir", "corriger", "cocher", "oter", "rappel", "importer"];
    let l: Vec<Value> = (0..h.n(6))
        .map(|k| {
            let jour = format!("2026-12-{:02}", 1 + h.n(28));
            json!({"quoi": h.un(&quoi), "n": h.n(1000), "jour": jour, "texte": *h.un(&["CM Bio", "é\"\\", "", "x\ny"]),
                "seance": {"title": format!("Ajout {graine}-{k}"), "start": format!("{jour}T08:00"), "end": format!("{jour}T10:00")},
                "evenements": [{"title": "TD", "kind": "TD", "start": format!("{jour}T14:00"), "end": format!("{jour}T15:00"), "uid": *h.un(&["", "u1", "u2"])},
                    {"title": "TP", "kind": "TP", "start": format!("{jour}T16:00"), "end": format!("{jour}T17:00"), "uid": "u2"}]})
        })
        .collect();
    json!(l)
}

fn agir(p: &mut Planner, actions: &Value) {
    for a in actions.as_array().unwrap() {
        let (n, texte) = (a["n"].as_u64().unwrap() as usize, t(a, "texte"));
        let (jour, reste) = (t(a, "jour"), |l: usize| n % l.max(1));
        let sid = p.seances.get(reste(p.seances.len())).map_or("absent".into(), |s| s.id.clone());
        let hid = p.devoirs.get(reste(p.devoirs.len())).map_or("absent".into(), |s| s.id.clone());
        match a["quoi"].as_str().unwrap() {
            "ajouter" => drop(p.ajouter_seance(seance(&a["seance"]))),
            "changer" => {
                if let Some(s) = p.seance_mut(&sid) {
                    (s.titre, s.salle) = (texte, "Z9".into());
                }
            }
            "supprimer" => p.supprimer_seance(&sid, None),
            "sauter" => p.supprimer_seance(&sid, Some(&jour)),
            "devoir" => p.ajouter_devoir(&texte, "CM", &jour),
            "corriger" => drop(p.corriger_devoir(&hid, &texte, "TD", if n.is_multiple_of(3) { "" } else { &jour })),
            "cocher" => drop(p.cocher(&hid, n % 2 == 1)),
            "oter" => p.devoirs.retain(|d| d.id != hid),
            "rappel" => p.rappel = (n % 60) as i64,
            _ => {
                let i = reste(p.sources.len());
                let id = p.sources.get(i).map(|s| s.id.clone());
                let id = id.unwrap_or_else(|| p.nouvelle_source("Neuve", ""));
                p.importer(&id, seances(&a["evenements"]));
            }
        }
    }
}

/// La première ligne différente de chaque fichier
fn ecart(a: &Value, b: &Value) -> String {
    let noms = |v: &Value| v.as_array().unwrap().iter().map(|f| f[0].to_string()).collect::<Vec<_>>();
    let mut t = format!("{:?} {:?}\n", noms(a), noms(b));
    for (x, y) in a.as_array().unwrap().iter().zip(b.as_array().unwrap()) {
        let (l, m) = (x[1].as_str().unwrap().lines(), y[1].as_str().unwrap().lines());
        if let Some((n, (l, m))) = l.zip(m).enumerate().find(|(_, (l, m))| l != m) {
            t += &format!("{} ligne {n}\n{l}\n{m}\n", x[0]);
        }
    }
    t
}

/// Les fichiers sont les mêmes ; quand le hasard y a mis des clés d'une version plus récente, l'ancienne les perd et la nouvelle les
/// garde : on compare sans elles.
fn compare(ancien: &Value, nouveau: Value, quoi: &str) {
    if ancien == &nouveau {
        return;
    }
    let nettoyer = |v: &Value| -> Value {
        let l = v.as_array().unwrap().iter().map(|f| {
            let mut d: Value = serde_json::from_str(f[1].as_str().unwrap()).unwrap_or(f[1].clone());
            if let Some(o) = d.as_object_mut() {
                o.remove("nouveau");
                for c in ["sessions", "homework"] {
                    o.get_mut(c).and_then(Value::as_array_mut).into_iter().flatten().filter_map(Value::as_object_mut).for_each(|e| drop(e.shift_remove("couleur")));
                }
            }
            json!([f[0], serde_json::to_string(&d).unwrap()])
        });
        l.collect()
    };
    let tout = format!("{ancien}{nouveau}");
    assert!(tout.contains("couleur") || tout.contains("nouveau"), "{quoi}\n{}", ecart(ancien, &nouveau));
    assert_eq!(nettoyer(ancien), nettoyer(&nouveau), "{quoi}");
}

#[test]
fn memes_fichiers_et_memes_calculs() {
    let _seul = SEUL.lock().unwrap_or_else(|e| e.into_inner());
    let (mut py, mut h) = (Ancien::nouveau(), Hasard(0x9E37_79B9_7F4A_7C15));
    for g in 0..tours() {
        let d = Dossier::nouveau("a");
        let chemin = |d: &Dossier| d.0.to_str().unwrap().to_string();
        py.demander(json!({"quoi": "creer", "dossier": chemin(&d), "graine": g, "suite": 1}));
        for (du, au) in [("2026-12-07", "2026-12-13"), ("2026-10-01", "2027-06-30"), ("2026-12-08", "2026-12-08")] {
            let a = py.demander(json!({"quoi": "calculs", "dossier": chemin(&d), "du": du, "au": au}));
            assert_eq!(calculs(&d.ouvrir(), du, au, &a["abimes"]), a, "calculs, jeu {g}");
        }
        // les mêmes gestes, puis les mêmes octets
        let (a, b) = (d.copie("py"), d.copie("rs"));
        let gestes = actions(&mut h, g);
        let ancien = py.demander(json!({"quoi": "agir", "dossier": chemin(&a), "actions": gestes, "suite": 5000}));
        let mut p = b.ouvrir();
        agir(&mut p, &gestes);
        p.enregistrer().unwrap();
        compare(&ancien, b.contenu(), &format!("gestes, jeu {g}"));
        // l'ancienne appli relit ce qu'a écrit la nouvelle (retour arrière), et l'inverse
        let relu = py.demander(json!({"quoi": "agir", "dossier": chemin(&b), "actions": [], "suite": 1}));
        let mut p = a.ouvrir();
        p.enregistrer().unwrap();
        compare(&relu, a.contenu(), &format!("retour arrière, jeu {g}"));
        // deux fenêtres ouvertes, qui enregistrent chacune à leur tour
        let (a, b) = (d.copie("py"), d.copie("rs"));
        let (x, y, z) = (actions(&mut h, g), actions(&mut h, g + 1000), actions(&mut h, g + 2000));
        let ancien = py.demander(json!({"quoi": "croisees", "dossier": chemin(&a), "a": x, "b": y, "c": z, "suite": 7000}));
        let (mut p, mut q) = (b.ouvrir(), b.ouvrir());
        agir(&mut p, &x);
        p.enregistrer().unwrap();
        agir(&mut q, &y);
        q.enregistrer().unwrap();
        agir(&mut p, &z);
        p.enregistrer().unwrap();
        // un fichier abîmé que l'autre fenêtre a déjà réparé n'est plus mis de côté une seconde fois : seul planner.json se compare
        let garde = |v: Value| -> Value {
            let abime = v.to_string().contains(".abime");
            v.as_array().unwrap().iter().filter(|f| !abime || f[0] == "planner.json").cloned().collect()
        };
        compare(&garde(ancien), garde(b.contenu()), &format!("écritures croisées, jeu {g}"));
    }
}

#[test]
fn memes_imports_et_memes_annonces() {
    let _seul = SEUL.lock().unwrap_or_else(|e| e.into_inner());
    let mut py = Ancien::nouveau();
    for g in 0..tours() {
        let d = Dossier::nouveau("import");
        py.demander(json!({"quoi": "creer", "dossier": d.0, "graine": g}));
        let e = d.copie("import-rs");
        let now = if g % 3 == 0 { "2026-12-08T10:40" } else { "2026-11-20T23:59:30" };
        let ancien = py.demander(json!({"quoi": "importer", "dossier": d.0, "graine": g, "suite": 900, "now": now}));
        unsafe { std::env::set_var("SMOKY_PLANNER_DIR", &e.0) };
        let mut p = e.ouvrir();
        let id = p.nouvelle_source("Suivi", "");
        for (i, tour) in ancien.as_array().unwrap().iter().enumerate() {
            let c = poser(&mut p, &id, seances(&tour["evenements"]));
            assert_eq!(json!(c.map(|c| messages(&c))), tour["changements"], "annonces, jeu {g}, import {i}");
        }
        p.enregistrer().unwrap();
        let semaine = |d: &Dossier| -> Value { serde_json::from_str(&fs::read_to_string(d.0.join("semaine.json")).unwrap()).unwrap() };
        assert_eq!(semaine(&d), semaine(&e));
        let (mut a, mut b) = (d.contenu(), e.contenu());
        for v in [&mut a, &mut b] {
            v.as_array_mut().unwrap().retain(|f| !f[0].as_str().unwrap().starts_with("semaine"));
        }
        compare(&a, b, &format!("import, jeu {g}"));
    }
}

fn lu(texte: &str) -> Value {
    match ics::lire(texte) {
        Err(_) => Value::Null,
        Ok(l) => {
            l.iter().map(|s| json!([s.titre, s.genre, s.debut, s.fin, s.salle, s.prof, s.notes, s.uid, s.jusqu_a, s.sauf])).collect()
        }
    }
}

#[test]
fn memes_calendriers() {
    let _seul = SEUL.lock().unwrap_or_else(|e| e.into_inner());
    let mut py = Ancien::nouveau();
    let (mut compris, mut refuses, mut seances) = (0, 0, 0);
    for g in 0..tours() * 12 {
        let tz = ["Europe/Paris", "America/New_York", "UTC", "Pacific/Auckland", "Australia/Lord_Howe"][(g % 5) as usize];
        let a = py.demander(json!({"quoi": "ics", "graine": g, "tz": tz}));
        let texte = a["texte"].as_str().unwrap();
        assert_eq!(lu(texte), a["lu"], "jeu {g}, {tz}\n{texte}");
        match a["lu"].as_array() {
            Some(l) => (compris, seances) = (compris + 1, seances + l.len()),
            None => refuses += 1,
        }
    }
    println!("{compris} calendriers compris ({seances} séances), {refuses} refusés");
    assert!(compris > refuses && refuses > 0);
    // énormes ou piégés
    let ev = |x: &str| format!("BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20260105T080000\n{x}\nEND:VEVENT\nEND:VCALENDAR");
    let mille = "BEGIN:VEVENT\nDTSTART:20260105T080000\nRRULE:FREQ=DAILY;COUNT=2000\nEND:VEVENT\n";
    for texte in [
        String::new(),
        ev("RRULE:FREQ=DAILY;INTERVAL=0;COUNT=99999999"),
        ev("RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=99991231T000000Z"),
        ev("RRULE:FREQ=WEEKLY;INTERVAL=9999999999;BYDAY=MO"),
        ev(&format!("SUMMARY:{}", "é".repeat(100_000))),
        ev(&format!("DESCRIPTION:{}", "\n ab".repeat(50_000))),
        ev(&format!("DESCRIPTION:{}", "\\n".repeat(50_000))),
        ev(&format!("DESCRIPTION:A{} Bc", " A".repeat(9_000))),
        ev(&format!("EXDATE:{}", vec!["20260105T080000"; 5_000].join(","))),
        mille.repeat(10),
        mille.repeat(11),
        "é".repeat(10_000_001),
        "x".repeat(10_000_000),
    ] {
        let debut = std::time::Instant::now();
        let r = lu(&texte);
        assert!(debut.elapsed().as_secs() < 20, "trop long");
        assert!(r == py.demander(json!({"quoi": "lire", "texte": texte})), "{}", texte.chars().take(120).collect::<String>());
    }
    let titres = ["TD", "CTD", "TD2", "1TD", "éTD", "CC1", "CC", "_CC", "cc-2", "Contrôle", "controles", "tp/cm", "CM TD", "partiel", "exam.", "", "ds\u{301}", "straße"];
    let genres: Vec<&str> = titres.iter().map(|t| ics::genre(t)).collect();
    assert_eq!(json!(genres), py.demander(json!({"quoi": "genre", "titres": titres})));
}
