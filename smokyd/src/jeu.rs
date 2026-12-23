//! Un vrai jeu tourne-t-il ? (v1.18) Reconnu sans jamais parcourir tout /proc.
//!
//! KDE range chaque appli ouverte dans son propre groupe du noyau (`…/user@1000.service/app.slice/app-steam@….service`).
//! smokyd lit les NOMS de ces groupes ; il ne regarde les processus que des groupes d'un lanceur de jeux (Steam, Epic,
//! Horizon). Sans lanceur ouvert, aucun processus n'est lu, sauf une fois ou deux l'appli qui vient de s'ouvrir : un
//! raccourci « Mon jeu » créé par Steam ouvre Steam dans un groupe qui porte le nom du jeu.
//!
//! Dans un lanceur, seule une preuve positive compte, sur la ligne de commande : « SteamLaunch AppId=… » (reaper de
//! Steam), « -epicapp=… » (Epic), un programme Windows (Wine, Proton), un jeu Unreal « …-Shipping », Minecraft, le
//! client de Horizon. Lanceur, téléchargement, mise à jour, installateur et compilation de shaders n'en ont aucune.
//! Ounce2NX (convertisseur) et Prism (téléchargements) ne lancent pas de jeu : jamais regardés.
//!
//! Tout ce qui est lu ici vient d'un compte ordinaire et smokyd est root : tailles bornées, aucun chemin suivi (seuls des
//! numéros de processus et des noms de groupes rendus par le noyau), nom réduit à des caractères sûrs. La ligne de
//! commande n'est ni journalisée ni publiée : Epic y met des jetons de connexion.

use std::collections::HashMap;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

/// Un jeu doit être vu à deux relevés de suite (3 s) avant de compter : un outil de préparation passe inaperçu.
pub const ENTREE: Duration = Duration::from_millis(2500);
/// … et avoir disparu depuis ce temps pour être fini : un jeu qui se relance (anti-triche, menu) ne fait pas osciller.
pub const SORTIE: Duration = Duration::from_secs(20);

const LIGNE_MAX: usize = 8 * 1024;
const LISTE_MAX: usize = 16 * 1024;
const UNITES_MAX: usize = 1000;
const PROCESSUS_MAX: usize = 512;
/// Relevés pendant lesquels une appli inconnue est regardée (elle peut encore changer de programme au premier).
const EXAMENS: u8 = 2;

/// Le nom du groupe suffit à reconnaître un lanceur.
const LANCEURS: [&str; 7] = ["steam", "epic", "horizon", "prismlauncher", "minecraft", "heroic", "lutris"];
/// Programme de démarrage d'un lanceur, dans un groupe qui porte un autre nom.
const PROGRAMMES: [&str; 5] = ["steam", "epicgameslauncher", "smoky-epic", "horizon-launcher", "smoky-horizon"];
/// Programmes Windows de Wine, Proton et des lanceurs : le jeu, s'il y en a un, est un autre programme.
const WINE: [&str; 30] = [
    "services", "winedevice", "plugplay", "explorer", "rpcss", "svchost", "wineboot", "tabtip", "conhost", "start", "cmd",
    "winecfg", "wineconsole", "dllhost", "mscorsvw", "xalia", "beservice",
    "rundll32", "msiexec", "winemenubuilder", "winedbg", "regedit", "regsvr32", "reg", "steam", "iscriptevaluator",
    "start_protected_game", "upc", "eadesktop", "dxsetup",
];
/// Même chose, morceau du nom ; les services des lanceurs peuvent rester ouverts après le jeu.
const AIDES: [&str; 19] = [
    "launcher", "setup", "install", "redist", "crashreport", "crashhandler", "crashpad", "updater", "webhelper",
    "subprocess", "easyanticheat", "epiconlineservices", "ubisoftconnect",
    "eosoverlay", "qtwebengine", "eabackground", "uplayweb", "rockstarservice", "socialclub",
];
const MINECRAFT: [&str; 7] = ["-Dminecraft.", "net.minecraft.", "net.fabricmc.", "net.neoforged.", "cpw.mods.", "org.quiltmc.",
                              "org.prismlauncher.EntryPoint"];

/// Lit au plus `max` octets.
fn lire(p: &Path, max: usize) -> Option<Vec<u8>> {
    let mut f = File::open(p).ok()?;
    let mut t = vec![0; max];
    let mut n = 0;
    while n < max {
        match f.read(&mut t[n..]) {
            Ok(0) | Err(_) => break,
            Ok(k) => n += k,
        }
    }
    t.truncate(n);
    Some(t)
}

/// Nom montrable : lettres, chiffres et ponctuation simple, 48 caractères. Jamais de guillemet, de chevron, de retour à la
/// ligne ni de caractère invisible.
fn nom_propre(s: &str) -> Option<String> {
    let n: String = s.chars().filter(|c| c.is_alphanumeric() || " -_.'&:!+(),".contains(*c)).take(48).collect();
    let n = n.trim();
    (!n.is_empty()).then(|| n.to_string())
}

fn fichier(chemin: &str) -> &str {
    chemin.rsplit(['/', '\\']).next().unwrap_or(chemin)
}

/// « FortniteClient-Win64-Shipping » → « Fortnite »
fn nom_programme(p: &str) -> Option<String> {
    let court = ["-Win64", "-Win32", "-WinGDK", "-Linux"].iter().find_map(|s| p.split_once(s)).map_or(p, |(a, _)| a);
    nom_propre(court.strip_suffix("Client").filter(|c| !c.is_empty()).unwrap_or(court))
}

/// « …/steamapps/common/Hades II/… » → « Hades II » (Proton et ses environnements sont rangés au même endroit).
fn nom_steam(args: &[&str]) -> Option<String> {
    args.iter().rev().find_map(|a| {
        let (_, reste) = a.rsplit_once("/common/").filter(|(d, _)| d.to_ascii_lowercase().ends_with("steamapps"))?;
        let d = reste.split('/').next()?;
        let outil = ["Proton", "SteamLinuxRuntime", "Steam Linux Runtime"].iter().any(|o| d.starts_with(o));
        nom_propre(d).filter(|_| !outil)
    })
}

enum Windows<'a> {
    Aucun,
    /// Wine, lanceur, installateur…
    Aide,
    Jeu(&'a str),
}

fn windows<'a>(args: &[&'a str]) -> Windows<'a> {
    let mut vu = Windows::Aucun;
    for a in args {
        let f = fichier(a);
        let Some(i) = f.len().checked_sub(4).filter(|i| *i > 0 && f.is_char_boundary(*i) && f[*i..].eq_ignore_ascii_case(".exe")) else {
            continue;
        };
        let bas = f[..i].to_ascii_lowercase();
        if WINE.contains(&bas.as_str()) {
            vu = Windows::Aide; // « steam.exe /chemin/jeu.exe » : le jeu vient après
        } else if AIDES.iter().any(|m| bas.contains(m)) {
            return Windows::Aide;
        } else {
            return Windows::Jeu(&f[..i]);
        }
    }
    vu
}

/// Nom du jeu si cette ligne de commande (arguments séparés par des octets nuls) est celle d'un jeu.
pub fn jeu(ligne: &[u8]) -> Option<String> {
    let texte = String::from_utf8_lossy(ligne);
    let args: Vec<&str> = texte.split('\0').filter(|a| !a.is_empty()).collect();
    let prog = fichier(args.first()?);
    let exe = windows(&args);
    if let Windows::Aide = exe {
        return None;
    }
    let steam = args.windows(2).find(|p| p[0] == "SteamLaunch").and_then(|p| p[1].strip_prefix("AppId="));
    if let Some(id) = steam.filter(|i| !i.is_empty() && i.len() <= 20 && i.bytes().all(|b| b.is_ascii_digit())) {
        return nom_steam(&args).or_else(|| Some(format!("Jeu Steam {}", id)));
    }
    if let Windows::Jeu(p) = exe {
        return nom_steam(&args).or_else(|| nom_programme(p)).or_else(|| Some("Jeu".into()));
    }
    let bas = prog.to_ascii_lowercase();
    if AIDES.iter().any(|m| bas.contains(m)) {
        return None; // le lanceur d'Epic est aussi un programme Unreal
    }
    if prog.ends_with("-Shipping") {
        return nom_programme(prog);
    }
    if let Some(app) = args.iter().find_map(|a| a.strip_prefix("-epicapp=")) {
        return nom_propre(app);
    }
    if prog == "java" || prog == "javaw" {
        return args.iter().any(|a| MINECRAFT.iter().any(|m| a.starts_with(m))).then(|| "Minecraft".into());
    }
    let horizon = prog.starts_with("horizon") && !["ctl", "updat"].iter().any(|m| prog.contains(m));
    horizon.then(|| "Horizon".into())
}

/// Cette appli, au nom inconnu, est-elle un lanceur ? (« bash …/steam.sh steam://rungameid/… »)
fn demarre_un_lanceur(ligne: &[u8]) -> bool {
    let texte = String::from_utf8_lossy(ligne);
    let trouve = texte.split('\0').take(3).any(|a| {
        let f = fichier(a).to_ascii_lowercase();
        let f = f.split('.').next().unwrap_or("");
        PROGRAMMES.contains(&f) || f.starts_with("epicgameslauncher-")
    });
    trouve
}

pub struct Detecteur {
    racine: PathBuf,
    /// Applis au nom inconnu déjà regardées : (est un lanceur, examens faits, vue à ce relevé).
    applis: HashMap<String, (bool, u8, bool)>,
    /// Processus du jeu en cours : tant qu'il vit, lui seul est relu.
    connu: Option<u32>,
}

impl Detecteur {
    pub fn nouveau(racine: &Path) -> Detecteur {
        Detecteur { racine: racine.to_path_buf(), applis: HashMap::new(), connu: None }
    }

    fn ligne(&self, pid: u32) -> Vec<u8> {
        lire(&self.racine.join("proc").join(pid.to_string()).join("cmdline"), LIGNE_MAX).unwrap_or_default()
    }

    /// Nom du jeu en cours, à cet instant.
    pub fn voir(&mut self) -> Option<String> {
        if let Some(nom) = self.connu.and_then(|p| jeu(&self.ligne(p))) {
            return Some(nom);
        }
        self.connu = None;
        self.applis.values_mut().for_each(|a| a.2 = false);
        let mut reste = PROCESSUS_MAX;
        let mut trouve = None;
        for (unite, chemin) in self.unites() {
            let Some(pids) = self.a_regarder(&unite, &chemin) else { continue };
            for pid in pids.into_iter().take(reste) {
                reste -= 1;
                if let Some(nom) = jeu(&self.ligne(pid)) {
                    self.connu = Some(pid);
                    trouve = trouve.or(Some(nom));
                    break;
                }
            }
            if trouve.is_some() {
                return trouve; // les applis pas encore revues gardent leur examen : rien n'est oublié ici
            }
        }
        self.applis.retain(|_, a| a.2);
        None
    }

    /// Applis ouvertes des comptes connectés : nom du groupe et dossier.
    fn unites(&self) -> Vec<(String, PathBuf)> {
        let base = self.racine.join("sys/fs/cgroup/user.slice");
        let mut v = Vec::new();
        for u in fs::read_dir(&base).into_iter().flatten().flatten().take(64) {
            let nom = u.file_name().to_string_lossy().into_owned();
            let Some(uid) = nom.strip_prefix("user-").and_then(|n| n.strip_suffix(".slice")) else { continue };
            let applis = u.path().join(format!("user@{}.service/app.slice", uid));
            for e in fs::read_dir(applis).into_iter().flatten().flatten().take(UNITES_MAX) {
                let nom = e.file_name().to_string_lossy().into_owned();
                if nom.starts_with("app-") && (nom.ends_with(".scope") || nom.ends_with(".service")) {
                    v.push((nom, e.path()));
                }
            }
        }
        v
    }

    /// Processus de cette appli si c'est un lanceur de jeux.
    fn a_regarder(&mut self, unite: &str, chemin: &Path) -> Option<Vec<u32>> {
        let bas = unite.to_ascii_lowercase();
        let par_nom = LANCEURS.iter().any(|l| bas.contains(l));
        let (lanceur, examens) = self.applis.get(unite).map_or((false, 0), |a| (a.0, a.1));
        if !par_nom && !lanceur && examens >= EXAMENS {
            self.applis.get_mut(unite)?.2 = true;
            return None;
        }
        let liste = lire(&chemin.join("cgroup.procs"), LISTE_MAX).unwrap_or_default();
        // liste coupée à la borne : le dernier numéro peut l'être aussi, il ne compte pas
        let entiere = liste.len() - liste.iter().rev().position(|b| *b == b'\n').unwrap_or(liste.len());
        let pids: Vec<u32> = String::from_utf8_lossy(&liste[..entiere]).lines().filter_map(|l| l.parse().ok()).collect();
        if par_nom {
            return Some(pids);
        }
        let lanceur = lanceur || pids.iter().take(3).any(|p| demarre_un_lanceur(&self.ligne(*p)));
        self.applis.insert(unite.to_string(), (lanceur, examens.saturating_add(1), true));
        lanceur.then_some(pids)
    }
}

/// Anti-rebond : ce qui est publié et appliqué.
#[derive(Default)]
pub struct Partie {
    nom: Option<String>,
    /// ce que le relevé dit d'autre que `nom`, et depuis quand
    ecart: Option<(Option<String>, Instant)>,
    commence: bool,
}

impl Partie {
    pub fn suivre(&mut self, vu: Option<String>, maintenant: Instant) -> Option<&str> {
        if vu == self.nom {
            self.ecart = None;
        } else if !self.commence {
            self.nom = vu; // smokyd vient d'être relancé en pleine partie : ne pas annoncer « jeu terminé » entre-temps
        } else {
            let depuis = match &self.ecart {
                Some((v, t)) if *v == vu => *t,
                _ => maintenant,
            };
            let delai = if vu.is_some() { ENTREE } else { SORTIE };
            if maintenant.saturating_duration_since(depuis) >= delai {
                self.nom = vu;
                self.ecart = None;
            } else {
                self.ecart = Some((vu, depuis));
            }
        }
        self.commence = true;
        self.nom.as_deref()
    }

    /// Un début ou une fin de partie est en train d'être confirmé : smokyd ne doit pas espacer ses relevés.
    pub fn en_attente(&self) -> bool {
        self.ecart.is_some()
    }
}

/// Clé « game » de state.json (contrat avec smoky-notify).
pub fn json(nom: Option<&str>) -> String {
    format!("{{\"active\":{},\"name\":{}}}", nom.is_some(), nom.map_or("null".into(), crate::json_str))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn j(args: &[&str]) -> Option<String> {
        jeu(args.join("\0").as_bytes())
    }
    fn oui(args: &[&str], nom: &str) {
        assert_eq!(j(args).as_deref(), Some(nom), "{:?}", args);
    }

    const STEAM: &str = "/home/smoky/.local/share/Steam";

    #[test]
    fn jeux_steam() {
        let reaper = format!("{STEAM}/ubuntu12_32/reaper");
        let emballe = format!("{STEAM}/ubuntu12_32/steam-launch-wrapper");
        let runtime = format!("{STEAM}/steamapps/common/SteamLinuxRuntime_sniper/_v2-entry-point");
        let proton = format!("{STEAM}/steamapps/common/Proton 9.0 (Beta)/proton");
        let hades = format!("{STEAM}/steamapps/common/Hades II/Ship/Hades2.exe");
        oui(&[&reaper, "SteamLaunch", "AppId=1145350", "--", &emballe, "--", &runtime, "--verb=waitforexitandrun", "--", &proton,
              "waitforexitandrun", &hades], "Hades II");
        oui(&[&reaper, "SteamLaunch", "AppId=646570", "--", &emballe, "--", &format!("{STEAM}/steamapps/common/SlayTheSpire/SlayTheSpire")],
            "SlayTheSpire");
        oui(&[&reaper, "SteamLaunch", "AppId=4095042428", "--", "/opt/jeu/run.sh"], "Jeu Steam 4095042428"); // jeu hors Steam ajouté
        // dans Wine, sans le reaper (menu du jeu resté ouvert, jeu lancé par lui)
        oui(&["c:\\windows\\system32\\steam.exe", &hades], "Hades II");
        oui(&["Z:\\games\\Skyrim\\SkyrimSE.exe"], "SkyrimSE");
    }

    #[test]
    fn jeux_epic_unreal_minecraft_horizon() {
        oui(&["Z:\\home\\smoky\\Games\\Fortnite\\FortniteGame\\Binaries\\Win64\\FortniteClient-Win64-Shipping.exe",
              "-AUTH_PASSWORD=secret", "-epicapp=Fortnite"], "Fortnite");
        oui(&["/home/smoky/Games/Jeu/Binaries/Linux/MonJeu-Linux-Shipping", "-AUTH_PASSWORD=secret"], "MonJeu");
        oui(&["/home/smoky/Games/Truc/truc.sh", "-epicapp=Sugar", "-epicenv=Prod"], "Sugar");
        oui(&["/usr/lib/jvm/java-21/bin/java", "-Xmx4G", "-Dminecraft.launcher.brand=x", "-cp", "a.jar"], "Minecraft");
        oui(&["java", "-cp", "NewLaunch.jar", "org.prismlauncher.EntryPoint"], "Minecraft");
        oui(&["/home/smoky/.local/share/horizon/bin/horizon-client", "--minecraft-dir", "x"], "Horizon");
    }

    #[test]
    fn jamais_un_jeu() {
        for args in [
            &["/home/smoky/.local/share/Steam/ubuntu12_32/steam", "-srt-logger-opened", "steam://rungameid/1145350"][..],
            &["./steamwebhelper", "--type=renderer", "--buildid=1"],
            &["/home/smoky/.local/share/Steam/ubuntu12_64/fossilize_replay", "/x/steamapps/shadercache/1145350/fozpipelinesv6"],
            &["/x/reaper", "SteamLaunch", "AppId=1145350", "--", "/x/steamapps/common/Proton 9.0/proton", "run",
              "/x/legacycompat/iscriptevaluator.exe", "--get-current-step"],
            &["/x/reaper", "SteamLaunch", "AppId=1", "--", "/x/steamapps/common/Jeu/_CommonRedist/vcredist_x64.exe"],
            &["/x/reaper", "SteamLaunch", "AppId=1", "--", "/x/proton", "run", "/x/steamapps/common/Jeu/JeuLauncher.exe"],
            &["/x/reaper", "SteamLaunch", "AppId=../../etc"],
            &["/x/reaper", "SteamLaunch", "AppId="],
            &["/home/smoky/Applications/EpicGamesLauncher-x86_64.AppImage"],
            &["/tmp/.mount_EpicGabc/usr/bin/EpicGamesLauncher", "--resume-download=Fortnite"],
            &["/usr/libexec/webkit2gtk-4.1/WebKitWebProcess", "7", "12"],
            &["C:\\windows\\system32\\services.exe"],
            &["C:\\windows\\system32\\winedevice.exe"],
            &["Z:\\x\\EasyAntiCheat_EOS_Setup.exe", "install"],
            &["Z:\\x\\EpicWebHelper.exe", "--type=gpu"],
            &["Z:\\x\\CrashReportClient.exe"],
            // le lanceur d'Epic est lui-même un programme Unreal : « …-Mac-Shipping » sur Mac
            &["/tmp/.mount_EpicGabc/Engine/Binaries/Linux/EpicGamesLauncher-Linux-Shipping", "-epicapp=Fortnite"],
            &["/home/smoky/Games/Jeu/Engine/Binaries/Linux/CrashReportClient-Linux-Shipping"],
            // restent parfois ouverts après le jeu : surcouches et services de Proton, d'Epic, d'EA, d'Ubisoft, de Rockstar
            &["Z:\\x\\Overlay\\EOSOverlayRenderer-Win64-Shipping.exe"],
            &["C:\\windows\\system32\\xalia.exe"],
            &["C:\\windows\\system32\\winecfg.exe"],
            &["C:\\windows\\system32\\wineconsole.exe"],
            &["C:\\windows\\system32\\dllhost.exe", "/Processid:{0}"],
            &["C:\\windows\\Microsoft.NET\\Framework64\\v4.0.30319\\mscorsvw.exe"],
            &["C:\\Program Files\\EA\\QtWebEngineProcess.exe", "--type=gpu-process"],
            &["C:\\Program Files\\EA\\EABackgroundService.exe"],
            &["C:\\Program Files\\Ubisoft\\UplayWebCore.exe"],
            &["C:\\Program Files\\Rockstar Games\\RockstarService.exe"],
            &["C:\\Program Files\\Rockstar Games\\SocialClubHelper.exe"],
            &["/home/smoky/.local/share/smoky/horizon/horizon-launcher"],
            &["java", "-jar", "serveur.jar"],
            &["/usr/bin/curl", "https://exemple/jeu-Shipping"],
            &[".exe"],
            &["é.exé"],
            &[""],
            &[],
        ] {
            assert_eq!(j(args), None, "{:?}", args);
        }
    }

    #[test]
    fn nom_hostile_rendu_sur_et_court() {
        let n = j(&["x", "SteamLaunch", "AppId=1", "/steamapps/common/A\"},\\\n\x1b[31m<b>\u{202e}B'é/x"]).unwrap();
        assert_eq!(n, "A,31mbB'é");
        assert_eq!(json(Some(&n)), "{\"active\":true,\"name\":\"A,31mbB'é\"}");
        assert_eq!(json(None), "{\"active\":false,\"name\":null}");
        let long = format!("/steamapps/common/{}/x", "a".repeat(5000));
        assert_eq!(j(&["x", "SteamLaunch", "AppId=1", &long]).unwrap().len(), 48);
        assert_eq!(jeu(b"\xff\xfe\0SteamLaunch\0AppId=x\0\xff.exe\0").as_deref(), Some("Jeu"));
    }

    #[test]
    fn anti_rebond() {
        let t = Instant::now();
        let s = |n: u64| t + Duration::from_secs(n);
        let vu = || Some("Hades II".to_string());
        let mut p = Partie::default();
        assert_eq!(p.suivre(None, s(0)), None);
        assert_eq!(p.suivre(vu(), s(0)), None);
        assert!(p.en_attente());
        assert_eq!(p.suivre(None, s(3)), None); // outil d'un instant : jamais compté
        assert!(!p.en_attente());
        assert_eq!(p.suivre(vu(), s(6)), None);
        assert_eq!(p.suivre(vu(), s(9)), Some("Hades II"));
        assert_eq!(p.suivre(Some("Autre".into()), s(12)), Some("Hades II")); // nom stable
        assert_eq!(p.suivre(None, s(15)), Some("Hades II"));
        assert_eq!(p.suivre(None, s(33)), Some("Hades II"));
        assert_eq!(p.suivre(vu(), s(34)), Some("Hades II")); // relancé : la sortie repart de zéro
        assert_eq!(p.suivre(None, s(36)), Some("Hades II"));
        assert_eq!(p.suivre(None, s(55)), Some("Hades II"));
        assert_eq!(p.suivre(None, s(56)), None);
        assert!(!p.en_attente());
    }

    #[test]
    fn deuxieme_jeu_annonce_sous_son_nom_sans_rien_couper() {
        // quitter un jeu pour un autre en moins de 20 s : toute la seconde partie portait le nom du premier
        let t = Instant::now();
        let s = |n: u64| t + Duration::from_secs(n);
        let (a, b) = (|| Some("Hades II".to_string()), || Some("Fortnite".to_string()));
        let mut p = Partie::default();
        assert_eq!(p.suivre(None, s(0)), None);
        p.suivre(a(), s(3));
        assert_eq!(p.suivre(a(), s(6)), Some("Hades II"));
        assert_eq!(p.suivre(None, s(9)), Some("Hades II"));
        assert_eq!(p.suivre(b(), s(12)), Some("Hades II")); // un outil d'un instant ne change pas le nom
        assert_eq!(p.suivre(a(), s(15)), Some("Hades II"));
        assert_eq!(p.suivre(b(), s(18)), Some("Hades II"));
        assert_eq!(p.suivre(b(), s(21)), Some("Fortnite"));
        assert!(!p.en_attente());
    }

    #[test]
    fn premier_releve_cru_tout_de_suite() {
        // smokyd relancé en pleine partie : pas de « jeu terminé » de 3 s (sauvegarde lancée, profil et courbes changés)
        let t = Instant::now();
        assert_eq!(Partie::default().suivre(Some("Hades II".into()), t), Some("Hades II"));
        assert_eq!(Partie::default().suivre(None, t), None);
    }

    struct Faux(PathBuf);
    impl Faux {
        fn nouveau(n: &str) -> Faux {
            let d = std::env::temp_dir().join(format!("smokyd-jeu-{}-{}", n, std::process::id()));
            let _ = fs::remove_dir_all(&d);
            Faux(d)
        }
        fn unite(&self, nom: &str) -> PathBuf {
            self.0.join("sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice").join(nom)
        }
        fn appli(&self, nom: &str, procs: &[(u32, &[&str])]) {
            let pids: String = procs.iter().map(|(p, _)| format!("{}\n", p)).collect();
            fs::create_dir_all(self.unite(nom)).unwrap();
            fs::write(self.unite(nom).join("cgroup.procs"), pids).unwrap();
            for (p, a) in procs {
                fs::create_dir_all(self.0.join("proc").join(p.to_string())).unwrap();
                fs::write(self.0.join(format!("proc/{}/cmdline", p)), a.join("\0")).unwrap();
            }
        }
        fn retirer(&self, nom: &str) {
            fs::remove_dir_all(self.unite(nom)).unwrap();
        }
    }
    impl Drop for Faux {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    const JEU: [&str; 4] = ["/x/reaper", "SteamLaunch", "AppId=7", "/x/steamapps/common/Hades/hades"];

    #[test]
    fn seulement_dans_un_lanceur() {
        let f = Faux::nouveau("lanceur");
        let mut d = Detecteur::nouveau(&f.0);
        assert_eq!(d.voir(), None); // ni cgroup ni /proc
        f.appli("app-org.kde.konsole-10.scope", &[(10, &["konsole"]), (11, &JEU)]);
        assert_eq!(d.voir(), None);
        f.appli("app-steam@ab.service", &[(20, &["steam"]), (21, &["steamwebhelper"])]);
        assert_eq!(d.voir(), None);
        f.appli("app-steam@ab.service", &[(20, &["steam"]), (22, &JEU)]);
        assert_eq!(d.voir().as_deref(), Some("Hades"));
        assert_eq!(d.connu, Some(22));
        fs::remove_dir_all(f.0.join("proc/22")).unwrap();
        assert_eq!(d.voir(), None);
        // Steam peut aussi donner au jeu son propre groupe
        f.appli("app-steam-app7-30.scope", &[(30, &JEU)]);
        assert_eq!(d.voir().as_deref(), Some("Hades"));
    }

    #[test]
    fn groupes_des_lanceurs_ouverts_par_kde_ou_flatpak() {
        let f = Faux::nouveau("noms");
        for u in ["app-smoky\\x2depic@0c.service", "app-horizon\\x2dlauncher@1.service", "app-steam@autostart.service",
                  "app-flatpak-com.valvesoftware.Steam-12.scope", "app-flatpak-org.prismlauncher.PrismLauncher-13.scope",
                  "app-flatpak-com.heroicgameslauncher.hgl-14.scope", "app-net.lutris.Lutris-15.scope"] {
            f.appli(u, &[(70, &["lanceur"]), (71, &JEU)]);
            assert_eq!(Detecteur::nouveau(&f.0).voir().as_deref(), Some("Hades"), "{}", u);
            f.retirer(u);
        }
        // page d'un magasin de jeux ouverte dans un navigateur, jeu en ligne compris
        f.appli("app-firefox@2.service", &[(80, &["firefox", "https://store.steampowered.com/steam"]), (81, &["Isolated Web"])]);
        let mut d = Detecteur::nouveau(&f.0);
        assert_eq!((d.voir(), d.voir(), d.voir()), (None, None, None));
    }

    #[test]
    fn raccourci_au_nom_du_jeu_qui_ouvre_steam() {
        let f = Faux::nouveau("raccourci");
        let mut d = Detecteur::nouveau(&f.0);
        let u = "app-The\\x20Chronicles@2f8b.service";
        f.appli(u, &[(40, &["bash", "/home/s/.local/share/Steam/steam.sh", "steam://rungameid/7"])]);
        assert_eq!(d.voir(), None);
        for _ in 0..5 {
            d.voir();
        }
        f.appli(u, &[(40, &["bash", "/home/s/.local/share/Steam/steam.sh"]), (41, &JEU)]);
        assert_eq!(d.voir().as_deref(), Some("Hades"));
    }

    #[test]
    fn appli_ordinaire_regardee_deux_fois_puis_plus_jamais() {
        let f = Faux::nouveau("ordinaire");
        let mut d = Detecteur::nouveau(&f.0);
        let u = "app-firefox@1.service";
        f.appli(u, &[(50, &["firefox"])]);
        d.voir();
        d.voir();
        fs::write(f.0.join("proc/50/cmdline"), "steam").unwrap(); // plus relu : la réponse ne change pas
        d.voir();
        assert_eq!(d.applis[u], (false, 2, true));
        f.retirer(u);
        d.voir();
        assert!(d.applis.is_empty()); // appli fermée : oubliée
    }

    #[test]
    fn liste_de_processus_bornee_et_absurde() {
        let f = Faux::nouveau("borne");
        let mut d = Detecteur::nouveau(&f.0);
        f.appli("app-steam@1.service", &[(60, &JEU)]);
        fs::write(f.unite("app-steam@1.service").join("cgroup.procs"), "../../etc\n-1\n99999999999\n\n60\n").unwrap();
        assert_eq!(d.voir().as_deref(), Some("Hades"));
        d.connu = None;
        // le numéro coupé par la borne n'est pas pris pour un autre processus
        let mut long = "1\n".repeat(LISTE_MAX / 2 - 1);
        long.push_str("60999\n");
        fs::write(f.unite("app-steam@1.service").join("cgroup.procs"), &long).unwrap();
        assert_eq!(&long[LISTE_MAX - 2..LISTE_MAX], "60");
        assert_eq!(d.a_regarder("app-steam@1.service", &f.unite("app-steam@1.service")).unwrap().len(), LISTE_MAX / 2 - 1);
    }
}
