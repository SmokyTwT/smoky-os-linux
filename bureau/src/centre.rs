//! Centre de contrôle : ce que montrent ses tuiles, d'après `smokyctl centre etat`. Mêmes textes que celui de la barre de Plasma.

use crate::EtatTuile;
use smokyd::json::Val;
use std::process::{Command, Stdio};

/// Ce que fait le toucher d'une tuile de réglage : arguments de `smokyctl centre`.
pub fn ordre(cle: &str, etat: Option<&Val>) -> Option<Vec<String>> {
    let v = |a: &str, b: &str| etat.and_then(|e| e.get(a)).and_then(|x| x.get(b));
    let mots = |a: &str, b: &str| Some(vec![a.to_string(), b.to_string()]);
    match cle {
        "bt" => mots("bt", if v("bt", "on").is_some_and(Val::vrai) { "off" } else { "on" }),
        "hz" => {
            let taux: Vec<f64> = v("screen", "rates").map(|r| r.liste().iter().filter_map(Val::nombre).collect()).unwrap_or_default();
            let (bas, haut) = (*taux.first()?, *taux.last()?);
            let suivant = if v("screen", "hz").and_then(Val::nombre)? >= 100.0 { bas } else { haut };
            (bas != haut).then(|| vec!["hz".into(), format!("{suivant:.0}")])
        }
        "tourner" => Some(vec!["tourner".into()]),
        _ => None,
    }
}

/// `en_cours` : une action tourne pour cette tuile.
pub fn tuile(cle: &str, etat: Option<&Val>, en_cours: bool) -> EtatTuile {
    let objet = etat.and_then(|e| e.get(match cle { "hz" | "tourner" => "screen", x => x }));
    let v = |c: &str| objet.and_then(|o| o.get(c));
    let texte = |c: &str| v(c).and_then(Val::texte).unwrap_or("").to_string();
    let present = v("present").is_some_and(Val::vrai);
    let on = v("on").is_some_and(Val::vrai);
    let hz = v("hz").and_then(Val::nombre).unwrap_or(0.0);
    let ou = |t: String, sinon: &str| if t.is_empty() { sinon.to_string() } else { t };
    let detail = match cle {
        _ if en_cours => "en cours…".into(),
        _ if etat.is_none() => "…".into(),
        _ if !present => ou(texte("raison"), "indisponible"),
        "wifi" if on => ou(texte("ssid"), "aucun réseau"),
        "bt" if on => ou(texte("device"), "aucun appareil"),
        "hz" => format!("{hz:.0} Hz · {}", if ordre("hz", etat).is_none() { "fixe" } else if hz >= 100.0 { "fluide" } else { "économie" }),
        "tourner" => ou(texte("orientation"), "paysage"),
        _ => "désactivé".into(),
    };
    EtatTuile { present: present && !en_cours, allume: present && if cle == "hz" { hz >= 100.0 } else { on }, detail: crate::avis::propre(&detail, 60).replace('\n', " ").into() }
}

pub fn lire() -> Option<Val> {
    smokyd::json::lire(&smokyd::centre::etat())
}

/// Phrase à montrer si l'action a été refusée.
pub fn agir(args: &[String]) -> Option<String> {
    let (dit, code) = smokyd::centre::commande(args);
    (code != 0).then(|| dit.trim().strip_prefix("err ").unwrap_or("Réglage impossible").to_string())
}

/// `smokyctl profil …` : smokyd répond en quelques secondes au plus.
pub fn choisir_profil(p: &str) -> Option<String> {
    match Command::new("smokyctl").args(["profil", p]).stdin(Stdio::null()).stdout(Stdio::null()).output() {
        Ok(r) if r.status.success() => None,
        Ok(r) => Some(format!("Mode SMOKY : {}", crate::avis::propre(&String::from_utf8_lossy(&r.stderr), 160))),
        Err(_) => Some("Mode SMOKY : smokyctl est introuvable".into()),
    }
}

/// Une glissière en mouvement : une commande à la fois, seule la dernière valeur compte.
#[derive(Default)]
pub struct Glissiere {
    occupee: bool,
    suivante: Option<i32>,
}

impl Glissiere {
    /// La valeur à envoyer tout de suite.
    pub fn bouger(&mut self, v: i32) -> Option<i32> {
        if std::mem::replace(&mut self.occupee, true) {
            self.suivante = Some(v);
            return None;
        }
        Some(v)
    }
    /// La commande a fini ; la valeur à envoyer ensuite.
    pub fn finie(&mut self) -> Option<i32> {
        let s = self.suivante.take();
        self.occupee = s.is_some();
        s
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tuiles() {
        let e = smokyd::json::lire(r#"{"wifi":{"present":true,"on":true,"ssid":""},"bt":{"present":false,"raison":"non installé"},
            "screen":{"present":true,"hz":120,"rates":[60,120],"orientation":"portrait"}}"#);
        let t = |c: &str| { let t = tuile(c, e.as_ref(), false); (t.present, t.allume, t.detail.to_string()) };
        assert_eq!(t("wifi"), (true, true, "aucun réseau".into()));
        assert_eq!(t("bt"), (false, false, "non installé".into()));
        assert_eq!(t("hz"), (true, true, "120 Hz · fluide".into()));
        assert_eq!(t("tourner"), (true, false, "portrait".into()));
        assert_eq!(ordre("hz", e.as_ref()), Some(vec!["hz".into(), "60".into()]));
        assert_eq!(ordre("bt", e.as_ref()), Some(vec!["bt".into(), "on".into()]));
        assert_eq!(tuile("wifi", None, false).detail, "…");
        assert_eq!(tuile("wifi", e.as_ref(), true).detail, "en cours…");
        assert_eq!(ordre("hz", smokyd::json::lire(r#"{"screen":{"present":true,"hz":60,"rates":[60]}}"#).as_ref()), None);
    }

    #[test]
    fn derniere_valeur_seulement() {
        let mut g = Glissiere::default();
        assert_eq!((g.bouger(1), g.bouger(2), g.bouger(3), g.finie(), g.finie(), g.bouger(4)), (Some(1), None, None, Some(3), None, Some(4)));
    }
}
