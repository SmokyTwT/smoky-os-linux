//! Le jeton Moodle, dans le trousseau chiffré du système (Secret Service, par `secret-tool`), jamais dans un fichier. Mêmes attributs
//! que l'ancienne appli : la connexion survit à la mise à jour comme au retour arrière.
//!
//! Un trousseau verrouillé (KWallet attend son mot de passe) ou en panne vaut un trousseau vide : Campus s'ouvre.

use smoky_session::commande::{Sortie, lancer};
use smoky_session::ecrit::var;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};

/// s : le temps de déverrouiller KWallet, pas plus
const DELAI: f64 = 15.0;

#[derive(Clone)]
pub struct Trousseau(Option<PathBuf>);

impl Trousseau {
    pub fn nouveau() -> Self {
        let nom = PathBuf::from(var("SMOKY_SECRET_TOOL").unwrap_or("secret-tool".into()));
        let lance = |p: &PathBuf| p.metadata().is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0);
        if nom.components().count() > 1 {
            return Trousseau(Some(nom).filter(lance));
        }
        Trousseau(std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default()).map(|d| d.join(&nom)).find(lance))
    }

    /// Sans trousseau, on reste connecté seulement le temps de la fenêtre.
    pub fn absent() -> Self {
        Trousseau(None)
    }

    pub fn present(&self) -> bool {
        self.0.is_some()
    }

    /// Le jeton passe par l'entrée standard, jamais en argument.
    fn lancer(&self, avant: &[&str], site: &str, entree: Option<&str>) -> Option<Sortie> {
        let mut c = Command::new(self.0.as_ref()?);
        c.args(avant).args(["service", "smoky-campus", "site", site]).stdin(Stdio::null());
        if let Some(t) = entree {
            // un jeton est court (`moodle::JETON_MAX`) : il tient dans le tube, écrire n'attend personne
            let (lire, mut ecrire) = std::io::pipe().ok()?;
            ecrire.write_all(t.as_bytes()).ok()?;
            c.stdin(lire);
        }
        lancer(c, DELAI).ok().filter(|s| s.ok)
    }

    pub fn ranger(&self, site: &str, jeton: &str) -> bool {
        self.lancer(&["store", "--label=SMOKY CAMPUS (Moodle)"], site, Some(jeton)).is_some()
    }

    pub fn lire(&self, site: &str) -> Option<String> {
        let t = self.lancer(&["lookup"], site, None)?.texte.trim().to_string();
        (!t.is_empty()).then_some(t)
    }

    pub fn oublier(&self, site: &str) {
        self.lancer(&["clear"], site, None);
    }
}

/// Le jeton est lisible sans rien demander : `SearchItems` range à part les éléments fermés. Ne démarre pas le trousseau.
pub fn ouvert(site: &str) -> bool {
    let mut c = Command::new(var("SMOKY_BUSCTL").unwrap_or("busctl".into()));
    c.args(["--user", "--auto-start=no", "--timeout=5", "call", "org.freedesktop.secrets", "/org/freedesktop/secrets"]);
    c.args(["org.freedesktop.Secret.Service", "SearchItems", "a{ss}", "2", "service", "smoky-campus", "site", site]).stdin(Stdio::null());
    // « aoao 1 "/org/…/12" 0 »
    let nombre = |s: Sortie| s.texte.split_whitespace().nth(1)?.parse::<u32>().ok();
    lancer(c, 10.0).ok().filter(|s| s.ok).and_then(nombre).is_some_and(|n| n > 0)
}
