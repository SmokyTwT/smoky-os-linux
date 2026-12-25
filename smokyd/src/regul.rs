//! Régulateur thermique du processeur (v1.22) : la limite de puissance suit la température.
//!
//! Avant, smokyd posait une limite longue (PL1) fixe et ne regardait jamais la température. Mesuré sur le Z13 : 96 °C et
//! bridages dès la première seconde d'une charge complète, tant que la limite courte (PL2, 115 W) laissait 64 W passer ;
//! en BEAST (PL1 d'usine, 60 W), 49 W tenus à 96 °C et 2 028 bridages en 10 s. Une PL2 fixe à 50 W n'y changeait rien :
//! la bonne valeur dépend de la pièce, du ventilateur et de la RTX 3050 Ti, qui partage le refroidissement.
//!
//! À froid, rien n'est limité. Au-dessus de `temp_max`, la PL2 descend juste assez pour tenir la température (elle agit en
//! quelques millisecondes, la PL1 seulement sur une moyenne de 56 s), puis remonte d'elle-même et la valeur d'usine est
//! rendue. Le micrologiciel garde ses propres protections : ce module ne fait que baisser une limite, jamais la monter.

use crate::Mode;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const RAPL: &str = "sys/class/powercap/intel-rapl:0";

/// Température tenue par défaut (°C). Le processeur se bride à 96 °C sur ce PC (mesuré).
pub const TEMP_MAX_DEFAUT: f32 = 90.0;
/// Jamais moins (W) : 35 W tiennent à 85-89 °C processeur seul (mesuré) ; en dessous de 28 W, un jeu en pâtirait.
pub const PLANCHER_W: f32 = 28.0;
/// Revenue à cette valeur (W), la limite ne sert plus : l'usine est rendue. Le Z13 ne dépasse jamais 64 W (mesuré).
pub const LIBRE_W: f32 = 65.0;
/// Sous `temp_max` moins cet écart, la limite remonte ; entre les deux, elle ne bouge pas.
const MARGE_C: f32 = 3.0;
/// Au-dessus de `temp_max` plus cet écart, le processeur va se brider : baisse plus forte.
const URGENT_C: f32 = 4.0;
/// Sous cette température et sans limite en cours, un relevé toutes les 3 s suffit.
pub const TIEDE_C: f32 = 75.0;
/// Relevés sans température (1 à 3 s chacun) après lesquels la limite est rendue.
const MUET_MAX: u32 = 5;

/// Décision seule, sans accès au matériel : un appel par seconde environ.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Regulateur {
    limite: Option<f32>,
    temp_prec: Option<f32>,
}

impl Regulateur {
    /// Nouvelle limite (W), ou None : rien à limiter. Une température illisible ne change rien.
    pub fn pas(&mut self, temp: Option<f32>, watts: Option<f32>, temp_max: f32) -> Option<f32> {
        let Some(t) = temp else { return self.limite };
        // moyenne de deux lectures : une pointe isolée d'un seul cœur ne vaut pas une limite pour tous
        let Some(avant) = self.temp_prec.replace(t) else { return self.limite };
        let t = (t + avant) / 2.0;
        // v1.28 : le plus bas que ce module pose (28 W) est encore au-dessus de ce que le processeur consomme : la chaleur vient
        // d'un cœur ou deux en turbo, pas de la puissance totale, et la limite ne refroidit rien. Mesuré le 24 déc. en
        // navigation : 16,7 à 23 W, un cœur à 4,9 GHz et 94 °C, trois limites à 28 W en 15 min, sans effet.
        if watts.is_some_and(|w| w < PLANCHER_W - 2.0) {
            self.limite = self.limite.map(|l| l + 1.0).filter(|l| *l < LIBRE_W);
            return self.limite;
        }
        // La limite part de ce que le processeur consomme vraiment : baisser une limite qu'il n'atteint pas est sans effet
        let depart = match (self.limite, watts) {
            (Some(l), Some(w)) => l.min(w + 2.0),
            (Some(l), None) => l,
            (None, Some(w)) => w,
            (None, None) => LIBRE_W,
        };
        self.limite = if t >= temp_max + URGENT_C {
            Some((depart - 4.0).max(PLANCHER_W))
        } else if t > temp_max {
            Some((depart - 1.0).max(PLANCHER_W))
        } else if t < temp_max - MARGE_C {
            self.limite.map(|l| l + 1.0).filter(|l| *l < LIBRE_W)
        } else {
            self.limite
        };
        self.limite
    }

    pub fn limite(&self) -> Option<f32> {
        self.limite
    }
}

/// PL1 à demander pendant une limite thermique : jamais au-dessus de celle du mode. `usine` : celle d'avant SMOKY.
pub fn pl1_effective(voulue: Option<u32>, limite: Option<u32>, usine: Option<u32>) -> Option<u32> {
    match (voulue, limite) {
        (v, None) => v,
        (Some(v), Some(l)) => Some(v.min(l)),
        (None, Some(l)) => usine.filter(|u| l < *u).map(|_| l),
    }
}

/// Régulateur relié au matériel. Avant la première écriture, la PL2 d'usine est notée dans /run (`pl2_avant`, avec la
/// dernière valeur posée) : un redémarrage de smokyd la rend quand même. /run et la PL2 repartent à neuf au démarrage.
pub struct Thermique {
    root: PathBuf,
    /// Relevés de suite sans température lisible
    muet: u32,
    temp: Option<PathBuf>,
    pl2: Option<PathBuf>,
    energie: PathBuf,
    plage: Option<u64>,
    note: PathBuf,
    reg: Regulateur,
    /// (valeur d'usine, dernière valeur posée), en W
    posee: Option<(u32, u32)>,
    energie_prec: Option<(u64, f64)>,
}

fn nombre(p: &Path) -> Option<f64> {
    fs::read_to_string(p).ok()?.trim().parse().ok()
}

impl Thermique {
    pub fn nouveau(root: &Path, run: &Path) -> Thermique {
        let note = run.join("pl2_avant");
        let posee = fs::read_to_string(&note).ok().and_then(|t| {
            let mut v = t.split_whitespace().map(|n| n.parse::<u32>().ok().filter(|w| *w > 0));
            Some((v.next()??, v.next()??))
        });
        let mut t = Thermique {
            root: root.to_path_buf(),
            muet: 0,
            temp: None,
            pl2: None,
            plage: None,
            energie: root.join(RAPL).join("energy_uj"),
            note,
            reg: Regulateur::default(),
            posee,
            energie_prec: None,
        };
        t.chercher();
        t
    }

    /// Trouve le capteur et la limite courte : au départ, puis tant qu'il en manque un (pilote du noyau chargé après
    /// smokyd, zone thermique renumérotée).
    fn chercher(&mut self) {
        let est = |p: PathBuf, nom: &str| fs::read_to_string(p).is_ok_and(|t| t.trim() == nom);
        let zones = fs::read_dir(self.root.join("sys/class/thermal")).into_iter().flatten().flatten();
        self.temp = zones.map(|e| e.path()).find(|z| est(z.join("type"), "x86_pkg_temp")).map(|z| z.join("temp"));
        // seulement la vraie limite courte : l'ordre des contraintes n'est pas garanti par le noyau
        let rapl = self.root.join(RAPL);
        self.pl2 = est(rapl.join("constraint_1_name"), "short_term").then(|| rapl.join("constraint_1_power_limit_uw"));
        self.plage = nombre(&rapl.join("max_energy_range_uj")).map(|v| v as u64);
    }

    /// Limite posée en ce moment (W).
    pub fn limite(&self) -> Option<u32> {
        self.reg.limite().and(self.posee).map(|(_, l)| l)
    }

    /// Valeur d'usine encore à rendre (écriture refusée, ou limite en cours).
    pub fn en_attente(&self) -> bool {
        self.posee.is_some()
    }

    /// None aussi pour une valeur impossible : une lecture fausse ne doit ni limiter ni libérer.
    pub fn temperature(&self) -> Option<f32> {
        self.temp.as_deref().and_then(nombre).map(|m| (m / 1000.0) as f32).filter(|t| (1.0..=125.0).contains(t))
    }

    /// Faut-il regarder chaque seconde ? Au frais et sans limite, non.
    pub fn de_pres(&self) -> bool {
        self.en_attente() || self.temperature().is_some_and(|t| t >= TIEDE_C)
    }

    /// Un pas de régulation. `temp_max` None (SILENT, ou coupé dans smokyd.conf) : la valeur d'usine est rendue.
    /// Une erreur d'écriture est rendue à l'appelant ; le pas suivant réessaie.
    pub fn pas(&mut self, temp_max: Option<f32>, t_s: f64) -> io::Result<Option<u32>> {
        let mut temp = temp_max.and_then(|_| self.temperature());
        if temp_max.is_some() && (temp.is_none() || self.pl2.is_none()) {
            self.chercher();
            temp = self.temperature();
        }
        self.muet = if temp.is_some() { 0 } else { self.muet.saturating_add(1) };
        let Some(pl2) = self.pl2.clone() else { return Ok(None) };
        // capteur perdu pour de bon : la limite n'aurait plus de fin ; le micrologiciel protège toujours le processeur
        let Some(max) = temp_max.filter(|_| self.muet < MUET_MAX) else {
            self.reg = Regulateur::default();
            self.energie_prec = None;
            return self.rendre(&pl2).map(|_| None);
        };
        let lue = nombre(&self.energie).map(|v| v as u64);
        let watts = match (self.energie_prec, lue) {
            (Some((uj, t)), Some(e)) => crate::rapl_watts(uj, t, e, t_s, self.plage),
            _ => None,
        };
        self.energie_prec = lue.map(|e| (e, t_s));
        let Some(l) = self.reg.pas(temp, watts, max) else {
            return self.rendre(&pl2).map(|_| None);
        };
        let actuelle = nombre(&pl2).map(|uw| (uw / 1e6).round() as u32).filter(|w| *w > 0);
        let Some(actuelle) = actuelle else { return Ok(self.limite()) };
        // Autre valeur que la nôtre : le micrologiciel vient de poser la sienne (chargeur débranché). C'est elle qu'on rendra.
        let usine = self.posee.filter(|(_, p)| *p == actuelle).map_or(actuelle, |(u, _)| u);
        let voulue = (l.round() as u32).min(usine); // jamais au-dessus de l'usine
        if self.posee != Some((usine, voulue)) {
            crate::write_atomic(&self.note, &format!("{} {}\n", usine, voulue))?; // noté AVANT d'écrire
            self.posee = Some((usine, voulue));
        }
        if actuelle != voulue {
            fs::write(&pl2, (voulue as u64 * 1_000_000).to_string())?;
        }
        Ok(Some(voulue))
    }

    /// Rend la valeur d'usine, sauf si le micrologiciel a mis la sienne entre-temps (chargeur débranché) : on la garde.
    fn rendre(&mut self, pl2: &Path) -> io::Result<()> {
        let Some((usine, posee)) = self.posee else { return Ok(()) };
        if nombre(pl2).map(|uw| (uw / 1e6).round() as u32) == Some(posee) {
            fs::write(pl2, (usine as u64 * 1_000_000).to_string())?;
        }
        self.posee = None;
        let _ = fs::remove_file(&self.note);
        Ok(())
    }
}

/// Température à tenir dans ce mode. SILENT garde les limites du micrologiciel sur batterie : aucun relevé en plus.
pub fn temp_max(mode: Mode, reglage: Option<f32>) -> Option<f32> {
    reglage.filter(|_| mode != Mode::Silent)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Modèle grossier du Z13, calé sur les mesures du 19 déc. : puce rapide (0,75 K/W) et radiateur lent (0,95 K/W,
    /// ≈ 60 s). 35 W → ≈ 87 °C établis, 64 W → 96 °C presque tout de suite, 50 W → 96 °C en moins d'une minute.
    struct Puce {
        puce: f32,
        radiateur: f32,
    }

    impl Puce {
        fn seconde(&mut self, w: f32, autre_w: f32) -> f32 {
            self.radiateur += (27.0 + 0.95 * (w + autre_w) - self.radiateur) / 60.0;
            self.puce += (self.radiateur + 0.75 * w - self.puce) * 0.7;
            self.puce
        }
    }

    /// Charge complète pendant `n` secondes : (températures, puissances).
    fn essai(n: usize, demande: impl Fn(usize) -> f32, autre_w: f32, max: Option<f32>) -> (Vec<f32>, Vec<f32>) {
        let (mut p, mut r) = (Puce { puce: 50.0, radiateur: 42.0 }, Regulateur::default());
        let (mut ts, mut ws) = (vec![], vec![]);
        for i in 0..n {
            let w = demande(i).min(r.limite().unwrap_or(115.0));
            let t = p.seconde(w, autre_w);
            if let Some(m) = max {
                r.pas(Some(t), Some(w), m);
            }
            ts.push(t);
            ws.push(w);
        }
        (ts, ws)
    }

    fn moyenne(v: &[f32]) -> f32 {
        v.iter().sum::<f32>() / v.len() as f32
    }

    #[test]
    fn modele_proche_des_mesures() {
        let (t, _) = essai(600, |_| 35.0, 0.0, None);
        assert!((85.0..90.0).contains(t.last().unwrap()), "{:?}", t.last());
        let (t, _) = essai(60, |_| 50.0, 0.0, None);
        assert!(*t.last().unwrap() > 94.0, "{:?}", t.last());
    }

    #[test]
    fn charge_complete_tenue_sans_bridage_ni_sous_emploi() {
        let (t, w) = essai(600, |_| 60.0, 0.0, Some(90.0));
        assert!(t[15..].iter().all(|t| *t < 93.0), "trop chaud : {:?}", t[15..].iter().cloned().fold(0.0, f32::max));
        // toute la puissance que le refroidissement permet : entre 85 et 90 °C, pas 70
        assert!(moyenne(&t[120..]) > 85.5, "sous-employé : {}", moyenne(&t[120..]));
        assert!(moyenne(&w[300..]) > 33.5, "{}", moyenne(&w[300..]));
        // et sans oscillation audible ou sensible en jeu
        let (min, max) = w[300..].iter().fold((999f32, 0f32), |(a, b), x| (a.min(*x), b.max(*x)));
        assert!(max - min <= 5.0, "oscille de {} à {} W", min, max);
    }

    #[test]
    fn rtx_qui_chauffe_le_meme_radiateur() {
        let (t, w) = essai(900, |_| 60.0, 12.0, Some(90.0));
        assert!(t[200..].iter().all(|t| *t < 93.0));
        assert!(moyenne(&w[600..]) < 35.0 && moyenne(&w[600..]) >= PLANCHER_W);
    }

    #[test]
    fn a_froid_rien_n_est_limite_puis_tout_est_rendu() {
        let mut r = Regulateur::default();
        for t in [50.0, 70.0, 86.0, 90.0] {
            assert_eq!(r.pas(Some(t), Some(45.0), 90.0), None);
        }
        r.pas(Some(96.0), Some(60.0), 90.0);
        assert!(r.pas(Some(96.0), Some(60.0), 90.0).is_some());
        let n = (0..200).take_while(|_| r.pas(Some(70.0), Some(20.0), 90.0).is_some()).count();
        assert!(n < 45, "limite rendue trop tard : {} s", n);
    }

    #[test]
    fn pointe_isolee_et_lecture_ratee() {
        let mut r = Regulateur::default();
        r.pas(Some(75.0), Some(25.0), 90.0);
        assert_eq!(r.pas(Some(97.0), Some(25.0), 90.0), None);
        assert_eq!(r.pas(Some(76.0), Some(25.0), 90.0), None);
        r.pas(Some(96.0), Some(50.0), 90.0);
        let l = r.pas(Some(96.0), Some(50.0), 90.0);
        assert!(l.is_some());
        assert_eq!(r.pas(None, None, 90.0), l);
    }

    #[test]
    fn jamais_sous_le_plancher() {
        let mut r = Regulateur::default();
        for _ in 0..100 {
            r.pas(Some(100.0), Some(27.0), 90.0);
        }
        assert_eq!(r.limite(), Some(PLANCHER_W));
    }

    #[test]
    fn un_coeur_en_turbo_ne_vaut_pas_une_limite_de_puissance() {
        // 24 déc., navigation : 90 à 94 °C pour 16,7 à 23,2 W
        let mut r = Regulateur::default();
        for w in [16.7, 23.2, 19.0, 21.0].into_iter().cycle().take(60) {
            assert_eq!(r.pas(Some(93.0), Some(w), 90.0), None);
        }
        // une vraie charge arrive : limitée tout de suite ; elle s'arrête : l'usine est rendue
        assert!(r.pas(Some(95.0), Some(55.0), 90.0).is_some());
        let n = (0..200).take_while(|_| r.pas(Some(93.0), Some(20.0), 90.0).is_some()).count();
        assert!(n < 45, "{} s", n);
    }

    #[test]
    fn pl1_jamais_au_dessus_du_mode() {
        assert_eq!(pl1_effective(Some(35), None, None), Some(35));
        assert_eq!(pl1_effective(Some(35), Some(50), Some(60)), Some(35));
        assert_eq!(pl1_effective(Some(35), Some(30), Some(60)), Some(30));
        assert_eq!(pl1_effective(None, None, Some(60)), None);
        assert_eq!(pl1_effective(None, Some(42), Some(60)), Some(42));
        assert_eq!(pl1_effective(None, Some(60), Some(60)), None);
        assert_eq!(pl1_effective(None, Some(42), None), None);
    }

    #[test]
    fn silent_jamais_regule() {
        assert_eq!(temp_max(Mode::Silent, Some(90.0)), None);
        assert_eq!(temp_max(Mode::Beast, Some(90.0)), Some(90.0));
        assert_eq!(temp_max(Mode::Beast, None), None);
    }
}
