//! File d'attente : ordre de lecture, aléatoire, répétition. Aucune dépendance, tout est testé.

use crate::modele::Morceau;

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Repetition {
    #[default]
    Non,
    Tout,
    Un,
}

#[derive(Default)]
pub struct File {
    /// Liste d'où vient la file (les titres suivants s'y ajoutent pendant qu'elle se charge)
    pub source: String,
    /// Combien de titres de cette liste sont déjà passés par la file : rouverte ou rechargée, elle ne s'ajoute pas deux fois
    recus: usize,
    morceaux: Vec<Morceau>,
    /// Ordre de lecture : indices de `morceaux`
    ordre: Vec<usize>,
    place: usize,
    /// Titres ajoutés à la main, juste après celui en cours : ils passent dans l'ordre où ils ont été ajoutés
    ajoutes: usize,
    pub aleatoire: bool,
    pub repetition: Repetition,
    graine: u64,
}

impl File {
    pub fn nouvelle(graine: u64) -> Self {
        File { graine: graine | 1, ..Default::default() }
    }

    pub fn remplacer(&mut self, source: &str, morceaux: Vec<Morceau>, debut: usize) {
        self.source = source.to_string();
        self.ordre = (0..morceaux.len()).collect();
        self.recus = morceaux.len();
        self.morceaux = morceaux;
        self.ajoutes = 0;
        self.place = debut.min(self.ordre.len().saturating_sub(1));
        if self.aleatoire {
            self.melanger();
        }
    }

    /// Des titres de la même liste viennent d'arriver ; `depuis` : rang du premier dans la liste.
    pub fn completer(&mut self, source: &str, depuis: usize, morceaux: &[Morceau]) {
        if source != self.source || source.is_empty() || depuis > self.recus {
            return;
        }
        let Some(morceaux) = morceaux.get(self.recus - depuis..).filter(|m| !m.is_empty()) else { return };
        self.recus += morceaux.len();
        let n = self.morceaux.len();
        self.morceaux.extend_from_slice(morceaux);
        self.ordre.extend(n..self.morceaux.len());
        if self.aleatoire {
            // l'ordre déjà entendu ne bouge pas : seul ce qui suit est mélangé
            let debut = self.place + 1 + self.ajoutes;
            self.battre(debut);
        }
    }

    pub fn ajouter(&mut self, m: Morceau) {
        self.morceaux.push(m);
        let i = self.morceaux.len() - 1;
        if self.ordre.is_empty() {
            self.ordre.push(i);
        } else {
            self.ordre.insert(self.place + 1 + self.ajoutes, i);
            self.ajoutes += 1;
        }
    }

    pub fn courant(&self) -> Option<&Morceau> {
        self.ordre.get(self.place).map(|&i| &self.morceaux[i])
    }

    pub fn a_venir(&self) -> impl Iterator<Item = &Morceau> {
        self.ordre.iter().skip(self.place + 1).map(|&i| &self.morceaux[i])
    }

    fn indice_suivant(&self, manuel: bool) -> Option<usize> {
        if self.ordre.is_empty() {
            return None;
        }
        if self.repetition == Repetition::Un && !manuel {
            return Some(self.place);
        }
        match self.place + 1 {
            p if p < self.ordre.len() => Some(p),
            _ if self.repetition != Repetition::Non => Some(0),
            _ => None,
        }
    }

    /// Le prochain sans avancer (préchargement).
    pub fn prochain(&self) -> Option<&Morceau> {
        self.indice_suivant(false).map(|p| &self.morceaux[self.ordre[p]])
    }

    /// `manuel` : bouton « suivant » (la répétition d'un seul titre ne le retient pas).
    pub fn avancer(&mut self, manuel: bool) -> Option<&Morceau> {
        let p = self.indice_suivant(manuel)?;
        if p != self.place {
            self.ajoutes = self.ajoutes.saturating_sub(1);
        }
        self.place = p;
        self.courant()
    }

    pub fn reculer(&mut self) -> Option<&Morceau> {
        if self.place > 0 {
            self.place -= 1;
            self.ajoutes += usize::from(self.ajoutes > 0);
        }
        self.courant()
    }

    /// `n` : rang dans « à suivre » (0 = le prochain).
    pub fn sauter(&mut self, n: usize) -> Option<&Morceau> {
        if self.place + 1 + n >= self.ordre.len() {
            return None;
        }
        self.place += 1 + n;
        self.ajoutes = self.ajoutes.saturating_sub(1 + n);
        self.courant()
    }

    pub fn retirer(&mut self, n: usize) {
        if self.place + 1 + n < self.ordre.len() {
            self.ordre.remove(self.place + 1 + n);
            self.ajoutes -= usize::from(n < self.ajoutes);
        }
    }

    /// Vide la suite ; le titre en cours reste.
    pub fn vider(&mut self) {
        self.ordre.truncate(self.place + 1);
        self.ajoutes = 0;
        self.source.clear();
    }

    pub fn regler_aleatoire(&mut self, oui: bool) {
        if self.aleatoire == oui {
            return;
        }
        self.aleatoire = oui;
        self.ajoutes = 0;
        if oui {
            self.melanger();
        } else if let Some(&i) = self.ordre.get(self.place) {
            // retour à l'ordre de la liste, sans faire revenir ce qui a été retiré
            self.ordre.sort_unstable();
            self.place = self.ordre.iter().position(|&x| x == i).unwrap_or(0);
        }
    }

    /// Nombre au hasard sous `n` (0 si `n` est nul)
    pub fn hasard(&mut self, n: usize) -> usize {
        // xorshift : largement assez pour mélanger des chansons
        self.graine ^= self.graine << 13;
        self.graine ^= self.graine >> 7;
        self.graine ^= self.graine << 17;
        (self.graine >> 33) as usize % n.max(1)
    }

    /// Le titre en cours passe en premier, le reste est mélangé.
    fn melanger(&mut self) {
        if self.ordre.is_empty() {
            return;
        }
        self.ordre.swap(0, self.place);
        self.place = 0;
        self.battre(1);
    }

    /// Fisher-Yates sur ordre[debut..], xorshift64 : aucun besoin d'un hasard de qualité cryptographique.
    fn battre(&mut self, debut: usize) {
        for i in (debut + 1..self.ordre.len()).rev() {
            let j = debut + self.hasard(i - debut + 1);
            self.ordre.swap(i, j);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn m(n: usize) -> Morceau {
        Morceau { uri: format!("t{n}"), ..Default::default() }
    }
    fn pleine(n: usize) -> File {
        let mut f = File::nouvelle(42);
        f.remplacer("l", (0..n).map(m).collect(), 0);
        f
    }
    fn uri(x: Option<&Morceau>) -> &str {
        x.map_or("-", |m| &m.uri)
    }

    #[test]
    fn avance_recule_et_s_arrete_a_la_fin() {
        let mut f = pleine(3);
        assert_eq!(uri(f.avancer(false)), "t1");
        assert_eq!(uri(f.avancer(true)), "t2");
        assert_eq!(uri(f.prochain()), "-");
        assert_eq!(uri(f.avancer(false)), "-");
        assert_eq!(uri(f.courant()), "t2");
        assert_eq!(uri(f.reculer()), "t1");
        f.reculer();
        assert_eq!(uri(f.reculer()), "t0");
    }

    #[test]
    fn repetition() {
        let mut f = pleine(2);
        f.repetition = Repetition::Un;
        assert_eq!(uri(f.avancer(false)), "t0");
        assert_eq!(uri(f.avancer(true)), "t1", "le bouton suivant avance quand même");
        f.repetition = Repetition::Tout;
        assert_eq!(uri(f.avancer(false)), "t0");
    }

    #[test]
    fn aleatoire_joue_chaque_titre_une_fois_puis_revient_a_l_ordre() {
        let mut f = pleine(50);
        f.sauter(9);
        assert_eq!(uri(f.courant()), "t10");
        f.regler_aleatoire(true);
        assert_eq!(uri(f.courant()), "t10");
        let mut vus: Vec<String> = f.a_venir().map(|m| m.uri.clone()).collect();
        assert_ne!(vus[..5], ["t0", "t1", "t2", "t3", "t4"].map(String::from));
        vus.sort();
        vus.dedup();
        assert_eq!(vus.len(), 49);
        f.regler_aleatoire(false);
        assert_eq!((uri(f.courant()), uri(f.prochain())), ("t10", "t11"));
    }

    #[test]
    fn la_suite_d_une_liste_ne_change_pas_ce_qui_est_passe() {
        let mut f = pleine(5);
        f.regler_aleatoire(true);
        f.avancer(false);
        let en_cours = uri(f.courant()).to_string();
        f.completer("l", 5, &(5..100).map(m).collect::<Vec<_>>());
        assert_eq!(uri(f.courant()), en_cours);
        assert_eq!(f.a_venir().count(), 98);
        f.completer("autre", 0, &[m(200)]);
        assert_eq!(f.a_venir().count(), 98);
    }

    #[test]
    fn ajouter_retirer_vider() {
        let mut f = File::nouvelle(1);
        f.ajouter(m(0));
        assert_eq!(uri(f.courant()), "t0");
        f.ajouter(m(1));
        f.ajouter(m(2));
        assert_eq!(uri(f.prochain()), "t1", "dans l'ordre des ajouts");
        f.retirer(0);
        assert_eq!(uri(f.prochain()), "t2");
        f.retirer(7);
        f.vider();
        assert_eq!((uri(f.courant()), f.a_venir().count()), ("t0", 0));
        assert!(File::nouvelle(0).courant().is_none());
    }
}
