//! Limite de puissance de la RTX 3050 Ti interne (v1.04).
//!
//! Mesuré sur le Z13 le 20 déc. (nvidia-smi, mode Standard, BEAST, en jeu) : limite appliquée 35 W, limite par
//! défaut 35 W, limite maximale de la carte 40 W, « SW Power Cap : Active » à 34 W et 77 °C. Les 5 W de Dynamic
//! Boost prévus par ASUS ne viennent jamais sous Linux : asus-armoury n'a pas de table pour ce modèle
//! (« No matching power limits found for this system », nv_dynamic_boost illisible) et le pilote NVIDIA ne lit
//! pas les tables du BIOS (« failed to get target temp from SBIOS » ; nvidia-powerd : contrôleur désactivé).
//! En BEAST (choisi, sur secteur, chaleur et bruit acceptés), SMOKY donne à la carte la limite maximale que son
//! propre VBIOS autorise ; ailleurs, celle d'usine. Réglage volatil : un redémarrage le remet à l'usine.
//!
//! v1.08 : mesuré sur le Z13 (v1.07, `rtx-107.txt`) : en Standard la carte s'endort en D3cold après ≈ 10 s, et à son
//! réveil la limite appliquée est revenue à 35 W. smokyd suit donc `power/runtime_status` (sysfs : ne réveille rien)
//! et règle la limite à chaque réveil, jamais pendant la veille.
//!
//! v1.11 : mesuré sur le Z13 (root, mode GPU Standard, carte éveillée en P0) : « nvidia-smi -pl 40 » répond
//! « Changing power management limit is not supported for GPU … Treating as warning and moving on. All done. »
//! et sort avec le code 0 ; la limite relue reste 35 W. smokyd annonçait donc « 40 W » à tort. Il relit maintenant
//! la limite après chaque réglage ; si le pilote refuse, il le dit une fois et ne réessaie plus jusqu'au prochain
//! démarrage (le mode GPU ne change qu'au redémarrage). En Ultimate, la limite s'appliquait (39,24 W relus).
use std::fs;
use std::path::Path;

use crate::Mode;

/// Identifiant PCI de la RTX 3050 Ti Laptop (GA107M) du Z13 : seule cette carte est réglée (jamais le XG Mobile).
pub const RTX_3050_TI: &str = "0x25a0";

/// Emplacement PCI (« 0000:01:00.0 ») de la RTX 3050 Ti interne si elle est présente ET tenue par le pilote
/// nvidia. Lecture de sysfs seulement : ne réveille pas la carte.
pub fn rtx_interne(root: &Path) -> Option<String> {
    let bus = root.join("sys/bus/pci/devices");
    let mut slots: Vec<_> = fs::read_dir(&bus).ok()?.filter_map(|e| e.ok()).collect();
    slots.sort_by_key(|e| e.file_name());
    slots.into_iter().find_map(|e| {
        let d = e.path();
        let lit = |f: &str| fs::read_to_string(d.join(f)).ok().map(|s| s.trim().to_string());
        let pilote = fs::read_link(d.join("driver")).ok()?;
        (lit("vendor").as_deref() == Some("0x10de")
            && lit("device").as_deref() == Some(RTX_3050_TI)
            && pilote.file_name()? == "nvidia")
            .then(|| e.file_name().to_string_lossy().to_string())
    })
}

/// La carte est-elle éveillée ? `power/runtime_status` lu dans sysfs : ne la réveille pas. Sans gestion d'énergie
/// (fichier absent, « unsupported »), elle est toujours allumée.
pub fn eveillee(root: &Path, slot: &str) -> bool {
    let f = root.join("sys/bus/pci/devices").join(slot).join("power/runtime_status");
    !matches!(fs::read_to_string(f).ok().as_deref().map(str::trim),
              Some("suspended" | "suspending" | "resuming" | "error"))
}

/// Identifiant attendu par « nvidia-smi -i » : domaine sur 8 chiffres (« 00000000:01:00.0 »).
pub fn id_nvidia_smi(slot: &str) -> String {
    match slot.split_once(':') {
        Some((dom, reste)) if dom.len() < 8 => format!("{:0>8}:{}", dom, reste),
        _ => slot.to_string(),
    }
}

/// Limites lues par « nvidia-smi --query-gpu=power.default_limit,power.max_limit,enforced.power.limit
/// --format=csv,noheader,nounits » : « 35.00, 40.00, 35.00 ».
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Limites {
    pub defaut: f64,
    pub max: f64,
    pub actuelle: f64,
}

pub fn lire_limites(csv: &str) -> Option<Limites> {
    let v: Vec<f64> = csv.lines().next()?.split(',').map(|x| x.trim().parse::<f64>()).collect::<Result<_, _>>().ok()?;
    match v[..] {
        [defaut, max, actuelle] if defaut > 0.0 && max >= defaut && actuelle > 0.0 => {
            Some(Limites { defaut, max, actuelle })
        }
        _ => None,
    }
}

/// Limite voulue (en W entiers, comme l'attend « nvidia-smi -pl ») pour ce mode, ou None s'il n'y a rien à
/// changer. `relevee` : SMOKY a-t-il déjà relevé la limite ? Hors BEAST, on ne rend l'usine que dans ce cas.
pub fn cible(mode: Mode, actif: bool, l: Limites) -> Option<f64> {
    let voulue = if actif && mode == Mode::Beast { l.max } else { l.defaut };
    ((voulue - l.actuelle).abs() >= 0.5).then_some(voulue.floor())
}

/// « nvidia-smi -pl » annonce-t-il un refus ? (Il sort avec 0 même dans ce cas : « Treating as warning ».)
pub fn refus_annonce(sortie: &str) -> bool {
    sortie.to_ascii_lowercase().contains("not supported")
}

/// La limite relue après « nvidia-smi -pl » est-elle celle demandée ?
pub fn appliquee(apres: Option<Limites>, voulue: f64) -> bool {
    apres.is_some_and(|l| (l.actuelle - voulue).abs() < 0.5)
}

/// Faut-il interroger la carte (éveillée : smokyd ne l'appelle jamais pendant sa veille) ? Seulement à un
/// changement de mode, quand elle apparaît ou se réveille, et hors BEAST seulement si SMOKY avait relevé sa limite.
pub fn faut_regarder(mode: Mode, actif: bool, changement: bool, relevee: bool) -> bool {
    changement && ((actif && mode == Mode::Beast) || relevee)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn carte(root: &Path, slot: &str, vendor: &str, device: &str, pilote: Option<&str>) {
        let d = root.join("sys/bus/pci/devices").join(slot);
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join("vendor"), format!("{}\n", vendor)).unwrap();
        fs::write(d.join("device"), format!("{}\n", device)).unwrap();
        if let Some(p) = pilote {
            let cible = root.join("sys/bus/pci/drivers").join(p);
            fs::create_dir_all(&cible).unwrap();
            std::os::unix::fs::symlink(&cible, d.join("driver")).unwrap();
        }
    }

    fn racine(n: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("smoky-gpu-{}-{}", n, std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn trouve_seulement_la_3050_ti_tenue_par_nvidia() {
        let r = racine("trouve");
        carte(&r, "0000:00:02.0", "0x8086", "0x46a6", Some("i915"));
        carte(&r, "0000:3c:00.0", "0x10de", "0x249c", Some("nvidia")); // RTX 3080 du XG Mobile : jamais
        assert_eq!(rtx_interne(&r), None);
        carte(&r, "0000:01:00.0", "0x10de", RTX_3050_TI, None); // carte retirée du pilote (Éco)
        assert_eq!(rtx_interne(&r), None);
        let _ = fs::remove_dir_all(r.join("sys/bus/pci/devices/0000:01:00.0"));
        carte(&r, "0000:01:00.0", "0x10de", RTX_3050_TI, Some("nvidia"));
        assert_eq!(rtx_interne(&r).as_deref(), Some("0000:01:00.0"));
        let _ = fs::remove_dir_all(&r);
    }

    #[test]
    fn veille_lue_sans_reveiller() {
        let r = racine("veille");
        carte(&r, "0000:01:00.0", "0x10de", RTX_3050_TI, Some("nvidia"));
        let etat = r.join("sys/bus/pci/devices/0000:01:00.0/power");
        assert!(eveillee(&r, "0000:01:00.0")); // pas de gestion d'énergie : toujours allumée
        fs::create_dir_all(&etat).unwrap();
        for (s, eveil) in [("active\n", true), ("suspended\n", false), ("resuming\n", false), ("unsupported\n", true)] {
            fs::write(etat.join("runtime_status"), s).unwrap();
            assert_eq!(eveillee(&r, "0000:01:00.0"), eveil, "{}", s.trim());
        }
        let _ = fs::remove_dir_all(&r);
    }

    #[test]
    fn identifiant_pour_nvidia_smi() {
        assert_eq!(id_nvidia_smi("0000:01:00.0"), "00000000:01:00.0");
        assert_eq!(id_nvidia_smi("00000000:01:00.0"), "00000000:01:00.0");
    }

    #[test]
    fn lecture_des_limites_mesurees_sur_le_z13() {
        let l = lire_limites("35.00, 40.00, 35.00\n").unwrap();
        assert_eq!(l, Limites { defaut: 35.0, max: 40.0, actuelle: 35.0 });
        assert_eq!(lire_limites("[N/A], 40.00, 35.00"), None);
        assert_eq!(lire_limites("35.00, 30.00, 35.00"), None); // max sous la limite d'usine : incohérent
        assert_eq!(lire_limites(""), None);
    }

    #[test]
    fn beast_prend_le_maximum_ailleurs_l_usine() {
        let usine = Limites { defaut: 35.0, max: 40.0, actuelle: 35.0 };
        let relevee = Limites { actuelle: 40.0, ..usine };
        assert_eq!(cible(Mode::Beast, true, usine), Some(40.0));
        assert_eq!(cible(Mode::Beast, true, relevee), None);
        assert_eq!(cible(Mode::Secteur, true, relevee), Some(35.0));
        assert_eq!(cible(Mode::Silent, true, usine), None);
        assert_eq!(cible(Mode::Beast, false, relevee), Some(35.0)); // option coupée : retour à l'usine
    }

    #[test]
    fn refus_du_pilote_mesure_sur_le_z13() {
        let sortie = "Changing power management limit is not supported for GPU: 00000000:01:00.0.\n\
                      Treating as warning and moving on.\nAll done.";
        assert!(refus_annonce(sortie));
        assert!(!refus_annonce("Power limit for GPU 00000000:01:00.0 was set to 40.00 W from 35.00 W.\nAll done."));
        let usine = Limites { defaut: 35.0, max: 40.0, actuelle: 35.0 };
        assert!(!appliquee(Some(usine), 40.0)); // relue à 35 W : refusée sans le dire
        assert!(appliquee(Some(Limites { actuelle: 40.0, ..usine }), 40.0));
        assert!(appliquee(Some(Limites { actuelle: 39.6, ..usine }), 40.0));
        assert!(!appliquee(None, 40.0)); // illisible : on ne prétend rien
    }

    #[test]
    fn ne_reveille_la_carte_que_si_necessaire() {
        assert!(faut_regarder(Mode::Beast, true, true, false));
        assert!(!faut_regarder(Mode::Beast, true, false, false)); // pas de changement : rien
        assert!(!faut_regarder(Mode::Secteur, true, true, false)); // jamais relevée : on ne la réveille pas
        assert!(faut_regarder(Mode::Silent, true, true, true)); // relevée : on rend l'usine
        assert!(!faut_regarder(Mode::Beast, false, true, false));
    }
}
