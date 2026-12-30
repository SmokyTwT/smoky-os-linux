//! L'ancien Campus en Python (figé dans tests/campus/anciens) et le nouveau : mêmes fichiers, octet pour octet, mêmes calculs, mêmes places,
//! mêmes devoirs dans Planner, sur des données au hasard. `SMOKY_CAMPUS_TOURS` : nombre de jeux de données.

mod commun;
use commun::{Banc, JETON, Python, sans_relais};
use serde_json::{Value, json};
use smoky_campus::depot::{self, Cache};
use smoky_campus::echeances::{self, Element, Echeances};
use smoky_campus::horsligne::{Emplacements, Etat, identite};
use smoky_campus::moodle::{Moodle, coder, normaliser};
use smoky_campus::valeurs::Objet;
use smoky_campus::versplanner;
use smoky_planner::modele::Planner;
use std::collections::HashSet;
use std::fs;
use std::path::Path;

fn tours() -> u64 {
    std::env::var("SMOKY_CAMPUS_TOURS").ok().and_then(|t| t.parse().ok()).unwrap_or(150)
}

fn paris() {
    sans_relais();
    // SAFETY : premier geste de chaque essai, toujours la même valeur
    static UNE_FOIS: std::sync::Once = std::sync::Once::new();
    UNE_FOIS.call_once(|| unsafe { std::env::set_var("TZ", "Europe/Paris") });
}

fn objet(v: &Value) -> Objet {
    v.as_object().cloned().unwrap_or_default()
}

fn t(v: &Value) -> &str {
    v.as_str().unwrap_or_default()
}

#[test]
fn adresses_noms_et_textes() {
    paris();
    let mut py = Python::nouveau();
    for graine in 0..tours() / 10 {
        for paire in py.demander(json!({"quoi": "adresses", "graine": graine})).as_array().unwrap() {
            assert_eq!(identite(t(&paire[0])), t(&paire[1]), "{}", paire[0]);
        }
        for l in py.demander(json!({"quoi": "textes", "graine": graine})).as_array().unwrap() {
            let brut = t(&l[0]);
            assert_eq!([depot::nom_sur(brut), echeances::sans_html(brut), coder(brut)], [t(&l[1]), t(&l[2]), t(&l[3])], "{brut:?}");
        }
    }
    // la même forme : c'est la clé du trousseau
    let sites = ["moodle.univ.fr", " https://Moodle.univ.fr/ ", "https://m.fr/login/index.php", "https://m.fr/ecole/my/", "https://m.fr/moodle?x=1#a", "HTTPS://m.fr:8443/course",
        "https://m.fr/mycours", "http://127.0.0.1:80/", "http://localhost/login", ""];
    let anciens = py.demander(json!({"quoi": "sites", "textes": sites}));
    for (site, ancien) in sites.iter().zip(anciens.as_array().unwrap()) {
        match normaliser(site) {
            Ok(n) => assert_eq!(n, t(ancien), "{site}"),
            Err(e) => assert_eq!(e.to_string(), t(&ancien["erreur"]), "{site}"),
        }
    }
}

/// Les mêmes états et activités lus dans les réponses de la Moodle, même abîmées
#[test]
fn reponses_des_depots() {
    paris();
    let mut py = Python::nouveau();
    for graine in 0..tours() {
        let r = py.demander(json!({"quoi": "reponses", "graine": graine}));
        for (l, f) in r.as_array().unwrap().iter().zip([echeances::etat_du_depot as fn(&Value) -> Value, echeances::activite]) {
            for x in l.as_array().unwrap() {
                let neuf = f(&x[0]); // jamais d'arrêt
                assert!(x[1] == "panne" || neuf == x[1], "{} : {neuf}, {} avant", x[0], x[1]);
            }
        }
    }
}

fn comme_python(e: &Element) -> Value {
    json!({"id": e.id, "genre": e.genre, "name": e.nom, "course": e.cours, "due": e.quand, "ts": e.ts, "groupe": e.groupe, "etat": e.etat, "etatTexte": e.etat_texte, "note": e.note,
        "planned": e.prevu, "url": e.url, "premier": e.premier, "nbGroupe": e.nb_groupe, "late": e.en_retard(), "soon": e.bientot()})
}

#[test]
fn liste_des_echeances() {
    paris();
    let mut py = Python::nouveau();
    for graine in 0..tours() * 4 {
        let a = py.demander(json!({"quoi": "liste", "graine": graine}));
        let prevus: HashSet<String> = a["prevus"].as_array().unwrap().iter().map(|p| t(p).into()).collect();
        let l = echeances::liste(a["devoirs"].as_array().unwrap(), &objet(&a["donnees"]), t(&a["site"]), &prevus, a["now"].as_f64().unwrap());
        assert_eq!(l.len(), a["liste"].as_array().unwrap().len(), "graine {graine}");
        for (neuf, ancien) in l.iter().zip(a["liste"].as_array().unwrap()) {
            for (k, v) in comme_python(neuf).as_object().unwrap() {
                assert_eq!(v, &ancien[k], "graine {graine}, {k} de {ancien}");
            }
        }
        assert_eq!(echeances::a_faire(&l) as u64, a["a_faire"].as_u64().unwrap(), "graine {graine}");
    }
}

/// Comme `fichiers` en Python
fn contenu(d: &Path) -> Value {
    let mut l: Vec<(String, String)> = fs::read_dir(d)
        .unwrap()
        .map(|f| f.unwrap().path())
        .filter(|p| p.is_file() && p.extension().is_none_or(|e| e != "lock"))
        .map(|p| (p.file_name().unwrap().to_string_lossy().into_owned(), fs::read_to_string(&p).unwrap()))
        .collect();
    l.sort();
    json!(l)
}

#[test]
fn devoirs_dans_planner() {
    paris();
    let mut py = Python::nouveau();
    for graine in 0..tours() {
        let (ancien, b) = (Banc::nouveau(), Banc::nouveau());
        for (n, e) in py.dans("planner", &ancien, json!({"graine": graine})).as_array().unwrap().iter().enumerate() {
            if !e["gestes"].as_array().unwrap().is_empty() {
                let mut p = Planner::ouvrir(b.lieux.planner.clone());
                for g in e["gestes"].as_array().unwrap() {
                    let i = p.devoirs.iter().position(|d| d.id == t(&g[0])).unwrap();
                    match t(&g[1]) {
                        "fait" => p.devoirs[i].fait = !p.devoirs[i].fait,
                        "titre" => p.devoirs[i].titre = "à la main".into(),
                        "date" => p.devoirs[i].pour = "2025-12-19".into(),
                        "supprime" => drop(p.devoirs.remove(i)),
                        _ => {}
                    }
                }
                p.enregistrer().unwrap();
            }
            let (now, site) = (e["now"].as_f64().unwrap(), t(&e["site"]));
            let l = echeances::liste(e["devoirs"].as_array().unwrap(), &objet(&e["donnees"]), "https://moodle.exemple.fr", &HashSet::new(), now);
            versplanner::reporter(&b.lieux, site, &l, now).unwrap();
            if !e["ajout"].is_null() {
                versplanner::ajouter(&b.lieux, site, l.iter().find(|x| x.genre == "devoir" && x.id == e["ajout"]).unwrap()).unwrap();
            }
            assert_eq!(contenu(&b.lieux.donnees), e["campus"], "graine {graine}, tour {n}");
            assert_eq!(contenu(b.lieux.planner.parent().unwrap()), e["planner"], "graine {graine}, tour {n}");
        }
    }
}

/// Les dates du disque ne sont pas les mêmes des deux côtés
fn sans_dates(mut v: Value) -> Value {
    for d in v["dossiers"].as_object_mut().into_iter().flatten() {
        for e in d.1.as_object_mut().into_iter().flatten() {
            if let Some(x) = e.1.get_mut("disque") {
                x[0] = json!(0);
            }
        }
    }
    v
}

#[test]
fn places_des_fichiers() {
    paris();
    let mut py = Python::nouveau();
    for graine in 0..tours() {
        let (ancien, b) = (Banc::nouveau(), Banc::nouveau());
        let rep = &b.lieux.fichiers;
        for (n, x) in py.dans("places", &ancien, json!({"graine": graine})).as_array().unwrap().iter().enumerate() {
            let ou = format!("graine {graine}, étape {n}");
            let cours = t(&x["cours"]);
            for d in x["depot"].as_array().unwrap() {
                let d0 = rep.join(depot::nom_sur(cours));
                fs::create_dir_all(&d0).unwrap();
                fs::write(d0.join(t(&d[0])), t(&d[1])).unwrap();
            }
            // relancée à chaque étape : rien ne dépend de la mémoire
            let e = Emplacements::ouvrir(&b.lieux);
            let l = e.fichiers(cours, x["contenus"].as_array().unwrap().iter());
            let vus: Value = l.iter().map(|f| json!([f.id, f.dest.strip_prefix(rep).unwrap(), f.taille, f.modifie])).collect();
            assert_eq!(vus, x["fichiers"], "{ou}");
            let etats: Value = l.iter().map(|f| json!(match e.etat(f) { Etat::Absent => "absent", Etat::Present => "present", Etat::Nouvelle => "nouvelle", Etat::Differe => "differe" })).collect();
            assert_eq!(etats, x["etats"], "{ou}");
            for r in x["recus"].as_array().unwrap() {
                let f = l.iter().find(|f| f.id == t(&r[0])).unwrap();
                fs::create_dir_all(f.dest.parent().unwrap()).unwrap();
                let recu = f.dest.with_file_name("recu");
                fs::write(&recu, t(&r[1])).unwrap();
                assert_eq!(e.ranger(f, &recu).unwrap(), r[2], "{ou} : {}", f.id);
            }
            for a in x["annotes"].as_array().unwrap() {
                let p = rep.join(t(a));
                fs::write(&p, fs::read_to_string(&p).unwrap() + "annoté").unwrap();
            }
            e.enregistrer();
            let places = fs::read(b.lieux.donnees.join("telechargements.json")).map_or(Value::Null, |t| serde_json::from_slice(&t).unwrap());
            assert_eq!(sans_dates(places), sans_dates(x["places"].clone()), "{ou}");
            let mut disque: Vec<(String, String)> = b
                .tout()
                .into_iter()
                .filter_map(|(p, t)| Some((p.strip_prefix(rep).ok()?.to_string_lossy().into_owned(), String::from_utf8(t).unwrap())))
                .collect();
            disque.sort();
            // « gardé du 25 déc. à 14 h 32 » : l'heure peut changer entre les deux
            let sans_heure = |l: Vec<(String, String)>| {
                let mut l: Vec<_> = l.into_iter().map(|(n, t)| (n.split_once("gardé du").map_or(n.clone(), |(a, _)| format!("{a}gardé")), t)).collect();
                l.sort();
                l
            };
            let ancien: Vec<(String, String)> = serde_json::from_value(x["disque"].clone()).unwrap();
            assert_eq!(sans_heure(disque), sans_heure(ancien), "{ou}");
        }
    }
}

#[test]
fn mise_a_jour_complete_et_relue_des_deux_cotes() {
    paris();
    let mut py = Python::nouveau();
    let (ancien, b) = (Banc::nouveau(), Banc::nouveau());
    let m = Moodle::nouvelle(&py.url, JETON).unwrap();
    let neuf = || {
        let cache = depot::synchroniser(&m, &Cache::ouvrir(&b.lieux)).unwrap();
        cache.enregistrer().unwrap();
        let mut ech = Echeances::ouvrir(&b.lieux);
        let now = echeances::instant();
        let r = echeances::synchroniser(&m, &cache, &mut ech, now as i64);
        ech.enregistrer().unwrap();
        versplanner::reporter(&b.lieux, &m.site, &echeances::liste(cache.devoirs(), &ech.pour(&m.site), &m.site, &HashSet::new(), now), now).unwrap();
        json!({"ok": r.ok, "erreurs": r.erreurs, "calendrier": r.calendrier})
    };
    // les dates suivent l'heure du faux serveur : à la seconde près
    let sans_heure = |d: &Path| {
        let mut v = contenu(d);
        for f in v.as_array_mut().unwrap() {
            let t = f[1].as_str().unwrap().to_string();
            let mut neuf = String::new();
            let mut nombre = String::new();
            for c in t.chars().chain([' ']) {
                if c.is_ascii_digit() {
                    nombre.push(c);
                } else {
                    neuf += if nombre.len() == 10 { "<date>" } else { &nombre };
                    nombre.clear();
                    neuf.push(c);
                }
            }
            f[1] = json!(neuf);
        }
        v
    };
    for reglage in [
        json!({}),
        json!({"pannes": ["core_course_get_contents", "mod_assign_get_submission_status"]}),
        json!({"pannes": ["gradereport_user_get_grade_items", "mod_assign_get_assignments"], "refus": ["core_calendar_get_action_events_by_timesort"]}),
        json!({"pannes": [], "refus": [], "etat": {"core_course_get_contents:9": [], "mod_assign_get_submission_status:501": {"lastattempt": {"submission": {"status": "submitted"}}}}}),
    ] {
        py.poser(reglage.clone());
        let bilan = py.dans("synchroniser", &ancien, json!({}));
        assert_eq!(neuf(), bilan, "{reglage}");
        for (a, n) in [(&ancien.lieux.donnees, &b.lieux.donnees), (&ancien.d.join("planner"), &b.d.join("planner"))] {
            let (a, n) = (sans_heure(a), sans_heure(n));
            // le devoir de Planner porte la date à la minute près : le serveur a pu en changer entre les deux
            assert_eq!(a.as_array().unwrap().len(), n.as_array().unwrap().len(), "{reglage}");
            for (a, n) in a.as_array().unwrap().iter().zip(n.as_array().unwrap()) {
                if t(&a[0]).contains("planner") {
                    let long = |v: &Value| v[1].as_str().unwrap().len();
                    assert_eq!((&a[0], long(a)), (&n[0], long(n)), "{reglage}");
                } else {
                    assert_eq!(a, n, "{reglage}");
                }
            }
        }
    }
    // l'ancienne appli relit les fichiers de la nouvelle, et l'inverse
    let relu = py.dans("relire", &b, json!({}));
    assert_eq!(relu["cache"], json!(Cache::ouvrir(&b.lieux).d));
    assert_eq!(relu["echeances"], json!(Echeances::ouvrir(&b.lieux).d));
    assert_eq!(py.dans("relire", &ancien, json!({}))["cache"], json!(Cache::ouvrir(&ancien.lieux).d));
    for (p, contenu) in b.tout() {
        assert!(!String::from_utf8_lossy(&contenu).contains(JETON), "{}", p.display());
    }
}
