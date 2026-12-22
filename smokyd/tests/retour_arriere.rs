//! Retour arrière ostree (v1.15) : la ligne `clavier=` ajoutée au fichier de réglages (/etc/smoky/helper.conf, qui
//! survit au retour arrière) ne doit rien casser chez un smokyd plus ancien. On compile ici le lecteur de réglages
//! de smokyd v1.12, figé dans tests/anciens/settings_v1_12.rs, contre les types actuels.
pub use smokyd::{write_atomic, Mode};
pub mod asus {
    pub use smokyd::asus::*;
}
#[allow(dead_code)] // load / save du lecteur figé : pas utiles ici
#[path = "anciens/settings_v1_12.rs"]
mod ancien;

use smokyd::asus::{FanPreset, GpuMode};
use smokyd::settings::Settings;

#[test]
fn smokyd_v1_12_relit_les_reglages_d_un_plus_recent() {
    let nouveau = Settings {
        profile: Some(Mode::Silent),
        gpu: Some(GpuMode::Eco),
        charge: Some(60),
        fans: FanPreset::Silencieux,
        clavier: Some(2),
    };
    let texte = nouveau.to_text();
    assert!(texte.contains("\nclavier=2\n"), "{}", texte);
    let vu = ancien::Settings::parse(&texte);
    assert_eq!(vu.profile, Some(Mode::Silent));
    assert_eq!(vu.gpu, Some(GpuMode::Eco));
    assert_eq!(vu.charge, Some(60));
    assert_eq!(vu.fans, FanPreset::Silencieux);
}

#[test]
fn smokyd_actuel_relit_les_reglages_de_v1_12() {
    let vieux = ancien::Settings { profile: Some(Mode::Beast), gpu: Some(GpuMode::Standard), charge: Some(80), fans: FanPreset::Perf };
    let s = Settings::parse(&vieux.to_text());
    assert_eq!(s.profile, Some(Mode::Beast));
    assert_eq!(s.gpu, Some(GpuMode::Standard));
    assert_eq!(s.charge, Some(80));
    assert_eq!(s.fans, FanPreset::Perf);
    assert_eq!(s.clavier, None);
}
