//! Un faux PC (état, faux smokyd, faux programmes, dossier personnel vide) et ses écrans, dessinés sans bureau : tests,
//! `verifier-image.sh`, captures. Rien ne touche au vrai : ni systemctl, ni l'écran, ni les réglages du compte.

use crate::essais::passer;
use crate::interface::{Interface, Lectures};
use crate::xg;
use slint::ComponentHandle;
use smoky_socle::capture::{lire_taille, polices_du_depot, sans_ecran};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::UnixListener;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::{Arc, Mutex};

pub const ECRANS: [&str; 17] = [
    "secteur", "silent", "beast", "xg-actif", "hors-ligne", "nouveautes", "retour", "jeu", "restaurer", "documents", "xg", "xg-pret", "xg-erreur",
    "jeux", "style", "systeme", "sauvegarde",
];

pub struct Banc {
    pub dossier: PathBuf,
    /// commandes reçues par le faux smokyd
    pub recues: Arc<Mutex<Vec<String>>>,
    /// sa réponse ; vide : « ok » et la commande ; « muet » : jamais de réponse
    pub reponse: Arc<Mutex<String>>,
}

impl Drop for Banc {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.dossier);
    }
}

const SAUVEGARDE: &str = r#"{"dossier":"/media/CLE/SMOKY sauvegardes","defaut":false,"cle":"CLÉ VERBATIM","cles":[{"nom":"CLÉ VERBATIM","chemin":"/media/CLE"}],"auto":true,"garder":10,
"exclus":["Mots de passe et jetons : à ressaisir","Fichiers des jeux"],
"derniere":{"quand":"2026-12-24T08:02:00+01:00","taille":3400000},"absent":"","echec":null,"annulable":null,
"sauvegardes":[{"nom":"smoky-20261224-080200.zip","quand":"2026-12-24T08:02:00+01:00","taille":3400000,"applis":["Notes","Planner","Budget","Réglages"],"bonne":true},
{"nom":"smoky-20261223-192705.zip","quand":"2026-12-23T19:27:05+01:00","taille":3300000,"applis":["Notes","Planner"],"bonne":true},
{"nom":"smoky-20261222-101500.zip","quand":"2026-12-22T10:15:00+01:00","taille":12,"applis":[],"bonne":false,"erreur":"archive coupée"},
{"nom":"smoky-20261221-080000.zip","quand":"2026-12-21T08:00:00+01:00","taille":3200000,"applis":["Notes"],"bonne":true}],
"documents":{"choix":["documents","images"],"derniere":{"quand":"2026-12-24T08:02:00+01:00","fichiers":1240,"taille":2500000000},"echec":null}}"#;
const APERCU: &str = r#"{"nom":"smoky-20261223-192705.zip","quand":"2026-12-23T19:27:05+01:00","change":3,"lignes":["Notes : 2 cahiers remplacés","Planner : 1 fichier remplacé"],"ouvertes":[],"rappels":["Campus : reconnecte-toi à Moodle"]}"#;
const MESURE: &str = r#"{"dossiers":[{"cle":"documents","nom":"Documents","present":true,"texte":"1 120 fichiers, 1,9 Go","taille":1900000000,"a_copier":52000000,"laisses":["Documents/film.mkv (6,1 Go, trop gros)"]},
{"cle":"images","nom":"Images","present":true,"texte":"120 fichiers, 600 Mo","taille":600000000,"a_copier":0,"laisses":[]},
{"cle":"bureau","nom":"Bureau","present":false,"texte":"","taille":0,"a_copier":0,"laisses":[]}],"libre":21000000000,"raison":"","exclus":["Fichiers cachés","Dossiers node_modules, target, .git"]}"#;
const KSCREEN: &str = r#"{"outputs":[{"name":"eDP-1","connected":true,"enabled":true,"currentModeId":"2","modes":[{"id":"1","refreshRate":59.95,"size":{"width":1920,"height":1200}},{"id":"2","refreshRate":120.0,"size":{"width":1920,"height":1200}}]}]}"#;

fn etat(ecran: &str) -> String {
    let (mode, secteur, xg, cible, indice) = match ecran {
        "silent" => ("SILENT", false, false, "standard", "none"),
        "beast" | "xg-actif" => ("BEAST", true, true, if ecran == "beast" { "standard" } else { "xg" }, "none"),
        "nouveautes" => ("SECTEUR", true, false, "standard", "xg_detected"),
        _ => ("SECTEUR", true, false, "standard", "none"),
    };
    let jeu = if ecran == "jeu" { r#"{"active":true,"name":"Path of Exile 2"}"# } else { r#"{"active":false,"name":null}"# };
    format!(
        r#"{{"version":1,"time":1,"mode":"{mode}","on_ac":{secteur},"battery":{{"percent":59,"status":"Discharging","watts":8.4,"minutes_left":312}},"egpu_connected":{branche},"egpu_enabled":{xg},"cpu_temp_c":61,"cpu_mhz":2479,"cpu_watts":23.2,"hint":"{indice}","game":{jeu},"helper":{{"profile":"auto","gpu_current":"{actuel}","gpu_target":"{cible}","gpu_pending_reboot":{attente},"gpu_supported":["eco","standard","ultimate","xg"],"charge_limit":60,"fans":"auto","fan_curves":true,"attributes":"asus-armoury","kbd_backlight":{{"level":2,"max":3}}}}}}"#,
        branche = xg || indice == "xg_detected",
        actuel = if xg { "xg" } else { "standard" },
        attente = xg && cible == "standard",
    )
}

impl Banc {
    pub fn ecrire(&self, chemin: &str, texte: &str) {
        let f = self.dossier.join(chemin);
        let _ = std::fs::create_dir_all(f.parent().expect("dossier"));
        let _ = std::fs::write(f, texte);
    }

    pub fn programme(&self, nom: &str, suite: &str) {
        self.ecrire(&format!("bin/{nom}"), &format!("#!/bin/sh\necho \"{nom} $*\" >> '{}/journal'\n{suite}\n", self.dossier.display()));
        let _ = std::fs::set_permissions(self.dossier.join("bin").join(nom), std::fs::Permissions::from_mode(0o755));
    }

    pub fn journal(&self) -> String {
        std::fs::read_to_string(self.dossier.join("journal")).unwrap_or_default()
    }

    /// À appeler avant tout autre fil : change l'environnement du programme.
    pub fn nouveau(ecran: &str) -> Self {
        let d = std::env::temp_dir().join(format!("smoky-helper-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let b = Banc { dossier: d.clone(), recues: Default::default(), reponse: Default::default() };
        b.ecrire("os-release", "PRETTY_NAME=\"SMOKY OS 1.29 (Fedora 44)\"\n");
        if ecran != "hors-ligne" {
            b.ecrire("run/state.json", &etat(ecran));
        }
        if ecran == "jeu" {
            b.ecrire("run/state.env", "GAME=1\nGAME_BOOST=1\n");
            b.ecrire("run/update.json", r#"{"state":"ready","watched":true}"#);
        }
        if ecran == "retour" {
            b.ecrire("run/sante.json", r#"{"state":"retour"}"#);
        }
        if ecran != "nouveautes" {
            b.ecrire("home/.config/smoky/nouveautes-vues", "1.29\n");
        }
        b.ecrire("nouveautes.json", r#"[{"version":"1.29","points":["Helper en Rust : plus léger, mêmes réglages.","Accueil plus court : le reste est rangé dans quatre pages.","Un relevé ne redessine que ce qui a changé.","Une commande sans réponse est dite."]}]"#);
        b.ecrire(
            "essais.json",
            r#"[{"id":"a","titre":"Veille en BEAST","comment":"Ferme le capot dix minutes, puis rouvre : la batterie n'a presque pas bougé.","depuis":"1.0"},{"id":"b","titre":"Stylet dans SMOKY Notes","comment":"","depuis":"1.0"}]"#,
        );
        b.ecrire("home/.config/smoky/essais.json", r#"{"b":{"etat":"ok","quand":"2026-12-24 10:00","version":"1.29"}}"#);
        b.programme("kscreen-doctor", &format!("[ \"$1\" = -j ] && cat <<'FIN'\n{KSCREEN}\nFIN\nexit 0"));
        b.programme("police", "[ \"$1\" = etat ] && echo maquette; exit 0");
        b.programme("animations", "[ \"$1\" = etat ] && echo normales; exit 0");
        for n in ["systemctl", "xdg-open", "kdialog", "smoky-jeu"] {
            b.programme(n, "exit 0");
        }
        b.programme("diag", "echo ok; echo \"$HOME/Documents/smoky-diag.txt\"");
        b.programme(
            "smoky-sauvegarde",
            &format!("case \"$1 $2\" in etat*) cat <<'FIN'\n{}\nFIN\n;; restaurer*) cat <<'FIN'\n{APERCU}\nFIN\n;; 'documents --json') cat <<'FIN'\n{}\nFIN\n;; *) echo '{{}}';; esac", SAUVEGARDE.replace('\n', ""), MESURE.replace('\n', "")),
        );
        let p = |n: &str| d.join(n).display().to_string();
        let path = format!("{}:{}", p("bin"), std::env::var("PATH").unwrap_or_default());
        for (c, v) in [
            ("HOME", p("home")),
            ("XDG_CONFIG_HOME", p("home/.config")),
            ("XDG_STATE_HOME", p("home/.local/state")),
            ("XDG_DATA_HOME", p("home/.local/share")),
            ("SMOKY_MULTI_INSTANCE", "1".into()),
            ("SMOKY_RUN_DIR", p("run")),
            ("SMOKY_OS_RELEASE", p("os-release")),
            ("SMOKY_NOUVEAUTES", p("nouveautes.json")),
            ("SMOKY_ESSAIS", p("essais.json")),
            ("SMOKY_POLICE_CMD", p("bin/police")),
            ("SMOKY_ANIMATIONS_CMD", p("bin/animations")),
            ("SMOKY_DIAG_CMD", p("bin/diag")),
            ("SMOKY_SAUVEGARDE_CMD", p("bin/smoky-sauvegarde")),
            ("PATH", path),
        ] {
            // SAFETY : premier geste du programme, aucun autre fil
            unsafe { std::env::set_var(c, v) };
        }
        let _ = std::fs::create_dir_all(d.join("run"));
        if let Ok(l) = UnixListener::bind(d.join("run/control.sock")) {
            let (recues, reponse) = (b.recues.clone(), b.reponse.clone());
            std::thread::spawn(move || {
                let mut muets = vec![];
                for mut s in l.incoming().map_while(Result::ok) {
                    let mut ordre = String::new();
                    let _ = BufReader::new(&s).read_line(&mut ordre);
                    let ordre = ordre.trim().to_string();
                    let r = reponse.lock().unwrap().clone();
                    recues.lock().unwrap().push(ordre.clone());
                    match r.as_str() {
                        "muet" => muets.push(s),
                        "" => drop(s.write_all(format!("ok {ordre}\n").as_bytes())),
                        r => drop(s.write_all(format!("{r}\n").as_bytes())),
                    }
                }
            });
        }
        b
    }
}

pub fn capturer(fichier: &str, options: &[&str]) -> ExitCode {
    let nom = options.first().copied().unwrap_or("secteur");
    let defaut = if nom.starts_with("xg") && nom != "xg-actif" { "520x310" } else { "460x860" };
    let Some((l, h)) = lire_taille(options.get(1).copied().unwrap_or(defaut)) else {
        eprintln!("taille attendue : 460x860");
        return ExitCode::from(2);
    };
    if !ECRANS.contains(&nom) {
        eprintln!("écrans : {}", ECRANS.join(" "));
        return ExitCode::from(2);
    }
    let _banc = Banc::nouveau(nom);
    polices_du_depot();
    let e = sans_ecran(1.25);
    let (_i, _x);
    if defaut == "520x310" {
        let x = xg::nouvelle(|| ()).expect("fenêtre");
        x.fenetre.set_etape(nom.strip_prefix("xg-").unwrap_or("question").into());
        x.fenetre.set_erreur("XG Mobile non branché : branche-le et ferme le verrou du câble".into());
        x.fenetre.show().expect("fenêtre");
        e.taille(l, h);
        e.avancer(300);
        _x = x;
    } else {
        let i = Interface::nouvelle(Lectures::lancer()).expect("fenêtre");
        i.fenetre.show().expect("fenêtre");
        e.taille(l, h);
        passer(&e, &i, 600);
        let p = i.pont();
        match nom {
            "restaurer" => {
                p.invoke_vue("sauvegarde".into(), true);
                passer(&e, &i, 600);
                p.invoke_sauver("choix".into(), "".into(), "".into());
                p.invoke_sauver("voir".into(), "smoky-20261223-192705.zip".into(), "".into());
                p.set_details(true);
            }
            "jeux" | "style" | "systeme" | "sauvegarde" => {
                i.aller(nom);
                p.invoke_vue(nom.into(), true);
            }
            "documents" => {
                p.invoke_vue("sauvegarde".into(), true);
                passer(&e, &i, 600);
                p.invoke_sauver("docs".into(), "".into(), "".into());
                p.set_recherche(true);
            }
            _ => {}
        }
        if ["restaurer", "documents", "jeux", "style", "systeme", "sauvegarde"].contains(&nom) {
            passer(&e, &i, 600);
            if ["restaurer", "documents"].contains(&nom) {
                i.ouvrir("sauvegarde");
            }
            passer(&e, &i, 900);
        }
        _i = i;
    }
    match e.png(Path::new(fichier)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("{fichier} : {err}");
            ExitCode::FAILURE
        }
    }
}
