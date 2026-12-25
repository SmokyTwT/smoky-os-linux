//! La vraie fenêtre, dessinée sans bureau : rien de coupé, gestes au doigt et au clavier, vrais fichiers d'un dossier provisoire.
//! Un seul test : une plateforme par processus.

use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition};
use smoky_fichiers::demo::{Banc, ECRANS, disques, installer, stabiliser};
use smoky_fichiers::etat::reglages;
use smoky_fichiers::interface::{Interface, Theme};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::path::PathBuf;
use std::time::{Duration, Instant};

struct Doigts<'a>(&'a Interface, &'a SansEcran);

impl Doigts<'_> {
    fn envoyer(&self, e: WindowEvent) {
        self.0.fenetre.window().dispatch_event(e);
    }
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        self.envoyer(WindowEvent::KeyPressed { text: k.clone() });
        self.envoyer(WindowEvent::KeyReleased { text: k });
        self.1.avancer(20);
    }
    fn avec(&self, m: Key, k: impl Into<slint::SharedString>) {
        self.envoyer(WindowEvent::KeyPressed { text: m.into() });
        self.touche(k);
        self.envoyer(WindowEvent::KeyReleased { text: m.into() });
    }
    fn ecrire(&self, t: &str) {
        t.chars().for_each(|c| self.touche(c.to_string().as_str()));
    }
    /// Désigne un fichier par ses premières lettres. Machine figée pendant la frappe : au bout d'une seconde l'appli commence un
    /// autre mot, comme prévu (« no », puis « tes » désigne « TD 3 ») ; le mot est donc retapé.
    fn viser(&self, debut: &str) {
        loop {
            let t = Instant::now();
            self.ecrire(debut);
            if t.elapsed() < Duration::from_millis(900) {
                return;
            }
            self.1.avancer(1100);
        }
    }
    fn appuyer(&self, x: f32, y: f32, ms: u64, button: PointerEventButton) {
        let position = LogicalPosition::new(x, y);
        self.envoyer(WindowEvent::PointerMoved { position });
        self.envoyer(WindowEvent::PointerPressed { position, button });
        self.1.avancer(ms);
        self.envoyer(WindowEvent::PointerReleased { position, button });
        stabiliser(self.1);
    }
    fn jusqu_a(&self, nom: &str) {
        for _ in 0..60 {
            self.touche(Key::Tab);
            if self.focus().starts_with(nom) {
                return;
            }
        }
        panic!("« {nom} » jamais atteint, dernier : {}", self.focus());
    }
    fn focus(&self) -> String {
        regard::nom_du_focus(self.0.fenetre.window())
    }
    fn voit(&self, t: &str) -> bool {
        stabiliser(self.1);
        regard::texte(self.0.fenetre.window()).contains(t)
    }
    fn attendre(&self, quoi: &str, mut f: impl FnMut() -> bool) {
        let t = Instant::now();
        while !f() {
            let f = || (self.0.f.borrow().recherche.clone(), self.0.f.borrow().cherche, self.0.pont().get_recherche(), self.focus());
            assert!(t.elapsed() < Duration::from_secs(10), "{quoi} : {:?}", f());
            self.0.relever();
            self.1.avancer(10);
        }
        stabiliser(self.1);
    }
    fn choisis(&self) -> Vec<String> {
        let v = self.0.f.borrow().selectionnes();
        v.iter().map(|p| p.file_name().unwrap().to_string_lossy().into()).collect()
    }
    /// Milieu de la n-ième tuile (fenêtre de 1 200 × 780)
    fn tuile(&self, n: usize) -> (f32, f32) {
        let i = self.0.f.borrow().entrees.len();
        assert!(n < i, "{n} sur {i}");
        (353.0 + (n % 6) as f32 * 146.5, 200.0 + (n / 6) as f32 * 138.0)
    }
    fn toucher_nom(&self, nom: &str, ms: u64) {
        let n = self.0.f.borrow().entrees.iter().position(|e| e.nom() == nom).unwrap_or_else(|| panic!("{nom}"));
        let (x, y) = self.tuile(n);
        self.appuyer(x, y, ms, PointerEventButton::Left);
    }
}

#[test]
fn ecrans() {
    polices_du_depot();
    let e = sans_ecran(1.25);
    let sans = std::env::var_os("SMOKY_GESTES_SEULS").is_some();
    for nom in ECRANS.into_iter().filter(|_| !sans) {
        let (i, _banc) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            // portrait du Z13, demi-écran, plein écran, petite fenêtre
            for (l, h) in [(1200, 780), (768, 900), (720, 480), (960, 1448), (1536, 900)].into_iter().take(if classique { 3 } else { 5 }) {
                e.taille(l, h);
                stabiliser(&e);
                let coupes = regard::coupes(i.fenetre.window());
                // chemin, noms de dossiers et de disques : longs comme on veut, ils finissent par « … »
                let mut coupes: Vec<_> = coupes.into_iter().filter(|c| !["Noms longs", "Cours L2", "Sauvegardes de la famille 2019-2026"].contains(&c.as_str())).collect();
                if nom == "recherche" {
                    coupes.retain(|c| !c.contains("/maison"));
                }
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
        i.fenetre.hide().unwrap();
    }
    assert!(installer("inconnu").is_none());
    gestes(&e);
}

fn gestes(e: &SansEcran) {
    let (i, b): (_, Banc) = installer("grille").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1200, 780);
    stabiliser(e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let d = Doigts(&i, e);
    let c = |n: &str| b.m("Cours L2").join(n);
    let ici = || i.f.borrow().chemin.clone();
    let courant = || i.f.borrow().designe().unwrap().file_name().unwrap().to_string_lossy().into_owned();

    // ---- clavier : la première touche montre seulement où l'on est
    assert_eq!(d.focus(), "Cours L2");
    d.touche(Key::Delete);
    assert!(i.f.borrow().annulable.is_empty() && courant() == "budget.ods");
    d.touche(Key::RightArrow);
    assert_eq!(courant(), "Coucher de soleil.png");
    d.touche(Key::DownArrow);
    d.touche(Key::End);
    assert_eq!(courant(), "TD 3 - Intégrales.pdf");
    d.touche(Key::Home);
    d.viser("mo");
    assert_eq!(courant(), "Montagne.png");
    // une autre touche finit le mot, même moins d'une seconde après : « notes », pas « monotes »
    d.touche(Key::Escape);
    d.viser("notes");
    assert_eq!(courant(), "notes.txt");
    d.touche(Key::Home);
    d.viser("mo");
    assert_eq!(courant(), "Montagne.png");
    // Espace, puis Maj + flèche étend
    d.touche(" ");
    d.avec(Key::Shift, Key::RightArrow);
    assert_eq!(d.choisis(), ["Montagne.png", "notes.txt"]);
    assert!(d.voit("2 sélectionnés"));
    d.touche(Key::Escape);
    assert!(d.choisis().is_empty());
    // Suppr sur l'élément désigné, touche gardée enfoncée : un seul ; Ctrl+Z le remet
    d.touche(Key::Delete);
    i.fenetre.window().dispatch_event(WindowEvent::KeyPressRepeated { text: Key::Delete.into() });
    assert!(d.voit("1 élément mis à la corbeille") && !c("notes.txt").exists() && c("Projet.zip").exists());
    d.avec(Key::Control, "z");
    assert!(d.voit("1 élément remis en place") && c("notes.txt").exists());

    // ---- renommer au clavier : F2, le nom entier est choisi
    d.viser("notes");
    assert_eq!(courant(), "notes.txt");
    d.touche(" ");
    d.touche(Key::F2);
    assert_eq!((i.pont().get_boite().as_str(), d.focus().as_str()), ("renommer", "Nouveau nom"));
    d.ecrire("Projet.zip");
    d.touche(Key::Return);
    assert!(d.voit("« Projet.zip » existe déjà") && i.pont().get_boite() == "renommer" && c("notes.txt").exists());
    d.avec(Key::Control, "a");
    d.ecrire("mes notes.txt");
    d.touche(Key::Return);
    let noms = || std::fs::read_dir(b.m("Cours L2")).unwrap().flatten().map(|e| e.file_name()).collect::<Vec<_>>();
    assert!(i.pont().get_boite() == "" && c("mes notes.txt").exists() && !c("notes.txt").exists(), "{} · {} · {:?}", i.pont().get_boite(), regard::texte(i.fenetre.window()), noms());
    assert_eq!((courant().as_str(), d.focus().as_str()), ("mes notes.txt", "Cours L2"));
    // Échap ferme sans rien changer ; Suppr dans le champ ne jette rien
    d.touche(" ");
    d.touche(Key::F2);
    d.touche(Key::Delete);
    d.touche(Key::Escape);
    assert!(i.pont().get_boite() == "" && c("mes notes.txt").exists() && d.choisis().len() == 1);
    d.touche(Key::Escape);

    // ---- nouveau dossier, on entre, on colle
    d.avec(Key::Control, "c");
    assert!(i.f.borrow().presse().0 == 0, "rien de choisi, rien de copié");
    d.touche(" ");
    d.avec(Key::Control, "c");
    d.envoyer(WindowEvent::KeyPressed { text: Key::Shift.into() });
    d.avec(Key::Control, "n");
    d.envoyer(WindowEvent::KeyReleased { text: Key::Shift.into() });
    d.ecrire("Neuf");
    d.touche(Key::Return);
    assert!(c("Neuf").is_dir() && d.voit("Dossier « Neuf » créé"));
    d.touche(Key::Return);
    assert_eq!(ici(), c("Neuf"));
    assert!(d.voit("Ce dossier est vide") && d.voit("Coller ici (1)"));
    d.avec(Key::Control, "v");
    d.attendre("collé", || c("Neuf/mes notes.txt").exists() && i.f.borrow().occupe.is_empty());
    assert!(d.voit("1 élément collé") && c("mes notes.txt").exists());
    // une seconde fois : « (2) », jamais d'écrasement
    d.avec(Key::Control, "v");
    d.attendre("collé deux fois", || c("Neuf/mes notes (2).txt").exists() && i.f.borrow().occupe.is_empty());
    d.touche(Key::Backspace);
    assert_eq!((ici(), courant()), (b.m("Cours L2"), "Neuf".to_string()), "en remontant, le dossier d'où l'on vient");
    d.avec(Key::Alt, Key::LeftArrow);
    assert_eq!(ici(), c("Neuf"));
    d.avec(Key::Alt, Key::RightArrow);
    assert_eq!(ici(), b.m("Cours L2"));

    // ---- au doigt : appui long choisit, toucher complète, « Couper », dossier, « Déplacer ici »
    d.toucher_nom("Projet.zip", 600);
    assert_eq!(d.choisis(), ["Projet.zip"]);
    d.toucher_nom("Montagne.png", 10);
    assert_eq!(d.choisis().len(), 2);
    let bouton = |nom: &str| {
        d.jusqu_a(nom);
        d.touche(Key::Return);
        stabiliser(e);
    };
    bouton("Couper");
    e.avancer(80);
    assert_eq!(d.focus(), "Cours L2", "le bouton a disparu avec sa barre");
    assert!(d.voit("2 éléments à déplacer") && d.choisis().is_empty());
    d.toucher_nom("Neuf", 10);
    assert_eq!(ici(), c("Neuf"));
    bouton("Déplacer ici (2)");
    d.attendre("déplacés", || !c("Projet.zip").exists() && !c("Montagne.png").exists() && i.f.borrow().occupe.is_empty());
    assert!(c("Neuf/Projet.zip").exists() && c("Neuf/Montagne.png").exists() && d.voit("2 éléments déplacés"));

    // ---- clic droit, menu « autres », propriétés et leurs calculs
    i.f.borrow_mut().aller(&b.m("Cours L2"));
    i.peindre();
    stabiliser(e);
    let (x, y) = d.tuile(0);
    d.appuyer(x, y, 10, PointerEventButton::Right);
    assert_eq!(d.choisis(), ["Neuf"]);
    bouton("Autres actions");
    assert_eq!(i.pont().get_boite(), "autres");
    d.touche(Key::UpArrow);
    assert_eq!(d.focus(), "Propriétés");
    d.touche(Key::Return);
    assert!(i.pont().get_boite() == "proprietes" && d.voit("Emplacement"));
    d.attendre("taille comptée", || !i.pont().get_calcul() && regard::texte(i.fenetre.window()).contains("4 fichiers"));
    // Tab tourne dans la boîte, dans les deux sens, jamais derrière
    for touche in [Key::Tab, Key::Backtab] {
        let vus: Vec<String> = (0..6).map(|_| (d.touche(touche), d.focus()).1).collect();
        assert!(vus.iter().any(|v| v == "Fermer") && vus.iter().any(|v| v.starts_with("Copier")), "{vus:?}");
        assert!(!vus.iter().any(|v| v == "Accueil" || v == "Cours L2"), "{vus:?}");
    }
    d.touche(Key::Escape);
    assert_eq!((i.pont().get_boite().as_str(), d.focus().as_str()), ("", "Cours L2"));
    d.touche(Key::Escape);

    // ---- un programme : « Annuler » d'abord, « Lancer » sourd un instant
    use std::os::unix::fs::PermissionsExt;
    let preuve = b.m("lancé");
    std::fs::write(c("jeu.sh"), format!("#!/bin/sh\ntouch '{}'\n", preuve.display())).unwrap();
    std::fs::set_permissions(c("jeu.sh"), PermissionsExt::from_mode(0o755)).unwrap();
    i.geste("vue");
    i.geste("vue");
    d.viser("jeu");
    d.touche(Key::Return);
    assert_eq!((i.pont().get_boite().as_str(), d.focus().as_str()), ("lancer", "Annuler"));
    d.touche(Key::Return);
    assert!(i.pont().get_boite() == "" && !preuve.exists());
    // (machine trop chargée : l'instant est passé, rien à vérifier)
    let ouverte = Instant::now();
    let trop_tot = || ouverte.elapsed() < Duration::from_millis(600);
    d.touche(Key::Return);
    stabiliser(e);
    for _ in 0..4 {
        d.touche(Key::Tab);
        assert!(d.focus() != "Lancer" || !trop_tot(), "trop tôt");
    }
    e.avancer(800);
    d.jusqu_a("Lancer");
    d.touche(Key::Return);
    d.attendre("lancé", || preuve.exists());

    // un double toucher par habitude : le second ne tombe jamais sur « Lancer »
    std::fs::remove_file(&preuve).unwrap();
    let ouverte = Instant::now();
    d.toucher_nom("jeu.sh", 10);
    assert_eq!(i.pont().get_boite(), "lancer");
    for x in (300..900).step_by(20) {
        for y in [430.0, 445.0, 460.0] {
            let position = LogicalPosition::new(x as f32, y);
            // « Annuler » et « Ouvrir avec… » répondent, eux
            if x < 780 || ouverte.elapsed() > Duration::from_millis(600) {
                continue;
            }
            d.envoyer(WindowEvent::PointerPressed { position, button: PointerEventButton::Left });
            d.envoyer(WindowEvent::PointerReleased { position, button: PointerEventButton::Left });
        }
    }
    e.avancer(60);
    assert!(!preuve.exists());
    i.fenetre.global::<smoky_fichiers::interface::Pont>().invoke_confirmer(false);
    stabiliser(e);

    // ---- beaucoup de fichiers : l'élément désigné sorti de l'écran, Suppr le ramène au lieu de le jeter
    let gros = b.m("Gros");
    std::fs::create_dir(&gros).unwrap();
    (0..400).for_each(|n| std::fs::write(gros.join(format!("f{n:03}")), "").unwrap());
    i.f.borrow_mut().aller(&gros);
    i.peindre();
    stabiliser(e);
    d.touche(Key::Home);
    d.touche(Key::Home);
    assert!(d.voit("f001"));
    for _ in 0..12 {
        let position = LogicalPosition::new(700.0, 400.0);
        d.envoyer(WindowEvent::PointerScrolled { position, delta_x: 0.0, delta_y: -300.0 });
        stabiliser(e);
    }
    assert!(!d.voit("f001") && courant() == "f000");
    d.touche(Key::Delete);
    assert!(gros.join("f000").exists() && d.voit("f001"), "ramené à l'écran, pas jeté");
    d.touche(Key::End);
    assert!(d.voit("f399") && courant() == "f399");
    // un fichier apparaît ailleurs : ni l'endroit ni l'élément désigné ne bougent
    std::fs::write(gros.join("a-nouveau"), "").unwrap();
    d.attendre("nouveau fichier vu", || i.f.borrow().entrees.len() == 401);
    assert!(d.voit("f399") && courant() == "f399");
    i.geste("vue");
    stabiliser(e);
    e.avancer(60);
    assert!(d.voit("f399") && !d.voit("f001"), "l'autre vue garde l'élément à l'écran");
    d.touche(Key::UpArrow);
    assert_eq!(courant(), "f398");
    i.geste("vue");
    i.f.borrow_mut().aller(&b.m("Cours L2"));
    i.peindre();
    stabiliser(e);

    // ---- recherche pendant la frappe, « bas » va aux résultats, Échap revient
    d.avec(Key::Control, "f");
    assert_eq!(d.focus(), "Rechercher dans ce dossier");
    d.ecrire("notes");
    d.attendre("résultats", || i.f.borrow().recherche == "notes" && !i.f.borrow().cherche);
    assert_eq!(i.f.borrow().entrees.len(), 3);
    // Suppr et Ctrl+A restent au texte cherché
    d.avec(Key::Control, "a");
    assert!(d.choisis().is_empty());
    d.touche(Key::DownArrow);
    assert_eq!(d.focus(), "Recherche « notes »");
    d.touche(" ");
    assert_eq!(d.choisis().len(), 1);
    d.touche(Key::Escape);
    assert_eq!((i.f.borrow().recherche.as_str(), i.pont().get_recherche().as_str()), ("", ""));

    // ---- volet : flèches d'une ligne à l'autre, retirer un favori garde le focus à sa place
    d.jusqu_a("Bureau");
    d.touche(Key::UpArrow);
    assert_eq!(d.focus(), "Accueil");
    d.touche(Key::DownArrow);
    assert_eq!(d.focus(), "Bureau");
    d.touche(Key::Return);
    assert_eq!(ici(), b.m("Bureau"));
    d.jusqu_a("Retirer « Cours L2 »");
    d.touche(Key::Return);
    assert_eq!(d.focus(), "Corbeille");
    let r: serde_json::Value = serde_json::from_slice(&std::fs::read(reglages()).unwrap()).unwrap();
    assert_eq!(r["pins"], serde_json::json!([]));
    d.touche(Key::Return);
    assert!(i.f.borrow().a_la_corbeille() && d.voit("La corbeille est vide"));

    // ---- corbeille : vider demande deux appuis
    std::fs::write(b.m("adieu"), "").unwrap();
    i.f.borrow_mut().jeter(vec![b.m("adieu")]);
    smoky_fichiers::corbeille::jeter(&c("script.py")).unwrap();
    i.f.borrow_mut().actualiser();
    i.peindre();
    stabiliser(e);
    let corbeille = smoky_fichiers::corbeille::du_compte();
    d.jusqu_a("Vider la corbeille");
    d.touche(Key::Return);
    assert!(d.voit("Toucher encore") && std::fs::read_dir(&corbeille).unwrap().count() == 1);
    d.touche(Key::Return);
    d.attendre("vidée", || i.f.borrow().occupe.is_empty() && std::fs::read_dir(&corbeille).unwrap().count() == 0);

    // ---- disques : éjecter celui qu'on regarde ramène à l'accueil
    let cle: PathBuf = b.m("Images");
    i.f.borrow_mut().poser_disques(Some(disques(&cle)));
    i.f.borrow_mut().aller(&cle);
    i.peindre();
    assert!(d.voit("CLE COURS") && d.voit("931 Go · lecture seule · toucher pour ouvrir"));
    d.jusqu_a("Éjecter « CLE COURS »");

    // ---- menu et réglages gardés
    d.jusqu_a("Plus d'options");
    d.touche(Key::Return);
    for _ in 0..4 {
        d.touche(Key::DownArrow);
    }
    assert_eq!(d.focus(), "Trier par taille");
    d.touche(Key::Return);
    let r: serde_json::Value = serde_json::from_slice(&std::fs::read(reglages()).unwrap()).unwrap();
    assert_eq!(r["sort"], "taille");
    // jamais de bouton sans nom
    for _ in 0..40 {
        d.touche(Key::Tab);
        assert!(!d.focus().trim().is_empty(), "élément sans nom");
    }
}
