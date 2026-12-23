//! SILENT au repos : relevés complets espacés et état publié seulement quand il a changé.
//!
//! Un relevé complet lit une soixantaine de fichiers (20 fréquences de cœurs, RAPL, carte PCI, réglages ASUS par
//! ACPI/WMI…), puis réveille tous ceux qui suivent state.json. Au repos sur batterie, rien de tout cela ne bouge.
//! Entre deux relevés complets (15 s), un relevé LÉGER garde la cadence de 3 s pour ce qui ne peut pas attendre :
//! chargeur, XG Mobile, température, courbe des ventilateurs, début ou fin d'un jeu. Un écart → relevé complet tout de suite, donc aucune
//! réaction n'est plus lente qu'avant. Hors de SILENT au repos (secteur, BEAST, processeur chaud, réglage à
//! reprendre), rien ne change : un relevé complet toutes les 3 s.

use crate::asus::{self, FanPreset};
use crate::{Mode, Snapshot, Sys, Reveil};
use std::path::PathBuf;
use std::time::{Duration, Instant, SystemTime};

/// Écart maximal entre deux relevés complets au repos.
pub const COMPLET: Duration = Duration::from_secs(15);
/// state.json est réécrit au moins à cette cadence, même sans changement (sa clé « time » reste parlante).
pub const PUBLIER: Duration = Duration::from_secs(60);
/// Au-dessus, ce n'est plus du repos : les ventilateurs peuvent tourner (SILENT : arrêtés sous 55 °C), on suit de près.
pub const TIEDE_C: f32 = 60.0;
/// Écart de température qui vaut un relevé complet sans attendre.
pub const ECART_C: f32 = 5.0;

/// Ce qui est surveillé toutes les 3 s au repos.
#[derive(Clone, Debug, PartialEq)]
pub struct Leger {
    pub prise: Vec<Option<String>>,
    pub batterie: Vec<Option<String>>,
    pub xg: Option<bool>,
    pub egpu: Option<bool>,
    pub temp_c: Option<f32>,
    pub courbe_perdue: bool,
}

/// Fichiers du relevé léger, trouvés une fois par période de repos (chercher la bonne zone thermique relit sinon le
/// type de chacune à chaque fois).
pub struct Veilleur {
    prises: Vec<PathBuf>,
    batteries: Vec<PathBuf>,
    temp: Option<PathBuf>,
    /// dossier des ventilateurs, si SMOKY y tient une courbe
    ventilos: Option<PathBuf>,
}

impl Veilleur {
    pub fn nouveau(sys: &Sys, preset: FanPreset) -> Veilleur {
        let (mut prises, mut batteries) = (Vec::new(), Vec::new());
        for ps in sys.list("sys/class/power_supply") {
            match sys.read(&ps.join("type")).as_deref() {
                Some("Mains") => prises.push(ps.join("online")),
                Some("Battery") => batteries.push(ps.join("status")),
                _ => {}
            }
        }
        let temp = sys
            .list("sys/class/thermal")
            .into_iter()
            .find(|tz| sys.read(&tz.join("type")).as_deref() == Some("x86_pkg_temp"))
            .map(|tz| tz.join("temp"));
        let ventilos = asus::fan_hwmon(sys.root()).filter(|_| preset != FanPreset::Usine);
        Veilleur { prises, batteries, temp, ventilos }
    }

    pub fn lire(&self, sys: &Sys) -> Leger {
        Leger {
            prise: self.prises.iter().map(|p| sys.read(p)).collect(),
            batterie: self.batteries.iter().map(|p| sys.read(p)).collect(),
            xg: asus::read_flag(sys.root(), "egpu_connected"),
            egpu: asus::read_flag(sys.root(), "egpu_enable"),
            temp_c: self.temp.as_ref().and_then(|p| sys.read_num(p)).map(|m| (m / 1000.0) as f32),
            courbe_perdue: self.ventilos.as_deref().is_some_and(asus::courbe_coupee),
        }
    }
}

impl Leger {
    /// Faut-il un relevé complet tout de suite ? Une lecture devenue illisible compte comme un écart : c'est le relevé
    /// complet qui sait la départager (`Suivi`).
    pub fn ecart(&self, avant: &Leger) -> bool {
        let chaud = match (self.temp_c, avant.temp_c) {
            (Some(t), Some(a)) => t >= TIEDE_C || (t - a).abs() >= ECART_C,
            _ => true,
        };
        chaud
            || self.courbe_perdue
            || (&self.prise, &self.batterie, self.xg, self.egpu) != (&avant.prise, &avant.batterie, avant.xg, avant.egpu)
    }
}

/// Le relevé qui vient de finir permet-il d'espacer le suivant ? Jamais s'il reste quelque chose à surveiller ou à
/// réessayer : XG Mobile présent, prise illisible, réglage en échec (`en_attente`), processeur tiède.
pub fn au_repos(s: &Snapshot, mode: Mode, en_attente: bool) -> bool {
    mode == Mode::Silent
        && s.ac_lu == Some(false)
        && !s.on_ac
        && s.egpu_connected != Some(true)
        && s.egpu_enabled != Some(true)
        && s.cpu_temp_c.is_some_and(|t| t < TIEDE_C)
        && !en_attente
}

/// Attente au repos : relevé léger toutes les `pas`, jusqu'à un écart, une commande de Helper, un retour de veille ou
/// `COMPLET`. Un mode de veille se voit à l'horloge : celle du mur avance, `Instant` non. `jeu_change` : un jeu a-t-il
/// commencé ou fini depuis le relevé complet ?
pub fn attendre(sys: &Sys, wake: &Reveil, preset: FanPreset, pas: Duration, mut jeu_change: impl FnMut() -> bool) {
    let v = Veilleur::nouveau(sys, preset);
    let depart = v.lire(sys);
    let (t0, mur0) = (Instant::now(), SystemTime::now());
    while !wake.attendre(pas) {
        let ecoule = t0.elapsed();
        let mur = mur0.elapsed().unwrap_or(ecoule);
        if ecoule + pas / 2 > COMPLET || mur > ecoule + Duration::from_secs(2) || v.lire(sys).ecart(&depart)
            || jeu_change()
        {
            return;
        }
    }
}

/// Dernier état écrit : sa partie exacte (mode, chargeur, réglages…) et ses mesures.
#[derive(Default)]
pub struct Publie {
    exact: String,
    mesures: [Option<f32>; 5],
    quand: Option<Instant>,
}

impl Publie {
    /// Copie sans les mesures qui bougent sans cesse : ce qui reste doit être publié au moindre changement.
    pub fn sans_mesures(s: &Snapshot) -> Snapshot {
        let mut c = s.clone();
        (c.cpu_temp_c, c.cpu_mhz, c.cpu_watts, c.cpu_energy_uj) = (None, None, None, None);
        if let Some(b) = c.battery.as_mut() {
            b.watts = None;
            b.minutes_left = b.minutes_left.map(|_| 0);          // présent ou non : publié tout de suite
        }
        c
    }

    fn mesures(s: &Snapshot) -> [Option<f32>; 5] {
        let b = s.battery.as_ref();
        [s.cpu_temp_c, s.cpu_mhz.map(|m| m as f32), s.cpu_watts, b.and_then(|b| b.watts),
         b.and_then(|b| b.minutes_left).map(|m| m as f32)]
    }

    /// Faut-il écrire ? `exact` : l'état sans ses mesures ni l'heure. Au repos seulement, une mesure doit bouger d'un
    /// pas visible (2 °C, 200 MHz, 0,5 W, 10 min, ou 10 % si c'est plus) ; ailleurs tout relevé est écrit.
    pub fn a_ecrire(&mut self, s: &Snapshot, exact: String, repos: bool) -> bool {
        const PAS: [f32; 5] = [2.0, 200.0, 0.5, 0.5, 10.0];
        let m = Publie::mesures(s);
        let bouge = m.iter().zip(&self.mesures).enumerate().any(|(i, (n, a))| match (n, a) {
            (Some(n), Some(a)) => (n - a).abs() >= if i == 0 { PAS[0] } else { PAS[i].max(a.abs() * 0.1) },
            (None, None) => false,
            _ => true,
        });
        let vieux = self.quand.map_or(true, |t| t.elapsed() + COMPLET > PUBLIER);
        let oui = !repos || bouge || vieux || exact != self.exact;
        if oui {
            *self = Publie { exact, mesures: m, quand: Some(Instant::now()) };
        }
        oui
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Battery;

    fn repos() -> Snapshot {
        Snapshot {
            ac_lu: Some(false),
            battery: Some(Battery { percent: 78, status: "Discharging".into(), watts: Some(8.0), minutes_left: Some(300) }),
            egpu_connected: Some(false),
            egpu_enabled: Some(false),
            cpu_temp_c: Some(46.0),
            cpu_mhz: Some(900),
            cpu_watts: Some(3.0),
            ..Snapshot::default()
        }
    }

    fn leger() -> Leger {
        Leger { prise: vec![Some("0".into())], batterie: vec![Some("Discharging".into())], xg: Some(false),
                egpu: Some(false), temp_c: Some(46.0), courbe_perdue: false }
    }

    #[test]
    fn repos_seulement_en_silent_sur_batterie_et_frais() {
        assert!(au_repos(&repos(), Mode::Silent, false));
        assert!(!au_repos(&repos(), Mode::Silent, true));
        for m in [Mode::Secteur, Mode::Beast] {
            assert!(!au_repos(&repos(), m, false));
        }
        let non: [fn(&mut Snapshot); 6] = [
            |s| s.on_ac = true,
            |s| s.ac_lu = None,
            |s| s.egpu_connected = Some(true),
            |s| s.egpu_enabled = Some(true),
            |s| s.cpu_temp_c = Some(60.0),
            |s| s.cpu_temp_c = None,
        ];
        for f in non {
            let mut s = repos();
            f(&mut s);
            assert!(!au_repos(&s, Mode::Silent, false), "{:?}", s);
        }
    }

    #[test]
    fn tout_ecart_important_demande_un_releve_complet() {
        let a = leger();
        assert!(!a.ecart(&a));
        assert!(!Leger { temp_c: Some(49.0), ..a.clone() }.ecart(&a));
        for b in [
            Leger { prise: vec![Some("1".into())], ..a.clone() },
            Leger { prise: vec![None], ..a.clone() },
            Leger { batterie: vec![Some("Charging".into())], ..a.clone() },
            Leger { xg: Some(true), ..a.clone() },
            Leger { xg: None, ..a.clone() },
            Leger { egpu: Some(true), ..a.clone() },
            Leger { temp_c: Some(51.0), ..a.clone() },
            Leger { temp_c: None, ..a.clone() },
            Leger { courbe_perdue: true, ..a.clone() },
        ] {
            assert!(b.ecart(&a), "{:?}", b);
        }
        let tiede = Leger { temp_c: Some(58.0), ..a.clone() };
        assert!(Leger { temp_c: Some(60.0), ..a }.ecart(&tiede)); // seuil franchi, même d'un petit pas
    }

    #[test]
    fn ecrit_au_repos_seulement_si_une_valeur_utile_a_change() {
        let mut p = Publie::default();
        let s = repos();
        assert!(p.a_ecrire(&s, "a".into(), true)); // premier état
        assert!(!p.a_ecrire(&s, "a".into(), true));
        let mut petit = s.clone();
        petit.cpu_temp_c = Some(47.0);
        petit.cpu_mhz = Some(1000);
        petit.battery.as_mut().unwrap().watts = Some(8.4);
        petit.battery.as_mut().unwrap().minutes_left = Some(310);
        assert!(!p.a_ecrire(&petit, "a".into(), true));
        assert!(p.a_ecrire(&petit, "a".into(), false)); // hors repos : tout relevé est écrit
        assert!(p.a_ecrire(&petit, "b".into(), true)); // mode, chargeur, réglage…
        let mut chaud = petit.clone();
        chaud.cpu_temp_c = Some(49.0);
        assert!(p.a_ecrire(&chaud, "b".into(), true));
        chaud.cpu_watts = None;
        assert!(p.a_ecrire(&chaud, "b".into(), true));
    }

    #[test]
    fn la_derive_lente_finit_par_etre_ecrite() {
        // comparé au dernier état ÉCRIT, pas au dernier relevé : 0,5 °C par relevé finit par compter
        let mut p = Publie::default();
        let mut s = repos();
        p.a_ecrire(&s, "a".into(), true);
        let mut n = 0;
        for i in 1..=8 {
            s.cpu_temp_c = Some(46.0 + i as f32 * 0.5);
            n += p.a_ecrire(&s, "a".into(), true) as u32;
        }
        assert_eq!(n, 2);
    }

    #[test]
    fn partie_exacte_sans_les_mesures() {
        let mut b = repos();
        b.cpu_temp_c = Some(50.0);
        b.cpu_watts = Some(9.0);
        b.battery.as_mut().unwrap().minutes_left = Some(12);
        assert_eq!(Publie::sans_mesures(&repos()), Publie::sans_mesures(&b));
        b.battery.as_mut().unwrap().percent = 77;
        assert_ne!(Publie::sans_mesures(&repos()), Publie::sans_mesures(&b));
        let mut c = repos();
        c.battery.as_mut().unwrap().minutes_left = None;
        assert_ne!(Publie::sans_mesures(&repos()), Publie::sans_mesures(&c));
    }
}
