//! Lecture d'une commande sur le socket de contrôle (/run/smoky/control.sock).
//!
//! Audit de sécurité v0.95 : l'ancien `read_line` n'avait ni limite de taille ni délai global (2 s par
//! lecture seulement). Un client qui envoyait des octets au compte-gouttes bloquait le socket (Helper sans
//! réponse) et faisait grossir la mémoire du démon root. Ici : une ligne de `max` octets au plus, lue en
//! `delai` au total ; sinon la connexion est abandonnée.

use std::io::Read;
use std::os::unix::net::UnixStream;
use std::time::{Duration, Instant};

/// Taille maximale d'une commande (« ventilos silencieux », « charge 80 »… font moins de 40 octets).
pub const TAILLE_MAX: usize = 256;
/// Temps maximal pour recevoir une commande entière.
pub const DELAI: Duration = Duration::from_secs(2);

/// Lit une ligne terminée par « \n » (ou la fin de la connexion). `None` : trop longue, trop lente,
/// vide ou pas en UTF-8.
pub fn lire_requete(stream: &UnixStream, max: usize, delai: Duration) -> Option<String> {
    let fin = Instant::now() + delai;
    let mut lu: Vec<u8> = Vec::with_capacity(64);
    let mut octet = [0u8; 64];
    let mut flux = stream;
    loop {
        let reste = fin.checked_duration_since(Instant::now()).filter(|d| !d.is_zero())?;
        stream.set_read_timeout(Some(reste)).ok()?;
        let n = match flux.read(&mut octet) {
            Ok(0) => break,
            Ok(n) => n,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => return None, // délai dépassé ou connexion cassée
        };
        if let Some(p) = octet[..n].iter().position(|&b| b == b'\n') {
            lu.extend_from_slice(&octet[..p]);
            break;
        }
        lu.extend_from_slice(&octet[..n]);
        if lu.len() > max {
            return None;
        }
    }
    if lu.len() > max {
        return None;
    }
    let texte = String::from_utf8(lu).ok()?;
    let texte = texte.trim();
    if texte.is_empty() {
        None
    } else {
        Some(texte.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::thread;

    #[test]
    fn commande_normale() {
        let (mut a, b) = UnixStream::pair().unwrap();
        a.write_all(b"charge 80\n").unwrap();
        assert_eq!(lire_requete(&b, TAILLE_MAX, DELAI).as_deref(), Some("charge 80"));
    }

    #[test]
    fn sans_retour_a_la_ligne_puis_fermeture() {
        let (mut a, b) = UnixStream::pair().unwrap();
        a.write_all(b"etat").unwrap();
        drop(a);
        assert_eq!(lire_requete(&b, TAILLE_MAX, DELAI).as_deref(), Some("etat"));
    }

    #[test]
    fn trop_longue_refusee() {
        let (mut a, b) = UnixStream::pair().unwrap();
        a.write_all(&vec![b'x'; 10_000]).unwrap();
        assert_eq!(lire_requete(&b, TAILLE_MAX, DELAI), None);
    }

    #[test]
    fn compte_gouttes_coupe_au_delai_global() {
        // Le client envoie un octet toutes les 100 ms sans jamais finir : l'ancien code (2 s PAR lecture)
        // attendait indéfiniment ; ici la connexion est lâchée après le délai global.
        let (mut a, b) = UnixStream::pair().unwrap();
        let t = thread::spawn(move || {
            for _ in 0..40 {
                if a.write_all(b"e").is_err() {
                    break;
                }
                thread::sleep(Duration::from_millis(100));
            }
        });
        let debut = Instant::now();
        assert_eq!(lire_requete(&b, TAILLE_MAX, Duration::from_millis(500)), None);
        assert!(debut.elapsed() < Duration::from_millis(1500), "{:?}", debut.elapsed());
        drop(b);
        t.join().unwrap();
    }

    #[test]
    fn vide_ou_binaire_ignore() {
        let (mut a, b) = UnixStream::pair().unwrap();
        a.write_all(b"   \n").unwrap();
        assert_eq!(lire_requete(&b, TAILLE_MAX, DELAI), None);
        let (mut c, d) = UnixStream::pair().unwrap();
        c.write_all(&[0xff, 0xfe, b'\n']).unwrap();
        assert_eq!(lire_requete(&d, TAILLE_MAX, DELAI), None);
    }
}
