//! Ce qui s'ouvre et se ferme : lanceur, avis affichés, historique, volume. Rien de tout cela n'occupe la mémoire une fois fermé.

use crate::avis::{Avis, Ordre};
use crate::bus::{Demande, numero};
use crate::wayland::{Place, Surface};
use crate::{AvisAffiches, Bureau, Geste, LigneAppli, LigneAvis, Nouvelle, Osd, Panneau, Sortie, applis, etat, ouvrir, session, socle, toile};
use slint::{ComponentHandle, Image, ModelRc, VecModel};
use smithay_client_toolkit::reexports::client::{QueueHandle, protocol::wl_surface::WlSurface};
use smithay_client_toolkit::shell::wlr_layer::{Anchor, Layer};
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode, Stdio};
use std::rc::Rc;
use std::time::Duration;

const LARGEUR_AVIS: u32 = 400;
/// À gauche d'un volet ouvert (400 px et ses marges), sans le cacher.
pub const A_COTE: i32 = 424;
const OSD_MS: u64 = 1500;
/// Session qui tient depuis une minute : le compteur d'échecs repart de zéro.
const TENUE_MS: u64 = 60_000;

fn ligne(a: &Avis, vivant: bool) -> LigneAvis {
    let boutons: Vec<slint::SharedString> = a.actions.iter().filter(|x| x.0 != "default" && vivant).map(|x| x.1.as_str().into()).collect();
    LigneAvis {
        id: a.id as i32, appli: a.appli.as_str().into(), titre: a.titre.as_str().into(), texte: a.texte.as_str().into(), heure: a.heure.as_str().into(),
        critique: a.critique, defaut: vivant && a.actions.iter().any(|x| x.0 == "default"), boutons: ModelRc::new(VecModel::from(boutons)),
    }
}

fn lignes<'a>(v: impl Iterator<Item = (&'a Avis, bool)>) -> ModelRc<LigneAvis> {
    ModelRc::new(VecModel::from(v.map(|(a, v)| ligne(a, v)).collect::<Vec<_>>()))
}

fn lignes_applis(toutes: &[applis::Appli], trouvees: &[usize], donnees: &[PathBuf]) -> ModelRc<LigneAppli> {
    let l = |i: &usize| {
        let a = &toutes[*i];
        // Slint garde les images décodées : retrouver la même appli en tapant ne relit rien
        let icone = applis::icone(donnees, &a.icone).and_then(|p| Image::load_from_path(&p).ok());
        LigneAppli { nom: a.nom.as_str().into(), initiale: a.nom.chars().next().map(|c| c.to_uppercase().collect::<String>()).unwrap_or_default().into(), avec_icone: icone.is_some(), icone: icone.unwrap_or_default() }
    };
    ModelRc::new(VecModel::from(trouvees.iter().map(l).collect::<Vec<_>>()))
}

/// Une commande du système, sans attendre ; un refus se voit.
fn systeme(argv: &'static [&'static str]) {
    std::thread::spawn(move || {
        let r = Command::new(argv[0]).args(&argv[1..]).stdin(Stdio::null()).status();
        if !r.as_ref().is_ok_and(|s| s.success()) {
            eprintln!("SMOKY bureau : {} refusé ({r:?})", argv.join(" "));
        }
    });
}

impl Bureau {
    pub fn surfaces(&mut self) -> impl Iterator<Item = &mut Surface> {
        self.barres.iter_mut().map(|b| &mut b.surface).chain(self.affiches.iter_mut().map(|x| &mut x.1)).chain(self.osd.iter_mut().map(|x| &mut x.1))
            .chain(self.panneau.iter_mut().map(|x| &mut x.1)).chain(self.volet.iter_mut().map(|v| &mut v.surface)).chain(self.docks.iter_mut().map(|d| &mut d.surface))
    }

    /// Le compositeur a retiré cette surface (écran débranché).
    pub fn retirer(&mut self, s: &WlSurface) {
        self.barres.retain(|b| !b.surface.est(s));
        self.fonds.retain(|f| !f.est(s));
        self.docks.retain(|d| !d.surface.est(s));
        self.affiches.take_if(|x| x.1.est(s));
        self.osd.take_if(|x| x.1.est(s));
        self.panneau.take_if(|x| x.1.est(s));
        if self.volet.as_ref().is_some_and(|v| v.surface.est(s)) {
            self.fermer_volet();
        }
    }

    pub fn ms(&self) -> u64 {
        self.debut.elapsed().as_millis() as u64
    }

    fn dire_avis(&mut self, o: Vec<Ordre>) {
        for x in o {
            match (&x, self.question) {
                (Ordre::Action(id, _), Some((q, sortie))) if *id == q => self.sortir(sortie),
                _ => { let _ = self.envoi.send(Demande::Avis(x)); }
            }
        }
        if let Some((p, _)) = &self.panneau {
            p.set_avis(lignes(self.registre.historique()));
        }
        if let Some((a, _)) = &self.affiches {
            a.set_avis(lignes(self.registre.affiches().into_iter().map(|a| (a, true))));
        }
        self.accorder();
    }

    pub fn apprendre_bus(&mut self, n: Nouvelle) {
        let ms = self.ms();
        match n {
            Nouvelle::Avis(a) => {
                let o = self.registre.arriver(a, self.silence || self.voletier.derange_pas, ms);
                self.dire_avis(o);
            }
            Nouvelle::Fermer(id) => {
                let o = self.registre.fermer(id, 3);
                self.dire_avis(o);
            }
            Nouvelle::Silence(s) => {
                self.silence = s;
                if let Some((p, _)) = &self.panneau {
                    p.set_silence(s || self.voletier.derange_pas);
                }
                self.accorder_volet();
            }
            Nouvelle::Menu => self.gestes.faire(Geste::Panneau(0)),
            Nouvelle::MenuCopies => self.gestes.faire(Geste::OuvrirVolet(crate::Page::Copies)),
            Nouvelle::Osd(texte, valeur) => {
                if let (Some(v), true) = (valeur, texte == crate::kwin::LUMINOSITE) {
                    self.luminosite_changee(v);
                }
                if self.osd.is_none() {
                    // posé par `a_l_heure`, qui sait créer une surface
                    self.osd_voulu = Some((texte, valeur));
                } else if let Some((ui, _, fin)) = &mut self.osd {
                    ui.set_texte(texte.into());
                    ui.set_valeur(valeur.map_or(-1, |v| v as i32));
                    *fin = ms + OSD_MS;
                }
            }
            Nouvelle::Fermees(sortie, true) => self.sortir(sortie),
            Nouvelle::Fermees(sortie, false) => {
                let id = numero();
                self.question = Some((id, sortie));
                self.propre_avis(id, "Une fenêtre est restée ouverte", "Enregistre ton travail puis recommence, ou quitte sans attendre.", &[("quitter", "Quitter quand même")]);
            }
            Nouvelle::Verrou(true) => {}
            Nouvelle::Verrou(false) => self.propre_avis(numero(), "Écran non verrouillé", "Le verrouillage n'a pas répondu.", &[]),
            Nouvelle::BusPerdu => self.fini = true,
            autre => self.apprendre_volet(autre),
        }
    }

    pub fn propre_avis(&mut self, id: u32, titre: &str, texte: &str, actions: &[(&str, &str)]) {
        let a = Avis {
            id, appli: "SMOKY".into(), titre: titre.into(), texte: texte.into(), critique: true, delai: -1, heure: etat::heure_du_pc(),
            actions: actions.iter().map(|(c, t)| (c.to_string(), t.to_string())).collect(), ..Default::default()
        };
        let o = self.registre.arriver(a, false, self.ms());
        self.dire_avis(o);
    }

    fn sortir(&mut self, s: Sortie) {
        session::finie(); // voulue : pas un échec
        systeme(match s {
            Sortie::Deconnecter => &["systemctl", "--user", "--no-block", "stop", session::CIBLE],
            Sortie::Redemarrer => &["systemctl", "reboot"],
            Sortie::Eteindre => &["systemctl", "poweroff"],
        });
    }

    fn ouvrir_panneau(&mut self, genre: i32, qh: &QueueHandle<Bureau>) {
        self.fermer_volet();
        self.recherche_touchee = false;
        let meme = self.panneau.take().is_some_and(|(p, _)| p.get_genre() == genre);
        if meme {
            return; // le même bouton ferme
        }
        let Ok((ui, toile)) = toile::avec_toile(Panneau::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        ui.set_genre(genre);
        ui.set_silence(self.silence || self.voletier.derange_pas);
        ui.set_voulu(self.voletier.derange_pas);
        ui.set_avis(lignes(self.registre.historique()));
        if genre == 0 {
            self.applis = applis::toutes(&self.donnees);
            self.trouvees = applis::chercher(&self.applis, "");
            ui.set_applis(lignes_applis(&self.applis, &self.trouvees, &self.donnees));
        }
        brancher(&ui, &self.gestes);
        ui.invoke_commencer();
        let place = Place { nom: "smoky-panneau", couche: Layer::Overlay, ancres: Anchor::all(), reserve: 0, taille: (0, 0), flou: false, clavier: true };
        self.panneau = Surface::new(&self.etats, qh, None, toile, place).map(|s| (ui, s));
    }

    pub fn faire(&mut self, g: Geste, qh: &QueueHandle<Bureau>) {
        match g {
            Geste::Panneau(genre) => self.ouvrir_panneau(genre, qh),
            Geste::FermerPanneau => self.panneau = None,
            Geste::OuvrirVolet(p) => self.ouvrir_volet(p, qh),
            Geste::OuvrirZone(cle) => self.ouvrir_zone(cle, qh),
            Geste::Volet(t) => self.toucher(t, qh),
            Geste::Chercher(t) => {
                self.trouvees = applis::chercher(&self.applis, &t);
                if let Some((p, _)) = &self.panneau {
                    p.set_choisie(0);
                    p.set_applis(lignes_applis(&self.applis, &self.trouvees, &self.donnees));
                }
            }
            Geste::Ouvrir(i) => {
                if let Some(a) = self.trouvees.get(i).and_then(|i| self.applis.get(*i)) {
                    ouvrir(&a.id, &a.commande);
                }
                self.panneau = None;
            }
            Geste::Sortir(quoi) => {
                self.panneau = None;
                let sortie = match quoi.as_str() {
                    "verrouiller" => return { let _ = self.envoi.send(Demande::Verrouiller); },
                    "veille" => return systeme(&["systemctl", "suspend"]),
                    "deconnecter" => Sortie::Deconnecter,
                    "redemarrer" => Sortie::Redemarrer,
                    "eteindre" => Sortie::Eteindre,
                    _ => return,
                };
                let _ = self.envoi.send(Demande::Fermer(sortie));
            }
            Geste::Agir(id, rang) => {
                let cle = self.registre.historique().map(|x| x.0).chain(self.registre.affiches()).find(|a| a.id == id).and_then(|a| {
                    if rang < 0 { a.actions.iter().find(|x| x.0 == "default") } else { a.actions.iter().filter(|x| x.0 != "default").nth(rang as usize) }
                }).map(|x| x.0.clone());
                if let Some(cle) = cle {
                    let o = self.registre.agir(id, &cle);
                    self.panneau = None;
                    self.dire_avis(o);
                }
            }
            Geste::Ecarter(id) => {
                let o = self.registre.fermer(id, 2);
                self.dire_avis(o);
            }
            Geste::RappelerDock(n) => self.rappeler_dock(n),
            Geste::Dock(rang) => self.toucher_dock(rang),
            Geste::ToutEcarter => {
                let o = self.registre.vider();
                self.dire_avis(o);
            }
        }
    }

    /// Ouvre et ferme ce qui dépend du temps ; rend l'attente jusqu'à la prochaine échéance.
    pub fn a_l_heure(&mut self, qh: &QueueHandle<Bureau>) -> Option<Duration> {
        let ms = self.ms();
        if self.registre.prochaine().is_some_and(|f| f <= ms) {
            let o = self.registre.expirer(ms);
            self.dire_avis(o);
        }
        // l'historique ouvert les montre déjà
        if self.registre.affiches().is_empty() || self.panneau.as_ref().is_some_and(|p| p.0.get_genre() == 1) {
            self.affiches = None;
        } else if self.affiches.is_none() {
            self.montrer_avis(qh);
        }
        if let Some((ui, s)) = &self.affiches {
            s.demander_taille(LARGEUR_AVIS, ui.get_voulue().ceil().clamp(1.0, 2000.0) as u32);
        }
        self.osd.take_if(|o| o.2 <= ms);
        if let Some((texte, valeur)) = self.osd_voulu.take() {
            self.montrer_osd(qh, texte, valeur, ms + OSD_MS);
        }
        let dock = self.regler_docks(ms);
        if !self.session_tenue && ms >= TENUE_MS {
            self.session_tenue = true;
            session::finie();
        }
        [self.registre.prochaine(), self.osd.as_ref().map(|o| o.2), (!self.session_tenue).then_some(TENUE_MS), dock].into_iter().flatten().min()
            .map(|f| Duration::from_millis(f.saturating_sub(ms)))
    }

    fn montrer_avis(&mut self, qh: &QueueHandle<Bureau>) {
        let Ok((ui, toile)) = toile::avec_toile(AvisAffiches::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        ui.set_avis(lignes(self.registre.affiches().into_iter().map(|a| (a, true))));
        let g = self.gestes.clone();
        ui.on_agir(move |id, rang| g.faire(Geste::Agir(id as u32, rang)));
        let g = self.gestes.clone();
        ui.on_ecarter(move |id| g.faire(Geste::Ecarter(id as u32)));
        let place = Place { nom: "smoky-avis", couche: Layer::Overlay, ancres: Anchor::TOP | Anchor::RIGHT, reserve: 0,
                            taille: (LARGEUR_AVIS, ui.get_voulue().ceil().clamp(1.0, 2000.0) as u32), flou: false, clavier: false };
        self.affiches = Surface::new(&self.etats, qh, None, toile, place).map(|s| { s.marge(12, if self.volet.is_some() { A_COTE } else { 12 }); (ui, s) });
    }

    fn montrer_osd(&mut self, qh: &QueueHandle<Bureau>, texte: String, valeur: Option<u32>, fin: u64) {
        let Ok((ui, toile)) = toile::avec_toile(Osd::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        ui.set_texte(texte.into());
        ui.set_valeur(valeur.map_or(-1, |v| v as i32));
        let place = Place { nom: "smoky-reglage", couche: Layer::Overlay, ancres: Anchor::BOTTOM, reserve: 0, taille: (280, 72), flou: false, clavier: false };
        self.osd = Surface::new(&self.etats, qh, None, toile, place).map(|s| { s.marge(64, 64); s.traverser(&self.etats.compositeur); (ui, s, fin) });
    }
}

fn brancher(ui: &Panneau, gestes: &crate::Gestes) {
    let g = Rc::new(gestes.clone());
    let f = g.clone();
    ui.on_fermer(move || f.faire(Geste::FermerPanneau));
    let f = g.clone();
    ui.on_chercher(move |t| f.faire(Geste::Chercher(t.chars().take(100).collect())));
    let f = g.clone();
    ui.on_ouvrir(move |i| f.faire(Geste::Ouvrir(i.max(0) as usize)));
    let f = g.clone();
    ui.on_sortir(move |q| f.faire(Geste::Sortir(q.into())));
    let f = g.clone();
    ui.on_agir(move |id, rang| f.faire(Geste::Agir(id as u32, rang)));
    let f = g.clone();
    ui.on_ecarter(move |id| f.faire(Geste::Ecarter(id as u32)));
    ui.on_tout_ecarter(move || g.faire(Geste::ToutEcarter));
}

/// Exemples, dessinés sans écran.
pub fn capture(fichier: &Path, ecran: &str, e: &socle::capture::SansEcran, (l, h): (u32, u32)) -> ExitCode {
    let a = |id, appli: &str, titre: &str, texte: &str, critique, actions: &[&str]| Avis {
        id, appli: appli.into(), titre: titre.into(), texte: texte.into(), critique, heure: "jeu. 24 déc. 17:05".into(),
        actions: actions.iter().map(|t| (t.to_string(), t.to_string())).collect(), ..Default::default()
    };
    let v = [
        a(1, "SMOKY Planner", "Cours dans 15 minutes", "Analyse 2 (TD), salle B204\nPense à la feuille d'exercices n° 7.", false, &["Ouvrir Planner", "Plus tard"]),
        a(2, "SMOKY", "Batterie faible", "Il reste 9 %, environ 25 minutes.", true, &[]),
        a(3, "Firefox", &"Téléchargement terminé : un nom de fichier vraiment très long ".repeat(2), "<b>texte externe</b> affiché tel quel", false, &[]),
    ];
    let v = || lignes(v.iter().map(|a| (a, true)));
    fn montrer(c: &impl ComponentHandle) { let _ = c.show(); }
    let garde: Box<dyn std::any::Any>;
    match ecran {
        "avis" => {
            let Ok(ui) = AvisAffiches::new() else { return ExitCode::FAILURE };
            ui.set_avis(v());
            montrer(&ui);
            e.taille(l, ui.get_voulue().ceil() as u32);
            garde = Box::new(ui);
        }
        "dock" => {
            let Ok(ui) = crate::Dock::new() else { return ExitCode::FAILURE };
            let d = applis::donnees();
            let t = applis::toutes(&d);
            let mut v: Vec<_> = applis::epinglees(&t).map(|i| crate::dock::ligne(&t[i].nom, crate::dock::icone(&d, &t[i].icone), 0, false)).collect();
            if let Some(x) = v.get_mut(1) { (x.fenetres, x.active) = (2, true); }
            v.push(crate::dock::ligne("Jeu sans icône", None, 1, false));
            ui.set_applis(ModelRc::new(VecModel::from(v)));
            montrer(&ui);
            e.taille(l, h);
            garde = Box::new(ui);
        }
        "osd" => {
            let Ok(ui) = Osd::new() else { return ExitCode::FAILURE };
            ui.set_texte("Volume".into());
            ui.set_valeur(45);
            montrer(&ui);
            e.taille(l, h);
            garde = Box::new(ui);
        }
        "centre" | "wifi" | "wifi-passe" | "zone" | "copies" => {
            let Some(ui) = crate::volets::capture(ecran) else { return ExitCode::FAILURE };
            montrer(&ui);
            e.taille(l, h);
            garde = Box::new(ui);
        }
        _ => {
            let Ok(ui) = Panneau::new() else { return ExitCode::FAILURE };
            ui.set_genre((ecran == "recus") as i32);
            ui.set_avis(v());
            let d = applis::donnees();
            let t = applis::toutes(&d);
            ui.set_applis(lignes_applis(&t, &applis::chercher(&t, ""), &d));
            montrer(&ui);
            e.taille(l, h);
            garde = Box::new(ui);
        }
    }
    e.avancer(400);
    let r = e.png(fichier);
    drop(garde);
    if r.is_ok() { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}
