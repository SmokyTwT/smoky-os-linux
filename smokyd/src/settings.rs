//! Choix de l'utilisateur dans SMOKY Helper, gardés d'un démarrage à l'autre
//! dans /etc/smoky/helper.conf (écrit uniquement par smokyd, en root).

use crate::asus::{FanPreset, GpuMode};
use crate::Mode;
use std::fs;
use std::path::{Path, PathBuf};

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

/// Le texte contient-il au moins un de nos réglages ? (Non : fichier vidé, rempli de zéros ou d'un autre format.)
fn reconnu(text: &str) -> bool {
    text.lines()
        .filter_map(|l| l.split_once('='))
        .any(|(k, _)| matches!(k.trim(), "profile" | "gpu" | "charge" | "fans" | "clavier"))
}

/// « helper.conf » → « helper.conf.bak »
fn a_cote(path: &Path, suffixe: &str) -> PathBuf {
    let mut p = path.as_os_str().to_owned();
    p.push(suffixe);
    PathBuf::from(p)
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

    /// Fichier absent (jamais écrit, ou effacé exprès) : valeurs par défaut. Vidé, abîmé ou illisible : la copie
    /// `.bak` de l'enregistrement précédent. Un octet abîmé ne fait perdre que sa ligne.
    pub fn load(path: &Path) -> Settings {
        let texte = |p: &Path| fs::read(p).map(|o| String::from_utf8_lossy(&o).into_owned());
        let t = match texte(path) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Settings::default(),
            lu => lu.unwrap_or_default(),
        };
        if reconnu(&t) {
            return Settings::parse(&t);
        }
        Settings::parse(&texte(&a_cote(path, ".bak")).unwrap_or_default())
    }

    /// Écriture atomique ; l'enregistrement précédent est gardé en `.bak`, un contenu qu'on ne sait pas lire (autre
    /// version, fichier abîmé) en `.illisible`. Une copie impossible n'empêche pas d'enregistrer.
    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(dir) = path.parent() {
            fs::create_dir_all(dir)?;
        }
        let nouveau = self.to_text();
        let ancien = fs::read(path).unwrap_or_default();
        if ancien == nouveau.as_bytes() {
            return Ok(());
        }
        let t = String::from_utf8_lossy(&ancien);
        if reconnu(&t) {
            let _ = crate::write_atomic(&a_cote(path, ".bak"), &t);
        } else if ancien.iter().any(|b| *b != 0 && !b.is_ascii_whitespace()) {
            let _ = fs::write(a_cote(path, ".illisible"), &ancien);
        }
        crate::write_atomic(path, &nouveau)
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
    fn fichier_abime_repris_de_la_copie_jamais_ecrase_sans_copie() {
        let d = std::env::temp_dir().join(format!("smoky-reglages-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let f = d.join("helper.conf");
        assert_eq!(Settings::load(&f), Settings::default()); // jamais écrit
        let a = Settings { charge: Some(60), ..Default::default() };
        let b = Settings { charge: Some(60), fans: FanPreset::Perf, ..Default::default() };
        a.save(&f).unwrap();
        b.save(&f).unwrap();
        b.save(&f).unwrap(); // inchangé : la copie reste celle d'avant
        assert_eq!(Settings::load(&f), b);
        assert_eq!(Settings::load(&d.join("helper.conf.bak")), a);
        fs::write(&f, "").unwrap();
        assert_eq!(Settings::load(&f), a);
        a.save(&f).unwrap(); // le fichier vide ne remplace pas la bonne copie
        assert_eq!(Settings::load(&d.join("helper.conf.bak")), a);
        // coupé au milieu : ce qui reste est lu ; format inconnu : mis de côté avant d'être remplacé
        fs::write(&f, "profile=auto\ngpu=eco\ncharge=6").unwrap();
        assert_eq!(Settings::load(&f), Settings { gpu: Some(GpuMode::Eco), ..Default::default() });
        fs::write(&f, "{\"charge\": 60}").unwrap();
        b.save(&f).unwrap();
        assert_eq!(fs::read_to_string(d.join("helper.conf.illisible")).unwrap(), "{\"charge\": 60}");
        // un octet abîmé : seule sa ligne est perdue
        fs::write(&f, b"# \xff\xfe\ncharge=80\n").unwrap();
        assert_eq!(Settings::load(&f).charge, Some(80));
        fs::remove_file(&f).unwrap(); // effacé exprès : retour aux valeurs par défaut
        assert_eq!(Settings::load(&f), Settings::default());
        let _ = fs::remove_dir_all(&d);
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
