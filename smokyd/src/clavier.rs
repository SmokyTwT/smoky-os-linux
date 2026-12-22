//! Rétroéclairage du clavier ASUS (comme la rangée « Keyboard » de G-Helper).
//!
//! Mesuré sur le Flow Z13 le 22 déc. (`clavier.txt`) : la LED `asus::kbd_backlight` (niveaux 0 à 3) vient de la
//! plateforme `asus-nb-wmi`. Elle est donc là même quand le clavier est détaché, et ne dit pas s'il est branché.
//! Sur un PC où elle dépend du clavier USB, elle disparaît avec lui : Helper cache alors le réglage.
//!
//! Sûreté (smokyd tourne en root) : on n'écrit QUE dans /sys/class/leds/<nom>/brightness, pour un nom de la liste
//! blanche (`asus::kbd_backlight`, ou `asus::kbd_backlight_<n>` quand le noyau en numérote plusieurs), jamais dans un
//! chemin reçu du socket. Le niveau est un entier de 0 à 3, et jamais au-dessus du `max_brightness` de la LED.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const LEDS: &str = "sys/class/leds";
const NOM: &str = "asus::kbd_backlight";
/// Niveau le plus haut accepté (le firmware ASUS en connaît 4 : éteint, faible, moyen, fort).
pub const NIVEAU_MAX: u8 = 3;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Clavier {
    /// Dossier de la LED principale (la première de la liste blanche, par ordre de nom).
    pub led: PathBuf,
    /// Niveau actuel lu dans `brightness` (0 = éteint).
    pub niveau: u8,
    /// Niveau maximal de la LED (`max_brightness`, de 1 à 3).
    pub max: u8,
}

/// Nom de LED autorisé : `asus::kbd_backlight` ou `asus::kbd_backlight_<chiffres>`, rien d'autre.
pub fn nom_autorise(nom: &str) -> bool {
    match nom.strip_prefix(NOM) {
        Some("") => true,
        Some(reste) => reste
            .strip_prefix('_')
            .is_some_and(|n| !n.is_empty() && n.len() <= 3 && n.bytes().all(|b| b.is_ascii_digit())),
        None => false,
    }
}

fn lire_u8(p: &Path) -> Option<u8> {
    fs::read_to_string(p).ok()?.trim().parse().ok()
}

/// LED de la liste blanche présentes, avec leur maximum (1 à 3), triées par nom.
fn leds(root: &Path) -> Vec<(PathBuf, u8)> {
    let mut v: Vec<(PathBuf, u8)> = fs::read_dir(root.join(LEDS))
        .map(|it| {
            it.filter_map(|e| e.ok())
                .filter(|e| e.file_name().to_str().is_some_and(nom_autorise))
                .filter_map(|e| {
                    let d = e.path();
                    let max = lire_u8(&d.join("max_brightness")).filter(|m| (1..=NIVEAU_MAX).contains(m))?;
                    d.join("brightness").exists().then_some((d, max))
                })
                .collect()
        })
        .unwrap_or_default();
    v.sort();
    v
}

/// Rétroéclairage du clavier, s'il est là (None : le noyau ne donne pas cette LED).
pub fn lire(root: &Path) -> Option<Clavier> {
    let (led, max) = leds(root).into_iter().next()?;
    let niveau = lire_u8(&led.join("brightness"))?.min(max);
    Some(Clavier { led, niveau, max })
}

/// Règle le niveau sur toutes les LED de la liste blanche (chacune plafonnée à son maximum).
/// Refuse un niveau au-dessus de 3 ou du maximum de la LED principale, et l'absence de clavier.
pub fn regler(root: &Path, niveau: u8) -> io::Result<()> {
    let toutes = leds(root);
    let Some(&(_, max)) = toutes.first() else {
        return Err(io::Error::new(io::ErrorKind::NotFound, "rétroéclairage du clavier absent : le noyau ne donne pas ce réglage"));
    };
    if niveau > max {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, format!("niveau entre 0 et {}", max)));
    }
    for (led, m) in toutes {
        fs::write(led.join("brightness"), niveau.min(m).to_string())?;
    }
    Ok(())
}

/// Niveau enregistré à réappliquer : seulement quand le clavier vient d'apparaître (démarrage de smokyd, clavier
/// rebranché) et qu'il n'est pas déjà à ce niveau. Jamais en continu : les touches du clavier et KDE gardent la main
/// entre deux branchements.
pub fn a_reappliquer(choix: Option<u8>, present_avant: bool, actuel: Option<&Clavier>) -> Option<u8> {
    let c = actuel?;
    let n = choix?;
    (!present_avant && n <= c.max && c.niveau != n).then_some(n)
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Fake(PathBuf);
    impl Fake {
        fn new(n: &str) -> Fake {
            let d = std::env::temp_dir().join(format!("smoky-clavier-{}-{}", n, std::process::id()));
            let _ = fs::remove_dir_all(&d);
            fs::create_dir_all(&d).unwrap();
            Fake(d)
        }
        fn led(&self, nom: &str, niveau: &str, max: &str) {
            let d = self.0.join(LEDS).join(nom);
            fs::create_dir_all(&d).unwrap();
            fs::write(d.join("brightness"), format!("{}\n", niveau)).unwrap();
            fs::write(d.join("max_brightness"), format!("{}\n", max)).unwrap();
        }
        fn niveau(&self, nom: &str) -> String {
            fs::read_to_string(self.0.join(LEDS).join(nom).join("brightness")).unwrap().trim().to_string()
        }
    }
    impl Drop for Fake {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn liste_blanche_des_noms() {
        assert!(nom_autorise("asus::kbd_backlight"));
        assert!(nom_autorise("asus::kbd_backlight_1"));
        for nom in ["asus::kbd_backlight_", "asus::kbd_backlight_x", "asus::kbd_backlight_1/../..", "input3::capslock",
                    "asus::kbd_backlight_1234", "platform::micmute", "asus::kbd_backlight-1", "../asus::kbd_backlight",
                    "Asus::kbd_backlight", "tpacpi::kbd_backlight"] {
            assert!(!nom_autorise(nom), "{}", nom);
        }
    }

    #[test]
    fn absent_rien_a_lire_ni_a_ecrire() {
        let f = Fake::new("absent");
        assert_eq!(lire(&f.0), None);
        assert_eq!(regler(&f.0, 1).unwrap_err().kind(), io::ErrorKind::NotFound);
        // d'autres LED (verr. maj., micro) ne sont jamais prises pour le clavier
        f.led("input3::capslock", "0", "1");
        f.led("platform::micmute", "0", "1");
        assert_eq!(lire(&f.0), None);
        assert!(regler(&f.0, 1).is_err());
        assert_eq!(f.niveau("input3::capslock"), "0");
    }

    #[test]
    fn lecture_et_reglage() {
        let f = Fake::new("regle");
        f.led("asus::kbd_backlight", "1", "3");
        let c = lire(&f.0).unwrap();
        assert_eq!((c.niveau, c.max), (1, 3));
        regler(&f.0, 3).unwrap();
        assert_eq!(f.niveau("asus::kbd_backlight"), "3");
        regler(&f.0, 0).unwrap();
        assert_eq!(lire(&f.0).unwrap().niveau, 0);
    }

    #[test]
    fn valeurs_hors_bornes_refusees() {
        let f = Fake::new("bornes");
        f.led("asus::kbd_backlight", "2", "3");
        assert_eq!(regler(&f.0, 4).unwrap_err().kind(), io::ErrorKind::InvalidInput);
        assert_eq!(f.niveau("asus::kbd_backlight"), "2");
        // LED à 1 niveau : 2 refusé
        let g = Fake::new("bornes1");
        g.led("asus::kbd_backlight", "0", "1");
        assert!(regler(&g.0, 2).is_err());
        regler(&g.0, 1).unwrap();
        assert_eq!(g.niveau("asus::kbd_backlight"), "1");
    }

    #[test]
    fn led_au_maximum_bizarre_ignoree() {
        // un maximum hors 1..=3 (0, 255, illisible) : ce n'est pas le rétroéclairage ASUS connu, on n'y touche pas
        let f = Fake::new("bizarre");
        f.led("asus::kbd_backlight", "0", "255");
        f.led("asus::kbd_backlight_1", "0", "0");
        assert_eq!(lire(&f.0), None);
        assert!(regler(&f.0, 1).is_err());
        assert_eq!(f.niveau("asus::kbd_backlight"), "0");
    }

    #[test]
    fn plusieurs_led_reglees_ensemble() {
        let f = Fake::new("deux");
        f.led("asus::kbd_backlight_1", "0", "1");
        f.led("asus::kbd_backlight", "0", "3");
        assert_eq!(lire(&f.0).unwrap().max, 3); // la principale : par ordre de nom
        regler(&f.0, 2).unwrap();
        assert_eq!(f.niveau("asus::kbd_backlight"), "2");
        assert_eq!(f.niveau("asus::kbd_backlight_1"), "1"); // plafonnée à son maximum
    }

    #[test]
    fn reapplique_seulement_a_l_apparition() {
        let c = Clavier { led: PathBuf::new(), niveau: 0, max: 3 };
        assert_eq!(a_reappliquer(Some(2), false, Some(&c)), Some(2));  // démarrage ou clavier rebranché
        assert_eq!(a_reappliquer(Some(2), true, Some(&c)), None);      // déjà là : Fn / KDE gardent la main
        assert_eq!(a_reappliquer(None, false, Some(&c)), None);        // jamais choisi dans Helper
        assert_eq!(a_reappliquer(Some(2), false, None), None);         // clavier détaché
        assert_eq!(a_reappliquer(Some(0), false, Some(&c)), None);     // déjà au bon niveau
        let petit = Clavier { led: PathBuf::new(), niveau: 0, max: 1 };
        assert_eq!(a_reappliquer(Some(3), false, Some(&petit)), None); // autre clavier, moins de niveaux
    }
}
