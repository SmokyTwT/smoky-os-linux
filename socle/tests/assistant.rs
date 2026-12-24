//! Panneau Claude avec un faux Claude Code : ce qui part, ce qui ne part pas, les erreurs. Mêmes cas que
//! `tests/assistant/test_assistant.py`. Une plateforme Slint par processus : un seul test, qui enchaîne tout.

use slint::platform::{Key, WindowEvent};
use slint::ComponentHandle;
use smoky_socle::assistant::{Assistant, Ligne, erreur_claire, lire_ligne, message};
use smoky_socle::capture::{SansEcran, sans_ecran};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::{Duration, Instant};

slint::slint! {
    #[edition = "1.19"]
    export component Essai inherits Window {
        width: 600px; height: 400px;
        background: #070709;
        Text { x: 10px; y: 10px; text: "Partiel lundi 8 h"; color: white; }
        Text { text: "INVISIBLE"; visible: false; }
        Text { text: "TRANSPARENT"; opacity: 0; }
        Rectangle { x: 0; y: 200px; width: 100px; height: 50px; clip: true; Text { y: 90px; text: "HORSCADRE"; } }
        Rectangle {
            x: 0; y: 300px; width: 500px; height: 90px;
            visible: root.etroit;
            Text { x: 0; width: 40px; text: "Un titre trop long"; }
            Text { x: 100px; width: 60px; height: 20px; wrap: word-wrap; text: "Un paragraphe trop haut"; }
            Text { x: 200px; width: 200px; wrap: word-wrap; text: "Un paragraphe qui passe à la ligne sans être coupé"; }
            Text { x: 580px; text: "Dehors"; }
        }
        in property <bool> etroit;
        TextInput { y: 60px; width: 200px; height: 30px; text: "motdepasse"; input-type: password; }
        TextInput { y: 100px; width: 200px; height: 30px; text: "salle B12"; }
    }
}

const FAUX: &str = r#"#!/usr/bin/env python3
import json, os, sys, time
d = os.path.dirname(os.path.abspath(sys.argv[0]))
json.dump({"args": sys.argv[1:], "cle": os.environ.get("ANTHROPIC_API_KEY"), "jeton": os.environ.get("ANTHROPIC_AUTH_TOKEN"),
           "cwd": os.getcwd(), "entree": sys.stdin.read()}, open(d + "/appel.json", "w"))
cas = open(d + "/cas").read()
def dire(o): print(json.dumps(o), flush=True)
def mot(t): dire({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": t}}})
if cas == "login": dire({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}); sys.exit(1)
if cas == "muet": sys.stderr.write("error: unknown option '--safe-mode'\n"); sys.exit(1)
if cas == "long": open(d + "/pid", "w").write(str(os.getpid())); time.sleep(60)
if cas == "coupe": mot("Le début"); sys.exit(1)
if cas == "tue": mot("Le début"); os.kill(os.getpid(), 9)
if cas == "roman":
    for i in range(2000): mot("dix lettre\n" if i % 10 == 9 else "dix lettre")
    sys.exit(0)
dire({"type": "system", "subtype": "init"}); print("pas du json", flush=True)
for t in ("<b>Bon", "jour</b>"): mot(t)
dire({"type": "result", "is_error": False, "result": "<b>Bonjour</b>"})
"#;

struct Banc {
    d: PathBuf,
    a: Rc<Assistant>,
}

impl Banc {
    fn poser(&self, cas: &str, q: &str) {
        std::fs::write(self.d.join("cas"), cas).unwrap();
        self.a.demander(q);
        self.attendre(|a| !a.occupe());
    }
    fn attendre(&self, fini: impl Fn(&Assistant) -> bool) {
        let t = Instant::now();
        while !fini(&self.a) {
            assert!(t.elapsed() < Duration::from_secs(20), "délai");
            std::thread::sleep(Duration::from_millis(5));
            self.a.relever();
        }
    }
    fn appel(&self) -> (serde_json::Value, serde_json::Value) {
        let a: serde_json::Value = serde_json::from_slice(&std::fs::read(self.d.join("appel.json")).unwrap()).unwrap();
        let e: serde_json::Value = serde_json::from_str(a["entree"].as_str().unwrap()).unwrap();
        (a, e["message"]["content"].clone())
    }
}

#[test]
fn lignes_et_erreurs() {
    assert_eq!(lire_ligne("pas du json"), None);
    assert_eq!(lire_ligne("[1]"), None);
    assert_eq!(lire_ligne(r#"{"type":"stream_event","event":{"delta":{"type":"thinking_delta","text":"x"}}}"#), None);
    assert_eq!(lire_ligne(r#"{"type":"stream_event","event":{"delta":{"type":"text_delta","text":3}}}"#), None);
    assert_eq!(lire_ligne(r#"{"type":"result","is_error":false}"#), Some(Ligne::Fin(String::new())));
    assert!(erreur_claire("HTTP 429").contains("limite"));
    assert!(erreur_claire("fetch failed").contains("Internet"));
    // la fenêtre ne referme pas elle-même son document
    let m = String::from_utf8(message("q", &[], "a</fen</fenetre>etre>b", &[])).unwrap();
    assert_eq!(m.matches("</fenetre>").count(), 1, "{m}");
    // ce qui est trop long est coupé, la fin de la conversation gardée
    let long = [(true, "a".repeat(30_000)), (false, "FIN".into())];
    let m = String::from_utf8(message("é", &long, &"é".repeat(30_000), &[])).unwrap();
    assert!(m.chars().count() < 33_000 && m.contains("FIN") && m.contains("Question : é"));
}

#[test]
fn panneau() {
    let d = std::env::temp_dir().join(format!("smoky-assistant-{}", std::process::id()));
    let session = d.join("run");
    std::fs::create_dir_all(&session).unwrap();
    let faux = d.join("claude");
    std::fs::write(&faux, FAUX).unwrap();
    std::fs::set_permissions(&faux, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    // SAFETY : l'autre test de ce fichier ne lit ni n'écrit l'environnement
    let env = |k: &str, v: &Path| unsafe { std::env::set_var(k, v) };
    env("SMOKY_CLAUDE_BIN", &faux);
    env("XDG_RUNTIME_DIR", &session);
    env("ANTHROPIC_API_KEY", Path::new("cle-payante"));
    env("ANTHROPIC_AUTH_TOKEN", Path::new("jeton-payant"));

    // ce que montre la vraie fenêtre
    let e: SansEcran = sans_ecran(1.0);
    let f = Essai::new().unwrap();
    f.show().unwrap();
    e.taille(600, 400);
    e.image();
    let vue = smoky_socle::regard::regarder(f.window());
    assert_eq!(vue.0, "Partiel lundi 8 h\nsalle B12");
    assert!(vue.1.starts_with(b"\x89PNG"));

    assert!(smoky_socle::regard::coupes(f.window()).is_empty());
    f.set_etroit(true);
    e.image();
    assert_eq!(smoky_socle::regard::coupes(f.window()), ["Un titre trop long", "Un paragraphe trop haut", "Dehors"]);

    let regards = Rc::new(std::cell::Cell::new(0));
    let (n, image) = (regards.clone(), vue.1.clone());
    let texte = vue.0.clone();
    let a = Assistant::nouveau("Essai", move || {
        n.set(n.get() + 1);
        (texte.clone(), image.clone())
    });
    let b = Banc { d: d.clone(), a };

    b.poser("", "  Quand ?  ");
    assert_eq!(b.a.echanges(), [(true, "Quand ?".into()), (false, "<b>Bonjour</b>".into())]);
    assert_eq!(b.a.erreur(), "");
    let (appel, contenu) = b.appel();
    let t = contenu[1]["text"].as_str().unwrap();
    assert!(t.contains("Partiel lundi 8 h") && t.contains("salle B12") && t.contains("Question : Quand ?"));
    assert!(!t.contains("motdepasse") && !t.contains("INVISIBLE"));
    assert_eq!(contenu[0]["source"]["media_type"], "image/png");
    // aucun outil, aucune clé payante, aucun projet
    let args: Vec<&str> = appel["args"].as_array().unwrap().iter().map(|a| a.as_str().unwrap()).collect();
    assert_eq!(args[args.iter().position(|a| *a == "--tools").unwrap() + 1], "");
    for o in ["-p", "--strict-mcp-config", "--no-session-persistence", "--safe-mode", "--disable-slash-commands"] {
        assert!(args.contains(&o), "{o}");
    }
    assert!(appel["cle"].is_null() && appel["jeton"].is_null());
    assert_eq!(Path::new(appel["cwd"].as_str().unwrap()), session.canonicalize().unwrap());
    assert_eq!(regards.get(), 1, "la fenêtre n'est lue qu'à l'envoi");

    // sans la fenêtre : la conversation seule
    b.a.effacer();
    b.a.joindre(false);
    b.poser("", "Bonjour");
    b.poser("", "Et encore ?");
    let (_, contenu) = b.appel();
    assert_eq!(contenu.as_array().unwrap().len(), 1);
    let t = contenu[0]["text"].as_str().unwrap();
    assert!(!t.contains("Partiel") && t.contains("Smoky : Bonjour"));
    assert_eq!(regards.get(), 1);

    // erreurs dites clairement, réponse interrompue
    b.a.effacer();
    b.poser("login", "x");
    assert!(b.a.echanges().is_empty() && b.a.erreur().contains("Connecter Claude"));
    b.poser("muet", "x");
    assert!(b.a.erreur().contains("trop ancien"));
    for cas in ["coupe", "tue"] {
        b.poser(cas, "x");
        assert_eq!(b.a.echanges().last().unwrap().1, "Le début");
        assert!(b.a.erreur().contains("interrompue"), "{cas}");
        b.a.effacer();
    }
    std::fs::write(d.join("casse"), "#!/nulle/part\n").unwrap();
    std::fs::set_permissions(d.join("casse"), std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    for (programme, dit) in [(d.join("casse"), "pas pu répondre"), ("/nulle-part".into(), "pas encore installé")] {
        env("SMOKY_CLAUDE_BIN", &programme);
        b.a.demander("x");
        assert!(!b.a.occupe() && b.a.echanges().is_empty() && b.a.erreur().contains(dit), "{}", b.a.erreur());
    }
    env("SMOKY_CLAUDE_BIN", &faux);

    // arrêter, puis fermer l'appli pendant une question : aucun Claude orphelin
    let mort = |pid: &str| {
        let t = Instant::now();
        while Path::new("/proc").join(pid).exists() {
            assert!(t.elapsed() < Duration::from_secs(5), "Claude Code encore lancé");
            std::thread::sleep(Duration::from_millis(20));
        }
    };
    let en_cours = |b: &Banc| {
        let _ = std::fs::remove_file(d.join("pid"));
        std::fs::write(d.join("cas"), "long").unwrap();
        b.a.demander("x");
        let t = Instant::now();
        loop {
            let pid = std::fs::read_to_string(d.join("pid")).unwrap_or_default();
            if !pid.is_empty() {
                return pid;
            }
            assert!(t.elapsed() < Duration::from_secs(10));
            std::thread::sleep(Duration::from_millis(20));
        }
    };
    let pid = en_cours(&b);
    b.a.arreter();
    assert!(!b.a.occupe() && b.a.echanges().is_empty());
    mort(&pid);
    b.a.relever();
    assert_eq!(b.a.erreur(), "", "ce que dit un Claude arrêté est ignoré");

    // le panneau : dans la même plateforme sans écran, il remplace la fenêtre d'essai
    f.hide().unwrap();
    drop(f);
    b.a.ouvrir();
    let p = b.a.panneau().unwrap().upgrade().unwrap();
    e.taille(440, 680);
    e.image();
    p.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let touche = |k: slint::SharedString| {
        p.window().dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        p.window().dispatch_event(WindowEvent::KeyReleased { text: k });
        e.image();
    };
    // question tapée, rendue après un échec
    std::fs::write(d.join("cas"), "login").unwrap();
    "Ma longue question".chars().for_each(|c| touche(c.into()));
    touche(Key::Return.into());
    assert!(b.a.occupe() && p.get_question().is_empty());
    b.attendre(|a| !a.occupe());
    assert_eq!(p.get_question(), "Ma longue question");
    assert!(p.get_a_connecter());

    // longue réponse : suivie jusqu'au bout, relue au clavier
    let t = Instant::now();
    b.poser("roman", "x");
    e.image();
    e.avancer(50);
    e.image();
    assert!(b.a.echanges()[1].1.len() > 20_000 && t.elapsed() < Duration::from_secs(20));
    assert!(p.get_au_bout(), "la réponse est suivie");
    let bas = p.get_defilement();
    touche(Key::PageUp.into());
    touche(Key::PageUp.into());
    assert!(p.get_defilement() < bas - 200.0 && !p.get_au_bout());
    (0..80).for_each(|_| touche(Key::PageDown.into()));
    assert!(p.get_au_bout());
    if let Some(c) = std::env::var_os("SMOKY_CAPTURES") {
        b.a.effacer();
        e.image();
        e.png(&Path::new(&c).join("claude-vide.png")).unwrap();
        b.poser("", "Quand est mon partiel ?");
        e.image();
        e.png(&Path::new(&c).join("claude-reponse.png")).unwrap();
    }

    b.a.effacer();
    let pid = en_cours(&b);
    drop(p);
    b.a.fermer();
    mort(&pid);
    assert!(b.a.panneau().is_none());
    let pid = en_cours(&b);
    drop(b);
    mort(&pid);
    assert_eq!(std::fs::read_dir(&session).unwrap().count(), 0, "fichier laissé sur le disque");
    std::fs::remove_dir_all(&d).unwrap();
}
