//! Gestes et opérations en fond, sans fenêtre. Un compte provisoire : HOME est celui de l'essai, jamais le vrai.

use super::*;
use crate::essais::{Bac, arbre};
use std::sync::{MutexGuard, OnceLock};

/// Les variables du compte sont communes au processus : un essai à la fois.
pub struct Compte {
    pub b: Bac,
    _seul: MutexGuard<'static, ()>,
}

pub fn compte() -> Compte {
    static SEUL: OnceLock<Mutex<()>> = OnceLock::new();
    let seul = SEUL.get_or_init(Mutex::default).lock().unwrap_or_else(|e| e.into_inner());
    let b = Bac::nouveau();
    std::fs::create_dir(b.chemin("maison")).unwrap();
    std::fs::create_dir(b.chemin("bin")).unwrap();
    for (n, d) in [("HOME", "maison"), ("XDG_DATA_HOME", "maison/.local/share"), ("XDG_CONFIG_HOME", "maison/.config"), ("XDG_DATA_DIRS", "partage")] {
        // SAFETY : sous le verrou ; les autres essais ne lisent pas l'environnement d'un compte
        unsafe { std::env::set_var(n, b.chemin(d)) };
    }
    unsafe { std::env::set_var("PATH", format!("{}:/usr/bin:/bin", b.chemin("bin").display())) };
    for n in ["Cours/TD 1.pdf", "Cours/TD 2.pdf", "Cours/Été.txt", "a.txt", "b.txt", "aa.txt", "Zoo/x"] {
        b.ecrire(&format!("maison/{n}"), n);
    }
    Compte { b, _seul: seul }
}

impl Compte {
    fn ouvrir(&self) -> Fichiers {
        Fichiers::nouveau(None, || {})
    }
    pub fn m(&self, n: &str) -> PathBuf {
        self.b.chemin("maison").join(n)
    }
    fn commande(&self, nom: &str, texte: &str) {
        use std::os::unix::fs::PermissionsExt;
        let p = self.b.ecrire(&format!("bin/{nom}"), &format!("#!/bin/sh\n{texte}\n"));
        std::fs::set_permissions(p, PermissionsExt::from_mode(0o755)).unwrap();
    }
}

fn noms(f: &Fichiers) -> Vec<String> {
    f.entrees.iter().map(|e| e.nom().to_string_lossy().into()).collect()
}

fn attendre(f: &mut Fichiers, mut fini: impl FnMut(&Fichiers) -> bool) {
    let t = Instant::now();
    while !fini(f) {
        assert!(t.elapsed() < Duration::from_secs(20), "jamais fini : {} / {}", f.message, f.occupe);
        std::thread::sleep(Duration::from_millis(5));
        f.relever();
    }
}

#[test]
fn navigation() {
    let c = compte();
    let mut f = c.ouvrir();
    assert_eq!((f.titre().as_str(), noms(&f)), ("Accueil", ["Cours", "Zoo", "a.txt", "aa.txt", "b.txt"].map(String::from).to_vec()));
    f.aller(&c.m("Zoo"));
    assert_eq!(f.fil().iter().map(|x| x.0.as_str()).collect::<Vec<_>>(), ["Accueil", "Zoo"]);
    f.monter();
    assert_eq!(f.designe(), Some(c.m("Zoo")), "en remontant, on désigne d'où l'on vient");
    f.historique(false);
    f.historique(false);
    assert_eq!((f.titre().as_str(), f.peut_reculer(), f.peut_avancer()), ("Accueil", false, true));
    f.historique(true);
    assert_eq!(f.titre(), "Zoo");
    f.aller(Path::new("/"));
    assert_eq!((f.titre().as_str(), f.fil()[0].0.as_str(), f.fil().len()), ("/", "Système", 1));
    f.aller(&c.m("rien"));
    assert_eq!((f.message.as_str(), f.titre().as_str()), ("Ce dossier n'existe pas", "/"));
    // dossier disparu dans l'historique : sauté
    std::fs::remove_dir_all(c.m("Zoo")).unwrap();
    f.historique(false);
    assert_eq!(f.titre(), "Accueil");
}

#[test]
fn reglages_partages_avec_l_ancienne_appli() {
    let c = compte();
    c.b.ecrire("maison/.config/smoky-fichiers.json", &format!(r#"{{"hidden": true, "view": "liste", "sort": "taille", "pins": ["{}", "/run/media/x/CLÉ"], "futur": 3}}"#, c.m("Zoo").display()));
    c.b.ecrire("maison/.config/user-dirs.dirs", "# x\nXDG_DOWNLOAD_DIR=\"$HOME/Zoo\"\nXDG_MUSIC_DIR=\"$HOME/\"\n");
    let mut f = c.ouvrir();
    assert!(f.caches && f.liste && f.tri == Tri::Taille);
    let noms: Vec<String> = f.lieux().iter().map(|l| l.nom.clone()).collect();
    assert_eq!(noms, ["Accueil", "Téléchargements", "Corbeille"], "un favori déjà dans la liste, ou absent, n'est pas montré");
    f.epingler(&c.m("Cours"));
    assert_eq!(f.message, "« Cours » ajouté aux favoris");
    f.changer_vue();
    let v: Value = serde_json::from_slice(&std::fs::read(reglages()).unwrap()).unwrap();
    assert_eq!((&v["futur"], &v["view"], v["pins"].as_array().unwrap().len()), (&3.into(), &"grille".into(), 3));
    let mut f = c.ouvrir();
    assert!(f.lieux().iter().any(|l| l.nom == "Cours" && l.favori));
    f.retirer_favori(&c.m("Cours"));
    assert!(!f.lieux().iter().any(|l| l.favori));
    // réglages abîmés : l'appli s'ouvre
    c.b.ecrire("maison/.config/smoky-fichiers.json", "{");
    assert!(!c.ouvrir().liste);
}

#[test]
fn clavier_et_selection() {
    let c = compte();
    let mut f = c.ouvrir(); // Cours Zoo a aa b
    use Deplacement::*;
    let pas = |f: &mut Fichiers, d, maj| {
        f.deplacer(d, 3, 2, maj);
        f.courant
    };
    assert_eq!([Droite, Bas, Bas, Haut, Gauche, Fin, Debut, PageBas, PageHaut].map(|d| pas(&mut f, d, false)), [1, 4, 4, 1, 0, 4, 0, 4, 1]);
    // Maj étend, revenir retire ce que Maj a ajouté
    f.maintenir(4);
    f.courant = 0;
    pas(&mut f, Droite, true);
    pas(&mut f, Droite, true);
    assert_eq!(f.selectionnes().len(), 4);
    pas(&mut f, Gauche, true);
    assert_eq!(f.selectionnes(), [c.m("Cours"), c.m("Zoo"), c.m("b.txt")]);
    f.deselectionner();
    // lettres : aa existe, a répété passe au suivant
    f.courant = 0;
    f.taper("a");
    assert_eq!(f.courant, 2);
    f.taper("A");
    assert_eq!(f.courant, 3);
    f.oublier_frappe();
    f.taper("z");
    assert_eq!(f.courant, 1);
    // souris : clic pendant une sélection = bascule ; droit = sélectionne ; Maj+clic = plage
    f.cliquer(2, false, false, true);
    f.cliquer(2, false, false, true);
    f.cliquer(3, false, false, false);
    assert_eq!(f.selection.len(), 2);
    f.cliquer(3, false, true, false);
    f.cliquer(4, true, false, false);
    assert_eq!(f.selectionnes(), [c.m("a.txt"), c.m("aa.txt"), c.m("b.txt")]);
    // un fichier disparu n'est plus sélectionné, le courant passe au voisin
    std::fs::remove_file(c.m("b.txt")).unwrap();
    f.actualiser();
    assert_eq!((f.selection.len(), f.courant), (2, 3));
    f.aller(&c.m("Cours"));
    assert!(f.selection.is_empty());
    f.oublier_frappe();
    f.taper("e");
    assert_eq!(noms(&f)[f.courant], "Été.txt");
    // dossier vide : rien ne plante
    std::fs::create_dir(c.m("vide")).unwrap();
    f.aller(&c.m("vide"));
    f.agir(true);
    f.agir(false);
    f.maintenir(0);
    f.taper("a");
    f.supprimer(true);
    pas(&mut f, Fin, true);
    assert!(f.selection.is_empty());
}

#[test]
fn copier_couper_coller() {
    let c = compte();
    let mut f = c.ouvrir();
    f.maintenir(2);
    f.maintenir(3);
    f.prendre(false);
    assert_eq!((f.message.as_str(), f.presse(), f.selection.len()), ("2 éléments copiés", (2, false), 0));
    f.aller(&c.m("Zoo"));
    f.coller();
    assert_eq!(f.occupe, "Copie en cours…");
    attendre(&mut f, |f| f.occupe.is_empty());
    assert_eq!((f.message.as_str(), noms(&f)), ("2 éléments collés", ["a.txt", "aa.txt", "x"].map(String::from).to_vec()));
    // déplacer : un disparu arrête, le reste attend dans le presse-papiers
    f.tout_selectionner();
    f.prendre(true);
    std::fs::remove_file(c.m("Zoo/aa.txt")).unwrap();
    f.aller(&c.m("Cours"));
    f.coller();
    attendre(&mut f, |f| f.occupe.is_empty());
    assert_eq!((f.message.as_str(), f.presse()), ("« aa.txt » n'existe plus (1 sur 3 déplacés avant)", (1, true)));
    f.coller();
    attendre(&mut f, |f| f.occupe.is_empty());
    assert_eq!((f.message.as_str(), f.presse().0), ("1 élément déplacé", 0));
    // fermer pendant une copie : elle finit, et le dit
    f.tout_selectionner();
    f.prendre(false);
    f.aller(&c.m("Zoo"));
    f.coller();
    if let Some(t) = f.finir() {
        assert_eq!(t, "5 éléments collés");
    }
    assert_eq!(arbre(&c.m("Zoo")).len(), 5);
    assert!(f.finir().is_none());
}

#[test]
fn corbeille_et_annuler() {
    let c = compte();
    let mut f = c.ouvrir();
    let arbre_utile = |p: &Path| arbre(p).into_iter().filter(|(_, t)| t != "/").collect::<Vec<_>>();
    let avant = arbre_utile(&f.chemin);
    f.maintenir(0);
    f.maintenir(2);
    f.supprimer(false);
    assert_eq!((f.annulable.as_str(), f.entrees.len(), f.message.as_str()), ("2 éléments mis à la corbeille", 3, ""));
    f.annuler();
    assert_eq!((f.message.as_str(), f.annulable.as_str()), ("2 éléments remis en place", ""));
    assert_eq!(arbre_utile(&f.chemin), avant);
    f.supprimer(false);
    assert_eq!(f.entrees.len(), 5, "rien de sélectionné ni désigné");
    f.courant = 0;
    f.supprimer(true);
    let t = f.lieux().into_iter().find(|l| l.nom == "Corbeille").unwrap();
    f.aller_au_lieu(&t);
    assert_eq!((f.titre().as_str(), f.a_la_corbeille(), noms(&f)), ("Corbeille", true, vec!["Cours".to_string()]));
    f.supprimer(true);
    assert_eq!(f.entrees.len(), 1, "Suppr ne fait rien dans la corbeille");
    // la place d'origine a été reprise : jamais d'écrasement
    std::fs::create_dir(c.m("Cours")).unwrap();
    f.maintenir(0);
    f.restaurer();
    assert_eq!(f.message, "1 élément restauré");
    assert!(c.m("Cours (2)/TD 1.pdf").exists());
    corbeille::jeter(&c.m("a.txt")).unwrap();
    f.actualiser();
    f.vider();
    attendre(&mut f, |f| f.occupe.is_empty());
    assert_eq!((f.message.as_str(), f.entrees.len()), ("Corbeille vidée (1 élément)", 0));
    assert!(arbre(&c.m(".local/share/Trash")).values().all(|t| t == "/"));
}

#[test]
fn creer_et_renommer() {
    let c = compte();
    let mut f = c.ouvrir();
    assert!(f.nouveau_dossier(" TP "));
    assert_eq!((f.message.as_str(), f.designe()), ("Dossier « TP » créé", Some(c.m("TP"))));
    assert!(!f.nouveau_dossier("a.txt") && f.message.contains("existe déjà"));
    f.selection = HashSet::from([c.m("a.txt")]);
    assert_eq!(f.nom_a_changer().unwrap(), "a.txt");
    assert!(!f.renommer("b.txt") && !f.renommer("x/y") && f.renommer("nouveau.txt"));
    assert_eq!((f.designe(), f.selection.len()), (Some(c.m("nouveau.txt")), 0));
    // un nom illisible, non modifié, reste tel quel
    let brut = c.m("Zoo").join(OsStr::from_bytes(b"r\xe9.txt"));
    std::fs::write(&brut, "x").unwrap();
    f.aller(&c.m("Zoo"));
    f.selection = HashSet::from([brut.clone()]);
    let nom = f.nom_a_changer().unwrap();
    assert!(f.renommer(&nom) && brut.exists());
}

#[test]
fn recherche_en_fond() {
    let c = compte();
    let mut f = c.ouvrir();
    f.chercher("td");
    assert!(f.cherche && f.titre() == "Recherche « td »");
    attendre(&mut f, |f| !f.cherche);
    assert_eq!((f.message.as_str(), f.entrees.len()), ("2 résultats", 2));
    // une clé branchée, un fichier ajouté : relancée sans rien dire, la sélection reste
    f.message.clear();
    f.maintenir(1);
    f.actualiser();
    attendre(&mut f, |f| !f.cherche);
    assert_eq!((f.message.as_str(), f.selection.len()), ("", 1));
    f.chercher("introuvable");
    f.chercher("été");
    attendre(&mut f, |f| !f.cherche);
    assert_eq!((f.message.as_str(), noms(&f)), ("1 résultat", vec!["Été.txt".to_string()]), "l'ancienne recherche est ignorée");
    f.chercher("");
    assert_eq!(f.titre(), "Accueil");
    f.chercher("rien du tout");
    attendre(&mut f, |f| !f.cherche);
    assert_eq!(f.message, "Aucun résultat");
}

#[test]
fn dossier_surveille() {
    let c = compte();
    let mut f = c.ouvrir();
    std::thread::sleep(Duration::from_millis(50));
    c.b.ecrire("maison/neuf.txt", "x");
    attendre(&mut f, |f| f.entrees.len() == 6);
    // cachée : plus rien
    f.dormir();
    c.b.ecrire("maison/neuf2.txt", "x");
    std::thread::sleep(Duration::from_millis(500));
    f.relever();
    assert_eq!(f.entrees.len(), 6);
    f.actualiser();
    c.b.ecrire("maison/neuf3.txt", "x");
    attendre(&mut f, |f| f.entrees.len() == 8);
    // l'ancien dossier ne compte plus
    f.aller(&c.m("Zoo"));
    c.b.ecrire("maison/neuf4.txt", "x");
    std::thread::sleep(Duration::from_millis(400));
    f.relever();
    assert_eq!(f.titre(), "Zoo");
}

fn appli(c: &Compte, id: &str, suite: &str) {
    c.b.ecrire(&format!("partage/applications/{id}.desktop"), &format!("[Desktop Entry]\nType=Application\nName={id}\n{suite}\n"));
}

/// Ce que l'appli a reçu, un argument par ligne
fn recu(c: &Compte) -> String {
    let p = c.b.chemin("recu");
    for _ in 0..500 {
        if let Ok(t) = std::fs::read_to_string(&p)
            && t.ends_with("FIN\n")
        {
            std::fs::remove_file(&p).unwrap();
            return t.trim_end_matches("FIN\n").into();
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    panic!("rien reçu")
}

#[test]
fn ouvrir_avec_sans_shell() {
    let c = compte();
    let sortie = c.b.chemin("recu").display().to_string();
    c.commande("editeur", &format!("{{ for a in \"$@\"; do printf '%s\\n' \"$a\"; done; echo FIN; }} > '{sortie}.t'; mv '{sortie}.t' '{sortie}'"));
    appli(&c, "Éditeur", "Exec=editeur --titre \"%c et \\\\$HOME\" %f\nMimeType=text/plain;");
    appli(&c, "Liens", "Exec=editeur %U");
    appli(&c, "Piège", "Exec=sh -c \"editeur %f\"");
    appli(&c, "Cachée", "Exec=editeur\nNoDisplay=true\nMimeType=text/plain;");
    let nom = "-x $(touch pirate) ; 'q' \"r\"\n%f.txt";
    let p = c.b.ecrire(&format!("maison/{nom}"), "x");
    let mut f = c.ouvrir();
    f.ouvrir_avec(&p, "Éditeur.desktop");
    assert_eq!(f.message, "Ouverture de Éditeur…");
    assert_eq!(recu(&c), format!("--titre\nÉditeur et $HOME\n{}\n", p.display()));
    f.ouvrir_avec(&p, "Liens.desktop");
    let r = recu(&c);
    assert!(r.starts_with("file:///") && r.contains("/maison/-x%20%24%28touch%20pirate%29%20%3B%20%27q%27%20%22r%22%0A%25f.txt"), "{r}");
    f.ouvrir_avec(&p, "Piège.desktop");
    assert!(f.message.contains("refusé par sécurité"));
    f.ouvrir_avec(&p, "Absente.desktop");
    assert_eq!(f.message, "Cette appli n'est plus installée");
    let noms = |t| applis::pour(&c.m("a.txt"), t).iter().map(|(a, _)| a.nom.clone()).collect::<Vec<_>>();
    assert_eq!(noms(true), if noms(false).is_empty() { vec!["Éditeur", "Liens", "Piège"] } else { vec!["Éditeur", "Liens", "Piège"] });
    assert!(!c.m("pirate").exists() && !c.b.chemin("pirate").exists());
}

#[test]
fn programme_jamais_sans_confirmation() {
    use std::os::unix::fs::PermissionsExt;
    let c = compte();
    let temoin = c.b.chemin("lance");
    let p = c.b.ecrire("maison/jeu", &format!("#!/bin/sh\ntouch '{}'\n", temoin.display()));
    let mut f = c.ouvrir();
    assert_eq!(applis::nature(&p), Nature::Document, "pas exécutable");
    std::fs::set_permissions(&p, PermissionsExt::from_mode(0o755)).unwrap();
    f.ouvrir(&p);
    let q = f.confirmation.clone().unwrap();
    assert!(q.texte.contains("est un programme") && q.autre_appli && q.detail.is_empty() && q.bouton == "Lancer");
    f.confirmer(false);
    f.confirmer(true);
    std::thread::sleep(Duration::from_millis(100));
    assert!(!temoin.exists());
    f.ouvrir(&p);
    f.confirmer(true);
    attendre(&mut f, |_| temoin.exists());
    // raccourci : la commande entière est montrée ; changé entre-temps, rien n'est lancé
    let r = c.b.ecrire("maison/photo.desktop", "[Desktop Entry]\nType=Application\nName=Photo\nExec=rm -rf \"/tmp/x y\"\n");
    f.ouvrir(&r);
    assert_eq!(f.confirmation.as_ref().unwrap().detail, "rm -rf '/tmp/x y'");
    std::fs::write(&r, "[Desktop Entry]\nType=Application\nName=Photo\nExec=touch autre\n").unwrap();
    f.confirmer(true);
    assert_eq!(f.message, "Ce raccourci vient de changer : rien n'a été lancé");
    // un lien « .jpg » vers un programme en reste un ; .exe et .jar demandent toujours
    std::os::unix::fs::symlink("jeu", c.m("photo.jpg")).unwrap();
    assert_eq!(applis::nature(&c.m("photo.jpg")), Nature::Programme);
    assert_eq!(applis::nature(&c.b.ecrire("maison/A.EXE", "MZ")), Nature::Windows);
    assert_eq!(applis::nature(&c.b.ecrire("maison/a.jar", "PK")), Nature::Java);
    // un programme donné à une appli qui ne le déclare pas
    appli(&c, "Terminal", "Exec=true %f");
    f.ouvrir_avec(&p, "Terminal.desktop");
    assert_eq!(f.confirmation.as_ref().unwrap().bouton, "Ouvrir avec Terminal");
}

#[test]
fn ejection_pendant_une_copie_ou_dans_le_disque() {
    let c = compte();
    let mut f = c.ouvrir();
    let d = Disque { dev: "/dev/zz9".into(), nom: "CLÉ".into(), montage: c.m("Zoo").to_str().unwrap().into(), entier: "/dev/zz".into(), amovible: true, ..Default::default() };
    c.commande("udisksctl", "exit 0");
    c.commande("lsblk", "echo '{\"blockdevices\": []}'");
    f.poser_disques(Some(vec![d.clone()]));
    f.occupe = "Copie en cours…".into();
    f.ejecter(&d);
    assert!(f.message.contains("Attends la fin") && f.ejection.is_empty());
    f.occupe.clear();
    f.ouvrir_disque(&d);
    assert_eq!(f.titre(), "Zoo");
    f.ejecter(&d);
    assert_eq!((f.titre().as_str(), f.ejection.as_str(), f.occupe.as_str()), ("Accueil", "/dev/zz9", "Éjection de « CLÉ »…"));
    attendre(&mut f, |f| f.occupe.is_empty());
    assert_eq!((f.message.as_str(), f.disques.len()), ("« CLÉ » est démonté : tu peux le retirer", 0));
}

#[test]
fn dossier_demande_au_lancement() {
    let c = compte();
    let d = |a: &str| depart(OsStr::new(a));
    let zoo = c.m("Zoo");
    assert_eq!(d(&format!("file://{}", c.m("Zoo/x").display())), Some(zoo.clone()));
    assert_eq!(d(&format!("file://{}", c.m("%5Aoo").display())), Some(zoo.clone()));
    assert_eq!(d("~/Zoo"), Some(zoo));
    assert_eq!((d("/rien/du/tout"), d("file:"), d("file://")), (None, None, None));
}

/// Sur SMOKY, /home est un lien vers /var/home : « Accueil », pas « Système / var / home ».
#[test]
fn accueil_derriere_un_lien() {
    let c = compte();
    std::os::unix::fs::symlink("maison", c.b.chemin("lien")).unwrap();
    // SAFETY : sous le verrou de `compte`
    unsafe { std::env::set_var("HOME", c.b.chemin("lien")) };
    let mut f = c.ouvrir();
    assert_eq!((f.titre().as_str(), f.fil().len()), ("Accueil", 1));
    f.aller(&c.b.chemin("lien/Cours"));
    assert_eq!(f.fil().iter().map(|x| x.0.as_str()).collect::<Vec<_>>(), ["Accueil", "Cours"]);
}

/// Supprimé sur une clé, un fichier reste sur la clé : sa corbeille se montre, se restaure et se vide.
#[test]
fn corbeille_d_une_cle() {
    let c = compte();
    let base = c.m("Zoo").join(corbeille::nom_de_disque());
    c.b.ecrire("maison/Zoo/TP/tp0.pdf", "");
    std::fs::create_dir_all(base.join("info")).unwrap();
    std::fs::create_dir_all(base.join("files")).unwrap();
    let mut f = c.ouvrir();
    let d = Disque { dev: "/dev/zz9".into(), nom: "CLÉ".into(), montage: c.m("Zoo").to_str().unwrap().into(), entier: "/dev/zz".into(), amovible: true, ..Default::default() };
    let corbeilles = |f: &Fichiers| f.lieux().into_iter().filter(|l| l.nom == "Corbeille de CLÉ").collect::<Vec<_>>();
    f.poser_disques(Some(vec![d.clone()]));
    assert!(corbeilles(&f).is_empty(), "vide : pas de ligne");
    std::fs::write(base.join("files/tp1.pdf"), "tp").unwrap();
    std::fs::write(base.join("info/tp1.pdf.trashinfo"), "[Trash Info]\nPath=TP/tp1.pdf\nDeletionDate=2026-12-24T10:00:00\n").unwrap();
    f.poser_disques(Some(vec![d]));
    let l = corbeilles(&f);
    f.aller_au_lieu(&l[0]);
    assert!(f.a_la_corbeille());
    assert_eq!((f.titre(), noms(&f)), ("Corbeille".into(), vec!["tp1.pdf".into()]));
}

/// « Annoter » : le vrai .desktop de Notes reçoit le PDF, en un seul argument.
#[test]
fn annoter_donne_le_pdf_a_notes() {
    let c = compte();
    let vrai = Path::new(env!("CARGO_MANIFEST_DIR")).join("../system/usr/share/applications/smoky-notes.desktop");
    let Ok(texte) = std::fs::read_to_string(vrai) else { return };
    let sortie = c.b.chemin("recu").display().to_string();
    c.commande("smoky-notes", &format!("{{ for a in \"$@\"; do printf '%s\\n' \"$a\"; done; echo FIN; }} > '{sortie}.t'; mv '{sortie}.t' '{sortie}'"));
    let p = c.b.ecrire("maison/L'été \"cité\" $(x) 100%.pdf", "%PDF");
    assert!(!applis::annotable(&p), "Notes absent");
    c.b.ecrire("partage/applications/smoky-notes.desktop", &texte);
    assert!(!applis::annotable(&c.m("a.txt")));
    // les types du système sont lus une fois par processus : absents si un essai sans eux est passé avant
    assert!(applis::annotable(&p) || crate::types::base().commentaire(crate::types::base().du_nom(b"a.pdf")).is_empty());
    let mut f = c.ouvrir();
    f.ouvrir_avec(&p, "smoky-notes.desktop");
    let r = recu(&c);
    assert!(r == format!("{}\n", p.display()) || r.starts_with("file:///") && r.contains("%24%28x%29%20100%25.pdf") && r.lines().count() == 1, "{r}");
}
