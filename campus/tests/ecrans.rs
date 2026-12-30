//! La vraie fenêtre, dessinée sans bureau : rien de coupé, gestes au doigt et au clavier. Un seul test : une plateforme par processus.
//! La Moodle est le faux serveur local ; le jeton est dans un faux trousseau.

mod commun;
use commun::{Banc, JETON, Python};
use serde_json::{Value, json};
use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, Model};
use smoky_campus::demo::{ECRANS, HEURE, figer_l_heure, installer, stabiliser};
use smoky_campus::interface::{Interface, Theme, recevoir};
use smoky_campus::trousseau::Trousseau;
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::Duration;

struct Doigts<'a>(&'a Interface, &'a SansEcran);

impl Doigts<'_> {
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: k });
        self.1.avancer(20);
    }
    fn ecrire(&self, t: &str) {
        t.chars().for_each(|c| self.touche(c.to_string().as_str()));
    }
    fn toucher(&self, x: f32, y: f32) {
        let w = self.0.fenetre.window();
        let position = LogicalPosition::new(x, y);
        w.dispatch_event(WindowEvent::PointerMoved { position });
        w.dispatch_event(WindowEvent::PointerPressed { position, button: PointerEventButton::Left });
        w.dispatch_event(WindowEvent::PointerReleased { position, button: PointerEventButton::Left });
        stabiliser(self.1);
    }
    /// Le bouton de ce nom, touché en son milieu
    fn bouton(&self, nom: &str) {
        stabiliser(self.1);
        let g = regard::gestes(self.0.fenetre.window());
        let g = g.iter().find(|g| g.nom.starts_with(nom)).unwrap_or_else(|| panic!("« {nom} » absent : {:?}", g.iter().map(|g| &g.nom).collect::<Vec<_>>()));
        self.toucher(g.place[0] + g.place[2] / 2.0, g.place[1] + g.place[3] / 2.0);
    }
    fn boutons(&self) -> Vec<String> {
        stabiliser(self.1);
        regard::gestes(self.0.fenetre.window()).into_iter().map(|g| g.nom).collect()
    }
    fn a_le_bouton(&self, nom: &str) -> bool {
        self.boutons().iter().any(|b| b == nom)
    }
    /// Tab jusqu'à l'élément nommé ainsi pour le lecteur d'écran
    fn jusqu_a(&self, nom: &str) {
        let mut vus = vec![];
        for _ in 0..30 {
            self.touche(Key::Tab);
            vus.push(self.focus());
            if self.focus().starts_with(nom) {
                return;
            }
        }
        panic!("« {nom} » jamais atteint : {vus:?}");
    }
    fn focus(&self) -> String {
        regard::nom_du_focus(self.0.fenetre.window())
    }
    fn voit(&self, t: &str) -> bool {
        stabiliser(self.1);
        regard::texte(self.0.fenetre.window()).contains(t)
    }
    fn message(&self) -> String {
        self.0.pont().get_message().into()
    }
    fn dit(&self, t: &str) {
        assert!(self.message().contains(t), "attendu « {t} », dit « {} »", self.message());
    }
    /// Les réponses des autres fils passent par la boucle de Slint, que ce test ne fait pas tourner : il les attend
    fn attendre(&self, quoi: &str, f: impl Fn() -> bool) {
        for _ in 0..6000 {
            self.1.traiter();
            if f() {
                return;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        panic!("jamais arrivé : {quoi} ; message : {} ; en cours : {}", self.message(), self.0.pont().get_occupe());
    }
    fn attendre_message(&self, t: &str) {
        self.attendre(t, || self.message().contains(t));
    }
    fn attendre_calme(&self) {
        self.attendre("la fin du travail", || !self.0.occupe());
    }
}

/// Une copie hors ligne écrite à la main
fn copie(b: &Banc, modules: Value, devoirs: Value) {
    // Moodle glisse parfois une icône HTML dans une note
    let notes = json!([{"gradeitems": [{"itemname": "DM <i>1</i>", "gradeformatted": "<i class=\"icon fa\"></i>15,50", "grademax": 20.0}]}]);
    let c = json!({"site": "https://moodle.exemple.fr", "fetched": HEURE - 600, "user": "Camille", "userid": 7, "sitename": "Moodle",
        "courses": [{"id": 1, "fullname": "Analyse", "shortname": "A"}, {"id": 2, "fullname": "Chimie", "shortname": "C"}, {"id": 3, "fullname": "Droit", "shortname": "D"}],
        "contents": {"1": [{"id": 5, "name": "Semaine 1", "summary": "", "modules": modules}]}, "grades": {"1": notes}, "assignments": devoirs});
    fs::write(b.lieux.donnees.join("cache.json"), c.to_string()).unwrap();
}

fn fichier(url: &str, n: &str, taille: i64, modifie: i64) -> Value {
    json!({"type": "file", "filename": n, "filesize": taille, "timemodified": modifie, "fileurl": url})
}

fn devoir(i: i64, n: &str, quand: i64) -> Value {
    json!({"id": i, "course": "Analyse", "courseid": 1, "name": n, "due": quand, "cmid": 100 + i})
}

fn ouvrir(b: &Banc, trousseau: Trousseau, e: &SansEcran) -> Rc<Interface> {
    let i = Interface::nouvelle(b.lieux.clone(), trousseau).unwrap();
    i.fenetre.show().unwrap();
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    e.taille(1180, 820);
    stabiliser(e);
    i
}

fn regler(cle: &str, v: impl AsRef<std::ffi::OsStr>) {
    // SAFETY : les autres fils du test sont finis ou ne lisent pas l'environnement à cet instant
    unsafe { std::env::set_var(cle, v) };
}

#[test]
fn ecrans() {
    figer_l_heure();
    commun::sans_relais();
    regler("TZ", "Europe/Paris");
    polices_du_depot();
    let e = sans_ecran(1.25);
    rien_de_coupe(&e);
    clavier(&e);
    mises_a_jour_de_la_liste(&e);
    recherche(&e);
    planner(&e);
    hors_ligne(&e);
    let mut py = Python::nouveau();
    connexion(&e, &mut py);
    telechargements(&e, &mut py);
    pertes(&e, &mut py);
    universite(&e, &mut py);
    trousseau_lent(&e, &mut py);
}

fn rien_de_coupe(e: &SansEcran) {
    for nom in ECRANS.into_iter().filter(|_| std::env::var_os("SANS_COUPES").is_none()) {
        let (i, _banc) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            for (l, h) in [(1180, 820), (760, 560), (768, 900), (760, 420), (960, 1400), (1536, 900), (1100, 700)].into_iter().take(if classique { 3 } else { 7 }) {
                e.taille(l, h);
                for occupe in ["", "Téléchargement de Partiel_2025_avec_corrige_detaille.pdf…"].into_iter().take(if matches!(nom, "cours" | "connexion") { 2 } else { 1 }) {
                    i.pont().set_occupe(occupe.into());
                    i.pont().set_defile(0.0);
                    stabiliser(e);
                    let w = i.fenetre.window();
                    let coupes: Vec<String> = regard::coupes(w)
                        .into_iter()
                        // noms donnés par la Moodle : ils finissent par « … »
                        .filter(|c| !["Mathématiques", "Programmation", "Anglais scientifique", "Polycopie", "Partiel_20", "Projet : ", "cours-"].iter().any(|l| c.contains(l)))
                        .filter(|c| !["CHAPITRE 1", "Vidéos du cours", "Polycopié du", "Annales des", "MATHÉMATIQUES", "Devoir maison", "Contrôle continu", "Quiz d'entr"].iter().any(|l| c.contains(l)) || c.len() > 400)
                        .filter(|c| !c.starts_with("mis à jour") && c != occupe)
                        .collect();
                    assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique}, {occupe:?} : {coupes:?}");
                    for g in regard::gestes(w) {
                        assert!(!g.nom.trim().is_empty(), "{nom} : bouton sans nom, {:?}", g.place);
                        assert!(g.place[2] >= 43.5 && g.place[3] >= 43.5, "{nom} {l}x{h} : « {} » {:?}", g.nom, g.place);
                    }
                }
            }
        }
        i.fenetre.hide().unwrap();
    }
    assert!(installer("inconnu").is_none());
    // trois colonnes seulement quand elles tiennent
    let (i, _banc) = installer("cours").unwrap();
    i.fenetre.show().unwrap();
    let d = Doigts(&i, e);
    for (l, colonne) in [(1180, true), (1099, false)] {
        e.taille(l, 820);
        assert_eq!(d.voit("ÉCHÉANCES"), colonne, "{l}");
    }
    d.bouton("À rendre · 5");
    assert!(d.voit("ÉCHÉANCES") && !d.voit("MES NOTES") && d.voit("MES COURS"));
    // au repos, rien ne se redessine
    e.taille(1180, 820);
    stabiliser(e);
    e.avancer(1000);
    assert!(!i.fenetre.window().has_active_animations());
}

fn clavier(e: &SansEcran) {
    let b = Banc::nouveau();
    let modules: Vec<Value> = (1..=20)
        .map(|n| json!({"id": n, "name": format!("Lien {n}"), "modname": "url", "url": format!("https://moodle.exemple.fr/mod/url/view.php?id={n}"), "contents": []}))
        .collect();
    copie(&b, json!(modules), json!([devoir(1, "Devoir A", HEURE + 86400), devoir(2, "Devoir B", HEURE + 2 * 86400)]));
    let i = ouvrir(&b, Trousseau::absent(), e);
    let (d, p) = (Doigts(&i, e), i.pont());

    // Tab : la barre, puis un seul arrêt par liste
    let mut tour = vec![];
    for _ in 0..6 {
        d.touche(Key::Tab);
        tour.push(d.focus());
    }
    assert_eq!(tour, ["Demander à Claude", "Mettre à jour", "Se déconnecter", "Analyse", "Ouvrir : Lien 1", "Ouvrir dans Moodle : Devoir A"]);

    // cours : flèches, Début, Fin, Entrée et Espace ouvrent ; rien ne s'ouvre en passant
    d.jusqu_a("Analyse");
    d.touche(Key::DownArrow);
    assert_eq!((d.focus().as_str(), p.get_nom_cours().as_str()), ("Chimie", "Analyse"));
    d.touche(Key::End);
    assert_eq!(d.focus(), "Droit");
    d.touche(Key::DownArrow);
    assert_eq!(d.focus(), "Droit");
    d.touche(Key::Return);
    assert_eq!(p.get_nom_cours(), "Droit");
    d.touche(Key::Home);
    d.touche(" ");
    assert_eq!(p.get_nom_cours(), "Analyse");
    // désigné sans être ouvert, puis quitté : Tab revient sur le cours ouvert
    d.touche(Key::End);
    d.touche(Key::Tab);
    d.touche(Key::Backtab);
    assert_eq!(d.focus(), "Analyse");

    // contenu : la ligne désignée est toujours à l'écran
    d.jusqu_a("Ouvrir : Lien 1");
    for n in 2..=20 {
        d.touche(Key::DownArrow);
        assert_eq!(d.focus(), format!("Ouvrir : Lien {n}"));
        assert!(d.a_le_bouton(&format!("Ouvrir : Lien {n}")));
    }
    let bas = p.get_defile();
    assert!(bas < -200.0, "{bas}");
    d.touche(Key::Home);
    assert_eq!((d.focus().as_str(), p.get_defile() > -60.0), ("Ouvrir : Lien 1", true));
    d.touche(Key::PageDown);
    assert_eq!(d.focus(), "Ouvrir : Lien 9");

    // échéances : deux boutons par carte
    d.jusqu_a("Ouvrir dans Moodle : Devoir A");
    let mut vus = vec![];
    for _ in 0..4 {
        vus.push(d.focus());
        d.touche(Key::RightArrow);
    }
    assert_eq!(vus, ["Ouvrir dans Moodle : Devoir A", "Ajouter à Planner : Devoir A", "Ouvrir dans Moodle : Devoir B", "Ajouter à Planner : Devoir B"]);

    // au doigt : aucun anneau, aucun focus pris
    d.bouton("Chimie");
    assert_eq!(p.get_nom_cours(), "Chimie");
}

/// Le bouton désigné au clavier et la place dans la page survivent à une mise à jour.
fn mises_a_jour_de_la_liste(e: &SansEcran) {
    let b = Banc::nouveau();
    let module = |n: i64| json!({"id": n, "name": format!("Lien {n}"), "modname": "url", "url": format!("https://moodle.exemple.fr/{n}"), "contents": []});
    copie(&b, (1..=25).map(module).collect(), json!([devoir(1, "Devoir A", HEURE + 86400), devoir(2, "Devoir B", HEURE + 2 * 86400)]));
    let i = ouvrir(&b, Trousseau::absent(), e);
    let (d, p) = (Doigts(&i, e), i.pont());
    d.jusqu_a("Ouvrir : Lien 1");
    (0..14).for_each(|_| d.touche(Key::DownArrow));
    let avant = p.get_defile();
    assert_eq!(d.focus(), "Ouvrir : Lien 15");
    // l'enseignant ajoute deux activités au-dessus
    let neuf = |modules: Vec<i64>| {
        copie(&b, modules.into_iter().map(module).collect(), json!([]));
        i.recharger();
        stabiliser(e);
    };
    neuf([101, 102].into_iter().chain(1..=25).collect());
    assert_eq!(d.focus(), "Ouvrir : Lien 15");
    assert!(p.get_defile() < avant - 60.0, "la page a bougé : {avant} → {}", p.get_defile());
    // l'activité désignée est retirée : celle qui a pris sa place
    neuf((1..=25).filter(|n| *n != 15).collect());
    assert_eq!(d.focus(), "Ouvrir : Lien 16");
    // plus rien : le focus n'est pas perdu, Tab marche encore
    neuf(vec![]);
    d.touche(Key::Tab);
    assert_eq!(d.focus(), "Demander à Claude");
    assert!(d.voit("Aucune échéance : rien à rendre pour le moment"));
}

fn recherche(e: &SansEcran) {
    let (i, _banc) = installer("cours").unwrap();
    i.fenetre.show().unwrap();
    e.taille(768, 900);
    let (d, p) = (Doigts(&i, e), i.pont());
    p.set_a_rendre_ouvert(true);
    i.vivre("cours:12");
    assert!(p.get_nom_cours().starts_with("Math"), "pas avant le premier dessin");
    i.dessinee();
    d.attendre("le cours demandé", || p.get_nom_cours().starts_with("Programmation"));
    assert!(!p.get_a_rendre_ouvert());
    recevoir("echeance:4".into());
    d.attendre("l'échéance demandée", || p.get_a_rendre_ouvert());
    let visees = || p.get_echeances().iter().filter(|x| x.visee).map(|x| x.nom.to_string()).collect::<Vec<_>>();
    assert_eq!(visees(), ["Devoir maison n°1 : suites et séries"]);
    // rendue, tout en bas : elle est à l'écran
    assert!(d.a_le_bouton("Ouvrir dans Moodle : Devoir maison n°1 : suites et séries"));
    let g = regard::gestes(i.fenetre.window());
    let place = g.iter().find(|g| g.nom.ends_with("Devoir maison n°1 : suites et séries")).unwrap().place;
    assert!(place[1] > 60.0 && place[1] + place[3] < 900.0, "{place:?}");
    e.avancer(2600);
    assert!(visees().is_empty());
    i.montrer_element("activite:900");
    assert_eq!(visees(), ["Quiz d'entraînement sur les séries entières"]);
    i.montrer_element("echeance:900");
    d.dit("Cette échéance n'est plus dans la liste");
    i.montrer_element("cours:999");
    d.dit("Ce cours n'est plus dans ta liste");
    p.set_message("".into());
    for x in ["", "cours", "cours:", "note:1", "cours:1;rm -rf /"] {
        i.montrer_element(x);
    }
    assert!(!d.message().contains("rm -rf"));
    // page de connexion : rien ne bouge
    let (i, _banc) = installer("connexion").unwrap();
    i.pont().set_adresse("moodle.f".into());
    i.montrer_element("cours:12");
    assert_eq!((i.pont().get_adresse().as_str(), i.pont().get_message().as_str(), i.pont().get_connecte()), ("moodle.f", "", false));
}

fn planner(e: &SansEcran) {
    let b = Banc::nouveau();
    copie(&b, json!([]), json!([devoir(1, "Rapport <b>final</b>", HEURE + 86400), devoir(2, "Sans date", 0)]));
    let i = ouvrir(&b, Trousseau::absent(), e);
    let d = Doigts(&i, e);
    d.bouton("Ajouter à Planner : Rapport <b>final</b>");
    d.dit("« Rapport <b>final</b> » ajouté aux devoirs de SMOKY Planner");
    let lu = || serde_json::from_slice::<Value>(&fs::read(&b.lieux.planner).unwrap()).unwrap()["homework"].clone();
    assert_eq!((lu()[0]["title"].clone(), lu()[0]["course"].clone(), lu().as_array().unwrap().len()), (json!("Rapport <b>final</b>"), json!("Analyse"), 1));
    // déjà dedans : le bouton le dit et n'ajoute plus rien, au doigt comme au clavier
    d.bouton("Déjà dans Planner : Rapport <b>final</b>");
    assert_eq!(lu().as_array().unwrap().len(), 1);
    // Planner impossible à écrire : c'est dit
    fs::create_dir(b.lieux.planner.with_extension("json.tmp")).unwrap();
    d.jusqu_a("Ouvrir dans Moodle : Rapport");
    d.touche(Key::End);
    assert_eq!(d.focus(), "Ajouter à Planner : Sans date");
    d.touche(Key::Return);
    d.dit("SMOKY Planner indisponible : ");
}

fn hors_ligne(e: &SansEcran) {
    let b = Banc::nouveau();
    let base = "https://moodle.exemple.fr/pluginfile.php/1/mod_resource/content/1";
    copie(
        &b,
        json!([{"id": 1, "name": "Cours", "modname": "resource", "url": "https://moodle.exemple.fr/1", "contents": [
                fichier(&format!("{base}/a.pdf"), "a.pdf", 5000, 10), fichier(&format!("{base}/evil.pdf"), "../../evil\u{202e}.pdf", 5, 10)]},
            {"id": 2, "name": "Piège", "modname": "url", "url": "", "contents": [{"type": "url", "fileurl": "file:///etc/passwd", "filename": "x"}]}]),
        json!([]),
    );
    let xdg = b.outil("xdg-open", "");
    regler("SMOKY_XDG_OPEN", &xdg);
    // SAFETY : comme `regler`
    unsafe { std::env::remove_var("SMOKY_CAMPUS_NO_OPEN") };
    let i = ouvrir(&b, Trousseau::absent(), e);
    let d = Doigts(&i, e);
    assert!(d.voit("Hors ligne") && d.voit("mis à jour le 9 déc. à 10:10") && d.voit("Camille"));
    assert!(d.voit("evil") && !d.voit("\u{202e}") && d.voit("DM <i>1</i>\n15,50 / 20"), "textes de la Moodle, tels quels");
    d.bouton("Mettre à jour");
    d.dit("Hors ligne : reconnecte-toi pour mettre à jour");
    d.bouton("Télécharger tous les fichiers");
    d.dit("Hors ligne : reconnecte-toi pour télécharger ce cours");
    d.bouton("Télécharger : a.pdf");
    d.dit("Hors ligne : ce fichier n'a pas encore été téléchargé");
    d.bouton("Ouvrir : Piège");
    d.dit("Lien refusé : ce n'est pas une page web");
    assert!(b.appels("xdg-open").is_empty());
    // nom distant : jamais hors du dossier du cours
    for f in i.fichiers() {
        assert_eq!(f.dest.parent().unwrap(), b.lieux.fichiers.join("Analyse"), "{}", f.dest.display());
    }
    // déjà sur le PC : ouvert sans rien demander
    let la = i.fichiers()[0].dest.clone();
    fs::create_dir_all(la.parent().unwrap()).unwrap();
    fs::write(&la, "x".repeat(5000)).unwrap();
    i.peindre();
    assert!(d.voit("4,9 Ko · hors ligne ✓"));
    d.bouton("Ouvrir : a.pdf");
    d.attendre("xdg-open", || b.appels("xdg-open") == [format!("file://{}", la.display())]);
    regler("SMOKY_CAMPUS_NO_OPEN", "1");
    // l'enseignant remplace le fichier : l'ancien s'ouvre encore, le nouveau se demande
    i.places.enregistrer();
    drop(i);
    copie(&b, json!([{"id": 1, "name": "Cours", "modname": "resource", "url": "", "contents": [fichier(&format!("{base}/a.pdf"), "a.pdf", 6000, 99)]}]), json!([]));
    let i = ouvrir(&b, Trousseau::absent(), e);
    let d = Doigts(&i, e);
    assert!(d.voit("nouvelle version") && d.a_le_bouton("Ouvrir : a.pdf"));
    d.bouton("Télécharger la nouvelle version : a.pdf");
    d.dit("Hors ligne : reconnecte-toi pour mettre à jour ce fichier");
}

/// Le jeton n'est écrit nulle part ailleurs que dans le trousseau, et le mot de passe nulle part.
fn aucun_secret(b: &Banc) {
    for (p, contenu) in b.tout() {
        let t = String::from_utf8_lossy(&contenu).into_owned();
        assert!(p.ends_with("coffre") || !t.contains(JETON), "jeton dans {}", p.display());
        assert!(!t.contains("mot2passe-secret"), "mot de passe dans {}", p.display());
    }
}

fn connexion(e: &SansEcran, py: &mut Python) {
    let b = Banc::nouveau();
    regler("SMOKY_SECRET_TOOL", b.trousseau());
    let i = ouvrir(&b, Trousseau::nouveau(), e);
    let (d, p) = (Doigts(&i, e), i.pont());
    assert!(!p.get_connecte() && d.voit("Ton mot de passe n'est jamais enregistré"));

    d.jusqu_a("Adresse de la Moodle");
    d.ecrire(&py.url.clone());
    d.touche(Key::Tab); // quitter le champ vérifie l'adresse, une fois
    d.attendre_message("connexion par identifiant");
    d.touche(Key::Backtab);
    d.touche(Key::Tab);
    e.traiter();
    assert!(!i.occupe(), "même adresse : pas redemandée");
    d.ecrire("etudiant");
    d.jusqu_a("Mot de passe");
    d.ecrire("mot2passe-secret");
    assert!(!d.voit("mot2passe-secret"), "jamais dans ce que lit Claude");
    d.touche(Key::Return);
    assert_eq!((p.get_mot_de_passe().as_str(), p.get_occupe().as_str()), ("", "Connexion…"));
    d.attendre_calme();
    assert!(!p.get_connecte() && !d.message().is_empty());
    assert_eq!(b.coffre(), None);

    d.ecrire("secret");
    d.touche(Key::Return);
    d.attendre("connecté", || p.get_connecte());
    d.attendre_message("Cours à jour");
    assert_eq!(b.coffre().as_deref(), Some(JETON));
    aucun_secret(&b);
    assert!(d.voit("En ligne") && d.voit("Automatique L1") && d.voit("Allemand") && !d.voit("Se connecter"));
    let mode = |f: &str| fs::metadata(b.lieux.donnees.join(f)).unwrap().permissions().mode() & 0o777;
    assert_eq!([mode("cache.json"), mode("echeances.json")], [0o600; 2]);

    // la Moodle retire le jeton : la page reste, le trousseau est vidé
    py.poser(json!({"jeton": "un-autre"}));
    d.bouton("Mettre à jour");
    d.attendre("hors ligne", || !p.get_en_ligne());
    i.arreter();
    assert!(p.get_connecte() && b.coffre().is_none() && !d.message().contains(JETON), "{}", d.message());
    py.poser(json!({"jeton": JETON}));

    // déconnexion : la copie est effacée, les fichiers reçus restent
    let garde = b.lieux.fichiers.join("garde.pdf");
    fs::write(&garde, "x").unwrap();
    d.bouton("Se déconnecter");
    d.dit("Déconnecté. Les fichiers téléchargés restent dans Documents/SMOKY Campus.");
    i.arreter();
    assert!(!p.get_connecte() && garde.exists() && b.coffre().is_none());
    assert!(["cache.json", "cache.json.bak", "echeances.json", "echeances.json.bak"].iter().all(|f| !b.lieux.donnees.join(f).exists()));

    // déconnecté pendant une mise à jour : rien ne revient sur le disque
    fs::write(b.d.join("coffre"), JETON).unwrap();
    fs::write(b.lieux.donnees.join("cache.json"), json!({"site": py.url, "courses": [], "fetched": 0}).to_string()).unwrap();
    let i = ouvrir(&b, Trousseau::nouveau(), e);
    let d = Doigts(&i, e);
    py.poser(json!({"etat": {"attente": 0.2}}));
    i.mettre_a_jour();
    d.attendre("la mise à jour part", || i.pont().get_occupe().starts_with("Mise à jour"));
    i.se_deconnecter();
    d.attendre_calme();
    i.arreter();
    py.poser(json!({"etat": {}}));
    assert!(!i.pont().get_connecte() && !b.lieux.donnees.join("cache.json").exists() && !b.lieux.donnees.join("echeances.json").exists());
    aucun_secret(&b);

    // un programme du trousseau abîmé vaut un trousseau vide
    let casse = b.d.join("casse");
    fs::write(&casse, "pas un programme").unwrap();
    let vrai = std::env::var_os("SMOKY_SECRET_TOOL").unwrap();
    for droits in [0o644, 0o755] {
        fs::set_permissions(&casse, fs::Permissions::from_mode(droits)).unwrap();
        regler("SMOKY_SECRET_TOOL", &casse);
        let t = Trousseau::nouveau();
        assert!(t.lire(&py.url).is_none() && !t.ranger(&py.url, "jeton"), "{droits:o}");
        t.oublier(&py.url);
    }
    regler("SMOKY_SECRET_TOOL", vrai);

    // trousseau absent : connecté quand même, et on le dit
    let i = ouvrir(&b, Trousseau::absent(), e);
    let (d, p) = (Doigts(&i, e), i.pont());
    p.set_adresse(py.url.as_str().into());
    p.set_identifiant("etudiant".into());
    p.set_mot_de_passe("secret".into());
    d.bouton("Se connecter");
    d.attendre("connecté", || p.get_connecte());
    d.dit("Trousseau indisponible : il faudra te reconnecter au prochain démarrage");
    d.attendre_message("Cours à jour");
    aucun_secret(&b);
}

/// Connecté à la fausse Moodle, à jour
fn branche(e: &SansEcran, py: &Python) -> (Banc, Rc<Interface>) {
    let b = Banc::nouveau();
    regler("SMOKY_SECRET_TOOL", b.trousseau());
    fs::write(b.d.join("coffre"), JETON).unwrap();
    fs::write(b.lieux.donnees.join("cache.json"), json!({"site": py.url, "courses": [], "fetched": 0}).to_string()).unwrap();
    let i = ouvrir(&b, Trousseau::nouveau(), e);
    i.mettre_a_jour();
    let d = Doigts(&i, e);
    d.attendre_message("Cours à jour");
    d.attendre_calme();
    (b, i)
}

fn telechargements(e: &SansEcran, py: &mut Python) {
    // un fichier hébergé ailleurs : refusé, sans que le jeton y parte
    let (b, i) = branche(e, py);
    let annexe = i.fichiers().into_iter().find(|f| f.nom == "annexe.pdf").unwrap();
    let d = Doigts(&i, e);
    d.jusqu_a("Télécharger : chapitre1.pdf");
    d.touche(Key::End);
    assert_eq!(d.focus(), "Télécharger : annexe.pdf");
    d.touche(Key::Return);
    d.attendre_calme();
    assert!(!annexe.dest.exists() && !i.pont().get_message().is_empty() && !i.pont().get_message().contains(JETON), "{}", i.pont().get_message());
    drop((b, i));
    let f = |n: &str| fichier(&format!("{{base}}/webservice/pluginfile.php/14/mod_folder/content/0/{n}"), n, 5022, 1);
    let contenu = json!([{"id": 1, "name": "Semaine 1", "modules": [{"id": 14, "name": "TD", "modname": "folder", "contents": [f("chapitre1.pdf"), f("td1.pdf"), f("td2.pdf")]}]}]);
    py.poser(json!({"etat": {"core_course_get_contents:7": contenu}}));
    let (b, i) = branche(e, py);
    let (d, p) = (Doigts(&i, e), i.pont());
    let noms = || i.fichiers().iter().map(|f| f.dest.clone()).collect::<Vec<PathBuf>>();
    let n = noms().len();
    assert!(n > 1);

    // pas la place : rien ne part
    i.libre.set(|_| smoky_campus::interface::MARGE_DISQUE + 1);
    d.bouton("Télécharger tous les fichiers du cours");
    d.dit("Espace disque insuffisant : ");
    assert!(!i.occupe());
    i.libre.set(|_| 1 << 40);

    // une erreur n'arrête pas les autres, et ne montre pas le jeton
    let distant = |f: &smoky_campus::horsligne::Fichier| url::Url::parse(&f.url).unwrap().path().rsplit('/').next().unwrap().to_string();
    let premier = distant(&i.fichiers()[0]);
    py.poser(json!({"coupes": [premier]}));
    d.bouton("Télécharger tous les fichiers du cours");
    d.dit(&format!("Téléchargement de {n} fichiers pour le hors ligne…"));
    assert!(p.get_annulable());
    i.tout_telecharger();
    d.dit("Un téléchargement de cours est déjà en cours");
    d.attendre_calme();
    d.dit(&format!("{} / {n} fichiers téléchargés, 1 en erreur (", n - 1));
    assert!(!d.message().contains(JETON) && !d.message().contains("token="), "{}", d.message());
    assert_eq!(noms().iter().filter(|f| f.exists()).count(), n - 1);
    py.poser(json!({"coupes": []}));
    i.tout_telecharger();
    d.attendre_calme();
    d.dit("Cours disponible hors ligne : ");
    assert!(noms().iter().all(|f| f.exists()));
    assert!(p.get_tout() == "Hors ligne ✓" && !p.get_tout_actif());
    assert!(py.lire("max_en_cours").as_i64().unwrap() <= 2);
    i.tout_telecharger();
    d.dit("Tout ce cours est déjà disponible hors ligne");
    // aucun reste de téléchargement
    assert!(b.tout().iter().all(|(f, _)| !f.starts_with(&b.lieux.fichiers) || noms().contains(f)), "{:?}", b.tout().iter().map(|f| &f.0).collect::<Vec<_>>());
    aucun_secret(&b);

    // un seul fichier, qui manque
    let f = i.fichiers()[0].clone();
    fs::remove_file(&f.dest).unwrap();
    i.peindre();
    d.bouton(&format!("Télécharger : {}", f.nom));
    d.attendre_message(&format!("Téléchargé : {}", f.dest.file_name().unwrap().to_string_lossy()));
    assert!(f.dest.exists());

    // annulé : compté, et la suite reste possible
    noms().iter().for_each(|f| fs::remove_file(f).unwrap());
    i.peindre();
    py.poser(json!({"lenteur": i.fichiers().iter().map(|f| (distant(f), json!(3600))).collect::<serde_json::Map<_, _>>()}));
    i.tout_telecharger();
    d.bouton("Annuler le téléchargement du cours");
    d.attendre_calme();
    d.dit("Téléchargement annulé : ");
    assert!(p.get_tout() == "Tout télécharger" && p.get_tout_actif());
    py.poser(json!({"lenteur": {}}));
    i.tout_telecharger();
    d.attendre_calme();
    assert!(noms().iter().all(|f| f.exists()));

    // déconnexion : le téléchargement s'arrête, sans reste
    let l = i.fichiers();
    noms().iter().for_each(|f| fs::remove_file(f).unwrap());
    i.peindre();
    py.poser(json!({"lenteur": l.iter().map(|f| (distant(f), json!(3600))).collect::<serde_json::Map<_, _>>()}));
    i.tout_telecharger();
    d.bouton(&format!("Télécharger : {}", l[0].nom));
    d.dit("Ce fichier arrive avec le téléchargement du cours en cours");
    i.se_deconnecter();
    d.attendre_calme();
    i.arreter();
    py.poser(json!({"lenteur": {}}));
    assert!(noms().is_empty() && !l[2].dest.exists());
    assert!(!b.tout().iter().any(|(f, _)| f.file_name().unwrap().to_string_lossy().contains(".part")));
    aucun_secret(&b);

    // rangés là avant toute liste : le complet est gardé sans être redemandé, l'interrompu (taille fausse) est repris
    let (_b, i) = branche(e, py);
    i.libre.set(|_| 1 << 40);
    let l = i.fichiers();
    fs::create_dir_all(l[0].dest.parent().unwrap()).unwrap();
    fs::write(&l[0].dest, [b'x'; 5022]).unwrap();
    fs::write(&l[1].dest, "%PDF interrompu").unwrap();
    let avant = py.lire("telecharges").as_array().unwrap().len();
    i.tout_telecharger();
    Doigts(&i, e).attendre_calme();
    let mut demandes = py.lire("telecharges").as_array().unwrap()[avant..].iter().map(|x| x.as_str().unwrap().to_string()).collect::<Vec<_>>();
    demandes.sort();
    assert_eq!(demandes, [distant(&l[1]), distant(&l[2])]);
    assert!(l.iter().all(|f| fs::metadata(&f.dest).unwrap().len() == 5022));
}

/// Rien de ce que la personne a écrit n'est perdu.
fn pertes(e: &SansEcran, py: &mut Python) {
    let (b, i) = branche(e, py);
    let d = Doigts(&i, e);
    let f = i.fichiers()[0].clone();
    d.bouton(&format!("Télécharger : {}", f.nom));
    d.attendre_message("Téléchargé : ");
    // annoté : toujours là. Remplacé par l'enseignant : « nouvelle version », et la version annotée est gardée à côté
    let recu = fs::read_to_string(&f.dest).unwrap();
    fs::write(&f.dest, recu.clone() + "annotations").unwrap();
    i.peindre();
    assert!(d.a_le_bouton(&format!("Ouvrir : {}", f.nom)) && !d.voit("nouvelle version"));
    let neuf = "z".repeat(4000);
    let contenu = json!([{"id": 1, "name": "Semaine 1", "modules": [{"id": 14, "name": "TD", "modname": "folder", "contents": [
        fichier(&f.url, &f.nom, 4000, 4_000_000_000)]}]}]);
    let chemin = url::Url::parse(&f.url).unwrap().path().trim_start_matches("/webservice/pluginfile.php").to_string();
    py.poser(json!({"etat": {"core_course_get_contents:7": contenu}, "corps": {chemin: neuf}}));
    i.mettre_a_jour();
    d.attendre_calme();
    d.dit("Cours à jour");
    assert!(d.voit("nouvelle version"));
    d.jusqu_a("Ouvrir : ");
    d.touche(Key::RightArrow);
    assert_eq!(d.focus(), format!("Télécharger la nouvelle version : {}", f.nom));
    d.touche(Key::Return);
    d.attendre_calme();
    d.dit(&format!("Mis à jour : {} ; ta version modifiée est gardée à côté", f.nom));
    assert_eq!(d.focus(), format!("Ouvrir : {}", f.nom), "le bouton touché est parti : l'autre de la ligne");
    let dossier: Vec<String> = fs::read_dir(f.dest.parent().unwrap()).unwrap().map(|x| fs::read_to_string(x.unwrap().path()).unwrap()).collect();
    assert!(dossier.len() == 2 && dossier.contains(&neuf) && dossier.contains(&(recu + "annotations")));
    py.poser(json!({"etat": {}, "corps": {}}));

    // la copie hors ligne ne peut pas s'écrire : les cours sont montrés, et c'est dit
    let panne = b.lieux.donnees.join("cache.json.tmp");
    fs::create_dir(&panne).unwrap();
    d.bouton("Mettre à jour");
    d.attendre_calme();
    d.dit("Cours à jour, mais la copie hors ligne n'a pas pu être enregistrée : ");
    fs::remove_dir(&panne).unwrap();

    // devoirs en panne : la copie d'avant reste, et c'est dit
    let avant = i.pont().get_echeances().row_count();
    assert!(avant > 0);
    py.poser(json!({"pannes": ["mod_assign_get_submission_status"]}));
    d.bouton("Mettre à jour");
    d.attendre_message("certaines échéances n'ont pas pu être relues : copie précédente affichée");
    assert_eq!(i.pont().get_echeances().row_count(), avant);
    // la Moodle ne répond plus du tout : les cours restent
    py.poser(json!({"pannes": ["core_enrol_get_users_courses", "core_webservice_get_site_info"]}));
    d.bouton("Mettre à jour");
    d.attendre_message("Hors ligne : ");
    assert!(d.voit("Automatique L1") && i.en_ligne());
    py.poser(json!({"pannes": []}));
    // un cours retiré pendant qu'il est désigné au clavier : le cours ouvert prend sa place
    d.jusqu_a("Automatique L1");
    d.touche(Key::DownArrow);
    assert_eq!(d.focus(), "Allemand");
    py.poser(json!({"etat": {"core_enrol_get_users_courses": [{"id": 7, "fullname": "Automatique L1", "shortname": "AUTO"}, {"id": 8, "fullname": "Physique", "shortname": "P"}],
        "core_course_get_contents:8": [], "gradereport_user_get_grade_items:8": {"usergrades": []}}}));
    i.mettre_a_jour();
    d.attendre_calme();
    assert_eq!(i.pont().get_cours().iter().map(|c| c.nom.to_string()).collect::<Vec<_>>(), ["Automatique L1", "Physique"]);
    assert_eq!(d.focus(), "Automatique L1");
    py.poser(json!({"etat": {}}));
}

fn universite(e: &SansEcran, py: &mut Python) {
    let b = Banc::nouveau();
    regler("SMOKY_SECRET_TOOL", b.trousseau());
    regler("SMOKY_XDG_OPEN", b.outil("xdg-open", ""));
    // SAFETY : comme `regler`
    unsafe { std::env::remove_var("SMOKY_CAMPUS_NO_OPEN") };
    let i = ouvrir(&b, Trousseau::nouveau(), e);
    let (d, p) = (Doigts(&i, e), i.pont());
    py.poser(json!({"typeoflogin": 2}));
    p.set_adresse(py.url.as_str().into());
    i.verifier(&py.url);
    d.attendre_message("connexion par la page de l'université");
    assert!(p.get_par_universite() && !d.voit("Identifiant universitaire") && !d.a_le_bouton("Se connecter"));
    d.bouton("Se connecter avec la page de l'université");
    d.dit("Connecte-toi dans le navigateur : SMOKY Campus reprendra la main tout seul");
    d.attendre("le navigateur", || !b.appels("xdg-open").is_empty());
    let note = b.json("sso.json");
    let passeport = note["passport"].as_str().unwrap().to_string();
    assert_eq!((note["site"].as_str(), passeport.len()), (Some(py.url.as_str()), 16));
    assert_eq!(fs::metadata(b.lieux.donnees.join("sso.json")).unwrap().permissions().mode() & 0o777, 0o600);
    assert!(b.appels("xdg-open")[0].contains(&format!("passport={passeport}")));

    // un retour signé pour un autre passeport est refusé, et le passeport ne sert qu'une fois
    let retour = |passeport: &str| {
        use base64::Engine;
        use md5::Digest;
        let signe: String = md5::Md5::digest(format!("{}{passeport}", py.url)).iter().map(|o| format!("{o:02x}")).collect();
        format!("smokycampus://token={}", base64::engine::general_purpose::STANDARD.encode(format!("{signe}:::{JETON}:::prive")))
    };
    recevoir(retour("0123456789abcdef"));
    d.attendre("refus", || !b.lieux.donnees.join("sso.json").exists() && !i.occupe());
    assert!(!p.get_connecte() && b.coffre().is_none() && !d.message().contains(JETON));
    recevoir(retour(&passeport));
    d.attendre_message("Aucune connexion en attente");
    // trop tard
    let poser = |quand: f64| fs::write(b.lieux.donnees.join("sso.json"), json!({"site": py.url, "passport": passeport, "time": quand}).to_string()).unwrap();
    let maintenant = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64();
    poser(maintenant - 1000.0);
    i.retour(&retour(&passeport));
    d.dit("retour de connexion trop ancien, recommence");
    // le bon
    poser(maintenant);
    recevoir(retour(&passeport));
    d.attendre("connecté", || p.get_connecte());
    d.attendre_message("Cours à jour");
    assert_eq!(b.coffre().as_deref(), Some(JETON));
    aucun_secret(&b);
    py.poser(json!({"typeoflogin": 1}));
    regler("SMOKY_CAMPUS_NO_OPEN", "1");
}

/// KWallet attend son mot de passe : la fenêtre est là, « En ligne », et les gestes partent dès qu'il répond.
fn trousseau_lent(e: &SansEcran, py: &mut Python) {
    let b = Banc::nouveau();
    let porte = b.d.join("porte");
    regler("SMOKY_SECRET_TOOL", b.outil("secret-tool", &format!("while [ ! -e '{}' ]; do sleep 0.02; done; [ \"$1\" = lookup ] && printf {JETON}", porte.display())));
    fs::write(b.lieux.donnees.join("cache.json"), json!({"site": py.url, "courses": [{"id": 7, "fullname": "Automatique L1", "shortname": "AUTO"}], "fetched": 0}).to_string()).unwrap();
    let i = ouvrir(&b, Trousseau::nouveau(), e);
    let d = Doigts(&i, e);
    assert!(d.voit("En ligne") && d.voit("Automatique L1"));
    d.bouton("Mettre à jour");
    assert_eq!((i.pont().get_occupe().as_str(), d.message().as_str()), ("", ""));
    fs::write(&porte, "").unwrap();
    d.attendre_message("Cours à jour");
    assert!(i.en_ligne());
}
