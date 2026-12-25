//! Un compte inventé et ses écrans, dessinés sans bureau : tests, `verifier-image.sh`, captures. Tout est dans un dossier
//! provisoire, effacé avec lui : aucun vrai fichier n'est touché.

use crate::disques::Disque;
use crate::interface::Interface;
use smoky_socle::capture::{SansEcran, lire_taille, polices_du_depot, sans_ecran};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::rc::Rc;

pub const ECRANS: [&str; 15] = [
    "grille", "liste", "selection", "pdf", "vide", "noms", "recherche", "corbeille", "menu", "nouveau", "renommer", "proprietes", "avec", "lancer", "disques",
];

/// Compte provisoire : HOME et les réglages y mènent, l'environnement de départ revient à la fin.
pub struct Banc {
    pub dossier: PathBuf,
    avant: Vec<(&'static str, Option<std::ffi::OsString>)>,
}

impl Drop for Banc {
    fn drop(&mut self) {
        for (n, v) in self.avant.drain(..) {
            // SAFETY : comme dans `nouveau`
            unsafe { v.map_or_else(|| std::env::remove_var(n), |v| std::env::set_var(n, v)) };
        }
        let _ = crate::copie::supprimer(&self.dossier);
    }
}

fn image(l: u32, h: u32, de: [u8; 3], a: [u8; 3]) -> Vec<u8> {
    let i = image::RgbImage::from_fn(l, h, |x, y| {
        let t = (x + y) as f32 / (l + h) as f32;
        image::Rgb(std::array::from_fn(|c| (de[c] as f32 * (1.0 - t) + a[c] as f32 * t) as u8))
    });
    let mut o = std::io::Cursor::new(vec![]);
    i.write_to(&mut o, image::ImageFormat::Png).expect("en mémoire");
    o.into_inner()
}

impl Banc {
    /// À appeler avant tout fil : change HOME pour ce programme.
    pub fn nouveau() -> std::io::Result<Banc> {
        static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let d = std::env::temp_dir().canonicalize()?.join(format!("smoky-fichiers-demo-{}-{n}", std::process::id()));
        let _ = crate::copie::supprimer(&d);
        let m = d.join("maison");
        let ecrire = |n: &str, o: &[u8], jours: u64| -> std::io::Result<()> {
            let p = m.join(n);
            std::fs::create_dir_all(p.parent().unwrap_or(&m))?;
            std::fs::write(&p, o)?;
            let quand = std::time::SystemTime::now() - std::time::Duration::from_secs(jours * 86_400 + 3_600);
            std::fs::File::open(&p)?.set_modified(quand)
        };
        for n in ["Bureau", "Documents", "Téléchargements", "Images", "Musique", "Vidéos", "Dossier vide", ".cache", "Cours L2"] {
            std::fs::create_dir_all(m.join(n))?;
        }
        let blanc = vec![b'x'; 1_300_000];
        for (n, k, j) in [
            ("Cours L2/TD 3 - Intégrales.pdf", 480_000, 1),
            ("Cours L2/Projet.zip", 1_250_000, 3),
            ("Cours L2/Résumé.odt", 48_000, 9),
            ("Cours L2/notes.txt", 1_800, 0),
            ("Cours L2/script.py", 900, 40),
            ("Cours L2/budget.ods", 22_000, 400),
            ("Cours L2/exposé.odp", 730_000, 12),
            (".config-cachée", 10, 5),
            ("Emploi du temps.pdf", 92_000, 2),
            ("Mémoire.odt", 310_000, 6),
        ] {
            ecrire(n, &blanc[..k], j)?;
        }
        for (n, a, b) in [("Coucher de soleil.png", [250, 120, 60], [60, 30, 90]), ("Montagne.png", [90, 130, 170], [230, 235, 240]), ("Forêt.png", [20, 60, 40], [140, 180, 90])] {
            ecrire(&format!("Cours L2/{n}"), &image(320, 240, a, b), 20)?;
        }
        for n in [
            "Rapport de stage de fin d'études sur la thermodynamique des écoulements, version définitive relue et corrigée (3).pdf",
            "Emploi_du_temps_L2_informatique_semestre_2_groupe_de_TD_numéro_4_semaine_12.xlsx",
            "anticonstitutionnellementanticonstitutionnellementanticonstitutionnellement.txt",
            "<b>pas du gras & « accents » éàü.txt",
            "photo\u{202e}gpj.exe",
            "retour\nligne.txt",
            "日本語のファイル名.txt",
            "Archive des photos de vacances d'été en Grèce avec toute la famille.tar.gz",
        ] {
            ecrire(&format!("Noms longs/{n}"), b"x", 3)?;
        }
        std::fs::create_dir_all(m.join("Noms longs/Dossier au nom vraiment très long qui ne tient pas du tout sur une seule ligne"))?;
        ecrire("Cours L2/jeu.sh", b"#!/bin/sh\necho bonjour\n", 1)?;
        std::os::unix::fs::symlink("disparu", m.join("Cours L2/lien cassé"))?;
        let c = d.join("config");
        std::fs::create_dir_all(&c)?;
        std::fs::write(c.join("user-dirs.dirs"), "XDG_DOWNLOAD_DIR=\"$HOME/Téléchargements\"\nXDG_DESKTOP_DIR=\"$HOME/Bureau\"\nXDG_PICTURES_DIR=\"$HOME/Images\"\nXDG_MUSIC_DIR=\"$HOME/Musique\"\nXDG_VIDEOS_DIR=\"$HOME/Vidéos\"\n")?;
        let favoris = serde_json::json!({ "pins": [m.join("Cours L2")] });
        std::fs::write(c.join("smoky-fichiers.json"), favoris.to_string())?;
        let mut avant = vec![];
        for (n, v) in [("HOME", m), ("XDG_CONFIG_HOME", c), ("XDG_DATA_HOME", d.join("donnees"))] {
            avant.push((n, std::env::var_os(n)));
            // SAFETY : aucun autre fil ne lit l'environnement à ce moment (début du programme, ou essai seul dans son processus)
            unsafe { std::env::set_var(n, v) };
        }
        Ok(Banc { dossier: d, avant })
    }

    pub fn m(&self, n: &str) -> PathBuf {
        self.dossier.join("maison").join(n)
    }
}

/// Des disques comme lsblk en montre sur le Z13 ; `cle` : où est « montée » la clé
pub fn disques(cle: &Path) -> Vec<Disque> {
    let d = |dev: &str, nom: &str, taille: &str, fs: &str, amovible: bool| Disque {
        dev: dev.into(),
        nom: nom.into(),
        fs: fs.into(),
        taille: taille.into(),
        montage: String::new(),
        lecture_seule: false,
        entier: dev.into(),
        amovible,
        eteignable: amovible,
    };
    vec![
        Disque { montage: cle.to_string_lossy().into(), ..d("/dev/sdb1", "CLE COURS", "28,9 Go", "vfat", true) },
        Disque { lecture_seule: true, ..d("/dev/sdc1", "Sauvegardes de la famille 2019-2026", "931 Go", "ntfs", false) },
    ]
}

pub fn installer(ecran: &str) -> Option<(Rc<Interface>, Banc)> {
    if !ECRANS.contains(&ecran) {
        return None;
    }
    let b = Banc::nouveau().expect("dossier provisoire");
    let ou = match ecran {
        "vide" => "Dossier vide",
        "noms" => "Noms longs",
        "recherche" => "",
        _ => "Cours L2",
    };
    let i = Interface::nouvelle(Some(b.m(ou)), false).expect("fenêtre");
    let agir = |g: &str| i.geste(g);
    let choisir = |noms: &[&str]| {
        let mut f = i.f.borrow_mut();
        for n in noms {
            let p = b.m("Cours L2").join(n);
            f.selection.insert(p.canonicalize().unwrap_or(p));
        }
        drop(f);
        i.peindre();
    };
    match ecran {
        "liste" => agir("vue"),
        "selection" => choisir(&["Montagne.png", "Projet.zip", "notes.txt"]),
        "pdf" => choisir(&["TD 3 - Intégrales.pdf"]),
        "recherche" => {
            i.f.borrow_mut().chercher("e");
            while i.f.borrow().cherche {
                i.relever();
                std::thread::sleep(std::time::Duration::from_millis(5));
            }
            agir("vue");
        }
        "corbeille" => {
            choisir(&["Montagne.png", "Projet.zip"]);
            agir("jeter");
            i.f.borrow_mut().aller(&crate::corbeille::du_compte());
            i.peindre();
        }
        "menu" => agir("menu"),
        "nouveau" => agir("nouveau"),
        "renommer" => {
            choisir(&["Résumé.odt"]);
            agir("renommer");
        }
        "proprietes" => i.proprietes(vec![b.m("Cours L2/TD 3 - Intégrales.pdf")]),
        "avec" => i.choisir_appli(b.m("Cours L2/notes.txt")),
        "lancer" => {
            use std::os::unix::fs::PermissionsExt;
            let p = b.m("Cours L2/jeu.sh");
            let _ = std::fs::set_permissions(&p, PermissionsExt::from_mode(0o755));
            i.f.borrow_mut().ouvrir(&p);
            i.peindre();
        }
        "disques" => {
            i.f.borrow_mut().poser_disques(Some(disques(&b.m("Cours L2"))));
            i.peindre();
        }
        _ => {}
    }
    Some((i, b))
}

pub fn stabiliser(e: &SansEcran) {
    for _ in 0..3 {
        e.image();
        e.avancer(20);
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("grille");
    let Some((l, h)) = lire_taille(options.get(1).copied().unwrap_or("1200x780")) else {
        eprintln!("taille attendue : 1200x780");
        return ExitCode::from(2);
    };
    let fichier = std::path::absolute(fichier).unwrap_or_else(|_| fichier.into());
    polices_du_depot();
    let e = sans_ecran(1.25);
    let Some((i, _banc)) = installer(nom) else {
        eprintln!("écrans : {}", ECRANS.join(" "));
        return ExitCode::from(2);
    };
    slint::ComponentHandle::show(&i.fenetre).expect("fenêtre");
    e.taille(l, h);
    stabiliser(&e);
    e.avancer(800);
    match e.png(&fichier) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{} : {err}", fichier.display());
            ExitCode::FAILURE
        }
    }
}
