//! État de la machine publié par smokyd. Seul ce fichier est lu : aucune question à la carte NVIDIA, qui peut dormir.

use crate::Lieux;
use smokyd::json::{self, Val};

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Etat {
    pub mode: String,
    pub carte: String,
    pub alimentation: String,
    pub temperature: String,
    /// Nom du jeu en cours, reconnu par smokyd
    pub jeu: Option<String>,
    /// RTX 3050 Ti coupée et XG Mobile absent : un jeu tournerait sur la puce Intel
    pub sans_rtx: bool,
    pub batterie: bool,
}

pub fn lire(l: &Lieux) -> Etat {
    crate::lire_texte(&l.smokyd.join("state.json"), 256 * 1024).and_then(|t| json::lire(&t)).map(|v| depuis(&v)).unwrap_or_default()
}

fn depuis(v: &Val) -> Etat {
    let vrai = |c: &str| v.get(c).is_some_and(Val::vrai);
    let helper = v.get("helper");
    let gpu = helper.and_then(|h| h.get("gpu_current")).and_then(Val::texte).unwrap_or_default();
    let xg = vrai("egpu_enabled") || gpu == "xg";
    let sans_rtx = !xg && (vrai("dgpu_disabled") || gpu == "eco");
    let secteur = vrai("on_ac");
    let pourcent = v.get("battery").and_then(|b| b.get("percent")).and_then(Val::nombre);
    let pourcent = pourcent.map(|p| format!(" {p:.0} %")).unwrap_or_default();
    let partie = v.get("game").filter(|g| g.get("active").is_some_and(Val::vrai));
    Etat {
        mode: crate::modele::propre(v.get("mode").and_then(Val::texte).unwrap_or_default()),
        carte: match () {
            _ if xg => "RTX 3080 (XG Mobile)",
            _ if sans_rtx => "Puce Intel, RTX coupée",
            _ if gpu.is_empty() => "",
            _ => "RTX 3050 Ti",
        }
        .into(),
        alimentation: if secteur { format!("Secteur{pourcent}") } else { format!("Batterie{pourcent}") },
        temperature: v.get("cpu_temp_c").and_then(Val::nombre).map(|t| format!("{t:.0} °C")).unwrap_or_default(),
        jeu: partie.map(|g| crate::modele::propre(g.get("name").and_then(Val::texte).unwrap_or("Un jeu"))),
        sans_rtx,
        batterie: !secteur,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn etats() {
        let e = |t: &str| depuis(&json::lire(t).unwrap());
        let a = e(r#"{"mode":"BEAST","on_ac":true,"battery":{"percent":59},"egpu_enabled":true,"dgpu_disabled":true,"cpu_temp_c":71,"game":{"active":true,"name":"Hades II"},"helper":{"gpu_current":"xg"}}"#);
        assert_eq!((a.carte.as_str(), a.alimentation.as_str(), a.jeu.as_deref(), a.sans_rtx), ("RTX 3080 (XG Mobile)", "Secteur 59 %", Some("Hades II"), false));
        let b = e(r#"{"mode":"SILENT","on_ac":false,"battery":null,"egpu_enabled":null,"dgpu_disabled":true,"game":{"active":false,"name":null}}"#);
        assert!(b.sans_rtx && b.batterie && b.jeu.is_none() && b.alimentation == "Batterie" && b.temperature.is_empty());
        assert_eq!(e(r#"{"helper":{"gpu_current":"standard"},"on_ac":true}"#).carte, "RTX 3050 Ti");
        assert_eq!(e("[]").carte, "");
    }
}
