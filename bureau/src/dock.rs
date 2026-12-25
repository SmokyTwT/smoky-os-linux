//! Dock : applis épinglées et ouvertes, un par écran. Il s'efface dès qu'une fenêtre passe dessous.

use crate::applis::{self, Appli};
use crate::toile;
use crate::wayland::{Place, Surface};
use crate::{Bureau, Dock, Geste, LigneDock, ouvrir, socle};
use slint::{ComponentHandle, Image, ModelRc, VecModel};
use smithay_client_toolkit::reexports::client::{QueueHandle, protocol::wl_output::WlOutput};
use smithay_client_toolkit::shell::wlr_layer::{Anchor, Layer};
use std::path::PathBuf;
use std::rc::Rc;

const HAUTEUR: i32 = 68;
const MARGE: i32 = 8;
const RAPPEL_MS: u64 = 3000;
/// Dock effacé : bande sensible au bord de l'écran.
const BANDE: (u32, u32) = (320, 12);

pub struct UnDock {
    numero: u32,
    ui: Dock,
    pub surface: Surface,
    lignes: Rc<VecModel<LigneDock>>,
    /// rappelé par-dessus une fenêtre, jusqu'à cette heure
    rappel: Option<u64>,
}

/// Une place du dock : l'appli du menu, ou une fenêtre sans fichier .desktop ; et ses fenêtres.
#[derive(Debug, PartialEq)]
pub struct Entree {
    appli: Result<usize, String>,
    fenetres: Vec<usize>,
}

fn entrees<'a>(applis: &[Appli], fenetres: impl Iterator<Item = &'a str>) -> Vec<Entree> {
    let mut v: Vec<Entree> = applis::epinglees(applis).map(|i| Entree { appli: Ok(i), fenetres: Vec::new() }).collect();
    for (n, id) in fenetres.enumerate() {
        let appli = applis::de_fenetre(applis, id).ok_or_else(|| id.to_string());
        match v.iter_mut().find(|e| e.appli == appli) {
            Some(e) => e.fenetres.push(n),
            None => v.push(Entree { appli, fenetres: vec![n] }),
        }
    }
    v
}

/// Deux rectangles (x, y, largeur, hauteur) se recouvrent.
fn touche(a: (i32, i32, i32, i32), b: (i32, i32, i32, i32)) -> bool {
    a.0 < b.0 + b.2 && b.0 < a.0 + a.2 && a.1 < b.1 + b.3 && b.1 < a.1 + a.3
}

pub fn icone(donnees: &[PathBuf], nom: &str) -> Option<Image> {
    applis::icone(donnees, nom).and_then(|p| Image::load_from_path(&p).ok())
}

pub fn ligne(nom: &str, icone: Option<Image>, fenetres: usize, active: bool) -> LigneDock {
    LigneDock {
        nom: nom.into(), initiale: nom.chars().next().map(|c| c.to_uppercase().collect::<String>()).unwrap_or_default().into(),
        avec_icone: icone.is_some(), icone: icone.unwrap_or_default(), fenetres: fenetres as i32, active,
    }
}

impl Bureau {
    fn entrees_dock(&self) -> Vec<Entree> {
        entrees(&self.applis, self.fenetres.liste().map(|f| f.appli.as_str()))
    }

    pub fn ajouter_dock(&mut self, qh: &QueueHandle<Bureau>, o: &WlOutput) {
        let Ok((ui, toile)) = toile::avec_toile(Dock::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        ui.set_cache(true);
        let lignes = Rc::new(VecModel::default());
        ui.set_applis(ModelRc::from(lignes.clone()));
        let g = self.gestes.clone();
        ui.on_toucher(move |i| g.faire(Geste::Dock(i.max(0) as usize)));
        let numero = crate::bus::numero();
        let g = self.gestes.clone();
        ui.on_rappeler(move || g.faire(Geste::RappelerDock(numero)));
        let place = Place { nom: "smoky-dock", couche: Layer::Top, ancres: Anchor::BOTTOM, reserve: 0, taille: BANDE, flou: true, clavier: false };
        if let Some(surface) = Surface::new(&self.etats, qh, Some(o), toile, place) {
            self.docks.push(UnDock { numero, ui, surface, lignes, rappel: None });
            self.fenetres.change = true;
        }
    }

    pub fn rappeler_dock(&mut self, numero: u32) {
        let fin = self.ms() + RAPPEL_MS;
        for d in self.docks.iter_mut().filter(|d| d.numero == numero) {
            d.rappel = Some(fin);
        }
        self.fenetres.change = true;
    }

    /// Une fenêtre : la montrer, ou la réduire si elle est déjà devant. Plusieurs : passer à la suivante. Aucune : ouvrir l'appli.
    pub fn toucher_dock(&mut self, rang: usize) {
        let v = self.entrees_dock();
        let Some(e) = v.get(rang) else { return };
        let f: Vec<_> = self.fenetres.liste().collect();
        let siennes: Vec<_> = e.fenetres.iter().filter_map(|i| f.get(*i)).collect();
        match (siennes.iter().position(|f| f.active()), siennes.len()) {
            (_, 0) => {
                if let Ok(a) = e.appli.as_ref().map(|i| &self.applis[*i]) {
                    ouvrir(&a.id, &a.commande);
                }
            }
            (Some(_), 1) => siennes[0].reduire(),
            (Some(i), n) => siennes[(i + 1) % n].activer(),
            (None, _) => siennes[0].activer(),
        }
    }

    /// Rend l'heure du prochain changement.
    pub fn regler_docks(&mut self, ms: u64) -> Option<u64> {
        for d in &mut self.docks {
            if d.rappel.is_some_and(|f| f <= ms) {
                // le pointeur est encore dessus : une seconde de plus
                d.rappel = d.ui.get_survol().then_some(ms + 1000);
                self.fenetres.change = true;
            }
        }
        if std::mem::take(&mut self.fenetres.change) {
            let entrees = self.entrees_dock();
            let f: Vec<_> = self.fenetres.liste().collect();
            let lignes: Vec<LigneDock> = entrees.iter().map(|e| {
                let active = e.fenetres.iter().any(|i| f[*i].active());
                match &e.appli {
                    Ok(i) => ligne(&self.applis[*i].nom, icone(&self.donnees, &self.applis[*i].icone), e.fenetres.len(), active),
                    Err(id) => ligne(e.fenetres.first().map(|i| f[*i].titre.as_str()).filter(|t| !t.is_empty()).unwrap_or(id), None, e.fenetres.len(), active),
                }
            }).collect();
            let largeur = lignes.len() as i32 * 56 + 16;
            for d in &mut self.docks {
                // au plus tout l'écran moins ses bords ; sans la liste des fenêtres, le dock reste effacé et se rappelle
                let ecran = d.surface.sortie.as_ref().and_then(|o| self.etats.sorties.info(o)).and_then(|i| Some((i.logical_position?, i.logical_size?)));
                let Some(((x, y), (l, h))) = ecran else { continue };
                let place = largeur.min(l - 16).max(72);
                let zone = (x + (l - place) / 2, y + h - HAUTEUR - MARGE, place, HAUTEUR + MARGE);
                let libre = self.fenetres.connues() && !f.iter().any(|f| !f.reduite() && touche(f.cadre, zone));
                let cache = !libre && d.rappel.is_none();
                if !cache {
                    socle::fenetre::accorder(&d.lignes, lignes.iter().take(((place - 16) / 56) as usize).cloned().collect());
                }
                d.ui.set_cache(cache);
                d.surface.marge_basse(if cache { 0 } else { MARGE });
                let (l, h) = if cache { BANDE } else { (place as u32, HAUTEUR as u32) };
                d.surface.demander_taille(l, h);
            }
        }
        self.docks.iter().filter_map(|d| d.rappel).min()
    }
}

#[test]
fn places_du_dock() {
    let d = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../system/usr/share");
    let v = applis::toutes(&[d]);
    let rang = |id: &str| v.iter().position(|a| a.id == id).unwrap();
    let e = entrees(&v, ["smoky-planner", "inconnue", "Smoky-Planner", "smoky-helper"].into_iter());
    assert_eq!(e[0], Entree { appli: Ok(rang("smoky-notes")), fenetres: vec![] });
    assert_eq!(e[1], Entree { appli: Ok(rang("smoky-planner")), fenetres: vec![0, 2] });
    assert_eq!(e[e.len() - 2..], [Entree { appli: Err("inconnue".into()), fenetres: vec![1] }, Entree { appli: Ok(rang("smoky-helper")), fenetres: vec![3] }]);
    assert!(touche((0, 0, 1536, 922), (500, 880, 400, 76)) && !touche((0, 38, 800, 600), (500, 880, 400, 76)));
}
