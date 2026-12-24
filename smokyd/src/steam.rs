//! Option de lancement `smoky-jeu` ajoutée aux jeux Steam (v1.22).
//!
//! Steam garde les options de chaque jeu dans `userdata/<compte>/config/localconfig.vdf` et réécrit ce fichier en se
//! fermant : on n'y touche que Steam fermé, juste avant de l'ouvrir (`smoky-jeu steam`). Un jeu qui a déjà une option,
//! choisie à la main, n'est jamais modifié. Le texte est changé sur place : tout le reste du fichier est gardé.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

/// Sans `smoky-jeu` (retour à une version précédente de SMOKY OS), la partie `$(…)` est vide et le jeu démarre quand même.
pub const OPTION: &str = "$(command -v smoky-jeu) %command%";
const VDF_MAX: u64 = 32 * 1024 * 1024;

#[derive(Debug, PartialEq)]
enum Jeton {
    /// texte entre guillemets : (début, fin) sans les guillemets
    Texte(usize, usize),
    Ouvre(usize),
    Ferme(usize),
}

fn jetons(t: &str) -> Option<Vec<Jeton>> {
    let b = t.as_bytes();
    let (mut i, mut v) = (0, Vec::new());
    while i < b.len() {
        match b[i] {
            b'"' => {
                let d = i + 1;
                i = d;
                while *b.get(i)? != b'"' {
                    i += if b[i] == b'\\' { 2 } else { 1 };
                }
                v.push(Jeton::Texte(d, i));
            }
            b'{' => v.push(Jeton::Ouvre(i)),
            b'}' => v.push(Jeton::Ferme(i)),
            b' ' | b'\t' | b'\r' | b'\n' => {}
            _ => return None, // forme inconnue : ne rien changer
        }
        i += 1;
    }
    Some(v)
}

const APPS: [&str; 5] = ["userlocalconfigstore", "software", "valve", "steam", "apps"];

/// Le fichier avec l'option ajoutée aux jeux `ids` qui n'en ont pas. None : rien à changer, ou fichier incompris.
pub fn ajouter(t: &str, ids: &[String]) -> Option<String> {
    let js = jetons(t)?;
    let mut chemin: Vec<&str> = Vec::new();
    let mut cle: Option<&str> = None;
    // (position, texte à insérer), dans l'ordre du fichier
    let mut ajouts: Vec<(usize, String)> = Vec::new();
    let mut vus: Vec<&str> = Vec::new();
    let mut option = false;
    let mut place_vide: Option<(usize, usize)> = None;
    let sous_apps = |c: &[&str]| c.len() >= 5 && c.iter().zip(APPS).all(|(a, b)| a.eq_ignore_ascii_case(b));
    let mut remplaces: Vec<(usize, usize)> = Vec::new();
    for j in &js {
        match j {
            Jeton::Texte(a, b) => match cle.take() {
                None => cle = Some(&t[*a..*b]),
                Some(k) => {
                    if chemin.len() == 6 && sous_apps(&chemin) && k.eq_ignore_ascii_case("LaunchOptions") {
                        option = true;
                        if t[*a..*b].trim().is_empty() {
                            place_vide = Some((*a, *b));
                        }
                    }
                }
            },
            Jeton::Ouvre(_) => {
                chemin.push(cle.take()?);
                if chemin.len() == 6 {
                    (option, place_vide) = (false, None);
                }
            }
            Jeton::Ferme(p) => {
                if cle.is_some() {
                    return None;
                }
                let debut = t[..*p].rfind('\n').map_or(*p, |n| n + 1);
                let marge = &t[debut..*p];
                if !marge.trim().is_empty() {
                    return None;
                }
                if chemin.len() == 6 && sous_apps(&chemin) {
                    let id = chemin[5];
                    vus.push(id);
                    if ids.iter().any(|i| i == id) {
                        match (option, place_vide) {
                            (false, _) => ajouts.push((debut, format!("{marge}\t\"LaunchOptions\"\t\t\"{OPTION}\"\n"))),
                            (true, Some(z)) => remplaces.push(z),
                            _ => {}
                        }
                    }
                }
                if chemin.len() == 5 && sous_apps(&chemin) {
                    for id in ids.iter().filter(|i| !vus.contains(&i.as_str())) {
                        ajouts.push((debut, format!("{marge}\t\"{id}\"\n{marge}\t{{\n{marge}\t\t\"LaunchOptions\"\t\t\"{OPTION}\"\n{marge}\t}}\n")));
                    }
                }
                chemin.pop()?;
            }
        }
    }
    if !chemin.is_empty() || cle.is_some() || (ajouts.is_empty() && remplaces.is_empty()) {
        return None;
    }
    let mut tout: Vec<(usize, usize, String)> = ajouts.into_iter().map(|(p, s)| (p, p, s)).collect();
    tout.extend(remplaces.into_iter().map(|(a, b)| (a, b, OPTION.to_string())));
    tout.sort_by_key(|x| x.0);
    let (mut s, mut fait) = (String::with_capacity(t.len() + 4096), 0);
    for (a, b, x) in tout {
        s.push_str(&t[fait..a]);
        s.push_str(&x);
        fait = b;
    }
    s.push_str(&t[fait..]);
    Some(s)
}

/// Valeurs d'une clé, où qu'elle soit (`path` de libraryfolders.vdf, `name` d'un appmanifest).
fn valeurs(t: &str, cle: &str) -> Vec<String> {
    let js = jetons(t).unwrap_or_default();
    js.windows(2).filter_map(|p| match p {
        [Jeton::Texte(a, b), Jeton::Texte(c, d)] if t[*a..*b].eq_ignore_ascii_case(cle) => Some(t[*c..*d].replace("\\\\", "\\")),
        _ => None,
    }).collect()
}

/// Numéros des jeux installés, dans toutes les bibliothèques ; Proton et les environnements de Steam ne sont pas des jeux.
pub fn installes(steam: &Path) -> Vec<String> {
    let mut biblios = vec![steam.to_path_buf()];
    if let Ok(t) = fs::read_to_string(steam.join("steamapps/libraryfolders.vdf")) {
        biblios.extend(valeurs(&t, "path").into_iter().map(PathBuf::from));
    }
    let mut v = Vec::new();
    for b in biblios {
        for e in fs::read_dir(b.join("steamapps")).into_iter().flatten().flatten() {
            let n = e.file_name().to_string_lossy().into_owned();
            let Some(id) = n.strip_prefix("appmanifest_").and_then(|n| n.strip_suffix(".acf")) else { continue };
            let nom = fs::read_to_string(e.path()).ok().and_then(|t| valeurs(&t, "name").into_iter().next()).unwrap_or_default();
            let outil = ["Proton", "Steam Linux Runtime", "Steamworks Common"].iter().any(|o| nom.starts_with(o));
            if !outil && !id.is_empty() && id.bytes().all(|c| c.is_ascii_digit()) {
                v.push(id.to_string());
            }
        }
    }
    v.sort();
    v.dedup();
    v
}

/// Steam est-il ouvert ? (`steam.pid`, tenu par Steam ; un numéro réutilisé par un autre programme ne compte pas)
pub fn ouvert(maison: &Path, proc: &Path) -> bool {
    fs::read_to_string(maison.join(".steam/steam.pid"))
        .ok()
        .and_then(|p| p.trim().parse::<u32>().ok())
        .and_then(|p| fs::read_to_string(proc.join(p.to_string()).join("comm")).ok())
        .is_some_and(|c| c.trim().starts_with("steam"))
}

pub fn dossier(maison: &Path) -> Option<PathBuf> {
    [".local/share/Steam", ".steam/steam"].iter().map(|d| maison.join(d)).find(|d| d.join("steamapps").is_dir())
}

/// Ajoute l'option pour tous les comptes Steam de ce PC. Steam doit être fermé. Rend le nombre de fichiers changés ; un
/// compte en échec est laissé tel quel et n'arrête pas les autres (son erreur est rendue à la fin).
/// `seulement` : ces jeux-là, au lieu de tous ceux qui sont installés.
pub fn preparer(steam: &Path, seulement: Option<&[String]>) -> io::Result<usize> {
    let mut ids = installes(steam);
    if let Some(s) = seulement {
        ids.retain(|i| s.contains(i));
    }
    let (mut n, mut echec) = (0, None);
    if ids.is_empty() {
        return Ok(0);
    }
    for u in fs::read_dir(steam.join("userdata")).into_iter().flatten().flatten() {
        let f = u.path().join("config/localconfig.vdf");
        if !fs::metadata(&f).is_ok_and(|m| m.is_file() && m.len() <= VDF_MAX) {
            continue;
        }
        // un seul « smoky-jeu steam » à la fois (deux clics rapprochés) : le second lira ce que le premier a écrit, et la copie de
        // l'original ne sera pas remplacée par le fichier déjà modifié
        let verrou = fs::File::open(u.path().join("config"));
        let _verrou = verrou.inspect(|v| drop(v.lock()));
        let Ok(t) = fs::read_to_string(&f) else { continue };
        let Some(neuf) = ajouter(&t, &ids) else { continue };
        match fs::copy(&f, f.with_extension("vdf.avant-smoky")).and_then(|_| crate::prereglage::ecrire(&f, &neuf)) {
            Ok(()) => n += 1,
            Err(e) => echec = Some(e),
        }
    }
    echec.map_or(Ok(n), Err)
}

#[cfg(test)]
mod tests {
    use super::*;

    const VDF: &str = "\"UserLocalConfigStore\"\n{\n\t\"Software\"\n\t{\n\t\t\"Valve\"\n\t\t{\n\t\t\t\"Steam\"\n\t\t\t{\n\t\t\t\t\"apps\"\n\t\t\t\t{\n\
\t\t\t\t\t\"10\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"LastPlayed\"\t\t\"1\"\n\t\t\t\t\t}\n\
\t\t\t\t\t\"20\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"LaunchOptions\"\t\t\"PROTON_LOG=1 %command% \\\"-x\\\"\"\n\t\t\t\t\t}\n\
\t\t\t\t\t\"30\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"LaunchOptions\"\t\t\"\"\n\t\t\t\t\t}\n\
\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n\t\"autre\"\t\t\"\u{e9}\"\n}\n";

    fn ids(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn option_ajoutee_sans_toucher_aux_choix_existants() {
        let n = ajouter(VDF, &ids(&["10", "20", "30", "40"])).unwrap();
        assert_eq!(n.matches(OPTION).count(), 3, "{n}");
        assert!(n.contains("PROTON_LOG=1 %command% \\\"-x\\\"") && n.contains("\"LastPlayed\"\t\t\"1\"") && n.contains("\"é\""));
        assert!(jetons(&n).is_some());
        assert_eq!(ajouter(&n, &ids(&["10", "20", "30", "40"])), None, "une seule fois");
        // l'original se retrouve en retirant les ajouts
        assert!(n.len() > VDF.len());
    }

    /// Deux clics rapprochés : deux « smoky-jeu steam » écrivent en même temps. Le fichier de Steam et sa copie restent entiers.
    #[test]
    fn deux_preparations_a_la_fois() {
        let d = std::env::temp_dir().join(format!("smoky-steam-double-{}", std::process::id()));
        let f = d.join("userdata/1/config/localconfig.vdf");
        fs::create_dir_all(f.parent().unwrap()).unwrap();
        fs::create_dir_all(d.join("steamapps")).unwrap();
        fs::write(d.join("steamapps/appmanifest_10.acf"), "\"AppState\"\n{\n\"appid\" \"10\"\n}\n").unwrap();
        // la taille d'un vrai fichier : quelques Mo
        let gros = VDF.replace("\"autre\"", &format!("\"long\"\t\t\"{}\"\n\t\"autre\"", "x".repeat(3_000_000)));
        let attendu = ajouter(&gros, &ids(&["10"])).unwrap();
        for tour in 0..60 {
            fs::write(&f, &gros).unwrap();
            let depart = std::sync::Barrier::new(4);
            let bilans: Vec<_> = std::thread::scope(|s| {
                let fils: Vec<_> = (0..4).map(|_| s.spawn(|| { depart.wait(); preparer(&d, None) })).collect();
                fils.into_iter().map(|t| t.join().unwrap()).collect()
            });
            assert!(bilans.iter().all(|b| b.is_ok()), "tour {tour} : {bilans:?}");
            assert!(fs::read_to_string(&f).unwrap() == attendu, "tour {tour} : fichier de Steam abîmé");
            assert!(fs::read_to_string(f.with_extension("vdf.avant-smoky")).unwrap() == gros, "tour {tour} : copie de l'original perdue");
        }
        fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn fichier_abime_ou_inconnu_jamais_touche() {
        for t in ["", "{", "\"a", "\"UserLocalConfigStore\"\n{\n\"x\"\n}\n", "abc", &VDF[..VDF.len() - 3]] {
            assert_eq!(ajouter(t, &ids(&["10"])), None, "{t:?}");
        }
    }

    /// Coupures, guillemets, accolades, `\\`, CRLF, UTF-8 n'importe où : jamais de panique, et le résultat, une fois les ajouts
    /// retirés, est exactement l'original.
    #[test]
    fn fichiers_malmenes_rien_de_perdu() {
        let base = VDF.replace("PROTON_LOG=1", "é\\\\ {} \\\"");
        let tous = ids(&["10", "20", "30", "40"]);
        let mut graine = 7u64;
        let mut hasard = |n: usize| {
            graine = graine.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (graine >> 33) as usize % n
        };
        let mut changes = 0;
        for tour in 0..40_000 {
            let mut c: Vec<char> = (if tour % 2 == 0 { base.clone() } else { base.replace('\n', "\r\n") }).chars().collect();
            for _ in 0..1 + hasard(3) {
                let i = hasard(c.len().max(1));
                match hasard(4) {
                    _ if c.is_empty() => c.push('"'),
                    0 => { c.remove(i); }
                    1 => c.insert(i, ['"', '{', '}', '\\', '\n', '\r', 'é', ' ', '/'][hasard(9)]),
                    2 => c.swap(i, 0),
                    _ => c.truncate(i.max(1)),
                }
            }
            let t: String = c.into_iter().collect();
            let Some(n) = ajouter(&t, &tous) else { continue };
            changes += 1;
            let mut reste = n.as_str();
            // sous-suite : tout caractère de l'original est encore là, dans l'ordre
            for ch in t.chars().filter(|c| !c.is_whitespace()) { // une option faite de blancs est remplacée
                let p = reste.find(ch).unwrap_or_else(|| panic!("perdu {ch:?} dans {t:?}"));
                reste = &reste[p + ch.len_utf8()..];
            }
            assert!(jetons(&n).is_some());
        }
        assert!(changes > 1000, "{changes}");
    }

    #[test]
    fn jeux_installes_sans_proton() {
        let d = std::env::temp_dir().join(format!("smoky-steam-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("steamapps")).unwrap();
        fs::create_dir_all(d.join("b/steamapps")).unwrap();
        let acf = |p: &str, nom: &str| fs::write(d.join(p), format!("\"AppState\"\n{{\n\t\"name\"\t\t\"{nom}\"\n}}\n")).unwrap();
        acf("steamapps/appmanifest_10.acf", "Hades II");
        acf("steamapps/appmanifest_99.acf", "Proton 10.0");
        acf("b/steamapps/appmanifest_20.acf", "Path of Exile 2");
        fs::write(d.join("steamapps/libraryfolders.vdf"),
                  format!("\"libraryfolders\"\n{{\n\t\"1\"\n\t{{\n\t\t\"path\"\t\t\"{}\"\n\t}}\n}}\n", d.join("b").display())).unwrap();
        assert_eq!(installes(&d), ids(&["10", "20"]));
        fs::create_dir_all(d.join("userdata/7/config")).unwrap();
        let f = d.join("userdata/7/config/localconfig.vdf");
        fs::write(&f, VDF).unwrap();
        assert_eq!(preparer(&d, None).unwrap(), 1);
        assert!(fs::read_to_string(&f).unwrap().contains(OPTION));
        assert_eq!(fs::read_to_string(f.with_extension("vdf.avant-smoky")).unwrap(), VDF);
        assert_eq!(preparer(&d, None).unwrap(), 0);
        fs::remove_dir_all(&d).unwrap();
    }
}
