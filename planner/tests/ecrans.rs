//! La vraie fenêtre, dessinée sans bureau : rien de coupé, gestes au doigt et au clavier. Un seul test : une plateforme par processus.

use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, Model};
use smoky_planner::demo::{ECRANS, HEURE, figer_l_heure, installer, stabiliser};
use smoky_planner::interface::{Interface, Theme, etiquette, montrer, relire_en_ligne, suivre};
use smoky_planner::modele::{MANUEL, Planner, Seance};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::io::{Read, Write};
use std::time::Duration;

struct Doigts<'a>(&'a Interface, &'a SansEcran);

impl Doigts<'_> {
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: k });
        self.1.avancer(20); // sans dessiner : des centaines d'appuis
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
    /// Tab jusqu'à l'élément nommé ainsi pour le lecteur d'écran
    fn jusqu_a(&self, nom: &str) {
        let mut vus = vec![];
        for _ in 0..60 {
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
        regard::texte(self.0.fenetre.window()).contains(t)
    }
    fn dit(&self, t: &str) {
        let m = self.0.pont().get_message();
        assert!(m.contains(t), "attendu « {t} », dit « {m} »");
    }
    fn fiche(&self) -> String {
        self.0.pont().get_fiche().into()
    }
    fn effacer(&self) {
        (0..60).for_each(|_| self.touche(Key::Backspace));
    }
    /// Les réponses des autres fils passent par la boucle de Slint, que ce test ne fait pas tourner : il les attend
    fn attendre(&self, quoi: &str, f: impl Fn() -> bool) {
        for _ in 0..300 {
            self.1.traiter();
            if f() {
                return;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        panic!("jamais arrivé : {quoi} ; message : {}", self.0.pont().get_message());
    }
}

const ICS: &str = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a1\r\nSUMMARY:CM Histoire\r\nLOCATION:Amphi Z\r\nDTSTART:20261210T140000\r\nDTEND:20261210T160000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";

/// Répond une fois par connexion : la suite des réponses, dans l'ordre
fn serveur(reponses: Vec<(u16, String)>) -> String {
    let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}/secret-abc.ics", l.local_addr().unwrap());
    std::thread::spawn(move || {
        for (code, corps) in reponses {
            let (mut c, _) = l.accept().unwrap();
            let _ = c.read(&mut [0; 4096]);
            let _ = write!(c, "HTTP/1.1 {code} X\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{corps}", corps.len());
        }
    });
    url
}

#[test]
fn ecrans() {
    figer_l_heure();
    assert_eq!(std::env::var("SMOKY_PLANNER_NOW").unwrap(), HEURE);
    // SAFETY : aucun autre fil
    unsafe {
        std::env::set_var("SMOKY_NOTIFY_ENCORE", "0");
        std::env::set_var("SMOKY_CAMPUS_DIR", "/nulle-part");
    }
    polices_du_depot();
    let e = sans_ecran(1.25);
    for nom in ECRANS.into_iter().filter(|_| std::env::var_os("SANS_COUPES").is_none()) {
        let (i, _banc) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            for (l, h) in [(1180, 820), (760, 420), (768, 900), (960, 1400), (1536, 900), (980, 700)].into_iter().take(if classique { 3 } else { 6 }) {
                e.taille(l, h);
                stabiliser(&e);
                let mut coupes = regard::coupes(i.fenetre.window());
                // intitulés, salles et noms venus de l'emploi du temps : ils finissent par « … », la fiche les montre en entier
                let libres = ["Introduction", "Simone-Veil", "LE GOFF", "Sport universitaire"];
                // un mot par ligne : plus large que son couloir, il finit par « … » (le mot, jamais la phrase)
                coupes.retain(|c| !libres.iter().any(|l| c.contains(l)) && !c.contains('\n'));
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
    }
    assert!(installer("inconnu").is_none());

    let (i, banc) = installer("semaine").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 820);
    stabiliser(&e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let d = Doigts(&i, &e);
    let relu = || banc.planner();
    let n = relu().seances.len();
    let p = i.pont();

    // ---- la grille : un seul arrêt de Tab, flèches, Entrée ouvre la fiche, Échap la referme et rend le focus
    d.jusqu_a("CM Microéconomie, lundi 08:00 – 10:00, Amphi A");
    d.touche(Key::DownArrow);
    assert!(d.focus().starts_with("TD Statistiques, lundi"), "{}", d.focus());
    d.touche(Key::RightArrow);
    assert!(d.focus().starts_with("TP Informatique, mardi"), "{}", d.focus());
    d.touche(Key::RightArrow);
    assert!(d.focus().starts_with("Anglais, mercredi"), "même heure : {}", d.focus());
    d.touche(Key::UpArrow);
    assert!(d.focus().starts_with("CM Sociologie, mercredi 10:00 – 12:00, Amphi C, en même temps qu'un autre cours"), "{}", d.focus());
    d.touche(Key::Return);
    stabiliser(&e);
    assert_eq!((d.fiche().as_str(), d.focus().as_str()), ("seance", "Fermer"));
    // Tab fait le tour de la fiche dans les deux sens, jamais la page derrière
    let mut vus = vec![];
    for _ in 0..20 {
        d.touche(Key::Tab);
        if d.focus() == "Fermer" {
            break;
        }
        vus.push(d.focus());
    }
    assert_eq!(vus, ["Voir CM Droit des affaires, 09:00 – 11:00", "Supprimer", "Modifier"]);
    d.touche(Key::Backtab);
    assert_eq!(d.focus(), "Modifier");
    // le cours en même temps s'ouvre à sa place
    d.jusqu_a("Voir CM Droit");
    d.touche(Key::Return);
    stabiliser(&e);
    assert!(d.voit("Salle : Amphi B") && d.voit("Enseignant : Mme Roux") && d.voit("CM · importé"));
    d.touche(Key::Escape);
    stabiliser(&e);
    assert_eq!(d.fiche(), "");
    assert!(d.focus().starts_with("CM Sociologie"), "focus rendu : {}", d.focus());
    d.touche(Key::Tab);
    assert!(!d.focus().starts_with("CM "), "une seule étape : {}", d.focus());

    // ---- nouveau cours au clavier ; refus dits, rien de perdu
    d.jusqu_a("Ajouter un cours");
    d.touche(Key::Return);
    stabiliser(&e);
    assert_eq!((d.fiche().as_str(), d.focus().as_str()), ("cours", "Nom du cours"));
    d.touche(Key::Return);
    d.dit("Donne un nom au cours.");
    d.ecrire("Partiel <b>Droit</b>");
    d.jusqu_a("Fin : moins");
    (0..9).for_each(|_| d.touche(Key::Return)); // 10 h → 7 h 45
    d.jusqu_a("Enregistrer");
    d.touche(Key::Return);
    d.dit("L'heure de fin doit être après l'heure de début.");
    assert_eq!((d.fiche().as_str(), relu().seances.len()), ("cours", n));
    d.jusqu_a("Fin : plus");
    (0..8).for_each(|_| d.touche(Key::Return)); // 9 h 45
    d.jusqu_a("Examen");
    d.touche(" ");
    d.jusqu_a("Salle");
    d.ecrire("  B1 ");
    d.jusqu_a("Répéter : plus");
    d.touche(Key::Return);
    d.touche(Key::Return);
    stabiliser(&e);
    assert!(d.voit("chaque semaine jusqu'au 23 déc. 2026"));
    d.jusqu_a("Enregistrer");
    d.touche(Key::Return);
    stabiliser(&e);
    d.dit("« Partiel <b>Droit</b> » ajouté · en même temps que « CM Droit des affaires » (mer. 9 déc.)");
    let pl = relu();
    let s = pl.seances.last().unwrap();
    assert_eq!((s.genre.as_str(), s.debut.as_str(), s.fin.as_str(), s.salle.as_str(), s.jusqu_a.as_str(), s.source.as_str()),
        ("Examen", "2026-12-09T08:00", "2026-12-09T09:45", "B1", "2026-12-23", MANUEL));
    let id = s.id.clone();
    drop(pl);

    // ---- modifier la série depuis une semaine plus tardive ne recale pas la première séance ; les jours sautés suivent
    let mut pl = relu();
    pl.seance_mut(&id).unwrap().sauf = vec!["2026-12-16".into()];
    pl.enregistrer().unwrap();
    i.relire();
    p.invoke_decaler(2);
    i.ouvrir_seance(&id, "2026-12-23");
    p.invoke_modifier();
    stabiliser(&e);
    assert!(d.voit("chaque semaine jusqu'au 23 déc. 2026"));
    d.jusqu_a("Jeu");
    d.touche(Key::Return);
    d.jusqu_a("Enregistrer");
    d.touche(Key::Return);
    let s = relu().seance(&id).unwrap().clone();
    assert_eq!((s.debut.as_str(), s.jusqu_a.as_str(), &s.sauf[..]), ("2026-12-10T08:00", "2026-12-24", &["2026-12-17".to_string()][..]));

    // ---- supprimer : un appui arme, Échap désarme sans fermer ; un jour, puis toute la série
    i.ouvrir_seance(&id, "2026-12-24");
    stabiliser(&e);
    d.jusqu_a("Supprimer ce jour");
    d.touche(Key::Return);
    assert!(d.voit("Toucher encore pour supprimer"));
    d.touche(Key::Escape);
    assert!(!d.voit("Toucher encore") && d.fiche() == "seance");
    d.jusqu_a("Supprimer ce jour");
    d.touche(" ");
    d.touche(" ");
    d.dit("supprimé pour ce jour");
    assert_eq!(relu().seance(&id).unwrap().sauf, ["2026-12-17", "2026-12-24"]);
    i.ouvrir_seance(&id, "2026-12-10");
    stabiliser(&e);
    d.jusqu_a("Supprimer toutes les semaines");
    d.touche(" ");
    d.touche(" ");
    assert!(relu().seance(&id).is_none());

    // ---- au doigt : case vide → nouveau cours à cette heure ; en-tête → vue Jour ; un cours → sa fiche
    p.invoke_revenir();
    p.invoke_voir(false);
    stabiliser(&e);
    d.toucher(16.0 + 56.0 + 1.5 * 151.0, 330.0);
    assert_eq!(d.fiche(), "cours");
    let ed = p.get_edition();
    assert_eq!((ed.jour, ed.debut % 15, ed.fin - ed.debut), (1, 0, 120));
    assert!((9 * 60..14 * 60).contains(&ed.debut), "{}", ed.debut);
    d.touche(Key::Escape);
    stabiliser(&e);
    d.toucher(16.0 + 56.0 + 0.5 * 151.0, 95.0);
    assert!(p.get_vue_jour() && p.get_jour() == 0);
    d.toucher(400.0, 260.0);
    assert_eq!(d.fiche(), "seance");
    assert!(d.voit("TD Statistiques"));
    assert_eq!(d.focus(), "", "au doigt : aucun anneau");
    d.touche(Key::Escape);
    // d'un jour à l'autre par-dessus le week-end
    p.invoke_decaler(-1);
    assert_eq!((p.get_semaine().as_str(), p.get_jour()), ("30 nov. – 6 déc. 2026", 6.min(p.get_jour())));
    p.invoke_voir(false);
    p.invoke_revenir();
    assert_eq!(p.get_semaine(), "7 – 13 déc. 2026");

    // ---- « en même temps » → vue Jour, tout côte à côte
    stabiliser(&e);
    assert_eq!((p.get_en_meme_temps().nombre, p.get_en_meme_temps().titres.as_str()), (1, "CM Droit des affaires · CM Sociologie"));
    d.jusqu_a("Voir les cours en même temps");
    d.touche(Key::Return);
    assert!(p.get_vue_jour() && p.get_jour() == 2);

    // ---- devoirs : ajouter avec un cours, tout au clavier
    d.jusqu_a("Nouveau devoir…");
    d.touche(Key::Return); // vide : rien
    let nd = relu().devoirs.len();
    d.ecrire("Lire <i>tout</i>");
    d.jusqu_a("Cours du devoir : aucun");
    d.touche(Key::Return);
    stabiliser(&e);
    assert!(p.get_choix_cours());
    d.jusqu_a("Anglais");
    d.touche(Key::Return);
    stabiliser(&e);
    assert!(!p.get_choix_cours() && p.get_cours_nouveau() == "Anglais");
    // pendant la saisie, la recherche n'ouvre rien d'autre
    i.montrer_element("seance:x");
    d.dit("Saisie en cours : rien d'autre n'a été ouvert");
    d.jusqu_a("Un jour plus tard");
    d.touche(Key::Return);
    assert!(d.voit("pour ven. 11 déc."));
    d.jusqu_a("Ajouter le devoir");
    d.touche(Key::Return);
    d.dit("Devoir ajouté · Anglais");
    let pl = relu();
    let v = pl.devoirs.last().unwrap().clone();
    assert_eq!((pl.devoirs.len(), v.titre.as_str(), v.cours.as_str(), &v.pour[..10]), (nd + 1, "Lire <i>tout</i>", "Anglais", "2026-12-11"));
    assert!(p.get_nouveau().is_empty() && p.get_cours_nouveau().is_empty());

    // la liste : un arrêt de Tab ; Espace coche, Entrée modifie, Suppr deux fois supprime, Échap désarme
    d.jusqu_a("Modifier le devoir : Fiche de lecture");
    d.touche(" ");
    let fiche = relu().devoirs.iter().find(|x| x.titre == "Fiche de lecture").unwrap().clone();
    assert!(fiche.fait);
    d.touche(Key::Home);
    d.touche(Key::DownArrow);
    assert_eq!(d.focus(), "Modifier le devoir : Lire <i>tout</i>");
    d.touche(Key::Return);
    stabiliser(&e);
    assert_eq!((d.fiche().as_str(), d.focus().as_str()), ("devoir", "Fermer"));
    d.jusqu_a("Devoir");
    d.effacer();
    d.touche(Key::Return);
    d.dit("Donne un nom au devoir.");
    d.ecrire("Relire");
    d.jusqu_a("Une semaine plus tôt");
    d.touche(Key::Return); // jamais avant aujourd'hui
    assert!(d.voit("pour aujourd'hui"));
    d.jusqu_a("Une semaine plus tard");
    d.touche(Key::Return);
    d.jusqu_a("Cours du devoir : Anglais");
    d.touche(Key::Return);
    stabiliser(&e);
    d.touche(Key::Escape); // ferme le choix, pas la fiche
    stabiliser(&e);
    assert_eq!((p.get_choix_cours(), d.fiche().as_str(), d.focus().as_str()), (false, "devoir", "Fermer"));
    d.jusqu_a("Enregistrer");
    d.touche(Key::Return);
    stabiliser(&e);
    let x = relu().devoir(&v.id).unwrap().clone();
    assert_eq!((x.titre.as_str(), x.cours.as_str(), x.pour.get(..10).unwrap()), ("Relire", "Anglais", "2026-12-16"));
    assert!(d.focus().starts_with("Modifier le devoir : "), "focus rendu : {}", d.focus());
    d.touche(Key::Home);
    let nom = d.focus();
    d.touche(Key::Delete);
    assert!(d.focus().starts_with("Suppr encore pour supprimer : "));
    i.montrer_element("cours");
    d.touche(Key::Escape);
    assert_eq!(d.focus(), nom);
    let nd = relu().devoirs.len();
    d.touche(Key::Delete);
    // une touche gardée enfoncée n'est pas un second appui
    i.fenetre.window().dispatch_event(WindowEvent::KeyPressRepeated { text: Key::Delete.into() });
    assert_eq!(relu().devoirs.len(), nd);
    d.touche(Key::Delete);
    assert_eq!(relu().devoirs.len(), nd - 1);

    // ---- rappel
    d.jusqu_a("Rappel avant un cours : 15 minutes");
    d.touche(Key::Return);
    stabiliser(&e);
    d.jusqu_a("30 min");
    d.touche(Key::Return);
    d.dit("Rappel 30 min avant chaque cours");
    assert_eq!((relu().rappel, d.fiche().as_str()), (30, ""));

    // ---- recherche du système : la fiche d'un cours, d'un devoir ; un identifiant inconnu le dit
    let anglais = relu().seances.iter().find(|s| s.titre == "Anglais").unwrap().id.clone();
    p.invoke_decaler(9);
    i.montrer_element(&format!("seance:{}", etiquette(&anglais)));
    stabiliser(&e);
    assert!(d.fiche() == "seance" && d.voit("Toutes les semaines") && p.get_semaine() == "7 – 13 déc. 2026");
    i.montrer_element(&format!("devoir:{}", etiquette(&v.id)));
    assert_eq!(d.fiche(), "devoir");
    i.montrer_element("seance:inconnu"); // un devoir en modification reste ouvert
    d.dit("Saisie en cours");
    p.invoke_fermer();
    i.montrer_element("seance:inconnu");
    d.dit("Ce cours n'existe plus");
    assert_eq!(etiquette("é/a b"), "=C3=A9=2Fa=20b");

    // ---- agendas en ligne : un cours écrit pendant le téléchargement reste, les autres sources aussi
    let avant = relu().seances.len();
    let url = serveur(vec![
        (200, ICS.into()),
        (200, "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n".into()),
        (503, "en panne".into()),
        (200, ICS.replace("Amphi Z", "Amphi Y")),
    ]);
    p.set_fiche("import".into());
    stabiliser(&e);
    d.jusqu_a("Adresse de l'emploi du temps");
    d.ecrire(&url);
    d.touche(Key::Tab);
    d.ecrire("Fac");
    d.jusqu_a("Importer le lien");
    d.touche(Key::Return);
    let mut ailleurs = relu();
    ailleurs.ajouter_seance(Seance { titre: "Ailleurs".into(), genre: "TD".into(), debut: "2026-12-08T08:00".into(), fin: "2026-12-08T09:00".into(), source: MANUEL.into(), ..Default::default() });
    ailleurs.enregistrer().unwrap();
    d.attendre("import", || p.get_message().contains("1 séance importée depuis « Fac »"));
    let pl = relu();
    assert_eq!(pl.seances.len(), avant + 2);
    assert!(pl.seances.iter().any(|s| s.titre == "Ailleurs") && pl.sources.iter().any(|s| s.url == url && !s.importe.is_empty()));
    let source = pl.sources.iter().find(|s| s.url == url).unwrap().id.clone();
    // seule cette adresse est relue : les autres, inventées, sont retirées
    let mut pl = relu();
    pl.sources.retain(|s| s.id == source);
    pl.enregistrer().unwrap();
    i.relire();
    i.tout_relire();
    d.attendre("vide en ligne", || p.get_message().contains("« Fac » est vide en ligne : les cours déjà là sont gardés."));
    i.tout_relire();
    d.attendre("panne", || p.get_message().contains("Téléchargement impossible : "));
    assert!(!p.get_message().contains("secret-abc"), "{}", p.get_message());
    assert!(relu().seances.iter().any(|s| s.salle == "Amphi Z"));
    i.tout_relire();
    d.attendre("salle changée", || relu().seances.iter().any(|s| s.salle == "Amphi Y"));
    let _ = relire_en_ligne; // demande le réseau de la machine : essayé dans l'image

    // ---- fichier .ics : la boîte de Plasma, remplacée ici
    let f = banc.0.join("Ma fac.ics");
    std::fs::write(&f, ICS).unwrap();
    let faux = banc.0.join("kdialog");
    std::fs::write(&faux, format!("#!/bin/sh\necho '{}'\n", f.display())).unwrap();
    std::process::Command::new("chmod").arg("+x").arg(&faux).status().unwrap();
    // SAFETY : aucun autre fil ne lit l'environnement
    unsafe { std::env::set_var("SMOKY_KDIALOG", &faux) };
    p.invoke_importer_fichier();
    d.attendre("fichier", || p.get_message().contains("1 séance importée depuis « Ma fac »"));
    std::fs::write(&f, "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:x\nDTSTART:pas une date\nEND:VEVENT\nEND:VCALENDAR").unwrap();
    let tout = relu().seances.len();
    i.importer_fichier(&f);
    assert!(p.get_message().contains("illisible") || p.get_message().contains("Aucun cours"), "{}", p.get_message());
    i.importer_fichier(&banc.0.join("absent.ics"));
    d.dit("Fichier illisible : il n'existe plus");
    assert_eq!(relu().seances.len(), tout);

    // ---- le widget écrit : la fenêtre suit toute seule, sans réveil entre-temps
    suivre(&banc.fichier());
    std::thread::sleep(Duration::from_millis(100));
    let mut pl = relu();
    pl.ajouter_devoir("Depuis le widget", "", "2026-12-10");
    pl.enregistrer().unwrap();
    d.attendre("relecture", || i.planner.borrow().devoirs.iter().any(|x| x.titre == "Depuis le widget"));
    // cachée : rien n'est relu ni dessiné avant son retour
    (0..3).for_each(|_| i.minute());
    assert!(i.cachee());
    let mut pl = relu();
    pl.ajouter_devoir("Pendant l'absence", "", "2026-12-10");
    pl.enregistrer().unwrap();
    std::thread::sleep(Duration::from_millis(200));
    e.traiter();
    let la = || i.planner.borrow().devoirs.iter().any(|x| x.titre == "Pendant l'absence");
    assert!(!la());
    i.dessinee();
    e.avancer(20);
    assert!(la() && !i.cachee());

    // ---- une seconde demande d'ouverture
    montrer(format!("seance:{}", etiquette(&anglais)));
    d.attendre("montrer", || d.fiche() == "seance");
    p.invoke_fermer();

    // ---- jamais de bouton sans nom, dans la page comme dans chaque fiche
    for f in ["", "import", "rappel"] {
        p.set_fiche(f.into());
        stabiliser(&e);
        for _ in 0..30 {
            d.touche(Key::Tab);
            assert!(!d.focus().trim().is_empty(), "« {f} » : élément sans nom");
        }
    }
    p.invoke_fermer();

    // ---- fenêtre étroite : « Devoirs » prend la place de la semaine
    e.taille(768, 900);
    stabiliser(&e);
    assert!(!d.voit("PROCHAIN COURS"));
    d.jusqu_a("Devoirs");
    d.touche(Key::Return);
    stabiliser(&e);
    assert!(d.voit("PROCHAIN COURS") && p.get_devoirs_montres());

    // ---- disque en panne : le devoir reste affiché et on le dit
    let panne = banc.0.join("planner.json.tmp");
    std::fs::create_dir(&panne).unwrap();
    d.jusqu_a("Nouveau devoir…");
    d.ecrire("Pas perdu");
    d.touche(Key::Return);
    d.dit("Enregistrement impossible : ");
    assert!(p.get_devoirs().iter().any(|x| x.titre == "Pas perdu"));
    std::fs::remove_dir(&panne).unwrap();

    // ---- fichier abîmé : gardé à côté, et dit
    std::fs::write(banc.fichier(), "{abîmé").unwrap();
    std::fs::remove_file(banc.0.join("planner.json.bak")).ok();
    let i2 = Interface::nouvelle(Planner::ouvrir(banc.fichier())).unwrap();
    assert!(i2.pont().get_message().contains("Emploi du temps illisible"));
}
