//! « smoky-session --essais » : le pont des tests (tests/session/pont.py). Chaque ligne reçue est un ordre JSON : l'environnement,
//! une heure et une horloge choisies, un nom de fonction et ses arguments ; la réponse tient sur une ligne. Les tests Python
//! éprouvent ainsi une règle à la fois, dans le vrai programme, et la comparent à l'ancienne. Aucun droit de plus que celui qui le
//! lance ; le service ne passe jamais par ici.

use crate::actualiser::{self, Campus, Planner};
use crate::alertes::{self, Chaleur, RappelSauvegarde};
use crate::auto::{self, Auto};
use crate::avis::{self, Avis, Message};
use crate::bureau::{self, Taux};
use crate::ecrit::{faire, json as en_json, plein, t as texte, texte as en_texte};
use crate::emploi::{self, Emploi, Source};
use crate::reseau::Reseau;
use crate::silence::Silence;
use crate::temps::{self, Quand};
use crate::rappels;
use smokyd::json::{Val, lire};
use std::cell::{Cell, RefCell};
use std::io::{BufRead, Write};
use std::rc::Rc;

/// Plasma d'essai : note ce qui lui est demandé.
#[derive(Default)]
struct Carnet {
    pris: Cell<bool>,
    muet: Cell<bool>,
    journal: RefCell<Vec<&'static str>>,
}

struct FauxSilence(Rc<Carnet>);

impl Silence for FauxSilence {
    fn prendre(&mut self, _: &str) -> bool {
        if self.0.muet.get() {
            return false;
        }
        self.0.pris.set(true);
        self.0.journal.borrow_mut().push("pris");
        true
    }
    fn rendre(&mut self) {
        if self.0.pris.replace(false) {
            self.0.journal.borrow_mut().push("rendu");
        }
    }
    fn pris(&self) -> bool {
        self.0.pris.get()
    }
    fn perdu(&mut self) -> bool {
        false
    }
    fn meme_plasma(&mut self) -> bool {
        true
    }
}

struct Banc {
    avis: Avis,
    chaleur: Chaleur,
    sauvegarde: RappelSauvegarde,
    auto: Auto,
    carnet: Rc<Carnet>,
    inhibe: Rc<Cell<Option<bool>>>,
    emploi: Emploi,
    reseau: Reseau,
    campus: Campus,
    planner: Planner,
}

fn banc(t: f64) -> Banc {
    let (carnet, inhibe) = (Rc::new(Carnet::default()), Rc::new(Cell::new(None)));
    let mut auto = Auto::new(t, Box::new(FauxSilence(carnet.clone())));
    let i = inhibe.clone();
    auto.inhibe = Box::new(move || i.get());
    Banc {
        avis: Avis::new(), chaleur: Chaleur::new(), sauvegarde: RappelSauvegarde::new(t), auto, carnet, inhibe,
        emploi: Emploi::default(), reseau: Reseau::default(), campus: Campus::default(), planner: Planner::default(),
    }
}

fn n(x: impl ToString) -> Val {
    Val::Nombre(x.to_string())
}

fn ou_nul(x: Option<impl Into<String>>) -> Val {
    x.map_or(Val::Nul, texte)
}

fn quand(v: Option<&Val>) -> Quand {
    v.and_then(Val::texte).and_then(Quand::locale).expect("date attendue")
}

fn seances(v: &Val) -> Vec<(Quand, Quand, bool)> {
    v.liste().iter().map(|s| (quand(s.liste().first()), quand(s.liste().get(1)), plein(s.liste().get(2)))).collect()
}

fn paires(l: &[(Quand, Quand)]) -> Val {
    Val::Liste(l.iter().map(|(b, e)| Val::Liste(vec![texte(b.iso()), texte(e.iso())])).collect())
}

fn message(cle: &str, m: &Message) -> Val {
    Val::Liste(vec![texte(cle), texte(&m.titre), texte(&m.texte), texte(m.urgence)])
}

impl Banc {
    fn faire(&mut self, f: &str, a: &[Val], t: f64, ici: Quand) -> Val {
        let rien = Val::Nul;
        let arg = |i: usize| a.get(i).unwrap_or(&rien);
        let mode = || arg(0).texte().unwrap_or_default();
        let oui = |i: usize| plein(a.get(i));
        let entier = |i: usize| arg(i).nombre().unwrap_or(0.0) as i64;
        match f {
            // bureau
            "fond" => Val::Bool(bureau::fond(mode())),
            "theme" => ou_nul(bureau::theme(mode())),
            "verrouillage" => ou_nul(bureau::verrouillage(mode())),
            "effets" => ou_nul(bureau::effets(mode(), oui(1))),
            "indexation" => ou_nul(bureau::indexation(oui(0))),
            "frequence" => match bureau::frequence(mode(), oui(1)) {
                Taux::Choix => Val::Nul,
                Taux::Echec => Val::Bool(false),
                Taux::Pose(hz) => n(hz),
            },
            // avis
            "inhibe" => avis::inhibe().map_or(Val::Nul, Val::Bool),
            "fenetre_beast" => Val::Bool(avis::fenetre_beast()),
            "beast_relache" => avis::beast_relache(arg(0).texte(), arg(1).texte(), arg(2)).map_or(Val::Nul, |m| Val::Liste(vec![texte(m.titre), texte(m.texte)])),
            "tranche" => n(avis::tranche(a.first(), entier(1))),
            "debut" => Val::Bool(self.avis.debut(mode(), if let Val::Bool(b) = arg(1) { Some(*b) } else { None }, t)),
            "nouveau" => Val::Bool(self.avis.nouveau(mode(), arg(1).clone())),
            "oublier" => {
                self.avis.oublier(mode());
                Val::Nul
            }
            "erreurs_disque" => alertes::erreurs_disque().map_or(Val::Nul, |(p, e)| Val::Liste(vec![n(p), n(e)])),
            "alerte_disque" => {
                alertes::disque((entier(0), entier(1)));
                Val::Nul
            }
            "rappeler_sauvegarde" => {
                alertes::sauvegarde((entier(0), arg(1).texte().unwrap_or_default()));
                Val::Nul
            }
            "chaleur_neuve" => {
                (self.avis, self.chaleur) = (Avis::new(), Chaleur::new());
                Val::Nul
            }
            "chaleur" => self.chaleur.passer(arg(0), &mut self.avis, t).map_or(Val::Nul, n),
            "chaleur_lectures" => n(self.chaleur.lectures),
            "sauvegarde_neuve" => {
                self.sauvegarde = RappelSauvegarde::new(t);
                Val::Nul
            }
            "sauvegarde" => self.sauvegarde.passer(t, || oui(0)).map_or(Val::Nul, |(j, q)| Val::Liste(vec![n(j), texte(q)])),
            // jeu, cours, écran externe
            "reglages" => {
                let r = auto::reglages();
                faire([("jeu", Val::Bool(r.jeu)), ("cours", Val::Bool(r.cours)), ("son", Val::Bool(r.son)), ("ecran", Val::Bool(r.ecran))])
            }
            "unites" => Val::Liste(auto::UNITES.iter().map(|u| texte(*u)).collect()),
            "periodes" => paires(&auto::periodes(&seances(arg(0)))),
            "seances" => {
                let e = Emploi::charger(&emploi::fichier(), ici.jour());
                let l = e.seances.iter().map(|(b, f, c)| Val::Liste(vec![texte(b.iso()), texte(f.iso()), Val::Bool(*c)])).collect();
                Val::Liste(vec![n(e.rappel), Val::Liste(l)])
            }
            "auto_neuf" => {
                let b = banc(t);
                (self.auto, self.carnet, self.inhibe, self.emploi) = (b.auto, b.carnet, b.inhibe, b.emploi);
                Val::Nul
            }
            "auto_poser" => {
                let x = arg(1).nombre().unwrap_or(0.0);
                match mode() {
                    "vu" => self.auto.vu = x,
                    "apres" => self.auto.apres = x,
                    _ => self.carnet.muet.set(oui(1)),
                }
                Val::Nul
            }
            // état, « Inhibited », séances imposées ou null (fichier de Planner), minutes du rappel
            "auto" => {
                self.inhibe.set(if let Val::Bool(b) = arg(1) { Some(*b) } else { None });
                if matches!(arg(2), Val::Liste(_)) {
                    (self.emploi.seances, self.emploi.rappel) = (seances(arg(2)), entier(3));
                } else {
                    self.emploi.relire(ici);
                }
                let etat = a.first().filter(|e| plein(Some(e)));
                let echeance = self.auto.passer(etat, &self.emploi, t, ici);
                let journal = self.carnet.journal.borrow().iter().map(|j| texte(*j)).collect();
                faire([("echeance", echeance.map_or(Val::Nul, n)), ("pris", Val::Bool(self.carnet.pris.get())), ("journal", Val::Liste(journal)),
                    ("essais", n(self.auto.essais)), ("apres", n(self.auto.apres)), ("vu", n(self.auto.vu)), ("jeu", Val::Bool(self.auto.jeu)),
                    ("leve", Val::Bool(self.auto.leve)), ("lectures", n(self.emploi.lectures))])
            }
            // Planner
            "rappels" => {
                let mut envoyes = match arg(0) {
                    Val::Objet(o) => o.iter().map(|(c, q)| (c.clone(), en_texte(Some(q)))).collect(),
                    _ => rappels::lire(),
                };
                let em = Emploi::charger(&emploi::fichier(), ici.jour());
                let dus = rappels::dus(&em, &mut envoyes, ici);
                if oui(1) {
                    dus.iter().for_each(|(_, m)| { m.envoyer(); });
                }
                if oui(2) && !dus.is_empty() {
                    rappels::garder(&envoyes);
                }
                let envoyes = envoyes.into_iter().map(|(c, q)| (c, texte(q))).collect();
                Val::Liste(vec![Val::Liste(dus.iter().map(|(c, m)| message(c, m)).collect()), Val::Objet(envoyes)])
            }
            "prochain" => ou_nul(rappels::prochain(&Emploi::charger(&emploi::fichier(), ici.jour()), ici).map(Quand::iso)),
            "rappels_lus" => Val::Objet(rappels::lire().into_iter().map(|(c, q)| (c, texte(q))).collect()),
            "due" => Val::Bool(actualiser::due(&Source { id: mode().into(), importe: arg(1).texte().unwrap_or_default().into() }, ici)),
            "fuseau" => texte(temps::fuseau()),
            "maintenant" => texte(temps::maintenant().iso()),
            "reseau_neuf" => {
                self.reseau = Reseau::default();
                Val::Nul
            }
            "reseau" => Val::Bool(self.reseau.la(t)),
            // réseau là ? → il a été demandé
            "planner" => {
                self.emploi = Emploi::charger(&emploi::fichier(), ici.jour());
                let demande = Cell::new(false);
                self.planner.passer(&self.emploi, ici, t, || {
                    demande.set(true);
                    oui(0)
                });
                Val::Bool(demande.get())
            }
            "planner_attendre" => {
                self.planner.attendre();
                Val::Nul
            }
            "campus_neuf" => {
                self.campus = Campus::default();
                Val::Nul
            }
            "campus_du" => Val::Bool(actualiser::campus_du()),
            "campus" => {
                let demande = Cell::new(false);
                self.campus.passer(t, || {
                    demande.set(true);
                    oui(0)
                });
                self.campus.attendre();
                Val::Bool(demande.get())
            }
            _ => panic!("ordre inconnu : {f}"),
        }
    }
}

fn environnement(o: &Val) {
    let Val::Objet(voulu) = o else { return };
    // SAFETY : un seul fil lit les ordres ; ceux lancés par « a_part » n'écrivent pas l'environnement.
    unsafe {
        for (c, _) in std::env::vars().filter(|(c, _)| !voulu.contains_key(c)) {
            std::env::remove_var(c);
        }
        for (c, v) in voulu {
            std::env::set_var(c, v.texte().unwrap_or_default());
        }
    }
}

pub fn servir() -> ! {
    let mut b: Option<Banc> = None;
    for ligne in std::io::stdin().lock().lines().map_while(Result::ok) {
        let o = lire(&ligne).expect("ordre JSON");
        environnement(o.get("env").unwrap_or(&Val::Nul));
        let t = o.get("t").and_then(Val::nombre).unwrap_or_else(temps::monotone);
        let ici = o.get("n").and_then(Val::texte).and_then(Quand::locale).unwrap_or_else(emploi::heure);
        let r = b.get_or_insert_with(|| banc(t)).faire(&en_texte(o.get("f")), o.get("a").map(Val::liste).unwrap_or_default(), t, ici);
        // le journal des fonctions va aussi sur cette sortie : la réponse se reconnaît à sa première lettre
        println!("={}", en_json(&r));
        let _ = std::io::stdout().flush();
    }
    std::process::exit(0)
}
