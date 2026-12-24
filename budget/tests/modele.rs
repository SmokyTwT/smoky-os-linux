//! Ce que le nouveau modèle ajoute à l'ancien : rien d'inconnu n'est perdu, rien d'abîmé n'est écrasé.

use serde_json::{Value, json};
use smoky_budget::modele::*;
use smoky_socle::temps::Jour;
use std::fs;
use std::path::PathBuf;

struct Dossier(PathBuf);

impl Dossier {
    fn nouveau(nom: &str) -> Self {
        let d = std::env::temp_dir().join(format!("smoky-modele-{}-{nom}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        Dossier(d)
    }
    fn budget(&self) -> Budget {
        let mut b = Budget::charger(self.0.clone());
        b.jour = Jour::lire("2026-12-08");
        b
    }
    fn lire(&self, f: &str) -> Value {
        serde_json::from_slice(&fs::read(self.0.join(f)).unwrap()).unwrap()
    }
    fn ecrire(&self, f: &str, v: impl ToString) {
        fs::write(self.0.join(f), v.to_string()).unwrap();
    }
    fn abimes(&self) -> Vec<String> {
        let mut l: Vec<String> = fs::read_dir(&self.0).unwrap().map(|f| f.unwrap()).filter(|f| f.file_name().to_string_lossy().contains(".abime-")).map(|f| fs::read_to_string(f.path()).unwrap()).collect();
        l.sort();
        l
    }
}

impl Drop for Dossier {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// Une version plus récente a ajouté des clés partout, et un élément de chaque liste est abîmé.
#[test]
fn rien_d_inconnu_n_est_perdu() {
    let d = Dossier::nouveau("inconnu");
    let ecrits = [
        ("budget.json", json!({"format": 2, "neuf": [1, {"a": null}],
            "operations": [{"id": "o1", "date": "2026-12-01", "amount": 1250, "kind": "depense", "category": "Courses", "label": "", "recurring": "f1", "photo": "ticket.jpg"}],
            "recurring": [{"id": "f1", "label": "Loyer", "amount": 100, "kind": "depense", "category": "Loyer", "day": 1, "start": "2026-12", "end": "", "indice": 1.5}],
            "budgets": {"Courses": 5000, "Jardin": 100}})),
        ("epargne.json", json!({"format": 1, "goals": [
            {"id": "g1", "name": "Vélo", "target": 9000, "deadline": "", "created": "", "deposits": [{"id": "v1", "date": "2026-12-01", "amount": 500, "source": "job"}], "image": "velo"},
            {"id": "g2", "name": "Sans montant"}]})),
        ("comptes.json", json!({"format": 1, "accounts": [{"id": "principal", "name": "Courant", "initial": 0, "created": "", "banque": "X"},
                {"id": "a1", "name": "Livret", "initial": 10, "created": "", "taux": 3}, {"id": "a2", "name": "Cassé", "initial": "beaucoup"}],
            "operations": {"o1": "a2"}, "recurring": {}, "transfers": [
                {"id": "t1", "date": "2026-12-02", "amount": 5, "source": "principal", "dest": "a1", "label": "", "motif": "x"},
                {"id": "t2", "date": "2026-12-02", "amount": 7, "source": "principal", "dest": "a2", "label": ""}], "last": "a1", "ordre": ["a1"]})),
    ];
    for (f, v) in &ecrits {
        d.ecrire(f, v);
    }
    let mut b = d.budget();
    assert!(!b.perdu);
    assert_eq!((b.operations.len(), b.objectifs.len(), b.comptes.len(), b.virements.len()), (1, 1, 2, 1));
    b.enregistrer().unwrap();
    for (f, v) in &ecrits {
        assert_eq!(&d.lire(f), v, "{f}");
    }
    // une correction ne touche que ce qu'elle corrige
    b.corriger("o1", DEPENSE, 99, "Sorties", "ciné", "2026-12-03", PRINCIPAL).unwrap();
    b.verser("g1", 100).unwrap();
    b.enregistrer().unwrap();
    assert_eq!(d.lire("budget.json")["operations"][0]["photo"], "ticket.jpg");
    assert_eq!(d.lire("epargne.json")["goals"][0]["deposits"][0]["source"], "job");
    // et une autre fenêtre, ouverte avant, ne les efface pas non plus
    let mut autre = d.budget();
    b.ajouter(DEPENSE, 1, "Autre", "", "2026-12-04", PRINCIPAL).unwrap();
    b.enregistrer().unwrap();
    autre.ajouter(DEPENSE, 2, "Autre", "", "2026-12-04", PRINCIPAL).unwrap();
    autre.enregistrer().unwrap();
    let fin = d.lire("budget.json");
    assert_eq!((fin["operations"].as_array().unwrap().len(), &fin["neuf"]), (3, &json!([1, {"a": null}])));
    assert_eq!(d.lire("comptes.json")["ordre"], json!(["a1"]));
}

#[test]
fn un_fichier_abime_est_garde_a_cote() {
    let d = Dossier::nouveau("abime");
    let mut b = d.budget();
    b.ajouter(DEPENSE, 1250, "Courses", "Leclerc", "2026-12-01", PRINCIPAL).unwrap();
    b.enregistrer().unwrap();
    b.ajouter(DEPENSE, 300, "Courses", "Pain", "2026-12-02", PRINCIPAL).unwrap();
    b.enregistrer().unwrap();
    // coupure : la copie de secours prend le relais, le fichier abîmé reste à côté
    d.ecrire("budget.json", "{\"operations\": [{\"id\"");
    let mut b = d.budget();
    assert_eq!((b.operations.len(), b.perdu), (1, false));
    b.enregistrer().unwrap();
    assert_eq!(d.abimes(), ["{\"operations\": [{\"id\""]);
    assert_eq!(d.budget().operations.len(), 1);
    // les deux illisibles : on le dit, et rien n'est effacé
    d.ecrire("budget.json", "[]");
    d.ecrire("budget.json.bak", json!({"operations": [{"id": "x"}]}));
    let mut b = d.budget();
    assert!(b.perdu && b.operations.is_empty());
    b.enregistrer().unwrap();
    assert_eq!(d.abimes().len(), 3);
    // devenu illisible pendant que la fenêtre est ouverte : notre version reste
    b.ajouter(DEPENSE, 5, "Autre", "", "2026-12-02", PRINCIPAL).unwrap();
    b.enregistrer().unwrap();
    d.ecrire("comptes.json", json!({"accounts": "tous"}));
    b.enregistrer().unwrap();
    assert_eq!(d.budget().operations.len(), 1);
    assert_eq!(d.abimes().len(), 4);
}

#[test]
fn ecriture_privee_et_disque_en_panne() {
    use std::os::unix::fs::PermissionsExt;
    let d = Dossier::nouveau("disque");
    let mut b = d.budget();
    b.ajouter(DEPENSE, 5, "Autre", "", "2026-12-02", PRINCIPAL).unwrap();
    b.enregistrer().unwrap();
    for f in ["budget.json", "comptes.json", "epargne.json", "budget.lock"] {
        assert_eq!(fs::metadata(d.0.join(f)).unwrap().permissions().mode() & 0o777, 0o600, "{f}");
    }
    assert!(!d.0.join("fixes.json").exists());
    // écriture impossible (un dossier à la place du provisoire) : l'erreur remonte, l'ancien fichier est intact
    let avant = fs::read(d.0.join("budget.json")).unwrap();
    fs::create_dir(d.0.join("budget.json.tmp")).unwrap();
    b.ajouter(DEPENSE, 6, "Autre", "", "2026-12-03", PRINCIPAL).unwrap();
    assert!(b.enregistrer().is_err());
    assert_eq!(fs::read(d.0.join("budget.json")).unwrap(), avant);
    fs::remove_dir(d.0.join("budget.json.tmp")).unwrap();
    b.enregistrer().unwrap();
    assert_eq!(d.budget().operations.len(), 2);
}

#[test]
fn horloge_fausse_et_cellules() {
    let d = Dossier::nouveau("horloge");
    let mut b = d.budget();
    b.ajouter_fixe("Loyer", 100, DEPENSE, "Loyer", 1, PRINCIPAL).unwrap();
    b.jour = Jour::lire("2099-01-02");
    assert_eq!(b.appliquer_fixes(), 0);
    b.jour = Jour::lire("2027-02-01");
    assert_eq!(b.appliquer_fixes(), 3);
    assert_eq!(b.appliquer_fixes(), 0);
    let fevrier = b.operations.last().unwrap().id.clone();
    assert!(b.supprimer(&fevrier));
    assert_eq!(b.appliquer_fixes(), 0, "supprimée : elle ne revient pas");
    b.ajouter(DEPENSE, 5, "Autre", "=SOMME(A1)", "2027-02-01", PRINCIPAL).unwrap();
    assert!(b.csv(Some("2027-02"), false).contains(";'=SOMME(A1);-0,05;"));
}
