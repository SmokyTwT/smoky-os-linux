//! `--ouvrir <élément>` (recherche du système) : même forme que `smoky_ui/ouvrir.py`. Un élément désigne ce qu'il faut
//! montrer, jamais une action ; l'appli le compare à ce qu'elle connaît déjà, aucun chemin n'est construit avec lui.

/// Ce qui suit `--ouvrir` s'il en a la forme, sinon vide : l'appli s'ouvre alors normalement.
pub fn demande(args: &[String]) -> String {
    let element = args.windows(2).find(|a| a[0] == "--ouvrir").map(|a| a[1].as_str()).unwrap_or_default();
    if lire(element).is_some() { element.to_string() } else { String::new() }
}

/// `genre:identifiant[:page]` ou un mot seul.
pub fn lire(texte: &str) -> Option<(&str, &str, u32)> {
    let mot = |t: &str, n: usize| (1..=n).contains(&t.len()) && t.bytes().all(|c| c.is_ascii_lowercase());
    let Some((genre, reste)) = texte.split_once(':') else {
        return mot(texte, 20).then_some((texte, "", 0));
    };
    let (id, page) = match reste.split_once(':') {
        None => (reste, 0),
        Some((id, p)) if p.len() <= 5 && !p.starts_with(['0', '+']) => (id, p.parse().ok()?),
        Some(_) => return None,
    };
    let sur = |c: u8| c.is_ascii_alphanumeric() || b"._~=-".contains(&c);
    (mot(genre, 12) && (1..=800).contains(&id.len()) && id.bytes().all(sur)).then_some((genre, id, page))
}

/// Même règle que `etiquette` de `smoky_ui/ouvrir.py`, dont se sert la recherche du système : un identifiant quelconque, écrit sans
/// caractère particulier.
pub fn etiquette(id: &str) -> String {
    let sur = |o: u8| o.is_ascii_alphanumeric() || b"._~-".contains(&o);
    id.bytes().map(|o| if sur(o) { (o as char).to_string() } else { format!("={o:02X}") }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn formes() {
        assert_eq!(lire("cahier:Maths:3"), Some(("cahier", "Maths", 3)));
        assert_eq!(lire("epargne"), Some(("epargne", "", 0)));
        for mauvais in ["", "Mois", "../etc", "a:b/c", "a:b:0", "a:b:+3", "a:b:123456", "a:", "a:b:c", "é"] {
            assert_eq!(lire(mauvais), None, "{mauvais}");
        }
        let args = |a: &[&str]| a.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        assert_eq!(demande(&args(&["--ouvrir", "comptes"])), "comptes");
        assert_eq!(demande(&args(&["--ouvrir", "rm -rf"])), "");
        assert_eq!(demande(&args(&["--ouvrir"])), "");
    }
}
