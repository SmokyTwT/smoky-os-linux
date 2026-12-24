//! Préréglages de jeu (v1.22) : Qualité, Équilibré, Perf max. Un seul choix, appliqué au lancement de chaque jeu.
//!
//! Trois leviers, du plus général au plus précis :
//!   1. variables lues par DXVK (DirectX 9 à 11), VKD3D-Proton (DirectX 12) et le pilote NVIDIA : plafond d'images par
//!      seconde, files d'attente (latence), finesse des textures. Valables pour tout jeu Windows, sans toucher au jeu ;
//!   2. jeux Unreal Engine (Fortnite et beaucoup d'autres) : les niveaux de qualité de `GameUserSettings.ini`, le fichier
//!      que le menu du jeu écrit lui-même. Seules les clés déjà présentes changent, jamais jeu ouvert, et l'original est
//!      gardé à côté pour « Le jeu décide » ;
//!   3. Steam : l'option de lancement `smoky-jeu` est ajoutée aux jeux qui n'en ont aucune (steam.rs).
//!
//! Aucun fichier de programme, aucune bibliothèque du jeu ni de l'anti-triche n'est touché. Un problème ici n'empêche
//! jamais le jeu de démarrer.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Prereglage {
    /// Le jeu décide : SMOKY ne règle rien et rend ce qu'il avait changé.
    Jeu,
    /// 60 images/s, belle image.
    Qualite,
    /// 120 images/s (l'écran du Z13), image moyenne.
    Equilibre,
    /// Sans plafond, textures allégées, latence la plus basse.
    Perf,
}

use Prereglage::*;

impl Prereglage {
    pub const TOUS: [Prereglage; 4] = [Jeu, Qualite, Equilibre, Perf];

    pub fn nom(self) -> &'static str {
        match self {
            Jeu => "jeu",
            Qualite => "qualite",
            Equilibre => "equilibre",
            Perf => "perf",
        }
    }

    pub fn libelle(self) -> &'static str {
        match self {
            Jeu => "Le jeu décide",
            Qualite => "Qualité (60 images/s)",
            Equilibre => "Équilibré (120 images/s)",
            Perf => "Perf max (sans plafond, latence au plus bas)",
        }
    }

    pub fn lire(s: &str) -> Option<Prereglage> {
        match s.trim().to_lowercase().as_str() {
            "jeu" | "off" | "aucun" => Some(Jeu),
            "qualite" | "qualité" | "quality" => Some(Qualite),
            "equilibre" | "équilibré" | "équilibre" | "balanced" => Some(Equilibre),
            "perf" | "performance" | "max" => Some(Perf),
            _ => None,
        }
    }

    fn plafond(self) -> u32 {
        match self {
            Qualite => 60,
            Equilibre => 120,
            Jeu | Perf => 0,
        }
    }

    /// Variables données au jeu.
    pub fn variables(self) -> Vec<(&'static str, String)> {
        let n = self.plafond();
        let images = format!("dxgi.maxFrameRate = {n}; d3d9.maxFrameRate = {n}; dxvk.maxFrameRate = {n}");
        match self {
            Jeu => vec![],
            Qualite => vec![
                ("DXVK_CONFIG", format!("{images}; d3d11.samplerAnisotropy = 16; d3d9.samplerAnisotropy = 16")),
                ("VKD3D_FRAME_RATE", n.to_string()),
            ],
            // une image d'avance au lieu de trois : la latence baisse sans perdre d'images
            Equilibre => vec![
                ("DXVK_CONFIG", format!("{images}; dxgi.maxFrameLatency = 1; d3d9.maxFrameLatency = 1")),
                ("VKD3D_FRAME_RATE", n.to_string()),
            ],
            Perf => vec![
                ("DXVK_CONFIG", "dxgi.maxFrameLatency = 1; d3d9.maxFrameLatency = 1; dxgi.syncInterval = 0; \
                                 d3d9.presentInterval = 0; dxvk.tearFree = False; d3d11.samplerAnisotropy = 0; \
                                 d3d9.samplerAnisotropy = 0; d3d11.samplerLodBias = 1.0; d3d9.samplerLodBias = 1.0".into()),
                ("VKD3D_SWAPCHAIN_LATENCY_FRAMES", "1".into()),
                ("__GL_SYNC_TO_VBLANK", "0".into()),
                ("__GL_MaxFramesAllowed", "1".into()),
                ("vblank_mode", "0".into()),
            ],
        }
    }

    /// Niveau Unreal d'une clé `sg.*` (0 bas, 1 moyen, 2 élevé, 3 épique). `grosse` : RTX 3080 du XG Mobile. La mémoire
    /// de la RTX 3050 Ti (4 Go) a été vue pleine en jeu : ses textures restent un cran plus bas.
    fn unreal(self, cle: &str, grosse: bool) -> Option<String> {
        let niveau = match (self, cle) {
            (Jeu, _) => return None,
            (Qualite, "sg.ResolutionQuality") => return Some("100".into()),
            (Equilibre, "sg.ResolutionQuality") => return Some(if grosse { "100" } else { "85" }.into()),
            (Perf, "sg.ResolutionQuality") => return Some(if grosse { "100" } else { "70" }.into()),
            (Perf, _) => 0,
            (Equilibre, _) => 1 + grosse as u8,
            (Qualite, "sg.GlobalIlluminationQuality" | "sg.ReflectionQuality" | "sg.ShadowQuality") => 1 + 2 * grosse as u8,
            (Qualite, _) => 2 + grosse as u8,
        };
        Some(niveau.to_string())
    }
}

// ---------------------------------------------------------------- choix enregistré

pub fn config(base: &Path) -> PathBuf {
    base.join("smoky/jeu.conf")
}

pub fn choisi(base: &Path) -> Prereglage {
    fs::read_to_string(config(base))
        .ok()
        .and_then(|t| t.lines().find_map(|l| Prereglage::lire(l.trim().strip_prefix("prereglage=")?)))
        .unwrap_or(Jeu)
}

pub fn enregistrer(base: &Path, p: Prereglage) -> io::Result<()> {
    let f = config(base);
    fs::create_dir_all(f.parent().unwrap_or(base))?;
    crate::write_atomic(&f, &format!("# SMOKY : préréglage de jeu (jeu, qualite, equilibre, perf)\nprereglage={}\n", p.nom()))
}

// ---------------------------------------------------------------- choix propre à un jeu Steam (SMOKY Jeux)

const PAR_JEU_MAX: usize = 2000;

/// Fichier à part : une version précédente de SMOKY OS réécrirait `jeu.conf` sans ces lignes. Elle ignore celui-ci.
pub fn config_par_jeu(base: &Path) -> PathBuf {
    base.join("smoky/jeu-par-jeu.conf")
}

/// Numéro de jeu Steam : des chiffres, rien d'autre.
pub fn id_steam(s: &str) -> bool {
    !s.is_empty() && s.len() <= 20 && s.bytes().all(|b| b.is_ascii_digit())
}

/// Jeux Steam qui ont leur propre préréglage, lignes `steam:<numéro>=<préréglage>`.
pub fn particuliers(base: &Path) -> Vec<(String, Prereglage)> {
    let t = fs::read_to_string(config_par_jeu(base)).unwrap_or_default();
    t.lines()
        .filter_map(|l| {
            let (id, p) = l.trim().strip_prefix("steam:")?.split_once('=')?;
            Some((id.to_string(), Prereglage::lire(p)?)).filter(|(id, _)| id_steam(id))
        })
        .take(PAR_JEU_MAX)
        .collect()
}

/// Le préréglage de ce jeu : le sien, sinon le choix commun.
pub fn choisi_pour(base: &Path, id: &str) -> Prereglage {
    particuliers(base).into_iter().find(|(i, _)| i == id).map_or_else(|| choisi(base), |(_, p)| p)
}

/// `None` : ce jeu reprend le choix commun.
pub fn enregistrer_pour(base: &Path, id: &str, p: Option<Prereglage>) -> io::Result<()> {
    if !id_steam(id) {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "numéro de jeu Steam attendu"));
    }
    let mut v = particuliers(base);
    v.retain(|(i, _)| i != id);
    v.extend(p.map(|p| (id.to_string(), p)));
    let mut t = String::from("# SMOKY : préréglage propre à un jeu Steam ; les autres suivent jeu.conf\n");
    for (i, p) in v {
        t.push_str(&format!("steam:{}={}\n", i, p.nom()));
    }
    let f = config_par_jeu(base);
    fs::create_dir_all(f.parent().unwrap_or(base))?;
    crate::write_atomic(&f, &t)
}

// ---------------------------------------------------------------- jeux Unreal

const INI: &str = "GameUserSettings.ini";
const INI_MAX: u64 = 1024 * 1024;
/// Original gardé à côté, rendu par « Le jeu décide ».
const AVANT: &str = "GameUserSettings.ini.avant-smoky";

/// Le contenu avec les valeurs du préréglage. Fins de ligne, ordre, commentaires et clés inconnues gardés.
pub fn regler_ini(texte: &str, p: Prereglage, grosse: bool) -> String {
    let mut section = String::new();
    let mut s = String::with_capacity(texte.len());
    for brute in texte.split_inclusive('\n') {
        let ligne = brute.trim_end_matches(['\r', '\n']);
        let fin = &brute[ligne.len()..];
        if ligne.starts_with('[') {
            section = ligne.to_ascii_lowercase();
        }
        let neuve = ligne.split_once('=').and_then(|(k, v)| {
            let bool_ini = |b: bool| Some(if b { "True" } else { "False" }.to_string());
            let valeur = match k {
                _ if p == Jeu => None,
                _ if section == "[scalabilitygroups]" && k.starts_with("sg.") => p.unreal(k, grosse).map(|n| {
                    if v.contains('.') { format!("{}.000000", n) } else { n }
                }),
                "FrameRateLimit" if section.contains("settings]") => Some(format!("{}.000000", p.plafond())),
                "bUseVSync" if section.contains("settings]") => bool_ini(false),
                _ => None,
            }?;
            Some(format!("{}={}", k, valeur))
        });
        s.push_str(neuve.as_deref().unwrap_or(ligne));
        s.push_str(fin);
    }
    s
}

/// Fichiers de réglages Unreal d'un préfixe Wine/Proton (`…/pfx`), sans suivre de lien.
fn inis(prefixe: &Path) -> Vec<PathBuf> {
    let dossiers = |d: &Path| -> Vec<PathBuf> {
        fs::read_dir(d).into_iter().flatten().flatten().take(500)
            .filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()).collect()
    };
    let mut v = Vec::new();
    for u in dossiers(&prefixe.join("drive_c/users")) {
        for jeu in dossiers(&u.join("AppData/Local")) {
            for plateforme in dossiers(&jeu.join("Saved/Config")) {
                let f = plateforme.join(INI);
                if fs::symlink_metadata(&f).is_ok_and(|m| m.is_file() && m.len() <= INI_MAX) {
                    v.push(f);
                }
            }
        }
    }
    v
}

/// Applique le préréglage aux jeux Unreal de ce préfixe ; rend le nombre de fichiers changés. À appeler jeu fermé.
pub fn appliquer_unreal(prefixe: &Path, p: Prereglage, grosse: bool) -> usize {
    inis(prefixe).iter().filter(|f| appliquer_ini(f, p, grosse).unwrap_or(false)).count()
}

fn appliquer_ini(f: &Path, p: Prereglage, grosse: bool) -> io::Result<bool> {
    let texte = fs::read_to_string(f)?; // UTF-16 (rare) : illisible ici, laissé tel quel
    let avant = f.with_file_name(AVANT);
    if p == Jeu {
        // rendu seulement si SMOKY l'avait changé
        let Ok(original) = fs::read_to_string(&avant) else { return Ok(false) };
        let rendu = rendre_ini(&texte, &original);
        ecrire(f, &rendu)?;
        fs::remove_file(&avant)?;
        return Ok(rendu != texte);
    }
    let neuf = regler_ini(&texte, p, grosse);
    if neuf == texte {
        return Ok(false);
    }
    match fs::read_to_string(&avant) {
        // jamais écrasé : c'est le réglage d'avant SMOKY, complété des clés que le jeu a ajoutées depuis
        Ok(original) => {
            let (connues, posees) = (valeurs(&original), valeurs(&neuf));
            let mut plus: Vec<_> = valeurs(&texte).into_iter()
                .filter(|(c, v)| !connues.contains_key(c) && posees.get(c) != Some(v)).collect();
            plus.sort();
            if !plus.is_empty() {
                let ajout: String = plus.iter().map(|((s, k), v)| format!("\n{}\n{}={}\n", s, k, v)).collect();
                crate::write_atomic(&avant, &(original + &ajout))?;
            }
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => crate::write_atomic(&avant, &texte)?,
        Err(e) => return Err(e),
    }
    ecrire(f, &neuf)?;
    Ok(true)
}

/// Valeur de chaque (section, clé).
fn valeurs(t: &str) -> std::collections::HashMap<(String, String), String> {
    let mut sec = String::new();
    t.lines().filter_map(|l| {
        if l.starts_with('[') { sec = l.trim().to_string(); }
        l.trim_end().split_once('=').map(|(k, v)| ((sec.clone(), k.to_string()), v.to_string()))
    }).collect()
}

/// Remet les clés que SMOKY règle à leur valeur d'origine ; le reste (touches, son, langue changés depuis) est gardé.
fn rendre_ini(texte: &str, original: &str) -> String {
    let origine = valeurs(original);
    let mut sec = String::new();
    texte.split_inclusive('\n').map(|brute| {
        let l = brute.trim_end_matches(['\r', '\n']);
        if l.starts_with('[') { sec = l.trim().to_string(); }
        match l.split_once('=') {
            Some((k, _)) if k.starts_with("sg.") || k == "FrameRateLimit" || k == "bUseVSync" => {
                match origine.get(&(sec.clone(), k.to_string())) {
                    Some(v) => format!("{}={}{}", k, v, &brute[l.len()..]),
                    None => brute.to_string(),
                }
            }
            _ => brute.to_string(),
        }
    }).collect()
}

/// Remplacement atomique qui garde les droits du fichier, et le lien s'il est rangé ailleurs.
pub(crate) fn ecrire(f: &Path, texte: &str) -> io::Result<()> {
    let f = &fs::canonicalize(f)?;
    let droits = fs::metadata(f)?.permissions();
    let tmp = f.with_extension(format!("{}.tmp-smoky", std::process::id())); // un nom par programme
    let fait = fs::write(&tmp, texte)
        .and_then(|_| fs::set_permissions(&tmp, droits))
        .and_then(|_| fs::File::open(&tmp)?.sync_all())
        .and_then(|_| fs::rename(&tmp, f));
    if fait.is_err() {
        let _ = fs::remove_file(&tmp); // disque plein : pas de reste à côté de l'original
    }
    fait
}

/// Préfixes Wine rangés hors de Steam (lanceur d'Epic) : recherche bornée en profondeur et en nombre, sans lien suivi.
pub fn prefixes(depart: &Path, profondeur: u8, reste: &mut usize) -> Vec<PathBuf> {
    if *reste == 0 {
        return vec![];
    }
    *reste -= 1;
    if depart.join("drive_c").is_dir() {
        return vec![depart.to_path_buf()];
    }
    if profondeur == 0 {
        return vec![];
    }
    let mut v = Vec::new();
    for e in fs::read_dir(depart).into_iter().flatten().flatten() {
        let n = e.file_name().to_string_lossy().to_lowercase();
        if e.file_type().is_ok_and(|t| t.is_dir()) && !["steam", "steamapps", "node_modules", ".git"].contains(&n.as_str()) {
            v.extend(prefixes(&e.path(), profondeur - 1, reste));
        }
    }
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    const FORTNITE: &str = "[ScalabilityGroups]\r\nsg.ResolutionQuality=100.000000\r\nsg.TextureQuality=3\r\nsg.ShadowQuality=3\r\n\
\r\n[/Script/FortniteGame.FortGameUserSettings]\r\nbUseVSync=True\r\nFrameRateLimit=240.000000\r\nMasterVolume=0.5\r\n\
[Autre]\r\nFrameRateLimit=7\r\n";

    #[test]
    fn ini_seulement_les_cles_connues() {
        let q = regler_ini(FORTNITE, Qualite, false);
        assert!(q.contains("sg.TextureQuality=2\r\n") && q.contains("sg.ShadowQuality=1\r\n"), "{q}");
        assert!(q.contains("FrameRateLimit=60.000000\r\n") && q.contains("bUseVSync=False\r\n"));
        assert!(q.contains("MasterVolume=0.5\r\n") && q.contains("[Autre]\r\nFrameRateLimit=7\r\n"));
        let p = regler_ini(FORTNITE, Perf, false);
        assert!(p.contains("sg.TextureQuality=0\r\n") && p.contains("FrameRateLimit=0.000000") && p.contains("Quality=70.000000"));
        assert!(regler_ini(FORTNITE, Qualite, true).contains("sg.ShadowQuality=3"));
        assert_eq!(regler_ini(FORTNITE, Jeu, false), FORTNITE);
        assert_eq!(p.lines().count(), FORTNITE.lines().count());
    }

    #[test]
    fn fichier_change_puis_rendu_sans_perdre_les_autres_reglages() {
        let d = std::env::temp_dir().join(format!("smoky-jeu-ini-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let dir = d.join("drive_c/users/steamuser/AppData/Local/FortniteGame/Saved/Config/WindowsClient");
        fs::create_dir_all(&dir).unwrap();
        let f = dir.join(INI);
        fs::write(&f, FORTNITE).unwrap();
        assert_eq!(appliquer_unreal(&d, Jeu, false), 0);
        assert_eq!(appliquer_unreal(&d, Perf, false), 1);
        assert_eq!(appliquer_unreal(&d, Perf, false), 0, "déjà réglé");
        assert_eq!(appliquer_unreal(&d, Qualite, false), 1);
        // le volume est changé dans le menu du jeu entre-temps
        fs::write(&f, fs::read_to_string(&f).unwrap().replace("Volume=0.5", "Volume=0.9")).unwrap();
        assert_eq!(appliquer_unreal(&d, Jeu, false), 1);
        assert_eq!(fs::read_to_string(&f).unwrap(), FORTNITE.replace("Volume=0.5", "Volume=0.9"));
        assert!(!dir.join(AVANT).exists());
        // une mise à jour du jeu ajoute un réglage après le premier passage de SMOKY : lui aussi est rendu
        fs::write(&f, FORTNITE).unwrap();
        appliquer_unreal(&d, Perf, false);
        let ajoute = |t: &str, v: &str| t.replace("sg.ShadowQuality", &format!("sg.EffectsQuality={v}\r\nsg.ShadowQuality"));
        fs::write(&f, ajoute(&fs::read_to_string(&f).unwrap(), "3")).unwrap();
        appliquer_unreal(&d, Perf, false);
        assert!(fs::read_to_string(&f).unwrap().contains("sg.EffectsQuality=0"));
        appliquer_unreal(&d, Jeu, false);
        assert_eq!(fs::read_to_string(&f).unwrap(), ajoute(FORTNITE, "3"));
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn utf16_lien_et_droits() {
        use std::os::unix::fs::PermissionsExt;
        let d = std::env::temp_dir().join(format!("smoky-jeu-utf16-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let dossier = |jeu: &str| {
            let x = d.join(format!("drive_c/users/u/AppData/Local/{jeu}/Saved/Config/Windows"));
            fs::create_dir_all(&x).unwrap();
            x.join(INI)
        };
        let u16: Vec<u8> = [0xff, 0xfe].into_iter().chain(FORTNITE.encode_utf16().flat_map(|c| c.to_le_bytes())).collect();
        let (a, b, c) = (dossier("A"), dossier("B"), dossier("C"));
        fs::write(&a, &u16).unwrap();
        std::os::unix::fs::symlink(&a, &b).unwrap();
        fs::write(&c, format!("\u{feff}{FORTNITE}")).unwrap();
        fs::set_permissions(&c, fs::Permissions::from_mode(0o600)).unwrap();
        appliquer_unreal(&d, Perf, false);
        assert_eq!(fs::read(&a).unwrap(), u16);
        assert!(fs::symlink_metadata(&b).unwrap().is_symlink());
        assert_eq!(fs::metadata(&c).unwrap().permissions().mode() & 0o777, 0o600);
        appliquer_unreal(&d, Jeu, false);
        assert_eq!(fs::read_to_string(&c).unwrap(), format!("\u{feff}{FORTNITE}"));
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn choix_propre_a_un_jeu() {
        let d = std::env::temp_dir().join(format!("smoky-par-jeu-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        enregistrer(&d, Qualite).unwrap();
        assert_eq!(choisi_pour(&d, "10"), Qualite);
        enregistrer_pour(&d, "10", Some(Perf)).unwrap();
        enregistrer_pour(&d, "20", Some(Jeu)).unwrap();
        assert_eq!((choisi_pour(&d, "10"), choisi_pour(&d, "20"), choisi_pour(&d, "30")), (Perf, Jeu, Qualite));
        assert_eq!(choisi(&d), Qualite, "le choix commun ne bouge pas");
        enregistrer_pour(&d, "10", None).unwrap();
        assert_eq!(particuliers(&d), [("20".to_string(), Jeu)]);
        for id in ["", "../x", "1=perf\nprereglage", "123456789012345678901"] {
            assert!(enregistrer_pour(&d, id, Some(Perf)).is_err(), "{id}");
        }
        fs::write(config_par_jeu(&d), "steam:x=perf\nsteam:7=ultra\n\u{0}\nsteam:8 = perf\nsteam:9=equilibre\n").unwrap();
        assert_eq!(particuliers(&d), [("9".to_string(), Equilibre)]);
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn variables_du_prereglage() {
        let v = |p: Prereglage, k: &str| p.variables().into_iter().find(|(n, _)| *n == k).map(|(_, v)| v);
        assert!(Jeu.variables().is_empty());
        assert_eq!(v(Qualite, "VKD3D_FRAME_RATE").as_deref(), Some("60"));
        assert_eq!(v(Equilibre, "VKD3D_FRAME_RATE").as_deref(), Some("120"));
        assert_eq!(v(Perf, "VKD3D_FRAME_RATE"), None);
        assert!(v(Perf, "DXVK_CONFIG").unwrap().contains("d3d11.samplerLodBias = 1.0"));
        for p in Prereglage::TOUS {
            assert_eq!(Prereglage::lire(p.nom()), Some(p));
        }
    }
}
