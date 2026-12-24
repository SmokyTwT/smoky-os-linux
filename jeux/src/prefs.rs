//! Choix de l'utilisateur dans SMOKY Jeux : `~/.config/smoky/jeux.json`, un fichier à part. Un fichier abîmé est gardé à côté
//! et l'appli repart de zéro : la bibliothèque, elle, est toujours relue chez les lanceurs.

use smokyd::json::{self, Val};
use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;

#[derive(Clone, Debug, PartialEq)]
pub struct Prefs {
    pub favoris: BTreeSet<String>,
    pub masques: BTreeSet<String>,
    /// Applis du menu ajoutées à la main (clé « menu:… »)
    pub ajoutes: BTreeSet<String>,
    /// Dernier lancement par SMOKY Jeux : Epic et le menu ne le notent pas
    pub lances: BTreeMap<String, u64>,
    pub rester_ouverte: bool,
    /// Où écrire ; `None` en démonstration
    chemin: Option<PathBuf>,
}

fn texte(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' | '\\' => o.extend(['\\', c]),
            c if c.is_control() => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o + "\""
}

impl Prefs {
    pub fn vides() -> Prefs {
        Prefs {
            favoris: Default::default(),
            masques: Default::default(),
            ajoutes: Default::default(),
            lances: Default::default(),
            rester_ouverte: false,
            chemin: None,
        }
    }

    pub fn lire(config: &std::path::Path) -> Prefs {
        let chemin = config.join("smoky/jeux.json");
        let mut p = Prefs { chemin: Some(chemin.clone()), ..Prefs::vides() };
        let Some(t) = crate::lire_texte(&chemin, 4 * 1024 * 1024) else { return p };
        let Some(v) = json::lire(&t).filter(|v| matches!(v, Val::Objet(_))) else {
            let _ = std::fs::rename(&chemin, chemin.with_extension("json.abime"));
            return p;
        };
        let liste = |c: &str| v.get(c).map(Val::liste).unwrap_or_default().iter().filter_map(Val::texte).map(String::from).collect();
        p.favoris = liste("favoris");
        p.masques = liste("masques");
        p.ajoutes = liste("ajoutes");
        p.rester_ouverte = v.get("rester_ouverte").is_some_and(Val::vrai);
        if let Some(Val::Objet(o)) = v.get("lances") {
            p.lances = o.iter().filter_map(|(k, n)| Some((k.clone(), n.nombre()?.max(0.0) as u64))).collect();
        }
        p
    }

    pub fn enregistrer(&self) -> std::io::Result<()> {
        let Some(chemin) = &self.chemin else { return Ok(()) };
        let liste = |s: &BTreeSet<String>| s.iter().map(|c| texte(c)).collect::<Vec<_>>().join(",");
        let lances: Vec<String> = self.lances.iter().map(|(k, n)| format!("{}:{n}", texte(k))).collect();
        let t = format!(
            "{{\"version\":1,\n\"rester_ouverte\":{},\n\"favoris\":[{}],\n\"masques\":[{}],\n\"ajoutes\":[{}],\n\"lances\":{{{}}}}}\n",
            self.rester_ouverte,
            liste(&self.favoris),
            liste(&self.masques),
            liste(&self.ajoutes),
            lances.join(",")
        );
        smoky_socle::fichiers::ecrire(chemin, t.as_bytes())
    }

    /// Ajoute, ou retire si la clé y est déjà. Rend vrai si elle y est maintenant.
    pub fn basculer(s: &mut BTreeSet<String>, cle: &str) -> bool {
        s.insert(cle.into()) || !s.remove(cle)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aller_retour_et_fichier_abime() {
        let d = std::env::temp_dir().join(format!("smoky-jeux-prefs-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        let mut p = Prefs::lire(&d);
        assert!(Prefs::basculer(&mut p.favoris, "menu:a\"b\\é") && !Prefs::basculer(&mut p.masques, "x") == false);
        assert!(!Prefs::basculer(&mut p.masques, "x"));
        p.lances.insert("epic:a:b".into(), 1_798_000_000);
        p.rester_ouverte = true;
        p.enregistrer().unwrap();
        assert_eq!(Prefs::lire(&d), p);
        std::fs::write(d.join("smoky/jeux.json"), "{\"favoris\":[").unwrap();
        assert!(Prefs::lire(&d).favoris.is_empty());
        assert!(d.join("smoky/jeux.json.abime").exists());
        std::fs::remove_dir_all(&d).unwrap();
    }
}
