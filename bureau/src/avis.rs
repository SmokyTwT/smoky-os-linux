//! Les avis (notifications) : lesquels s'affichent, combien de temps, lesquels restent dans l'historique. Sans écran ni D-Bus ici.

use std::collections::VecDeque;

pub const AFFICHES: usize = 3;
const GARDES: usize = 50;
const BOUTONS: usize = 3;

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Avis {
    pub id: u32,
    pub appli: String,
    pub titre: String,
    pub texte: String,
    /// (clé, texte) ; la clé « default » est l'avis lui-même
    pub actions: Vec<(String, String)>,
    pub critique: bool,
    /// demandé par l'appli, en millisecondes : -1 au choix du bureau, 0 jamais
    pub delai: i32,
    /// ne reste pas dans l'historique
    pub passager: bool,
    /// reste après une action
    pub reste: bool,
    pub heure: String,
}

/// À dire à l'appli qui a envoyé l'avis.
#[derive(Debug, Clone, PartialEq)]
pub enum Ordre {
    Action(u32, String),
    /// raison de la spécification : 1 expiré, 2 écarté, 3 fermé par l'appli
    Fermee(u32, u32),
}

/// Marques de sens d'écriture et signes invisibles : un nom de réseau ou d'appli pourrait s'en servir pour se faire passer pour un autre.
fn trompeur(c: &char) -> bool {
    matches!(c, '\u{200b}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{2069}' | '\u{feff}')
}

/// Texte d'une autre appli : brut, sans caractère de contrôle, borné.
pub fn propre(t: &str, max: usize) -> String {
    let t: String = t.trim().chars().filter(|c| !trompeur(c)).take(max * 2).map(|c| if c == '\n' { c } else if c.is_control() { ' ' } else { c }).collect();
    if t.chars().count() <= max { t } else { t.chars().take(max - 1).chain(['…']).collect() }
}

pub fn actions(brutes: &[String]) -> Vec<(String, String)> {
    let (tout, boutons): (Vec<_>, Vec<_>) = brutes.chunks_exact(2).map(|c| (c[0].chars().take(200).collect::<String>(), propre(&c[1], 40)))
        .partition(|c| c.0 == "default");
    tout.into_iter().take(1).chain(boutons.into_iter().filter(|b| !b.1.is_empty()).take(BOUTONS)).collect()
}

struct Carte {
    avis: Avis,
    visible: bool,
    /// l'appli attend encore une réponse
    vivant: bool,
    fin: Option<u64>,
}

#[derive(Default)]
pub struct Registre(VecDeque<Carte>);

impl Registre {
    pub fn arriver(&mut self, avis: Avis, silence: bool, ms: u64) -> Vec<Ordre> {
        self.0.retain(|c| c.avis.id != avis.id); // remplacé par l'appli : même numéro, rien à lui dire
        let visible = !silence || avis.critique;
        let duree = match avis.delai {
            0 => None,
            _ if avis.critique => None,
            d if d > 0 => Some((d as u64).clamp(1500, 30_000)),
            _ if avis.actions.iter().any(|a| a.0 != "default") => Some(12_000),
            _ => Some(6_000),
        };
        self.0.push_front(Carte { visible, vivant: true, fin: duree.filter(|_| visible).map(|d| ms + d), avis });
        self.0.drain(GARDES.min(self.0.len())..).filter(|c| c.vivant).map(|c| Ordre::Fermee(c.avis.id, 1)).collect()
    }

    /// Un avis avec des boutons quitte l'écran mais reste utilisable dans l'historique : l'appli attend toujours.
    pub fn expirer(&mut self, ms: u64) -> Vec<Ordre> {
        let mut o = Vec::new();
        for c in self.0.iter_mut().filter(|c| c.visible && c.fin.is_some_and(|f| f <= ms)) {
            c.visible = false;
            if c.avis.actions.is_empty() || c.avis.passager {
                c.vivant = false;
                o.push(Ordre::Fermee(c.avis.id, 1));
            }
        }
        self.0.retain(|c| c.visible || !c.avis.passager);
        o
    }

    pub fn prochaine(&self) -> Option<u64> {
        self.0.iter().filter(|c| c.visible).filter_map(|c| c.fin).min()
    }

    fn retirer(&mut self, id: u32) -> Option<Carte> {
        self.0.iter().position(|c| c.avis.id == id).and_then(|i| self.0.remove(i))
    }

    pub fn agir(&mut self, id: u32, cle: &str) -> Vec<Ordre> {
        let Some(c) = self.0.iter_mut().find(|c| c.avis.id == id) else { return Vec::new() };
        if !c.vivant || !c.avis.actions.iter().any(|a| a.0 == cle) {
            return Vec::new();
        }
        let mut o = vec![Ordre::Action(id, cle.into())];
        if c.avis.reste {
            c.visible = false;
        } else {
            self.retirer(id);
            o.push(Ordre::Fermee(id, 2));
        }
        o
    }

    pub fn fermer(&mut self, id: u32, raison: u32) -> Vec<Ordre> {
        self.retirer(id).filter(|c| c.vivant).map(|_| Ordre::Fermee(id, raison)).into_iter().collect()
    }

    pub fn vider(&mut self) -> Vec<Ordre> {
        self.0.drain(..).filter(|c| c.vivant).map(|c| Ordre::Fermee(c.avis.id, 2)).collect()
    }

    pub fn affiches(&self) -> Vec<&Avis> {
        self.0.iter().filter(|c| c.visible).map(|c| &c.avis).take(AFFICHES).collect()
    }

    /// (avis, ses boutons servent encore)
    pub fn historique(&self) -> impl Iterator<Item = (&Avis, bool)> {
        self.0.iter().filter(|c| !c.avis.passager).map(|c| (&c.avis, c.vivant))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn a(id: u32) -> Avis {
        Avis { id, delai: -1, ..Default::default() }
    }

    #[test]
    fn vie_d_un_avis() {
        let mut r = Registre::default();
        r.arriver(a(1), false, 0);
        r.arriver(Avis { actions: actions(&["oui".into(), "Oui".into()]), ..a(2) }, false, 0);
        r.arriver(Avis { critique: true, ..a(3) }, true, 0);
        r.arriver(a(4), true, 0);
        assert_eq!(r.affiches().iter().map(|a| a.id).collect::<Vec<_>>(), [3, 2, 1], "en silence, seul un avis critique s'affiche");
        assert_eq!(r.prochaine(), Some(6000));
        assert_eq!(r.expirer(6000), [Ordre::Fermee(1, 1)]);
        assert_eq!(r.expirer(20_000), [], "l'appli attend encore la réponse");
        assert_eq!(r.historique().count(), 4);
        assert_eq!(r.agir(2, "autre"), []);
        assert_eq!(r.agir(2, "oui"), [Ordre::Action(2, "oui".into()), Ordre::Fermee(2, 2)]);
        assert_eq!(r.agir(2, "oui"), []);
        assert_eq!(r.fermer(3, 3), [Ordre::Fermee(3, 3)]);
        assert_eq!((r.prochaine(), r.affiches().len()), (None, 0));
    }

    #[test]
    fn bornes() {
        let mut r = Registre::default();
        let perdus: usize = (1..=200).map(|i| r.arriver(a(i), true, 0).len()).sum();
        assert_eq!((perdus, r.historique().count()), (150, 50));
        r.arriver(Avis { titre: "neuf".into(), ..a(200) }, true, 0);
        assert_eq!(r.historique().count(), 50, "remplacé, pas ajouté");
        assert_eq!(propre(&"é".repeat(10_000), 600).chars().count(), 600);
        assert_eq!(propre(" a\u{1b}[31m\tb\nc ", 50), "a [31m b\nc");
        let v: Vec<String> = (0..21).map(|i| if i == 0 { "default".into() } else { format!("t{i}") }).collect();
        assert_eq!(actions(&v).len(), 4);
    }
}
