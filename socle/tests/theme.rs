//! Le thème Slint dit la même chose que Theme.qml (source de vérité), et ses textes restent lisibles.

use std::collections::HashMap;
use std::path::Path;

fn couleurs(texte: &str, genre: &str) -> HashMap<String, String> {
    let mut c = HashMap::new();
    for l in texte.lines() {
        let Some((_, reste)) = l.split_once(genre) else { continue };
        let Some((nom, valeur)) = reste.split_once(':') else { continue };
        let v = valeur.trim().trim_start_matches('"');
        if v.starts_with('#') && v.len() >= 7 {
            c.insert(nom.trim().to_string(), v[1..7].to_uppercase());
        }
    }
    c
}

fn slint() -> HashMap<String, String> {
    couleurs(include_str!("../ui/theme.slint"), "out property <color>")
}

#[test]
fn memes_couleurs_que_theme_qml() {
    let qml = Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/lib/smoky-ui/qml/Smoky/Theme.qml");
    let q = couleurs(&std::fs::read_to_string(qml).unwrap(), "readonly property color");
    let s = slint();
    assert!(s.len() > 15);
    for (nom, v) in &s {
        assert_eq!(q.get(nom), Some(v), "{nom}");
    }
}

fn luminance(c: &str) -> f64 {
    let v = |i: usize| {
        let x = u8::from_str_radix(&c[i..i + 2], 16).unwrap() as f64 / 255.0;
        if x <= 0.03928 { x / 12.92 } else { ((x + 0.055) / 1.055).powf(2.4) }
    };
    0.2126 * v(0) + 0.7152 * v(2) + 0.0722 * v(4)
}

#[test]
fn contraste_du_texte() {
    let s = slint();
    let paires = [
        ("ink", "bg raised hover surface bar dangerFill"),
        ("silver", "bg raised hover surface bar"),
        ("dim", "bg raised hover surface bar"),
        ("faint", "bg raised surface"),
        ("glacier", "bg raised surface"),
        ("emberSoft", "dangerFill bg"),
        ("ember", "bg raised surface"),
        ("mint", "bg raised surface"),
        ("amber", "bg raised surface"),
        ("bg", "silver ink"),
    ];
    for (texte, fonds) in paires {
        for fond in fonds.split(' ') {
            let (a, b) = (luminance(&s[texte]), luminance(&s[fond]));
            let c = (a.max(b) + 0.05) / (a.min(b) + 0.05);
            assert!(c >= 4.5, "{texte} sur {fond} : {c:.2}");
        }
    }
}

#[test]
fn aucune_couleur_en_dur_hors_du_theme() {
    let ici = Path::new(env!("CARGO_MANIFEST_DIR"));
    let mut fichiers = ["composants", "outils", "panneau-claude"].map(|f| ici.join(format!("ui/{f}.slint"))).to_vec();
    for appli in ["../musique/ui", "../jeux/ui", "../moniteur/ui", "../budget/ui", "../fichiers/ui", "../nas/ui", "../visionneuse/ui", "../planner/ui", "../helper/ui"] {
        fichiers.extend(std::fs::read_dir(ici.join(appli)).unwrap().map(|e| e.unwrap().path()).filter(|p| p.is_file()));
    }
    for f in fichiers {
        for l in std::fs::read_to_string(&f).unwrap().lines() {
            // blanc translucide : reflets et sélection, comme dans Smoky/*.qml
            let l = l.replace("rgba(255, 255, 255", "");
            assert!(!l.contains("rgba(") && !l.contains(": #"), "{} : {l}", f.display());
        }
    }
}
