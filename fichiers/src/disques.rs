//! Disques, clés USB, cartes microSD : liste (lsblk), ouverture et éjection (udisks). Le système n'y figure jamais.

use crate::copie::raison;
use crate::noms;
use serde_json::Value;
use std::collections::HashSet;
use std::io;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const COLONNES: &str = "NAME,PATH,LABEL,FSTYPE,UUID,MOUNTPOINTS,SIZE,TYPE,PARTTYPENAME,RM,HOTPLUG,TRAN";
const SYSTEME: [&str; 7] = ["/", "/boot", "/boot/efi", "/sysroot", "/var", "/etc", "/usr"];

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Disque {
    pub dev: String,
    pub nom: String,
    pub fs: String,
    pub taille: String,
    /// Vide : pas monté
    pub montage: String,
    /// NTFS : toujours ouvert en lecture seule
    pub lecture_seule: bool,
    /// Le disque entier qui porte cette partition
    pub entier: String,
    pub amovible: bool,
    /// SSD ou disque dur USB, qu'on éteint aussi. Jamais une clé ni un lecteur de cartes (support amovible) : un lecteur
    /// microSD interne branché en USB, une fois éteint, disparaîtrait jusqu'au redémarrage.
    pub eteignable: bool,
}

/// `false` : lsblk ne répond pas, la liste d'avant reste bonne
pub fn relever() -> Option<Vec<Disque>> {
    let s = Command::new("lsblk").args(["-J", "-b", "-o", COLONNES]).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    serde_json::from_slice(&s.stdout).ok().map(|v| lire(&v))
}

fn texte<'a>(n: &'a Value, cle: &str) -> &'a str {
    n[cle].as_str().unwrap_or("")
}

/// Booléen JSON, ou « 0 » / « 1 » des vieux lsblk
fn vrai(v: &Value) -> bool {
    v.as_bool().unwrap_or(false) || v.as_str().is_some_and(|t| matches!(t.trim(), "1" | "true")) || v.as_u64() == Some(1)
}

fn octets(n: &Value) -> u64 {
    n["size"].as_u64().or_else(|| texte(n, "size").parse().ok()).unwrap_or(0)
}

fn enfants(n: &Value) -> &[Value] {
    n["children"].as_array().map_or(&[], |v| v)
}

fn montages(n: &Value) -> Vec<&str> {
    n["mountpoints"].as_array().into_iter().flatten().filter_map(|m| m.as_str()).filter(|m| !m.is_empty()).collect()
}

fn du_systeme(montages: &[&str]) -> bool {
    montages.iter().any(|m| SYSTEME.contains(m) || m.starts_with("/sysroot") || m.starts_with("/boot"))
}

fn uuid(n: &Value) -> &str {
    let u = texte(n, "uuid");
    if u.is_empty() { texte(n, "fsuuid") } else { u }
}

/// Les partitions qu'on peut proposer. Exclues : système, EFI, échange, chiffrées, réservées, récupération, et le second
/// membre d'un système de fichiers déjà monté (sur le Z13, /var est un btrfs sur deux partitions, et lsblk ne rattache le
/// montage qu'à la première ; ouvrir la seconde remonterait le système une deuxième fois).
pub fn lire(v: &Value) -> Vec<Disque> {
    let tous = v["blockdevices"].as_array().map_or(&[][..], |v| v);
    let (mut systeme, mut btrfs) = (HashSet::new(), HashSet::new());
    relever_uuid(tous, &mut systeme, &mut btrfs);
    let mut d = vec![];
    parcourir(tous, None, &systeme, &btrfs, &mut d);
    d
}

fn relever_uuid<'a>(n: &'a [Value], systeme: &mut HashSet<&'a str>, btrfs: &mut HashSet<&'a str>) {
    for n in n {
        relever_uuid(enfants(n), systeme, btrfs);
        let (u, m) = (uuid(n), montages(n));
        if u.is_empty() || m.is_empty() {
            continue;
        }
        if du_systeme(&m) {
            systeme.insert(u);
        }
        if texte(n, "fstype").eq_ignore_ascii_case("btrfs") {
            btrfs.insert(u);
        }
    }
}

fn parcourir(v: &[Value], parent: Option<&Value>, systeme: &HashSet<&str>, btrfs: &HashSet<&str>, sortie: &mut Vec<Disque>) {
    for n in v {
        let disque = parent.unwrap_or(n);
        parcourir(enfants(n), Some(disque), systeme, btrfs, sortie);
        let fs = texte(n, "fstype").to_lowercase();
        if !matches!(texte(n, "type"), "part" | "disk") || fs.is_empty() {
            continue;
        }
        let (m, genre, nom) = (montages(n), texte(n, "parttypename").to_lowercase(), texte(n, "label"));
        let u = uuid(n);
        let deja = m.is_empty() && !u.is_empty() && (systeme.contains(u) || fs == "btrfs" && btrfs.contains(u));
        if matches!(fs.as_str(), "swap" | "linux_raid_member" | "lvm2_member" | "crypto_luks")
            || ["efi", "reserved", "recovery"].iter().any(|g| genre.contains(g))
            || matches!(nom.to_lowercase().as_str(), "recovery" | "winre")
            || du_systeme(&m)
            || deja
            // petites FAT : démarrage ou récupération
            || fs == "vfat" && octets(n) < 1_100_000_000
        {
            continue;
        }
        let chemin = |n: &Value| if texte(n, "path").is_empty() { format!("/dev/{}", texte(n, "name")) } else { texte(n, "path").into() };
        let usb = [disque, n].iter().map(|x| texte(x, "tran")).find(|t| !t.is_empty()) == Some("usb");
        let branche = [n, disque].iter().any(|x| vrai(&x["rm"]) || vrai(&x["hotplug"]));
        sortie.push(Disque {
            dev: chemin(n),
            nom: match nom {
                "" if fs.starts_with("ntfs") => "Disque NTFS".into(),
                "" => texte(n, "name").into(),
                n => n.into(),
            },
            taille: noms::taille(octets(n)),
            montage: m.first().copied().unwrap_or("").into(),
            lecture_seule: matches!(fs.as_str(), "ntfs" | "ntfs3" | "bitlocker"),
            entier: chemin(disque),
            amovible: usb || branche || texte(disque, "name").starts_with("mmcblk"),
            eteignable: usb && !vrai(&disque["rm"]),
            fs,
        });
    }
}

// -------------------------------------------------------------------- commandes

pub struct Sortie {
    pub ok: bool,
    pub texte: String,
}

/// Lance `udisksctl` ; les essais mettent le leur. `TimedOut` : toujours pas fini après deux minutes.
pub type Lanceur<'a> = &'a dyn Fn(&[&str]) -> io::Result<Sortie>;

pub fn udisks(args: &[&str]) -> io::Result<Sortie> {
    executer("udisksctl", args, Duration::from_secs(120))
}

fn executer(programme: &str, args: &[&str], delai: Duration) -> io::Result<Sortie> {
    // un fichier, pas un tube : il ne se remplit jamais, et on peut attendre avec un délai
    let sortie = std::fs::File::from(rustix::fs::memfd_create("smoky", rustix::fs::MemfdFlags::CLOEXEC)?);
    let mut c = Command::new(programme);
    c.args(args).env("LC_ALL", "C.UTF-8").stdin(Stdio::null()).stdout(sortie.try_clone()?).stderr(sortie.try_clone()?);
    let mut p = c.process_group(0).spawn()?;
    let debut = Instant::now();
    let statut = loop {
        if let Some(s) = p.try_wait()? {
            break s;
        }
        if debut.elapsed() > delai {
            let _ = p.kill();
            let _ = p.wait();
            return Err(io::ErrorKind::TimedOut.into());
        }
        std::thread::sleep(Duration::from_millis(20).max(debut.elapsed() / 20));
    };
    let mut t = vec![];
    let mut sortie = sortie;
    io::Seek::rewind(&mut sortie)?;
    io::Read::read_to_end(&mut sortie, &mut t)?;
    Ok(Sortie { ok: statut.success(), texte: String::from_utf8_lossy(&t).into() })
}

fn derniere_ligne(t: &str) -> &str {
    t.lines().map(str::trim).rfind(|l| !l.is_empty()).unwrap_or("erreur inconnue")
}

fn refuse(s: &Sortie) -> bool {
    !s.ok && (s.texte.contains("NotAuthorized") || s.texte.to_lowercase().contains("not authorized"))
}

/// Monte ce disque (NTFS : lecture seule). Le mot de passe n'est demandé que si udisks le réclame.
pub fn monter(d: &Disque, lancer: Lanceur) -> Result<(), String> {
    let mut args = vec!["mount", "--no-user-interaction", "-b", &d.dev];
    if d.lecture_seule {
        args.extend(["-o", "ro"]);
    }
    let echec = |t: &str| Err(format!("Impossible d'ouvrir « {} » : {t}", d.nom));
    let r = lancer(&args).and_then(|s| {
        if refuse(&s) {
            args.remove(1);
            return lancer(&args);
        }
        Ok(s)
    });
    match r {
        Ok(s) if s.ok || s.texte.contains("AlreadyMounted") => Ok(()),
        Ok(s) => echec(derniere_ligne(&s.texte)),
        Err(e) if e.kind() == io::ErrorKind::TimedOut => echec("le disque ne répond pas"),
        Err(e) => echec(&raison(&e)),
    }
}

/// Éjecte un disque : écrit tout, démonte, puis éteint un disque USB externe (`eteindre` : aucune autre de ses partitions
/// n'est ouverte). Un disque encore utilisé n'est jamais forcé.
pub fn ejecter(d: &Disque, eteindre: bool, lancer: Lanceur) -> Result<String, String> {
    let nom = &d.nom;
    // d'abord tout écrire, sans limite de temps (une clé lente peut demander des minutes) : une écriture ratée ne doit
    // jamais passer pour « tu peux le retirer »
    if let Ok(f) = std::fs::File::open(&d.montage) {
        crate::appels::tout_ecrire(&f, Path::new(&d.montage)).map_err(|e| {
            format!("« {nom} » n'a pas tout enregistré ({}) : vérifie tes derniers fichiers avant de le retirer", raison(&e))
        })?;
    }
    let demonter = |args: &[&str]| {
        lancer(args).map_err(|e| match e.kind() {
            io::ErrorKind::TimedOut => format!("« {nom} » n'a pas fini d'écrire : ne le retire pas, réessaie dans un moment"),
            _ => format!("Impossible d'éjecter « {nom} » : {}", raison(&e)),
        })
    };
    let mut r = demonter(&["unmount", "--no-user-interaction", "-b", &d.dev])?;
    if refuse(&r) {
        r = demonter(&["unmount", "-b", &d.dev])?;
    }
    // déjà démonté ailleurs (Plasma, autre appli) : on continue
    if !r.ok && !r.texte.contains("NotMounted") {
        if r.texte.contains("DeviceBusy") || r.texte.contains("target is busy") {
            return Err(format!("« {nom} » est encore utilisé : ferme les fichiers ouverts depuis ce disque, puis réessaie"));
        }
        return Err(format!("Impossible d'éjecter « {nom} » : {}", derniere_ligne(&r.texte)));
    }
    if !d.amovible {
        return Ok(format!("« {nom} » est démonté"));
    }
    let eteint = eteindre
        && d.eteignable
        && !d.entier.is_empty()
        && lancer(&["power-off", "--no-user-interaction", "-b", &d.entier]).is_ok_and(|s| s.ok);
    // clé, carte microSD, ou extinction refusée : le démontage a déjà tout écrit, le retirer est sans risque
    Ok(format!("« {nom} » est {} : tu peux le retirer", if eteint { "éjecté" } else { "démonté" }))
}

// -------------------------------------------------------------------- surveillance

/// Prévient quand une clé est branchée, retirée, montée ou démontée. Le fil dort dans le noyau : aucun réveil au repos.
pub fn surveiller(prevenir: impl Fn() + Send + 'static) {
    use rustix::event::{PollFd, PollFlags, poll};
    use rustix::fs::inotify;
    std::thread::spawn(move || {
        let Ok(m) = std::fs::File::open("/proc/self/mountinfo") else { return };
        let Ok(udev) = inotify::init(inotify::CreateFlags::NONBLOCK | inotify::CreateFlags::CLOEXEC) else { return };
        let quoi = inotify::WatchFlags::CREATE | inotify::WatchFlags::DELETE | inotify::WatchFlags::MOVED_TO;
        let _ = inotify::add_watch(&udev, "/run/udev/data", quoi);
        loop {
            let mut fds = [PollFd::new(&m, PollFlags::PRI), PollFd::new(&udev, PollFlags::IN)];
            match poll(&mut fds, None) {
                Err(rustix::io::Errno::INTR) => continue,
                Err(_) => return,
                Ok(_) => {}
            }
            let montage = !fds[0].revents().is_empty();
            // « b8:17 » : un disque ; les autres fiches (clavier, son…) ne nous regardent pas
            let mut tampon = [std::mem::MaybeUninit::uninit(); 4096];
            let mut lecteur = inotify::Reader::new(&udev, &mut tampon);
            let mut disque = false;
            while let Ok(e) = lecteur.next() {
                disque |= e.file_name().is_some_and(|n| n.to_bytes().starts_with(b"b"));
            }
            if montage || disque {
                // udev et udisks finissent leur travail ; plusieurs changements n'en font qu'un
                std::thread::sleep(Duration::from_millis(400));
                prevenir();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::cell::RefCell;

    #[test]
    fn disques_du_z13() {
        let v = json!({"blockdevices": [
            {"name": "nvme0n1", "type": "disk", "size": 1024209543168u64, "children": [
                {"name": "nvme0n1p1", "type": "part", "fstype": "vfat", "size": 272629760, "parttypename": "EFI System", "mountpoints": ["/boot/efi"]},
                {"name": "nvme0n1p2", "type": "part", "fstype": "ext4", "mountpoints": ["/boot"], "size": 2147483648u64},
                {"name": "nvme0n1p3", "type": "part", "fstype": null, "parttypename": "Microsoft reserved", "size": 1},
                {"name": "nvme0n1p6", "type": "part", "fstype": "btrfs", "uuid": "sys", "mountpoints": ["/var", "/sysroot"], "size": 9},
                {"name": "nvme0n1p4", "type": "part", "fstype": "btrfs", "uuid": "sys", "mountpoints": [null], "size": 9},
                {"name": "nvme0n1p5", "path": "/dev/nvme0n1p5", "type": "part", "fstype": "ntfs", "mountpoints": [null], "size": 5368709120u64}]},
            {"name": "sda", "path": "/dev/sda", "type": "disk", "rm": true, "hotplug": "1", "tran": "usb", "children": [
                {"name": "sda1", "path": "/dev/sda1", "label": "CLÉ", "type": "part", "fstype": "exfat", "mountpoints": ["/run/media/x/CLÉ"], "size": "2147483648"}]},
            {"name": "sdb", "type": "disk", "rm": "0", "tran": "usb", "fstype": "ext4", "mountpoints": [], "size": 1024},
            {"name": "mmcblk0", "type": "disk", "children": [{"name": "mmcblk0p1", "type": "part", "fstype": "vfat", "size": 32000000000u64}]},
        ]});
        let d = lire(&v);
        assert_eq!(d.iter().map(|d| d.dev.as_str()).collect::<Vec<_>>(), ["/dev/nvme0n1p5", "/dev/sda1", "/dev/sdb", "/dev/mmcblk0p1"]);
        assert_eq!((d[0].nom.as_str(), d[0].lecture_seule, d[0].amovible), ("Disque NTFS", true, false));
        assert_eq!((d[1].taille.as_str(), d[1].eteignable, d[1].amovible, d[1].entier.as_str()), ("2 Go", false, true, "/dev/sda"));
        assert_eq!((d[2].eteignable, d[2].nom.as_str(), d[3].amovible, d[3].eteignable), (true, "sdb", true, false));
        assert!(lire(&json!({})).is_empty() && lire(&json!({"blockdevices": null})).is_empty());
    }

    fn essayer(d: &Disque, eteindre: bool, reponses: &[(bool, &str)]) -> (Result<String, String>, Vec<String>) {
        let vues = RefCell::new(vec![]);
        let r = ejecter(d, eteindre, &|a| {
            vues.borrow_mut().push(a.join(" "));
            match reponses[vues.borrow().len() - 1] {
                (_, "délai") => Err(io::ErrorKind::TimedOut.into()),
                (ok, t) => Ok(Sortie { ok, texte: t.into() }),
            }
        });
        (r, vues.into_inner())
    }

    #[test]
    fn ejection() {
        let cle = Disque { dev: "/dev/sda1".into(), nom: "CLÉ".into(), amovible: true, entier: "/dev/sda".into(), ..Default::default() };
        let ssd = Disque { eteignable: true, ..cle.clone() };
        let demonter = "unmount --no-user-interaction -b /dev/sda1";
        let (r, v) = essayer(&cle, true, &[(true, "")]);
        assert_eq!((r.unwrap().as_str(), v), ("« CLÉ » est démonté : tu peux le retirer", vec![demonter.to_string()]));
        let (r, v) = essayer(&ssd, true, &[(true, ""), (true, "")]);
        assert!(r.unwrap().contains("éjecté") && v[1] == "power-off --no-user-interaction -b /dev/sda");
        assert!(essayer(&ssd, true, &[(true, ""), (false, "non")]).0.unwrap().contains("démonté : tu peux"));
        assert_eq!(essayer(&ssd, false, &[(true, "")]).1.len(), 1, "une autre partition est ouverte");
        assert!(essayer(&cle, true, &[(false, "UDisks2.Error.NotMounted")]).0.is_ok());
        let (r, v) = essayer(&cle, true, &[(false, "NotAuthorized"), (true, "")]);
        assert!(r.is_ok() && v[1] == "unmount -b /dev/sda1");
        for (rep, mot) in [("Error.DeviceBusy", "encore utilisé"), ("a\n\nraté \n", "Impossible d'éjecter « CLÉ » : raté"), ("délai", "ne le retire pas"), ("", "erreur inconnue")] {
            let (r, v) = essayer(&ssd, true, &[(false, rep)]);
            assert!(r.unwrap_err().contains(mot) && v.len() == 1, "{rep}");
        }
        assert_eq!(essayer(&Disque { amovible: false, ..cle }, true, &[(true, "")]).0.unwrap(), "« CLÉ » est démonté");
    }

    /// Écriture en attente ratée : la clé n'est ni démontée ni annoncée prête.
    #[test]
    fn ejection_ecriture_ratee() {
        let b = crate::essais::Bac::nouveau();
        let d = Disque { nom: "CLÉ".into(), montage: b.0.to_str().unwrap().into(), amovible: true, ..Default::default() };
        let _g = crate::appels::panne::poser(|q, _, _| if q == "tout_ecrire" { Err(rustix::io::Errno::IO.into()) } else { Ok(()) });
        let (r, v) = essayer(&d, true, &[]);
        assert!(r.unwrap_err().contains("n'a pas tout enregistré") && v.is_empty());
    }

    #[test]
    fn montage() {
        let d = Disque { dev: "/dev/x".into(), nom: "X".into(), lecture_seule: true, ..Default::default() };
        let vues = RefCell::new(vec![]);
        let r = monter(&d, &|a| {
            vues.borrow_mut().push(a.join(" "));
            Ok(Sortie { ok: vues.borrow().len() > 1, texte: "NotAuthorizedCanObtain".into() })
        });
        assert!(r.is_ok());
        assert_eq!(vues.into_inner(), ["mount --no-user-interaction -b /dev/x -o ro", "mount -b /dev/x -o ro"]);
        assert_eq!(monter(&d, &|_| Ok(Sortie { ok: false, texte: "raté".into() })).unwrap_err(), "Impossible d'ouvrir « X » : raté");
    }

    #[test]
    fn delai_et_sortie() {
        let s = executer("sh", &["-c", "echo bon; echo mal >&2; exit 3"], Duration::from_secs(5)).unwrap();
        assert!(!s.ok && s.texte == "bon\nmal\n");
        let e = executer("sleep", &["9"], Duration::from_millis(50)).err().unwrap();
        assert_eq!(e.kind(), io::ErrorKind::TimedOut);
    }
}
