//! L'ancien modèle Python et le nouveau : mêmes fichiers, octet pour octet, mêmes calculs, mêmes fusions, sur des données au hasard.
//! `SMOKY_BUDGET_TOURS` : nombre de jeux de données (60 d'ordinaire).

use serde_json::{Value, json};
use smoky_budget::modele::*;
use smoky_socle::temps::Jour;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

struct Ancien {
    enfant: Child,
    entree: ChildStdin,
    sortie: BufReader<ChildStdout>,
}

impl Ancien {
    fn nouveau() -> Self {
        let ici = Path::new(env!("CARGO_MANIFEST_DIR"));
        let mut enfant = Command::new("python3")
            .arg(ici.join("tests/croise.py"))
            .arg(ici.join("../system/usr/lib/smoky-budget"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("python3");
        let (entree, sortie) = (enfant.stdin.take().unwrap(), BufReader::new(enfant.stdout.take().unwrap()));
        Ancien { enfant, entree, sortie }
    }

    fn demander(&mut self, d: Value) -> Value {
        writeln!(self.entree, "{d}").unwrap();
        let mut l = String::new();
        self.sortie.read_line(&mut l).unwrap();
        serde_json::from_str(&l).unwrap_or_else(|_| panic!("l'ancien modèle s'est arrêté sur {d}"))
    }
}

impl Drop for Ancien {
    fn drop(&mut self) {
        let _ = self.enfant.kill();
        let _ = self.enfant.wait();
    }
}

struct Hasard(u64);

impl Hasard {
    fn n(&mut self, max: u64) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 % max
    }
    fn un<'a, T>(&mut self, l: &'a [T]) -> &'a T {
        &l[self.n(l.len() as u64) as usize]
    }
}

struct Dossier(PathBuf);

impl Dossier {
    fn nouveau(nom: &str) -> Self {
        let d = std::env::temp_dir().join(format!("smoky-croise-{}-{nom}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        Dossier(d)
    }
    fn copie(&self, nom: &str) -> Self {
        let d = Dossier::nouveau(nom);
        for f in fs::read_dir(&self.0).unwrap().map(|f| f.unwrap().path()) {
            fs::copy(&f, d.0.join(f.file_name().unwrap())).unwrap();
        }
        d
    }
    /// Contenu de chaque fichier ; les identifiants tirés au hasard sont numérotés dans l'ordre où ils apparaissent.
    fn contenu(&self, connus: &str) -> Vec<(String, String)> {
        let mut noms: Vec<String> = vec![];
        let mut l: Vec<(String, String)> = fs::read_dir(&self.0)
            .unwrap()
            .map(|f| f.unwrap().path())
            .filter(|p| !p.to_string_lossy().contains(".abime") && !p.to_string_lossy().contains("budget.lock"))
            .map(|p| (p.file_name().unwrap().to_string_lossy().into_owned(), fs::read_to_string(&p).unwrap()))
            .collect();
        l.sort();
        for (f, t) in &mut l {
            let hexa = |x: &str| x.len() == 12 && x.bytes().all(|b| b.is_ascii_hexdigit()) && !connus.contains(x);
            let neufs: Vec<String> = t.split(['"', ':']).filter(|x| hexa(x)).map(String::from).collect();
            for n in neufs {
                if !noms.contains(&n) {
                    noms.push(n);
                }
            }
            for (i, n) in noms.iter().enumerate() {
                *t = t.replace(n, &format!("#{i}"));
            }
            // rangé par identifiant : l'ordre change avec ceux qui viennent d'être tirés, pas ce qui est écrit
            if f.starts_with("fixes.json") {
                let mut lignes: Vec<&str> = t.lines().map(|l| l.trim_end_matches(',')).collect();
                lignes.sort();
                *t = lignes.join("\n");
            }
        }
        l
    }
}

impl Drop for Dossier {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn ouvrir(d: &Dossier) -> Budget {
    let mut b = Budget::charger(d.0.clone());
    b.jour = Jour::lire("2026-12-08");
    b
}

fn calculs(b: &Budget) -> Value {
    let mut mois = json!({});
    let mut graphiques = json!({});
    for k in ["2025-11", "2026-02", "2026-12", "2027-01"] {
        let s = b.bilan(k);
        let par_compte = |c: &Compte| {
            let ops = b.operations_du_mois(k, Some(&c.id)).iter().map(|o| o.id.clone()).collect::<Vec<_>>();
            [ops, b.virements_du_mois(k, Some(&c.id)).iter().map(|t| t.id.clone()).collect()].concat()
        };
        mois[k] = json!({
            "bilan": [s.revenus, s.depenses, s.a_venir, s.budget, s.reste, s.jours, s.par_jour],
            "categories": s.categories.iter().map(|c| json!([c.nom, c.couleur, c.depense, c.budget])).collect::<Vec<_>>(),
            "operations": b.operations_du_mois(k, None).iter().map(|o| json!([o.id, b.compte_de(o)])).collect::<Vec<_>>(),
            "par_compte": b.comptes.iter().map(par_compte).collect::<Vec<_>>(),
            "csv": b.csv(Some(k), false),
        });
        for n in [6, 12] {
            let t = b.totaux(k, n);
            let r = b.repartition(k, n);
            graphiques[format!("{k} {n}")] = json!([
                t,
                echelle(t.iter().map(|x| x.1.max(x.2)).max().unwrap()),
                r.iter().map(|p| json!([p.nom, p.total, p.pourcent])).collect::<Vec<_>>()
            ]);
        }
    }
    let objectif = |g: &&Objectif| {
        let s = b.avancement(g);
        json!([g.id, g.nom, s.cote, s.reste, s.pourcent, s.atteint, s.depasse, s.mois, s.par_mois])
    };
    let compte = |c: &Compte| json!([c.id, c.nom, c.depart, b.solde(&c.id), b.usage(&c.id).0, b.usage(&c.id).1]);
    json!({
        "soldes": b.comptes.iter().map(compte).collect::<Vec<_>>(),
        "total": b.solde_total(), "perdu": b.perdu, "dernier": b.dernier_compte, "sautes": b.sautes,
        "actives": b.fixes_actives().iter().map(|f| json!([f.id, f.libelle, b.compte_de_fixe(f)])).collect::<Vec<_>>(),
        "mois": mois, "graphiques": graphiques,
        "objectifs": b.objectifs_tries().iter().map(objectif).collect::<Vec<_>>(),
        "csv": b.csv(None, true),
    })
}

const TEXTES: [&str; 12] =
    ["Livret A", "livret a", "  ", "", "=1+1", "STRASSE", "Straße", "compte\u{a0}joint", "é;\"x\"\n", "\\\u{2028}🎓", "-5 €", " Espèces  du  mois "];

fn actions(h: &mut Hasard, n: u64) -> Value {
    const QUOI: [&str; 18] = [
        "ajouter", "corriger", "supprimer", "supprimer virement", "virer", "corriger virement", "compte", "corriger compte",
        "supprimer compte", "fixe", "arreter", "appliquer", "objectif", "verser", "retirer", "supprimer objectif", "budget", "dernier",
    ];
    let une = |h: &mut Hasard| {
        let jour = format!("2026-{:02}-{:02}", 9 + h.n(4), 1 + h.n(28));
        let quoi = *h.un(&QUOI);
        // l'ancien modèle s'arrêtait sur une dépense fixe d'un genre inconnu
        let genre = if quoi == "fixe" { *h.un(&[DEPENSE, REVENU]) } else { *h.un(&[DEPENSE, REVENU, DEPENSE, "autre"]) };
        json!({
            "quoi": quoi, "n": [h.n(5), h.n(5), h.n(99_999) + (quoi == "fixe") as u64, h.n(40)], "genre": genre,
            "categorie": h.un(&["Loyer", "Courses", "Bourse", "Zut"]), "texte": h.un(&TEXTES), "jour": jour,
            "limite": h.un(&["", "2027-3", "12/2026", "jamais"]),
        })
    };
    (0..n).map(|_| une(h)).collect()
}

fn agir(b: &mut Budget, actions: &Value) -> Value {
    let un = |a: &Value| {
        let n: Vec<usize> = a["n"].as_array().unwrap().iter().map(|n| n.as_u64().unwrap() as usize).collect();
        let t = |k: &str| a[k].as_str().unwrap().to_string();
        fn pris<T>(l: &[T], i: usize, id: impl Fn(&T) -> &String) -> String {
            if l.is_empty() { "absent".into() } else { id(&l[i % l.len()]).clone() }
        }
        let (c, c2) = (b.comptes[n[0] % b.comptes.len()].id.clone(), b.comptes[n[1] % b.comptes.len()].id.clone());
        let montant = n[2] as i64;
        let (op, virement) = (pris(&b.operations, n[3], |o| &o.id), pris(&b.virements, n[3], |t| &t.id));
        let (fixe, objectif) = (pris(&b.fixes, n[3], |f| &f.id), pris(&b.objectifs, n[3], |g| &g.id));
        let (genre, categorie, texte, jour) = (t("genre"), t("categorie"), t("texte"), t("jour"));
        match a["quoi"].as_str().unwrap() {
            "ajouter" => b.ajouter(&genre, montant, &categorie, &texte, &jour, &c).is_ok(),
            "corriger" => b.corriger(&op, &genre, montant, &categorie, &texte, &jour, &c).is_ok(),
            "supprimer" => (b.supprimer(&op), true).1,
            "supprimer virement" => (b.supprimer(&virement), true).1,
            "virer" => b.virer(&c, &c2, montant, &texte).is_ok(),
            "corriger virement" => b.corriger_virement(&virement, &c, &c2, montant, &texte).is_ok(),
            "compte" => b.ajouter_compte(&texte, montant).is_ok(),
            "corriger compte" => b.corriger_compte(&c, &texte, -montant).is_ok(),
            "supprimer compte" => b.supprimer_compte(&c).is_ok(),
            "fixe" => b.ajouter_fixe(&texte, montant, &genre, &categorie, n[3] as i64, &c).is_ok(),
            "arreter" => (b.arreter_fixe(&fixe), true).1,
            "appliquer" => (b.appliquer_fixes(), true).1,
            "objectif" => b.ajouter_objectif(&texte, montant, &t("limite"), n[3] as i64).is_ok(),
            "verser" => b.verser(&objectif, montant).is_ok(),
            "retirer" => b.retirer(&objectif, montant % 9000).is_ok(),
            "supprimer objectif" => (b.supprimer_objectif(&objectif), true).1,
            "budget" => (b.budgets.insert(categorie, json!(montant)), true).1,
            "dernier" => {
                b.dernier_compte = c;
                true
            }
            q => panic!("{q}"),
        }
    };
    actions.as_array().unwrap().iter().map(un).collect()
}

fn egal(a: &Value, b: &Value, quoi: &str) {
    if a == b {
        return;
    }
    if let (Value::Object(x), Value::Object(y)) = (a, b) {
        for (k, v) in x {
            egal(v, y.get(k).unwrap_or(&Value::Null), &format!("{quoi} / {k}"));
        }
    }
    panic!("{quoi}\n  ancien : {a}\n  nouveau : {b}");
}

fn memes_fichiers(a: &Dossier, b: &Dossier, connus: &str, quoi: &str) {
    let (a, b) = (a.contenu(connus), b.contenu(connus));
    assert_eq!(a.iter().map(|x| &x.0).collect::<Vec<_>>(), b.iter().map(|x| &x.0).collect::<Vec<_>>(), "{quoi}");
    for ((nom, x), (_, y)) in a.iter().zip(&b) {
        if let Some((i, (l, m))) = x.lines().zip(y.lines()).enumerate().find(|(_, (l, m))| l != m) {
            panic!("{quoi} : {nom}, ligne {}\n  ancien : {l}\n  nouveau : {m}", i + 1);
        }
        assert_eq!(x, y, "{quoi} : {nom}");
    }
}

#[test]
fn memes_donnees_dans_les_deux_sens() {
    let tours = std::env::var("SMOKY_BUDGET_TOURS").ok().and_then(|t| t.parse().ok()).unwrap_or(60);
    let mut py = Ancien::nouveau();
    for graine in 1..=tours {
        let quoi = |q: &str| format!("graine {graine}, {q}");
        let mut h = Hasard(graine * 7919 + 1);
        let origine = Dossier::nouveau("origine");
        py.demander(json!({"faire": "creer", "dossier": origine.0, "graine": graine}));
        egal(&py.demander(json!({"faire": "calculs", "dossier": origine.0})), &calculs(&ouvrir(&origine)), &quoi("lecture"));
        let connus: String = origine.contenu("").iter().map(|(f, _)| fs::read_to_string(origine.0.join(f)).unwrap()).collect();

        // relu puis réécrit : les mêmes octets
        let (a, b) = (origine.copie("a"), origine.copie("b"));
        py.demander(json!({"faire": "reecrire", "dossier": a.0}));
        ouvrir(&b).enregistrer().unwrap();
        memes_fichiers(&a, &b, &connus, &quoi("réécriture"));

        // deux fenêtres ouvertes en même temps, les mêmes gestes dans chacune, enregistrées l'une après l'autre
        let mut nous = [ouvrir(&b), ouvrir(&b)];
        for nom in 0..2 {
            py.demander(json!({"faire": "ouvrir", "nom": nom, "dossier": a.0}));
        }
        for tour in 0..4 {
            for (nom, moi) in nous.iter_mut().enumerate() {
                let n = 1 + h.n(8);
                let actions = actions(&mut h, n);
                let eux = py.demander(json!({"faire": "agir", "nom": nom, "actions": actions}));
                assert_eq!(eux, agir(moi, &actions), "{} : {actions}", quoi("gestes"));
            }
            for (nom, moi) in nous.iter_mut().enumerate() {
                py.demander(json!({"faire": "enregistrer", "nom": nom}));
                moi.enregistrer().unwrap();
                memes_fichiers(&a, &b, &connus, &quoi(&format!("fusion {tour}, fenêtre {nom}")));
            }
        }
        // chacun relit ce que l'autre a écrit
        egal(&py.demander(json!({"faire": "calculs", "dossier": b.0})), &calculs(&ouvrir(&b)), &quoi("relecture"));
        egal(&py.demander(json!({"faire": "calculs", "dossier": a.0})), &calculs(&ouvrir(&a)), &quoi("relecture de l'ancien"));
    }
}

#[test]
fn memes_lectures_de_textes_et_de_nombres() {
    let mut py = Ancien::nouveau();
    let mut h = Hasard(42);
    let mut textes: Vec<String> = [
        "", " ", "0", "0,00 €", "-0", "− 12,5 €", "12.", ".5", "1 200", "1\u{202f}200,5", "€", "-", "--5", "5-", "1,234", "12,50€", "2027-06", "2027-6", "06/2027",
        "13/2027", "1999-01", "31/02/2026", "29/02/28", "3.12", "3/12", "3/12/026", "2026-12-03", "2026-02-30", "3/12/26", "00/01/2026", "1/1/0026", "0,5", "00012",
    ]
    .map(String::from)
    .to_vec();
    for _ in 0..20_000 {
        let n = 1 + h.n(9);
        textes.push((0..n).map(|_| *h.un(&['0', '1', '2', '3', '9', '-', '−', '/', '.', ',', ' ', '€', '\u{202f}', 'x'])).collect());
    }
    let nous: Vec<Value> = textes.iter().map(|t| json!([lire_montant(t), lire_signe(t), lire_mois(t), lire_jour(t, 2026)])).collect();
    let eux = py.demander(json!({"faire": "textes", "liste": textes}));
    for ((t, a), b) in textes.iter().zip(eux.as_array().unwrap()).zip(&nous) {
        assert_eq!(a, b, "« {t} »");
    }

    let mut nombres = vec![0, 1, -1, 99, 100, 99_999, 100_000, -100_000_000];
    nombres.extend((0..20_000).map(|i| (h.n(10u64.pow(2 + (i % 11) as u32)) as i64) * if h.n(2) == 0 { 1 } else { -1 }));
    let nous: Vec<Value> = nombres.iter().map(|n| json!([euros(*n), euros_signe(*n), euros_ronds(*n), echelle(n.abs())])).collect();
    let eux = py.demander(json!({"faire": "nombres", "liste": nombres}));
    for ((n, a), b) in nombres.iter().zip(eux.as_array().unwrap()).zip(&nous) {
        assert_eq!(a, b, "{n}");
    }

    let listes: Vec<Vec<i64>> = (0..5000).map(|_| (0..h.n(9)).map(|_| h.n(50_000) as i64 * (h.n(3) as i64)).collect()).collect();
    let nous: Vec<Vec<i64>> = listes.iter().map(|l| parts(l)).collect();
    assert_eq!(py.demander(json!({"faire": "parts", "liste": listes})), json!(nous));
}
