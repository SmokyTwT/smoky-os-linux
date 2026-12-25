//! Des écrans d'exemple, dessinés sans bureau : tests, `verifier-image.sh`, captures. Les fichiers montrés sont fabriqués sur place.

use crate::coeur;
use crate::document::{Cle, Document, Nouvelle};
use crate::ecran::Ecran;
use crate::interface::Interface;
use image::{Rgb, RgbImage};
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use std::fmt::Write;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;
use std::sync::mpsc::channel;
use std::time::{Duration, Instant};

pub const ECRANS: [&str; 8] = ["photo", "pdf", "zoom", "pause", "presenter", "projeter", "abime", "vide"];

/// Un PDF de cours, écrit à la main : `n` pages A4, une sur quatre couchée
pub fn cours(n: usize) -> Vec<u8> {
    let mut objets = vec![
        "<< /Type /Catalog /Pages 2 0 R >>".to_string(),
        format!("<< /Type /Pages /Count {n} /Kids [{}] >>", (0..n).map(|i| format!("{} 0 R ", 4 + 2 * i)).collect::<String>()),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>".to_string(),
    ];
    for i in 0..n {
        let (l, h) = if i % 4 == 3 { (842, 595) } else { (595, 842) };
        let mut c = format!("BT /F1 22 Tf 56 {} Td (Chapitre {} : suites et s\\351ries) Tj ET\n", h - 80, i + 1);
        for k in 0..(h - 170) / 24 {
            let _ = writeln!(c, "BT /F1 12 Tf 56 {} Td (Page {}, ligne {} : toute suite croissante major\\351e converge vers sa borne sup\\351rieure.) Tj ET", h - 120 - 24 * k, i + 1, k + 1);
        }
        let _ = write!(c, "0.62 0.72 1 rg 56 {} 180 3 re f", h - 92);
        objets.push(format!("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {l} {h}] /Resources << /Font << /F1 3 0 R >> >> /Contents {} 0 R >>", 5 + 2 * i));
        objets.push(format!("<< /Length {} >>\nstream\n{c}\nendstream", c.len()));
    }
    let mut o = b"%PDF-1.4\n".to_vec();
    let mut places = Vec::new();
    for (i, t) in objets.iter().enumerate() {
        places.push(o.len());
        o.extend(format!("{} 0 obj\n{t}\nendobj\n", i + 1).bytes());
    }
    let table = o.len();
    o.extend(format!("xref\n0 {}\n0000000000 65535 f \n", objets.len() + 1).bytes());
    for p in &places {
        o.extend(format!("{p:010} 00000 n \n").bytes());
    }
    o.extend(format!("trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF\n", objets.len() + 1).bytes());
    o
}

/// Un paysage au crépuscule, dessiné par le calcul
pub fn paysage(l: u32, h: u32) -> RgbImage {
    RgbImage::from_fn(l, h, |x, y| {
        let (u, v) = (f64::from(x) / f64::from(l), f64::from(y) / f64::from(h));
        let crete = |b: f64, a: f64, f: f64| b + a * ((u * f).sin() + 0.5 * (u * f * 2.3 + 1.0).sin() + 0.25 * (u * f * 5.1).cos());
        let soleil = (-((u - 0.68).powi(2) * 40.0 + (v - 0.42).powi(2) * 60.0)).exp();
        let mut c = [30.0 + 190.0 * v + 60.0 * soleil, 40.0 + 90.0 * v + 80.0 * soleil, 90.0 + 40.0 * v + 40.0 * soleil];
        for (b, t) in [(crete(0.58, 0.05, 7.0), [70.0, 62.0, 96.0]), (crete(0.72, 0.045, 5.0), [38.0, 38.0, 62.0]), (crete(0.86, 0.03, 9.0), [16.0, 17.0, 28.0])] {
            if v > b {
                c = t;
            }
        }
        Rgb(c.map(|c| c.clamp(0.0, 255.0) as u8))
    })
}

/// Un dossier de vacances et de cours
pub fn dossier(d: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(d)?;
    let enregistrer = |nom: &str, i: RgbImage| i.save(d.join(nom)).map_err(std::io::Error::other);
    enregistrer("Crépuscule sur la crête.jpg", paysage(1800, 1200))?;
    enregistrer("Panorama.png", paysage(1600, 500))?;
    enregistrer("Vignette.webp", paysage(320, 400))?;
    std::fs::write(d.join("Analyse 2 — suites et séries (polycopié).pdf"), cours(12))?;
    std::fs::write(d.join("Scan abîmé.png"), b"\x89PNG\r\n\x1a\n")
}

pub fn deux_ecrans() -> Vec<Ecran> {
    let e = |nom: &str, x, l, h| Ecran { nom: nom.into(), x, y: 0, l, h };
    vec![e("eDP-1", 0, 1920, 1200), e("HDMI-A-1", 1536, 1920, 1080)]
}

/// Attend que tout ce qui est visible soit dessiné.
pub fn stabiliser(e: &SansEcran, i: &Rc<Interface>) {
    let fin = Instant::now() + Duration::from_secs(30);
    let mut calme = 0;
    while calme < 3 && Instant::now() < fin {
        e.image();
        e.avancer(20);
        i.traiter();
        calme = if i.au_travail() { 0 } else { calme + 1 };
    }
}

pub fn installer(ecran: &str, e: &SansEcran, d: &Path, (l, h): (u32, u32)) -> Option<Rc<Interface>> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    dossier(d).expect("dossier d'exemple");
    let i = Interface::nouvelle().expect("fenêtre");
    slint::ComponentHandle::show(&i.fenetre).expect("fenêtre");
    e.taille(l, h);
    if ecran == "projeter" {
        i.imposer_ecrans(deux_ecrans());
    }
    let (photo, pdf) = (d.join("Crépuscule sur la crête.jpg"), d.join("Analyse 2 — suites et séries (polycopié).pdf"));
    match ecran {
        "vide" => {}
        "photo" | "pause" => i.charger(&photo),
        "abime" => i.charger(&d.join("Scan abîmé.png")),
        _ => i.charger(&pdf),
    }
    stabiliser(e, &i);
    match ecran {
        "zoom" => {
            i.touche("+", false, false);
            i.touche("+", false, false);
        }
        "pause" => {
            i.demarrer_diaporama();
            i.mettre_en_pause();
        }
        "presenter" => {
            i.presenter(false);
            i.montrer_commandes();
        }
        "projeter" => {
            i.presenter(true);
            i.tourner(1);
        }
        _ => {}
    }
    e.avancer(500);
    stabiliser(e, &i);
    Some(i)
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("photo");
    let Some(t) = lire_taille(options.get(1).copied().unwrap_or("1200x820")) else {
        eprintln!("taille attendue : 1200x820");
        return ExitCode::from(2);
    };
    polices_du_depot();
    let d = std::env::temp_dir().join(format!("smoky-visionneuse-demo-{}", std::process::id()));
    // SAFETY : premier geste du programme, aucun autre fil. La vraie page lue de l'utilisateur n'a rien à faire ici.
    unsafe { std::env::set_var("XDG_STATE_HOME", d.join("etat")) };
    let e = sans_ecran(1.25);
    let i = installer(nom, &e, &d.join("Images"), t);
    let r = i.as_ref().map(|_| e.png(Path::new(fichier)));
    drop(i);
    let _ = std::fs::remove_dir_all(&d);
    match r {
        Some(Ok(())) => ExitCode::SUCCESS,
        Some(Err(err)) => {
            eprintln!("{fichier} : {err}");
            ExitCode::FAILURE
        }
        None => {
            eprintln!("écrans : {}", ECRANS.join(" "));
            ExitCode::from(2)
        }
    }
}

/// Une page de PDF, ou une photo dans un carré de `largeur`, par le même chemin que la fenêtre (atelier, puis repli)
pub fn page(p: &Path, page: &str, largeur: &str, sortie: &str) -> ExitCode {
    let (Ok(page), Ok(largeur)) = (page.parse::<u32>(), largeur.parse::<u32>()) else { return 2.into() };
    let p: PathBuf = p.canonicalize().unwrap_or(p.into());
    let (envoi, retours) = channel();
    let d = Document::ouvrir(&p, [7, 7, 9], move |n| _ = envoi.send(n));
    for n in retours {
        match n {
            Nouvelle::Pdf(t) => {
                println!("pages {}", t.len());
                d.vouloir(vec![Cle::Page(page, largeur)]);
            }
            Nouvelle::Photo { l, h, vectoriel } => {
                println!("photo {l} {h}");
                let (l, h) = crate::atelier::taille_cible(l, h, f64::from(largeur), 1.0, vectoriel);
                d.vouloir(vec![Cle::Photo(l, h)]);
            }
            Nouvelle::Probleme(t) => {
                eprintln!("{} : {t}", coeur::nom(&p));
                return ExitCode::FAILURE;
            }
            Nouvelle::Image(_, i) => return if i.is_some_and(|i| i.save(sortie).is_ok()) { ExitCode::SUCCESS } else { ExitCode::FAILURE },
        }
    }
    ExitCode::FAILURE
}
