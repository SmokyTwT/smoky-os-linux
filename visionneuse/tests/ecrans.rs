//! La vraie fenêtre et le vrai atelier, dessinés sans bureau : rien de coupé, puis les gestes, le clavier, le diaporama et la présentation
//! de l'ancienne version (tests/visionneuse jusqu'à la v1.27). Un seul test : une plateforme Slint par processus.

use i_slint_core::input::TouchPhase;
use i_slint_core::platform::InternalEvent;
use slint::ComponentHandle;
use slint::platform::{Key, WindowEvent};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use smoky_visionneuse::demo::{self, ECRANS, installer, stabiliser};
use smoky_visionneuse::interface::{Interface, Theme};
use std::fs;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::{Duration, Instant};

const MILIEU: (f32, f32) = (768.0, 480.0);

struct Main<'a> {
    i: Rc<Interface>,
    e: &'a SansEcran,
    d: PathBuf,
}

impl<'a> Main<'a> {
    /// Dossier neuf : a.jpg, b.jpg (photos), c.pdf (12 pages), d.jpg
    fn ouvrir(e: &'a SansEcran, d: &Path, nom: &str) -> Self {
        let _ = fs::remove_dir_all(d);
        fs::create_dir_all(d).unwrap();
        for (n, l, h) in [("a.jpg", 3000, 2000), ("b.jpg", 1200, 1600), ("d.jpg", 800, 600)] {
            demo::paysage(l, h).save(d.join(n)).unwrap();
        }
        fs::write(d.join("c.pdf"), demo::cours(12)).unwrap();
        let i = Interface::nouvelle().unwrap();
        i.fenetre.show().unwrap();
        e.taille(1536, 960);
        i.imposer_ecrans(vec![demo::deux_ecrans().remove(0)]);
        let m = Main { i, e, d: d.into() };
        m.charger(nom);
        m
    }
    fn charger(&self, nom: &str) {
        self.i.charger(&self.d.join(nom));
        self.calme();
    }
    fn calme(&self) {
        stabiliser(self.e, &self.i);
    }
    fn attendre(&self, quoi: &str, f: impl Fn() -> bool) {
        let fin = Instant::now() + Duration::from_secs(20);
        while !f() {
            assert!(Instant::now() < fin, "{quoi} : jamais arrivé");
            self.e.avancer(10);
            self.i.traiter();
        }
    }
    fn nom(&self) -> String {
        self.i.chemin().file_name().unwrap().to_string_lossy().into()
    }
    fn zoom(&self) -> f64 {
        self.i.etat_vue().0
    }
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        let w = self.i.fenetre.window();
        w.dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        w.dispatch_event(WindowEvent::KeyReleased { text: k });
        self.e.avancer(5);
        self.i.traiter();
    }
    fn doigt(&self, id: i32, x: f32, y: f32, phase: TouchPhase) {
        let e = InternalEvent::Touch { id, position: i_slint_core::lengths::LogicalPoint::new(x, y), phase, event_time: None, history: Default::default() };
        self.i.fenetre.window().dispatch_event(WindowEvent::internal(e));
        self.e.avancer(8);
    }
    fn toucher(&self, x: f32, y: f32) {
        self.doigt(1, x, y, TouchPhase::Started);
        self.doigt(1, x, y, TouchPhase::Ended);
    }
    /// Un toucher seul : après le délai du double toucher
    fn toucher_seul(&self) {
        self.toucher(MILIEU.0, MILIEU.1);
        self.e.avancer(450);
        self.calme();
    }
    fn glisser(&self, a: (f32, f32), b: (f32, f32), pause: u64) {
        self.doigt(1, a.0, a.1, TouchPhase::Started);
        for k in 1..=10 {
            let t = k as f32 / 10.0;
            self.doigt(1, a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t, TouchPhase::Moved);
        }
        self.e.avancer(pause);
        self.doigt(1, b.0, b.1, TouchPhase::Ended);
    }
    /// Deux doigts autour de (x, y), écartés de `de` à `a`, qui se déplacent aussi de `dx`
    fn pincer(&self, (x, y): (f32, f32), de: f32, a: f32, dx: f32, mut suivi: impl FnMut(f64, f64)) {
        self.doigt(1, x - de, y, TouchPhase::Started);
        self.doigt(2, x + de, y, TouchPhase::Started);
        for k in 1..=20 {
            let t = k as f32 / 20.0;
            let (c, r) = (x + dx * t, de + (a - de) * t);
            self.doigt(1, c - r, y, TouchPhase::Moved);
            self.doigt(2, c + r, y, TouchPhase::Moved);
            suivi(f64::from(c), f64::from(y));
        }
        self.doigt(1, x + dx - a, y, TouchPhase::Ended);
        self.doigt(2, x + dx + a, y, TouchPhase::Ended);
        self.e.avancer(20);
    }
    /// La touche Tab jusqu'à ce bouton
    fn aller_a(&self, nom: &str) {
        let mut vus = Vec::new();
        for _ in 0..40 {
            self.touche(Key::Tab);
            vus.push(regard::nom_du_focus(self.i.fenetre.window()));
            if vus.last().unwrap().starts_with(nom) {
                return;
            }
        }
        panic!("« {nom} » jamais atteint : {vus:?}");
    }
    fn presser(&self, nom: &str) {
        self.aller_a(nom);
        self.touche(Key::Return);
        self.calme();
    }
    fn texte(&self) -> String {
        regard::texte(self.i.fenetre.window())
    }
    fn diapo(&self) -> String {
        self.i.pont().get_diaporama().into()
    }
    fn barre(&self) -> bool {
        self.i.pont().get_barre()
    }
    fn page(&self) -> usize {
        self.i.page_presentee().0
    }
    fn fermer(self) {
        self.i.finir_presentation();
        self.i.fenetre.hide().unwrap();
    }
}

#[track_caller]
fn proche(a: f64, b: f64, d: f64) {
    assert!((a - b).abs() <= d, "{a} loin de {b}");
}

#[test]
fn ecrans() {
    let d = std::env::temp_dir().join(format!("smoky-visionneuse-essai-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    // SAFETY : premier geste du test, aucun autre fil
    unsafe {
        std::env::set_var("SMOKY_ATELIER", env!("CARGO_BIN_EXE_smoky-visionneuse"));
        std::env::set_var("XDG_STATE_HOME", d.join("etat"));
        std::env::set_var("XDG_DATA_HOME", d.join("donnees"));
    }
    polices_du_depot();
    let e = sans_ecran(1.25);
    mise_en_page(&e, &d.join("Images"));
    let d = d.join("photos");
    photos(&e, &d);
    pdf(&e, &d);
    diaporama(&e, &d);
    presentation(&e, &d);
    corbeille(&e, &d);
    let _ = fs::remove_dir_all(d.parent().unwrap());
}

fn mise_en_page(e: &SansEcran, d: &Path) {
    for nom in ECRANS {
        let i = installer(nom, e, d, (1200, 820)).unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            for (l, h) in [(1200, 820), (768, 900), (560, 420), (1536, 960), (960, 1536)] {
                if nom == "projeter" && l < 700 {
                    continue; // toujours en plein écran sur le PC
                }
                e.taille(l, h);
                stabiliser(e, &i);
                let mut coupes = regard::coupes(i.fenetre.window());
                coupes.retain(|c| !c.starts_with("Analyse 2") && !c.starts_with("Crépuscule")); // un nom de fichier finit par « … »
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
        i.finir_presentation();
        i.fenetre.hide().unwrap();
    }
    assert!(installer("inconnu", e, d, (800, 600)).is_none());
}

fn photos(e: &SansEcran, d: &Path) {
    let m = Main::ouvrir(e, d, "a.jpg");
    assert!(m.texte().contains("1 / 4 · 3000 × 2000 px"), "{}", m.texte());

    // le point pris reste entre les doigts
    let mut suivi = Vec::new();
    m.pincer((900.0, 420.0), 70.0, 260.0, 80.0, |x, y| {
        if m.zoom() > 1.5 {
            suivi.push(m.i.sous((x, y)).0);
        }
    });
    assert!((2.5..3.8).contains(&m.zoom()) && suivi.len() > 4, "{} {}", m.zoom(), suivi.len());
    for p in &suivi {
        proche(p.0, suivi[0].0, 0.004);
        proche(p.1, suivi[0].1, 0.004);
    }
    // bornes
    m.pincer(MILIEU, 20.0, 460.0, 0.0, |_, _| {});
    assert_eq!(m.zoom(), 8.0);
    for _ in 0..3 {
        m.pincer(MILIEU, 460.0, 30.0, 0.0, |_, _| {});
    }
    assert_eq!(m.i.etat_vue(), (1.0, 0.0, 0.0));
    assert_eq!(m.nom(), "a.jpg");

    // un second doigt pendant un balayage : c'est un pincement
    m.doigt(1, 800.0, 500.0, TouchPhase::Started);
    for k in 1..=10 {
        m.doigt(1, 800.0 - 15.0 * k as f32, 500.0, TouchPhase::Moved);
    }
    m.doigt(2, 760.0, 500.0, TouchPhase::Started);
    for k in 1..=15 {
        m.doigt(1, 650.0 - 8.0 * k as f32, 500.0, TouchPhase::Moved);
        m.doigt(2, 760.0 + 8.0 * k as f32, 500.0, TouchPhase::Moved);
    }
    // un doigt levé, l'autre continue : l'image se déplace, la photo ne change pas
    let avant = m.i.etat_vue();
    m.doigt(1, 530.0, 500.0, TouchPhase::Ended);
    for k in 1..=10 {
        m.doigt(2, 880.0 - 20.0 * k as f32, 500.0, TouchPhase::Moved);
    }
    assert!(m.i.etat_vue().1 > avant.1 + 100.0, "{avant:?} {:?}", m.i.etat_vue());
    m.doigt(2, 680.0, 500.0, TouchPhase::Ended);
    m.calme();
    assert_eq!(m.nom(), "a.jpg");
    assert!(m.zoom() > 1.5);

    // déplacement sans élan, puis avec, puis jusqu'au bord
    m.touche("0");
    m.attendre("image entière", || m.zoom() == 1.0);
    m.pincer(MILIEU, 60.0, 240.0, 0.0, |_, _| {});
    proche(m.zoom(), 480.0 / 138.0, 0.3); // reconnu après quelques points : un peu moins que 4
    let (_, x, y) = m.i.etat_vue();
    m.glisser((900.0, 500.0), (700.0, 450.0), 120);
    let (_, x2, y2) = m.i.etat_vue();
    proche(x2 - x, 200.0, 25.0);
    proche(y2 - y, 50.0, 12.0);
    e.avancer(80);
    assert_eq!(m.i.etat_vue().1, x2);
    m.glisser((900.0, 500.0), (700.0, 500.0), 0);
    let leve = m.i.etat_vue().1;
    m.calme();
    assert!(m.i.etat_vue().1 > leve + 10.0, "{x2} {leve} {:?}", m.i.etat_vue());
    for _ in 0..8 {
        m.glisser((1300.0, 500.0), (200.0, 500.0), 0);
    }
    m.calme();
    let bord = m.i.etat_vue();
    m.glisser((1300.0, 500.0), (200.0, 500.0), 0);
    m.calme();
    assert_eq!(m.i.etat_vue(), bord);
    // tablette pivotée : jamais de vide
    e.taille(960, 1536);
    m.calme();
    assert!(m.i.sous((0.0, 700.0)).0.0 >= 0.0 && m.i.sous((960.0, 700.0)).0.0 <= 1.0);
    e.taille(1536, 960);
    assert_eq!(m.nom(), "a.jpg");

    // double toucher : agrandit sous le doigt, puis revient ; la barre ne clignote pas
    m.touche("0");
    m.attendre("image entière", || m.zoom() == 1.0);
    let barre = m.barre();
    let point = m.i.sous((900.0, 600.0)).0;
    m.toucher(900.0, 600.0);
    m.toucher(900.0, 600.0);
    m.attendre("double toucher", || m.zoom() == 2.5);
    proche(m.i.sous((900.0, 600.0)).0.0, point.0, 0.01);
    m.toucher(900.0, 600.0);
    m.toucher(900.0, 600.0);
    m.attendre("retour", || m.zoom() == 1.0);
    assert_eq!(m.barre(), barre);
    // un toucher masque ou montre la barre ; pas sur son fond
    m.toucher_seul();
    assert_eq!(m.barre(), !barre);
    if !m.barre() {
        m.toucher_seul();
    }
    m.toucher(500.0, 30.0);
    e.avancer(450);
    assert!(m.barre());

    // balayages
    m.doigt(1, 900.0, 500.0, TouchPhase::Started);
    for k in 1..=6 {
        m.doigt(1, 900.0 - 20.0 * k as f32, 500.0, TouchPhase::Moved);
    }
    e.avancer(100);
    m.doigt(1, 780.0, 500.0, TouchPhase::Ended);
    m.calme();
    assert_eq!(m.nom(), "b.jpg");
    m.glisser((600.0, 500.0), (800.0, 500.0), 0);
    m.calme();
    assert_eq!(m.nom(), "a.jpg");
    m.glisser((900.0, 500.0), (850.0, 500.0), 120);
    m.calme();
    assert_eq!(m.nom(), "a.jpg");

    // clavier
    m.touche(Key::RightArrow);
    assert_eq!(m.nom(), "b.jpg");
    m.calme();
    m.touche(Key::LeftArrow);
    m.calme();
    m.touche("+");
    proche(m.zoom(), 1.4, 1e-9);
    m.touche("+");
    m.touche("+");
    let (z, x, y) = m.i.etat_vue();
    m.touche(Key::RightArrow);
    m.touche(Key::DownArrow);
    let (_, x2, y2) = m.i.etat_vue();
    assert!(x2 > x && y2 > y && m.nom() == "a.jpg");
    m.touche("-");
    proche(m.zoom(), z / 1.4, 1e-9);
    m.touche("+");
    m.calme();
    // la photo agrandie est redécodée plus finement, puis rendue en revenant
    assert!(m.i.au_travail() || m.zoom() > 2.0);
    m.touche("0");
    m.attendre("ajustée", || m.zoom() == 1.0);
    m.touche("+");
    m.touche(Key::PageDown);
    assert_eq!((m.nom().as_str(), m.zoom()), ("b.jpg", 1.0));
    m.calme();
    m.touche(Key::LeftArrow);
    m.calme();

    // rotation : à l'écran seulement, retenue par photo
    let empreinte = || fs::read(d.join("a.jpg")).unwrap();
    let avant = empreinte();
    let droite = m.i.sous((0.0, 480.0)).0;
    m.presser("Pivoter");
    assert_eq!(droite.0, 0.0);
    let (g, dr) = (m.i.sous((500.0, 480.0)).0.0, m.i.sous((1036.0, 480.0)).0.0);
    assert!(g > 0.0 && dr < 1.0, "photo pivotée tout en hauteur : {g} {dr}");
    assert!(m.i.sous((300.0, 480.0)).0.0 == 0.0, "le portrait laisse du noir à gauche");
    m.pincer((800.0, 420.0), 70.0, 260.0, 0.0, |_, _| {});
    m.touche("r");
    assert_eq!(m.zoom(), 1.0);
    m.touche("R");
    m.calme();
    assert_eq!(empreinte(), avant, "un fichier a été touché");

    // Tab ramène la barre ; Espace et Échap restent au bouton « Corbeille »
    if m.barre() {
        m.i.fenetre.invoke_prendre_focus();
        m.toucher_seul();
    }
    m.touche(Key::Tab);
    assert!(m.barre());
    m.aller_a("Corbeille");
    m.touche(" ");
    m.touche(Key::Escape);
    assert!(d.join("a.jpg").exists() && m.nom() == "a.jpg");
    assert!(m.i.fenetre.window().is_visible());

    // plein écran
    m.i.fenetre.invoke_prendre_focus();
    m.touche(Key::F11);
    assert!(m.i.est_plein());
    m.touche(Key::Escape);
    assert!(!m.i.est_plein() && m.i.fenetre.window().is_visible());

    // au repos, plus rien ne tourne
    m.attendre("repos", || m.i.en_marche() == 0);

    // fichiers disparus, puis ce qui ne s'ouvre pas
    fs::remove_file(d.join("b.jpg")).unwrap();
    m.i.voisin(1);
    assert_eq!(m.nom(), "c.pdf");
    m.charger("a.jpg");
    fs::write(d.join("abimee.png"), b"\x89PNG\r\n\x1a\n").unwrap();
    m.charger("abimee.png");
    assert_eq!(m.i.pont().get_message(), smoky_visionneuse::atelier::ILLISIBLE);
    fs::write(d.join("x.txt"), "x").unwrap();
    m.i.charger(&d.join("x.txt"));
    assert_eq!(m.i.pont().get_message(), "Fichier introuvable ou format non pris en charge");
    assert_eq!(m.nom(), "abimee.png");
    m.fermer();
}

fn pdf(e: &SansEcran, d: &Path) {
    let m = Main::ouvrir(e, d, "c.pdf");
    assert!(m.texte().contains("Page 1 / 12 · 12 pages"), "{}", m.texte());
    assert!(m.barre());
    let y = || m.i.etat_vue().2;
    m.touche(Key::DownArrow);
    proche(y(), 80.0, 0.01);
    m.touche(Key::PageDown);
    assert!(y() > 680.0, "{:?} {}", m.i.etat_vue(), regard::nom_du_focus(m.i.fenetre.window()));
    m.touche(Key::Home);
    assert_eq!(y(), 0.0);
    m.touche(Key::RightArrow);
    assert_eq!(m.nom(), "d.jpg");
    m.calme();
    m.touche(Key::LeftArrow);
    m.calme();
    assert_eq!(m.nom(), "c.pdf");

    // un doigt défile avec élan, et ne masque rien
    m.glisser((700.0, 800.0), (700.0, 400.0), 0);
    let leve = y();
    m.calme();
    assert!(y() > leve + 20.0);
    // pincement : même point entre les doigts
    let mut suivi = Vec::new();
    m.pincer((800.0, 500.0), 60.0, 170.0, 60.0, |x, y| {
        if m.zoom() > 1.3 {
            suivi.push(m.i.sous((x, y)).1);
        }
    });
    assert!(suivi.len() > 4);
    for p in &suivi {
        assert_eq!(p.0, suivi[0].0);
        proche(p.1, suivi[0].1, 0.003);
        proche(p.2, suivi[0].2, 0.003);
    }
    // à fond : net par carreaux, mémoire bornée
    m.pincer((768.0, 500.0), 20.0, 460.0, 0.0, |_, _| {});
    assert_eq!(m.zoom(), 4.0);
    m.calme();
    let (_, pixels) = m.i.pretes();
    assert!(pixels < 45_000_000, "{pixels} pixels gardés");
    m.touche("0");
    m.attendre("100 %", || m.zoom() == 1.0);
    m.calme();
    for _ in 0..4 {
        m.pincer((768.0, 500.0), 460.0, 100.0, 0.0, |_, _| {});
    }
    assert_eq!(m.zoom(), 0.5);
    m.touche("0");
    m.attendre("100 %", || m.zoom() == 1.0);
    // molette, Ctrl + molette, double toucher
    let avant = y();
    m.i.molette((700.0, 500.0), 0.0, -60.0, false);
    proche(y(), avant + 90.0, 0.01);
    let r = m.i.sous((700.0, 500.0)).1;
    m.i.molette((700.0, 500.0), 0.0, 60.0, true);
    proche(m.zoom(), 1.15, 1e-9);
    proche(m.i.sous((700.0, 500.0)).1.2, r.2, 0.002);
    m.touche("0");
    m.attendre("100 %", || m.zoom() == 1.0);
    m.toucher(700.0, 600.0);
    m.toucher(700.0, 600.0);
    m.attendre("double toucher", || m.zoom() == 1.8);
    m.touche("0");
    m.attendre("100 %", || m.zoom() == 1.0);
    // tablette pivotée : la même ligne en haut
    let haut = f64::from(64.0f32) + 1.0;
    let r = m.i.sous((700.0, haut)).1;
    e.taille(700, 1200);
    m.calme();
    let bas = m.i.sous((350.0, 130.0)).1;
    // d'un bout à l'autre du document : la ligne peut tomber entre deux pages (bas de l'une, haut de la suivante)
    let ligne = |p: (usize, f64, f64)| p.0 as f64 + p.2;
    assert!((ligne(bas) - ligne(r)).abs() < 0.12, "{r:?} {bas:?}");
    e.taille(1536, 960);

    // aller à une page, puis reprise à la page lue
    m.aller_a("Aller à la page");
    m.touche("7");
    m.touche(Key::Return);
    m.calme();
    assert!(m.texte().contains("Page 7 / 12"), "{}", m.texte());
    m.attendre("page notée", || d.parent().unwrap().join("etat/smoky/visionneuse-positions.json").exists());
    m.charger("d.jpg");
    m.charger("c.pdf");
    assert_eq!(m.i.pont().get_message(), "Reprise à la page 7");
    assert!(m.texte().contains("Page 7 / 12"));

    // écran gardé allumé : PDF lu en plein écran seulement
    assert!(!m.i.eveil.tenu());
    m.touche(Key::F11);
    assert!(m.i.eveil.tenu());
    m.i.activer(false);
    assert!(!m.i.eveil.tenu());
    m.i.activer(true);
    assert!(m.i.eveil.tenu());
    m.charger("a.jpg");
    assert!(!m.i.eveil.tenu());
    m.touche(Key::Escape);

    fs::write(d.join("faux.pdf"), "%PDF-1.4 rien").unwrap();
    m.charger("faux.pdf");
    assert_eq!(m.i.pont().get_message(), "Ce PDF ne peut pas être affiché (protégé ou abîmé)");
    m.fermer();
}

fn diaporama(e: &SansEcran, d: &Path) {
    let m = Main::ouvrir(e, d, "a.jpg");
    fs::write(d.join("bb-abimee.jpg"), b"\xff\xd8\xff\xe0 pas une photo").unwrap();
    m.charger("a.jpg");
    m.i.duree_photo.set(Duration::from_secs(60));
    m.presser("Diaporama");
    assert!(m.i.est_plein() && !m.barre() && m.i.eveil.tenu());
    m.touche(" ");
    m.i.duree_photo.set(Duration::from_millis(200));
    m.touche(" ");
    // un tour, sans le PDF ni la photo abîmée, puis tout s'arrête
    let mut vues = vec![m.nom()];
    m.attendre("fin du diaporama", || m.diapo().is_empty());
    vues.push(m.nom());
    assert!(vues.iter().all(|n| n.ends_with(".jpg")), "{vues:?}");
    assert_eq!(m.i.pont().get_message(), "Diaporama terminé");
    assert!(!m.i.est_plein() && m.barre() && !m.i.eveil.tenu());

    // en pause dès que le doigt se pose ; un toucher reprend
    m.i.duree_photo.set(Duration::from_secs(60));
    m.touche(Key::F5);
    assert_eq!(m.diapo(), "lecture");
    m.doigt(1, 768.0, 600.0, TouchPhase::Started);
    assert_eq!((m.diapo().as_str(), m.i.eveil.tenu(), m.barre()), ("pause", false, true));
    m.doigt(1, 768.0, 600.0, TouchPhase::Ended);
    e.avancer(500);
    assert_eq!(m.diapo(), "pause");
    m.toucher_seul();
    assert_eq!((m.diapo().as_str(), m.barre()), ("lecture", false));
    m.pincer(MILIEU, 60.0, 200.0, 0.0, |_, _| {});
    assert!(m.diapo() == "pause" && m.zoom() > 1.5);
    m.touche(" ");
    assert_eq!((m.diapo().as_str(), m.zoom()), ("lecture", 1.0));
    m.touche(" ");
    assert!(m.i.pont().get_message().contains("pour reprendre"));
    m.presser("Reprendre");
    assert_eq!((m.diapo().as_str(), m.i.pont().get_message().as_str()), ("lecture", ""));
    // une autre fenêtre prend la main
    m.i.activer(false);
    m.attendre("pause", || m.diapo() == "pause");
    m.i.activer(true);
    m.presser("Arrêter");
    assert_eq!((m.diapo().as_str(), m.i.eveil.tenu()), ("", false));
    m.touche(Key::F5);
    m.touche(Key::Escape);
    assert!(m.diapo().is_empty() && m.i.fenetre.window().is_visible());
    m.touche(Key::F5);
    m.charger("c.pdf");
    assert_eq!((m.diapo().as_str(), m.i.eveil.tenu()), ("", false));
    for n in ["b.jpg", "d.jpg", "bb-abimee.jpg"] {
        fs::remove_file(d.join(n)).unwrap();
    }
    m.charger("a.jpg");
    m.touche(Key::F5);
    assert!(m.diapo().is_empty() && !m.texte().contains("Diaporama"));
    m.fermer();
}

fn presentation(e: &SansEcran, d: &Path) {
    let m = Main::ouvrir(e, d, "a.jpg");
    fs::remove_file(d.parent().unwrap().join("etat/smoky/visionneuse-positions.json")).unwrap();
    // les positions déjà lues restent en mémoire : on repart du début
    m.charger("c.pdf");
    m.touche(Key::Home);
    assert!(m.texte().contains("Présenter") && !m.texte().contains("Présenter ici"));
    m.touche(Key::F5);
    m.calme();
    assert!(m.i.est_plein() && m.i.eveil.tenu());
    for (k, page) in [
        (Key::PageDown, 1), (Key::RightArrow, 2), (Key::Space, 3), (Key::DownArrow, 4), (Key::PageUp, 3), (Key::LeftArrow, 2),
        (Key::UpArrow, 1), (Key::Backspace, 0), (Key::LeftArrow, 0), (Key::End, 11), (Key::PageDown, 11), (Key::Home, 0),
    ] {
        m.touche(k);
        assert_eq!(m.page(), page);
    }
    m.calme();
    for p in 1..7 {
        m.touche(Key::PageDown);
        assert_eq!(m.i.page_presentee().1, p, "la suivante est déjà prête");
        m.calme();
        assert_eq!(m.i.pretes().0, [p - 1, p, p + 1]);
    }
    for t in ["b", ".", ":"] {
        m.touche(t);
        assert!(m.i.page_presentee().2);
        m.touche(t);
        assert!(!m.i.page_presentee().2);
    }
    m.touche("b");
    m.touche(Key::PageDown);
    assert_eq!((m.page(), m.i.page_presentee().2), (7, false));
    // cinq pages d'un coup : jamais une autre que la bonne à la place
    m.touche(Key::Home);
    m.calme();
    for _ in 0..5 {
        m.touche(Key::PageDown);
        assert!(m.i.page_presentee().1 <= m.page());
    }
    m.calme();
    assert_eq!(m.i.page_presentee(), (5, 5, false));
    // au doigt
    m.glisser((968.0, 480.0), (568.0, 500.0), 0);
    assert_eq!(m.page(), 6);
    m.glisser((568.0, 480.0), (968.0, 480.0), 0);
    assert_eq!(m.page(), 5);
    m.glisser((768.0, 380.0), (798.0, 630.0), 0);
    assert_eq!(m.page(), 5);
    assert!(!m.texte().contains("Terminer"));
    m.toucher(768.0, 300.0);
    m.calme();
    assert!(m.texte().contains("Terminer"));
    m.attendre("commandes effacées", || !m.i.pont().get_commandes());
    m.attendre("repos", || m.i.en_marche() == 0);
    m.toucher(768.0, 300.0);
    m.i.ecran_noir();
    assert!(!m.i.pont().get_commandes());
    m.toucher(768.0, 300.0);
    assert!(!m.i.page_presentee().2);
    // jamais oubliée ; de retour, on est à la page présentée
    m.i.activer(false);
    assert!(m.i.eveil.tenu());
    m.i.activer(true);
    m.touche(Key::Escape);
    m.calme();
    assert!(!m.i.est_plein() && !m.i.eveil.tenu());
    assert!(m.texte().contains("Page 6 / 12"), "{}", m.texte());

    // écran externe : la vue du PC ; débranché, l'état le dit, et la page revient
    m.i.imposer_ecrans(demo::deux_ecrans());
    assert!(m.texte().contains("Présenter ici") || { m.calme(); m.texte().contains("Présenter ici") });
    m.i.presenter(true);
    m.calme();
    let t = m.texte();
    assert!(t.contains("PAGE 6 SUR 12") && t.contains("SUIVANTE") && t.contains("Temps écoulé"), "{t}");
    m.i.imposer_ecrans(vec![demo::deux_ecrans().remove(0)]);
    m.calme();
    assert!(m.texte().contains("débranché"));
    m.touche(Key::PageDown);
    m.i.imposer_ecrans(demo::deux_ecrans());
    m.calme();
    assert!(!m.texte().contains("débranché") && m.page() == 6);
    m.touche("b");
    m.calme();
    assert!(m.texte().contains("Écran noir : la page est cachée."));
    m.presser("Terminer");
    e.avancer(20);
    assert!(!m.i.pont().get_presentation());
    // copie d'écran : rien n'est proposé
    let mut copie = demo::deux_ecrans();
    copie[1].x = 0;
    m.i.imposer_ecrans(copie);
    m.calme();
    assert!(!m.texte().contains("externe"));
    m.fermer();
}

fn corbeille(e: &SansEcran, d: &Path) {
    let m = Main::ouvrir(e, d, "a.jpg");
    m.aller_a("Corbeille");
    m.touche(Key::Return);
    assert!(d.join("a.jpg").exists());
    m.touche(Key::Return);
    m.calme();
    assert!(!d.join("a.jpg").exists());
    assert_eq!(m.nom(), "b.jpg");
    let c = d.parent().unwrap().join("donnees/Trash");
    assert!(c.join("files/a.jpg").exists());
    let info = fs::read_to_string(c.join("info/a.jpg.trashinfo")).unwrap();
    assert!(info.contains("Path=/") && info.contains("photos/a.jpg"), "{info}");
    m.presser("Ouvrir le dossier");
    assert_eq!(*m.i.lances.borrow(), [d.to_path_buf()]);
    m.fermer();
}
