//! Choix de l'utilisateur dans SMOKY Helper, gardés d'un démarrage à l'autre
//! dans /etc/smoky/helper.conf (écrit uniquement par smokyd, en root).

use crate::asus::{FanPreset, GpuMode};
use crate::Mode;
use std::fs;
use std::path::Path;

pub const SETTINGS_FILE: &str = "/etc/smoky/helper.conf";

#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    /// None = automatique (SILENT sur batterie, SECTEUR sur secteur, BEAST avec le XG Mobile).
    pub profile: Option<Mode>,
    /// Mode graphique voulu ; appliqué au prochain démarrage s'il diffère de l'actuel.
    pub gpu: Option<GpuMode>,
    /// Limite de charge de la batterie en %, réappliquée à chaque démarrage.
    pub charge: Option<u8>,
    pub fans: FanPreset,
    /// Rétroéclairage du clavier (0 à 3) choisi dans Helper ; réappliqué quand le clavier apparaît (v1.15).
    /// Retour arrière ostree : un smokyd plus ancien ignore la ligne `clavier=` (testé, tests/retour_arriere.rs).
    pub clavier: Option<u8>,
}

impl Default for Settings {
    fn default() -> Self {
        Settings { profile: None, gpu: None, charge: None, fans: FanPreset::Auto, clavier: None }
    }
}

impl Settings {
    pub fn parse(text: &str) -> Settings {
        let mut s = Settings::default();
        for line in text.lines() {
            let line = line.trim();
            if line.starts_with('#') {
                continue;
            }
            let Some((k, v)) = line.split_once('=') else { continue };
            let v = v.trim();
            match k.trim() {
                "profile" => s.profile = Mode::parse(v),
                "gpu" => s.gpu = GpuMode::parse(v),
                "charge" => s.charge = v.parse::<u8>().ok().filter(|c| (20..=100).contains(c)),
                "fans" => s.fans = FanPreset::parse(v).unwrap_or(FanPreset::Auto),
                "clavier" => s.clavier = v.parse::<u8>().ok().filter(|n| *n <= crate::clavier::NIVEAU_MAX),
                _ => {}
            }
        }
        s
    }

    pub fn to_text(&self) -> String {
        format!(
            "# SMOKY Helper — choix enregistrés (modifiés par la fenêtre SMOKY Helper ou smokyctl)\n\
profile={}\ngpu={}\ncharge={}\nfans={}\nclavier={}\n",
            self.profile.map(|m| m.name().to_lowercase()).unwrap_or_else(|| "auto".into()),
            self.gpu.map(|g| g.name()).unwrap_or(""),
            self.charge.map(|c| c.to_string()).unwrap_or_default(),
            self.fans.name(),
            self.clavier.map(|n| n.to_string()).unwrap_or_default()
        )
    }

    pub fn load(path: &Path) -> Settings {
        fs::read_to_string(path).map(|t| Settings::parse(&t)).unwrap_or_default()
    }

    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(dir) = path.parent() {
            fs::create_dir_all(dir)?;
        }
        crate::write_atomic(path, &self.to_text())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aller_retour() {
        let s = Settings {
            profile: Some(Mode::Beast),
            gpu: Some(GpuMode::Eco),
            charge: Some(80),
            fans: FanPreset::Silencieux,
            clavier: Some(2),
        };
        assert_eq!(Settings::parse(&s.to_text()), s);
        assert_eq!(Settings::parse(&Settings::default().to_text()), Settings::default());
    }

    #[test]
    fn valeurs_invalides_ignorees() {
        let s = Settings::parse("profile=turbo\ngpu=??\ncharge=5\nfans=bruyant\nclavier=4\n");
        assert_eq!(s, Settings::default());
        assert_eq!(Settings::parse("clavier=-1\n").clavier, None);
        assert_eq!(Settings::parse("clavier=\n").clavier, None);
        assert_eq!(Settings::parse("clavier=0\n").clavier, Some(0));
    }

    #[test]
    fn fichier_d_une_version_d_avant_le_clavier() {
        // écrit par smokyd v1.12 (sans « clavier= ») : relu à l'identique, rien de choisi pour le clavier
        let s = Settings::parse("# SMOKY Helper\nprofile=auto\ngpu=standard\ncharge=60\nfans=auto\n");
        assert_eq!(s.charge, Some(60));
        assert_eq!(s.gpu, Some(GpuMode::Standard));
        assert_eq!(s.clavier, None);
        // et une clé d'une version future est ignorée de la même façon
        assert_eq!(Settings::parse("charge=80\naura=ff0000\n").charge, Some(80));
    }
}
