//! Redémarrer sous Windows sans clavier.
//!
//! Le firmware UEFI garde une liste d'entrées de démarrage (Boot0000, Boot0001…) et accepte
//! une consigne « BootNext » : démarrer UNE fois sur une entrée précise, puis revenir à l'ordre
//! habituel. On cherche l'entrée « Windows Boot Manager » avec efibootmgr, on la met en BootNext,
//! puis on redémarre. Le prochain démarrage normal revient sur SMOKY OS.

use std::process::Command;

fn efibootmgr() -> String {
    std::env::var("SMOKY_EFIBOOTMGR").unwrap_or_else(|_| "efibootmgr".to_string())
}

/// Numéro de l'entrée Windows dans la sortie de `efibootmgr` (ex. « 0000 »).
pub fn parse_windows_entry(output: &str) -> Option<String> {
    output.lines().find_map(|line| {
        let rest = line.strip_prefix("Boot")?;
        let (num, label) = rest.split_once(['*', ' '])?;
        if num.len() == 4 && num.chars().all(|c| c.is_ascii_hexdigit()) && label.contains("Windows Boot Manager") {
            Some(num.to_string())
        } else {
            None
        }
    })
}

/// Entrée Windows du firmware, si elle existe (nécessite root pour lire les variables EFI).
pub fn find_windows() -> Option<String> {
    let out = Command::new(efibootmgr()).output().ok()?;
    if !out.status.success() {
        return None;
    }
    parse_windows_entry(&String::from_utf8_lossy(&out.stdout))
}

/// Programme le prochain démarrage (une seule fois) sur Windows.
pub fn set_boot_next_windows() -> Result<String, String> {
    let num = find_windows().ok_or("Windows n'a pas été trouvé dans le firmware")?;
    let out = Command::new(efibootmgr())
        .args(["--bootnext", &num])
        .output()
        .map_err(|e| format!("efibootmgr introuvable : {}", e))?;
    if out.status.success() {
        Ok(num)
    } else {
        Err(format!("efibootmgr a refusé : {}", String::from_utf8_lossy(&out.stderr).trim()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trouve_windows() {
        let out = "BootCurrent: 0002\nTimeout: 0 seconds\nBootOrder: 0002,0000,0001\n\
Boot0000* Windows Boot Manager\tHD(1,GPT,ab12,0x800,0x82000)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)\n\
Boot0001* UEFI: USB\tPciRoot(0x0)\n\
Boot0002* Fedora\tHD(1,GPT,ab12)/File(\\EFI\\fedora\\shimx64.efi)\n";
        assert_eq!(parse_windows_entry(out), Some("0000".to_string()));
    }

    #[test]
    fn entree_inactive_et_hexadecimal() {
        let out = "Boot000A  Windows Boot Manager\tHD(...)\n";
        assert_eq!(parse_windows_entry(out), Some("000A".to_string()));
    }

    #[test]
    fn pas_de_windows() {
        let out = "BootOrder: 0002\nBoot0002* Fedora\tHD(...)\nBootNext: 0000\n";
        assert_eq!(parse_windows_entry(out), None);
    }
}
