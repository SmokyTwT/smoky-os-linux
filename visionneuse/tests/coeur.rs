//! Fichiers et textes : ce que l'ancienne version (Python) lisait et écrivait, valeurs relevées sur elle.

use smoky_visionneuse::atelier::{extension, taille_cible};
use smoky_visionneuse::coeur::{Genre, Positions, chemin, genre, jeter, nom, taille_lisible, voisins};
use std::fs;
use std::path::{Path, PathBuf};

fn dossier(n: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("smoky-visionneuse-{n}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    d.canonicalize().unwrap()
}

#[test]
fn textes_et_tailles() {
    for (n, t) in [(0, "0 o"), (1023, "1023 o"), (1024, "1,0 Ko"), (1_572_864, "1,5 Mo"), (5_368_709_120, "5,0 Go"), (9 << 40, "9216,0 Go")] {
        assert_eq!(taille_lisible(n), t);
    }
    for (l, h, cote, zoom, v, attendu) in [
        (8000, 6000, 1920.0, 1.0, false, (1920, 1440)),
        (8000, 6000, 1920.0, 8.0, false, (6928, 5196)),
        (800, 600, 1920.0, 1.0, false, (800, 600)),
        (24, 24, 1920.0, 2.0, true, (3840, 3840)),
        (20000, 100, 1920.0, 8.0, false, (8192, 41)),
        (0, 600, 1920.0, 1.0, false, (0, 0)),
    ] {
        assert_eq!(taille_cible(l, h, cote, zoom, v), attendu, "{l}x{h}");
    }
    assert_eq!(extension(Path::new("Photo.JPG")), "jpg");
    assert_eq!((genre(Path::new("a.HEIC")), genre(Path::new("a.pdf")), genre(Path::new("a.txt"))), (Some(Genre::Photo), Some(Genre::Pdf), None));
}

#[test]
fn dossier_parcouru() {
    let d = dossier("voisins");
    for n in ["b.PNG", "a.jpg", "Élan.pdf", "C.webp", "note.txt"] {
        fs::write(d.join(n), "x").unwrap();
    }
    fs::create_dir(d.join("d.jpg")).unwrap();
    let v: Vec<String> = voisins(&d.join("a.jpg")).iter().map(|p| nom(p)).collect();
    assert_eq!(v, ["a.jpg", "b.PNG", "C.webp", "Élan.pdf"]);
    let u = format!("file://{}/%C3%89lan.pdf", d.display());
    assert_eq!(chemin(u.as_ref()), d.join("Élan.pdf"));
    fs::remove_dir_all(d).unwrap();
}

#[test]
fn page_lue() {
    let d = dossier("positions");
    let f = d.join("smoky/visionneuse-positions.json");
    let (a, b) = (Path::new("/x/a.pdf"), Path::new("/x/b.pdf"));
    let mut p = Positions::dans(f.clone());
    p.noter(a, 0, 0.0); // seulement ouvert
    p.enregistrer();
    assert!(!f.exists());
    p.noter(a, 6, 0.123_456);
    p.noter(b, 2, 0.5);
    p.enregistrer();
    // au caractère près ce qu'écrivait l'ancienne version : elle le relira après un retour arrière
    assert_eq!(fs::read_to_string(&f).unwrap().trim_end(), r#"{"format":1,"positions":{"/x/a.pdf":{"page":6,"y":0.1235},"/x/b.pdf":{"page":2,"y":0.5}}}"#);
    let mode = std::os::unix::fs::PermissionsExt::mode(&fs::metadata(&f).unwrap().permissions());
    assert_eq!(mode & 0o777, 0o600);
    assert_eq!(p.lire(a, 12), Some((6, 0.1235)));
    assert_eq!(p.lire(a, 3), Some((2, 0.0)), "PDF remplacé par un plus court");
    // une autre fenêtre a noté entre-temps ; le dernier lu passe à la fin
    let mut q = Positions::dans(f.clone());
    q.noter(Path::new("/x/c.pdf"), 1, 0.0);
    q.enregistrer();
    p.noter(a, 7, 0.0);
    p.enregistrer();
    let t = fs::read_to_string(&f).unwrap();
    let place = |c: &str| t.find(c).unwrap();
    assert!(place("b.pdf") < place("c.pdf") && place("c.pdf") < place("a.pdf"), "{t}");
    // rien de neuf : rien n'est écrit
    let avant = fs::metadata(&f).unwrap().modified().unwrap();
    p.noter(a, 7, 0.0);
    p.enregistrer();
    assert_eq!(fs::metadata(&f).unwrap().modified().unwrap(), avant);
    // borne
    for i in 0..300 {
        p.noter(Path::new(&format!("/y/{i}.pdf")), 1, 0.1);
    }
    p.enregistrer();
    let v: serde_json::Value = serde_json::from_slice(&fs::read(&f).unwrap()).unwrap();
    assert_eq!(v["positions"].as_object().unwrap().len(), 200);
    // abîmé ou absurde : ignoré, puis refait
    for t in ["", "[]", "{\"positions\":3}", r#"{"positions":{"/x/a.pdf":{"page":-4,"y":0}}}"#, r#"{"positions":{"/x/a.pdf":{"page":1,"y":1e99}}}"#] {
        fs::write(&f, t).unwrap();
        assert_eq!(Positions::dans(f.clone()).lire(a, 9), None, "{t}");
    }
    fs::remove_dir_all(d).unwrap();
}

#[test]
fn corbeille() {
    let d = dossier("corbeille");
    // SAFETY : seul test de ce fichier à lire ou à changer cette variable
    unsafe { std::env::set_var("XDG_DATA_HOME", d.join("donnees")) };
    let long = format!("{}.jpg", "é".repeat(125)); // 254 octets, le plus long nom possible
    for (n, k) in [("photo été 100%.jpg", 1), ("photo été 100%.jpg", 2), (&long, 1)] {
        let p = d.join(n);
        fs::write(&p, format!("{k}")).unwrap();
        let c = jeter(&p).unwrap();
        assert!(!p.exists());
        assert_eq!(fs::read_to_string(&c).unwrap(), format!("{k}"));
        let info = d.join("donnees/Trash/info").join(format!("{}.trashinfo", nom(&c)));
        let t = fs::read_to_string(info).unwrap();
        let l: Vec<&str> = t.lines().collect();
        assert_eq!(l[0], "[Trash Info]");
        assert!(l[1].starts_with("Path=/") && !l[1].contains(' ') && l[1].is_ascii(), "{}", l[1]);
        let date = l[2].strip_prefix("DeletionDate=").unwrap();
        assert!(date.len() == 19 && &date[4..5] == "-" && &date[10..11] == "T" && &date[13..14] == ":", "{date}");
    }
    assert!(d.join("donnees/Trash/files/photo été 100%.2.jpg").exists());
    assert!(jeter(&d.join("absent.jpg")).is_err());
    fs::remove_dir_all(d).unwrap();
}
