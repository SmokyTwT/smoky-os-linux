//! La vraie fenêtre, dessinée sans bureau : rien de coupé, puis tout le parcours au clavier avec de faux rclone, trousseau et kdialog.
//! Un seul test : une plateforme Slint par processus.

use slint::ComponentHandle;
use slint::platform::{Key, WindowEvent};
use smoky_nas::coeur::{Etat, Reglages};
use smoky_nas::demo::{ECRANS, installer, stabiliser};
use smoky_nas::interface::{Interface, Theme};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::time::{Duration, Instant};

struct Doigts<'a>(&'a Interface, &'a SansEcran);

impl Doigts<'_> {
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: k });
        self.1.avancer(10);
    }
    fn ecrire(&self, t: &str) {
        t.chars().for_each(|c| self.touche(c.to_string().as_str()));
    }
    fn jusqu_a(&self, nom: &str) {
        stabiliser(self.1);
        for _ in 0..60 {
            self.touche(Key::Tab);
            if regard::nom_du_focus(self.0.fenetre.window()).starts_with(nom) {
                return;
            }
        }
        panic!("« {nom} » jamais atteint");
    }
    fn presser(&self, nom: &str) {
        self.jusqu_a(nom);
        self.touche(Key::Return);
        stabiliser(self.1);
    }
    fn attendre(&self) {
        let fin = Instant::now() + Duration::from_secs(20);
        while !self.0.traiter() {
            assert!(Instant::now() < fin, "le fil n'a rien rendu");
            std::thread::sleep(Duration::from_millis(10));
        }
        stabiliser(self.1);
    }
    fn texte(&self) -> String {
        regard::texte(self.0.fenetre.window())
    }
    fn voit(&self, t: &str) {
        assert!(self.texte().contains(t), "« {t} » absent de :\n{}", self.texte());
    }
}

fn programme(p: &Path, code: &str) {
    fs::write(p, format!("#!/bin/sh\n{code}\n")).unwrap();
    fs::set_permissions(p, fs::Permissions::from_mode(0o755)).unwrap();
}

#[test]
fn ecrans() {
    let d = std::env::temp_dir().join(format!("smoky-nas-essai-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(d.join("maison/Documents")).unwrap();
    let chemin = |n: &str| d.join(n).to_string_lossy().into_owned();
    // SAFETY : premier geste du test, aucun autre fil
    unsafe {
        for (k, v) in [
            ("HOME", "maison"),
            ("XDG_CONFIG_HOME", "cfg"),
            ("XDG_STATE_HOME", "etat"),
            ("XDG_DATA_HOME", "donnees"),
            ("SMOKY_RCLONE", "rclone"),
            ("SMOKY_SECRET_TOOL", "trousseau"),
            ("SMOKY_KDIALOG", "kdialog"),
        ] {
            std::env::set_var(k, chemin(v));
        }
    }
    polices_du_depot();
    let e = sans_ecran(1.25);

    for nom in ECRANS {
        let i = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            for (l, h) in [(1100, 720), (768, 900), (400, 420), (760, 520), (1536, 900), (960, 1400)] {
                e.taille(l, h);
                stabiliser(&e);
                let mut coupes = regard::coupes(i.fenetre.window());
                // dossiers et partages, longs comme on veut : ils finissent par « … »
                coupes.retain(|c| !["Photos ", "⇄ ", "→ ", "PC : "].iter().any(|x| c.starts_with(x)));
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
    }
    assert!(installer("inconnu").is_none());

    // ---------------------------------------------------------------- parcours, compte neuf
    let journal = d.join("journal");
    let j = journal.display();
    programme(&d.join("rclone"), &format!(r#"echo "rclone $*" >>{j}; case $1 in obscure) read -r p; echo "OBS${{#p}}";; lsd) echo "NT_STATUS_LOGON_FAILURE" >&2; exit 1;; esac"#));
    programme(&d.join("trousseau"), &format!(r#"echo "trousseau $*" >>{j}; case $1 in store) cat >{0}/secret;; lookup) cat {0}/secret;; clear) rm {0}/secret;; esac"#, d.display()));
    let i = Interface::nouvelle(Reglages::charger(), Etat::charger(), false).unwrap();
    i.fenetre.show().unwrap();
    e.taille(1100, 720);
    stabiliser(&e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let g = Doigts(&i, &e);
    g.voit("Connecte-toi à ton NAS pour commencer.");
    g.presser("Se connecter");
    g.voit("Adresse, utilisateur et mot de passe nécessaires");
    let saisir = |secret: &str| {
        g.jusqu_a("Adresse du NAS");
        g.ecrire(if i.pont().get_adresse().is_empty() && !g.texte().contains("nas.local") { "nas.local" } else { "" });
        g.jusqu_a("Utilisateur du NAS");
        g.ecrire(if g.texte().contains("smoky") { "" } else { "smoky" });
        g.jusqu_a("Mot de passe du NAS");
        g.ecrire(secret);
        assert!(!g.texte().contains(secret), "un mot de passe ne part jamais chez Claude");
        g.touche(Key::Return);
        assert!(i.pont().get_occupe());
        g.attendre();
    };
    saisir("mauvais-secret");
    g.voit("identifiant ou mot de passe refusé par le NAS");
    assert!(!d.join("secret").exists() && !d.join("cfg/smoky/nas.json").exists(), "rien n'est rangé avant d'être vérifié");

    let partages = "echo '          -1 2026-01-01 00:00:00        -1 Photos'; echo '          -1 2026-01-01 00:00:00        -1 Cours  et <b>projets</b>'";
    programme(&d.join("rclone"), &format!(r#"echo "rclone $* [$RCLONE_CONFIG]" >>{j}; case $1 in obscure) read -r p; echo "OBS${{#p}}";; lsd) {partages};; esac"#));
    saisir("bon-secret");
    g.voit("connecté · 2 partages");
    g.voit("Cours  et <b>projets</b>");
    assert_eq!(fs::read_to_string(d.join("secret")).unwrap(), "bon-secret");
    let ecrits = || fs::read_to_string(d.join("cfg/smoky/nas.json")).unwrap();
    assert!(!ecrits().contains("secret") && !fs::read_to_string(&journal).unwrap().contains("bon-secret"));
    assert!(fs::read_to_string(&journal).unwrap().contains("--label SMOKY NAS (smoky@nas.local) service smoky-nas user smoky server nas.local"));
    assert_eq!(fs::metadata(d.join("cfg/smoky/nas.json")).unwrap().permissions().mode() & 0o777, 0o600);

    // proposition : Documents seulement, les autres dossiers n'existent pas
    g.voit("Documents : copiés sur le NAS");
    g.presser("Partage Photos");
    g.presser("Sauvegarder");
    g.voit("1 sauvegarde ajoutée vers Photos/SMOKY OS");
    assert!(i.pont().get_proposition().is_empty() && ecrits().contains("\"dossier\": \"SMOKY OS/"));

    // une synchro à deux sens : dossier choisi, abandonné, puis introuvable
    programme(&d.join("kdialog"), &format!("echo {}/maison/Documents", d.display()));
    g.presser("Choisir un dossier du PC");
    g.attendre();
    programme(&d.join("kdialog"), "exit 1");
    g.presser("PC : ");
    g.attendre();
    g.voit("maison/Documents");
    g.presser("Deux sens");
    g.jusqu_a("Dossier sur le NAS");
    g.ecrire("/Semestre 1/");
    g.touche(Key::Return);
    g.voit("⇄ Photos/Semestre 1");
    let c = Reglages::charger();
    assert_eq!(c.paires().len(), 2);
    assert_eq!((c.paires()[1].dossier.as_str(), c.paires()[1].sens.as_str()), ("Semestre 1", "deux sens"));

    // retirée pendant une synchro : le résultat de la synchro ne la fait pas revenir
    g.presser("Synchroniser maintenant");
    assert!(i.pont().get_occupe());
    i.retirer(&c.paires()[1].id);
    g.attendre();
    g.voit("tout est à jour");
    assert_eq!((Reglages::charger().paires().len(), i.reglages.borrow().paires().len()), (1, 1));
    let noté = fs::read_to_string(&journal).unwrap();
    assert!(noté.contains(":Photos/Semestre 1 --create-empty-src-dirs --resilient") && noté.contains("rclone copy "));

    // réglages impossibles à écrire : rien ne change à l'écran, et c'est dit
    let id = c.paires()[0].id.clone();
    fs::rename(d.join("cfg/smoky"), d.join("cfg/x")).unwrap();
    fs::write(d.join("cfg/smoky"), "").unwrap();
    i.retirer(&id);
    stabiliser(&e);
    g.voit("Enregistrement impossible");
    assert_eq!(i.reglages.borrow().paires().len(), 1);
    fs::remove_file(d.join("cfg/smoky")).unwrap();
    fs::rename(d.join("cfg/x"), d.join("cfg/smoky")).unwrap();

    // un autre dossier dans la même fenêtre : la clé d'une version future reste
    let futur = ecrits().replacen('{', "{\"cle_future\": [1],", 1);
    fs::write(d.join("cfg/smoky/nas.json"), futur).unwrap();
    let i = Interface::nouvelle(Reglages::charger(), Etat::charger(), false).unwrap();
    i.fenetre.show().unwrap();
    e.taille(768, 900);
    i.rafraichir();
    let g = Doigts(&i, &e);
    g.attendre();
    g.voit("connecté · 2 partages");
    g.voit("à jour");
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    g.jusqu_a("Oublier ce NAS");
    g.touche(Key::Return);
    assert!(i.pont().get_connecte(), "un seul appui ne suffit pas");
    g.touche(Key::Return);
    assert!(!i.pont().get_connecte());
    let fin = Instant::now() + Duration::from_secs(10);
    while d.join("secret").exists() && Instant::now() < fin {
        std::thread::sleep(Duration::from_millis(10));
    }
    assert!(!d.join("secret").exists());
    assert!(ecrits().contains("cle_future") && ecrits().contains("\"adresse\": \"\"") && Reglages::charger().paires().len() == 1);

    // rclone qui ne répond plus est arrêté
    let mut c = std::process::Command::new("sleep");
    c.arg("30");
    let debut = Instant::now();
    assert!(matches!(smoky_nas::coeur::lancer(c, None, Duration::from_millis(200)), Err(smoky_nas::coeur::Panne::Delai)));
    assert!(debut.elapsed() < Duration::from_secs(5));
    let _ = fs::remove_dir_all(&d);
}
