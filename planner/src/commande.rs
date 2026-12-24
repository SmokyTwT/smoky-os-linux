//! Planner en ligne de commande (widget « Aujourd'hui » du bureau). Écrit sous le verrou : la fenêtre ouverte relit le fichier
//! toute seule.

use crate::modele::Planner;
use smoky_session::emploi;
use smoky_session::temps::lire_jour;

pub const VERBES: [&str; 3] = ["fait", "afaire", "devoir"];

/// (code de sortie, réponse)
pub fn faire(args: &[String]) -> (u8, String) {
    let arg = |i: usize| args.get(i).map_or("", String::as_str);
    let mut p = Planner::ouvrir(emploi::fichier());
    let r = match arg(0) {
        verbe @ ("fait" | "afaire") => p.modifier(|p| p.cocher(arg(1), verbe == "fait").then_some(())).map(|r| r.ok_or("devoir introuvable")),
        _ if arg(1).trim().is_empty() => Ok(Err("titre manquant")),
        _ if !arg(2).is_empty() && lire_jour(arg(2)).is_none() => Ok(Err("date attendue : AAAA-MM-JJ")),
        _ => p.modifier(|p| {
            p.ajouter_devoir(arg(1).trim(), arg(3), arg(2));
            Some(())
        })
        .map(|_| Ok(())),
    };
    match r {
        Ok(Ok(())) => (0, "ok".into()),
        Ok(Err(e)) => (1, format!("err {e}")),
        Err(e) => (1, format!("err fichier non enregistré : {}", e.kind())),
    }
}
