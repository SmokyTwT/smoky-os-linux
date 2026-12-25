//! Ce que la barre écrit, d'après l'état de smokyd et l'heure. Fonctions pures : mêmes textes que la barre de Plasma (org.smoky.mode).

use smokyd::json::Val;
use smoky_socle::temps::Jour;
use std::path::{Path, PathBuf};

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Mode {
    pub nom: String,
    pub beast: bool,
    pub avis: &'static str,
    /// information, pas alerte
    pub avis_calme: bool,
    pub mesure: String,
    pub batterie: String,
    pub batterie_basse: bool,
}

pub fn dossier_smokyd() -> PathBuf {
    std::env::var_os("SMOKY_RUN_DIR").map_or_else(|| smokyd::RUN_DIR.into(), PathBuf::from)
}

pub fn lire_etat() -> Option<Val> {
    let t = std::fs::read_to_string(dossier_smokyd().join("state.json")).ok()?;
    smokyd::json::lire(&t).filter(|v| matches!(v, Val::Objet(o) if !o.is_empty()))
}

fn duree(minutes: f64) -> String {
    let m = minutes as u64;
    format!("{} h {:02}", m / 60, m % 60)
}

/// `carte` : réponse de « smokyctl carte », demandée en BEAST seulement.
pub fn mode(etat: Option<&Val>, carte: Option<&Val>, secours: Option<(f64, bool)>) -> Mode {
    let texte = |c: &str| etat.and_then(|e| e.get(c)).and_then(Val::texte);
    let nombre = |v: Option<&Val>, c: &str| v.and_then(|e| e.get(c)).and_then(Val::nombre);
    let nom = texte("mode").filter(|m| !m.is_empty()).unwrap_or("SMOKY").chars().take(12).collect::<String>();
    let beast = nom == "BEAST";
    let hint = texte("hint").unwrap_or("");
    let mesure = if beast {
        let veille = carte.and_then(|c| c.get("veille")).is_some_and(Val::vrai);
        match (veille, nombre(carte, "temp"), nombre(carte, "power")) {
            (true, ..) => "GPU en veille".into(),
            (_, Some(t), Some(w)) => format!("GPU {t:.0} °C · {w:.0} W"),
            (_, Some(t), None) => format!("GPU {t:.0} °C"),
            _ => String::new(),
        }
    } else {
        nombre(etat, "cpu_temp_c").map_or_else(String::new, |t| format!("CPU {t:.0} °C"))
    };
    let bat = etat.and_then(|e| e.get("battery"));
    let secteur = etat.and_then(|e| e.get("on_ac")).is_some_and(Val::vrai);
    // smokyd arrêté : la batterie reste lue dans le noyau, une fois par minute
    let niveau = nombre(bat, "percent").map(|p| (p, secteur)).or(secours);
    let batterie = match (niveau, nombre(bat, "minutes_left").filter(|m| *m >= 1.0)) {
        (Some((p, true)), _) => format!("Secteur · {p:.0} %"),
        (Some((p, false)), Some(m)) => format!("{p:.0} % · {}", duree(m)),
        (Some((p, false)), None) => format!("{p:.0} %"),
        (None, _) => String::new(),
    };
    Mode {
        nom,
        beast,
        avis: match hint {
            "xg_detected" => "XG branché",
            "beast_released" => "BEAST arrêté",
            "xg_enabled_but_absent" => "XG absent",
            _ => "",
        },
        avis_calme: hint == "beast_released",
        mesure,
        batterie,
        batterie_basse: niveau.is_some_and(|(p, s)| !s && p <= 15.0),
    }
}

/// (pourcentage, chargeur branché) lus dans le noyau.
pub fn batterie_noyau(racine: &Path) -> Option<(f64, bool)> {
    let lit = |p: PathBuf| std::fs::read_to_string(p).ok().map(|t| t.trim().to_string());
    let (mut pct, mut secteur) = (None, false);
    for d in std::fs::read_dir(racine).ok()?.flatten().map(|e| e.path()) {
        match lit(d.join("type")).as_deref() {
            // « Device » : batterie d'un stylet ou d'une souris
            Some("Battery") if lit(d.join("scope")).as_deref() != Some("Device") => {
                pct = pct.or(lit(d.join("capacity")).and_then(|c| c.parse().ok()));
            }
            Some("Mains") => secteur |= lit(d.join("online")).as_deref() == Some("1"),
            _ => {}
        }
    }
    pct.map(|p| (p, secteur))
}

/// « jeu. 24 déc. 17:05 »
pub fn heure(local: i64) -> String {
    const JOURS: [&str; 7] = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."];
    const MOIS: [&str; 12] = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
    let (j, s) = (Jour::de_1970(local.div_euclid(86_400)), local.rem_euclid(86_400));
    format!("{} {} {} {:02}:{:02}", JOURS[j.semaine()], j.jour, MOIS[j.mois as usize - 1], s / 3600, s / 60 % 60)
}

pub fn heure_du_pc() -> String {
    let m = smoky_socle::temps::maintenant();
    heure(m as i64 + smoky_socle::temps::decalage_local(m).unwrap_or(0))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lu(t: &str) -> Option<Val> {
        smokyd::json::lire(t)
    }

    #[test]
    fn textes_de_la_barre() {
        let e = lu(r#"{"mode":"SILENT","cpu_temp_c":46.4,"on_ac":false,"battery":{"percent":78,"minutes_left":400}}"#);
        let m = mode(e.as_ref(), None, None);
        assert_eq!((m.nom.as_str(), m.mesure.as_str(), m.batterie.as_str()), ("SILENT", "CPU 46 °C", "78 % · 6 h 40"));
        let e = lu(r#"{"mode":"BEAST","on_ac":true,"hint":"xg_detected","battery":{"percent":60,"minutes_left":null}}"#);
        let m = mode(e.as_ref(), lu(r#"{"temp":62,"power":148.4}"#).as_ref(), None);
        assert_eq!((m.beast, m.avis, m.mesure.as_str(), m.batterie.as_str()), (true, "XG branché", "GPU 62 °C · 148 W", "Secteur · 60 %"));
        assert_eq!(mode(e.as_ref(), lu(r#"{"veille":true}"#).as_ref(), None).mesure, "GPU en veille");
        // smokyd absent, ou état illisible : rien d'inventé
        let m = mode(None, None, Some((12.0, false)));
        assert_eq!((m.nom.as_str(), m.batterie.as_str(), m.batterie_basse, m.mesure.as_str()), ("SMOKY", "12 %", true, ""));
        assert_eq!(mode(lu("[1]").as_ref(), None, None).batterie, "");
    }

    #[test]
    fn date_en_francais() {
        assert_eq!(heure(0), "jeu. 1 janv. 00:00");
        assert_eq!(heure(Jour::lire("2026-12-24").unwrap().depuis_1970() * 86_400 + 17 * 3600 + 5 * 60 + 59), "jeu. 24 déc. 17:05");
    }
}
