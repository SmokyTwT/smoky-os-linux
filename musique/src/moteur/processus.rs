//! Le moteur dans son propre processus (`smoky-musique --moteur`), une ligne JSON par message sur ses entrées-sorties.
//! librespot termine son processus (`exit(1)`) devant un compte gratuit ou un état imprévu : isolé, il ne ferme jamais la
//! fenêtre. Les identifiants passent par le tube, jamais par les arguments ni par l'environnement.

use super::{Moteur, Sortie};
use crate::modele::{Commande, Evenement};
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};

pub struct Processus {
    lancer: Box<dyn Fn() -> Command>,
    sortie: Sortie,
    enfant: Option<(Child, ChildStdin)>,
    /// Numéro du moteur en cours : ce que dit encore un moteur arrêté est ignoré
    numero: Arc<AtomicU64>,
    /// Numéro du dernier moteur dont la sortie s'est fermée. Seul signe de sa fin : le processus, lui, peut finir un peu après
    fini: Arc<AtomicU64>,
}

impl Processus {
    pub fn nouveau(lancer: impl Fn() -> Command + 'static, sortie: Sortie) -> Self {
        Processus { lancer: Box::new(lancer), sortie, enfant: None, numero: Arc::default(), fini: Arc::default() }
    }

    fn demarrer(&mut self) -> std::io::Result<()> {
        let mut enfant = (self.lancer)().stdin(Stdio::piped()).stdout(Stdio::piped()).spawn()?;
        let entree = enfant.stdin.take().unwrap();
        let lecture = BufReader::new(enfant.stdout.take().unwrap());
        let n = self.numero.fetch_add(1, Ordering::SeqCst) + 1;
        let (numero, fini, sortie) = (self.numero.clone(), self.fini.clone(), self.sortie.clone());
        std::thread::Builder::new().name("moteur".into()).spawn(move || {
            for ligne in lecture.lines().map_while(Result::ok) {
                // une ligne qui n'est pas du protocole (message d'une bibliothèque) est ignorée
                if let Ok(e) = serde_json::from_str::<Evenement>(&ligne)
                    && numero.load(Ordering::SeqCst) == n
                {
                    sortie(e);
                }
            }
            fini.fetch_max(n, Ordering::SeqCst); // avant de l'annoncer : la réponse à cette annonce relance un moteur
            if numero.load(Ordering::SeqCst) == n {
                sortie(Evenement::MoteurArrete);
            }
        })?;
        self.enfant = Some((enfant, entree));
        Ok(())
    }
}

impl Moteur for Processus {
    fn envoyer(&mut self, c: Commande) {
        if self.enfant.is_some() && self.fini.load(Ordering::SeqCst) == self.numero.load(Ordering::SeqCst) {
            self.arreter();
        }
        if self.enfant.is_none() {
            // rien à arrêter ni à régler sur un moteur éteint : il ne démarre que pour une vraie demande
            if matches!(c, Commande::AnnulerConnexion | Commande::Pause | Commande::Arreter | Commande::Volume(_) | Commande::Aller(_)) {
                return;
            }
            if let Commande::Image(id) = c {
                return (self.sortie)(Evenement::Image { id, jpeg: String::new() });
            }
            if self.demarrer().is_err() {
                (self.sortie)(Evenement::MoteurArrete);
                return;
            }
        }
        let mut ligne = serde_json::to_string(&c).unwrap();
        ligne.push('\n');
        // tube cassé : le fil de lecture l'annonce (MoteurArrete)
        let _ = self.enfant.as_mut().unwrap().1.write_all(ligne.as_bytes());
    }

    fn arreter(&mut self) {
        self.numero.fetch_add(1, Ordering::SeqCst);
        if let Some((mut enfant, entree)) = self.enfant.take() {
            drop(entree);
            let _ = enfant.kill();
            let _ = enfant.wait();
        }
    }
}

impl Drop for Processus {
    fn drop(&mut self) {
        self.arreter();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc::{Receiver, channel};
    use std::time::Duration;

    fn moteur(script: &'static str) -> (Processus, Receiver<Evenement>) {
        let (tx, rx) = channel();
        let lancer = move || {
            let mut c = Command::new("sh");
            c.args(["-c", script]);
            c
        };
        (Processus::nouveau(lancer, Arc::new(move |e| drop(tx.send(e)))), rx)
    }
    fn recu(rx: &Receiver<Evenement>) -> Evenement {
        rx.recv_timeout(Duration::from_secs(10)).unwrap()
    }

    #[test]
    fn un_compte_gratuit_ferme_le_moteur_pas_l_appli() {
        let (mut m, rx) = moteur(r#"read l; echo 'Browse to: http://x'; echo '"CompteGratuit"'; exit 1"#);
        m.envoyer(Commande::ConnecterNavigateur);
        assert_eq!(recu(&rx), Evenement::CompteGratuit);
        assert_eq!(recu(&rx), Evenement::MoteurArrete);
        // et il repart à la demande suivante
        m.envoyer(Commande::Bibliotheque);
        assert_eq!(recu(&rx), Evenement::CompteGratuit);
    }

    /// Le noyau ferme la sortie d'un programme un instant avant de le déclarer terminé : une demande faite à ce moment
    /// partait dans le moteur mort et se perdait sans un mot.
    #[test]
    fn demande_pendant_que_le_moteur_finit() {
        let (mut m, rx) = moteur(r#"read l; echo '"CompteGratuit"'; exec >&-; exec sleep 30"#);
        for _ in 0..2 {
            m.envoyer(Commande::Bibliotheque);
            assert_eq!(recu(&rx), Evenement::CompteGratuit);
            assert_eq!(recu(&rx), Evenement::MoteurArrete);
        }
    }

    #[test]
    fn arrete_expres_il_ne_dit_plus_rien() {
        let (mut m, rx) = moteur(r#"trap '' TERM; while read l; do echo '"SessionPerdue"'; done"#);
        m.envoyer(Commande::Bibliotheque);
        assert_eq!(recu(&rx), Evenement::SessionPerdue);
        m.arreter();
        assert!(rx.recv_timeout(Duration::from_millis(300)).is_err());
        m.envoyer(Commande::Pause);
        assert!(rx.recv_timeout(Duration::from_millis(300)).is_err(), "« pause » ne relance pas un moteur éteint");
        // une pochette non plus : sans session il n'en a aucune, et il resterait en vie pour rien
        m.envoyer(Commande::Image("a".into()));
        assert_eq!(recu(&rx), Evenement::Image { id: "a".into(), jpeg: String::new() });
        assert!(m.enfant.is_none());
    }

    #[test]
    fn programme_absent() {
        let (tx, rx) = channel();
        let mut m = Processus::nouveau(|| Command::new("/nulle/part"), Arc::new(move |e| drop(tx.send(e))));
        m.envoyer(Commande::Bibliotheque);
        assert_eq!(recu(&rx), Evenement::MoteurArrete);
    }
}
