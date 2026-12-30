//! Les volets de droite : centre de contrôle, Wi-Fi, applis en fond, presse-papiers. Un seul ouvert à la fois ; fermé, rien n'en reste.

use crate::saisie::Champ;
use crate::wayland::{Place, Surface};
use crate::wifi::{self, Securite};
use crate::zone::{self, Dessin};
use crate::{Bureau, EtatMenu, EtatTuile, Geste, LigneCopie, LigneMenu, LigneWifi, LigneZone, Nouvelle, Page, Volet, centre, ouvrir, socle, toile};
use slint::{ComponentHandle, Image, ModelRc, Rgba8Pixel, SharedPixelBuffer, VecModel};
use smithay_client_toolkit::activation::{ActivationHandler, RequestData};
use smithay_client_toolkit::reexports::client::QueueHandle;
use smithay_client_toolkit::shell::wlr_layer::{Anchor, Layer};
use smokyd::json::Val;
use std::collections::{HashMap, HashSet};
use std::hash::{DefaultHasher, Hash, Hasher};
use std::rc::Rc;
use std::time::Duration;

/// 20 à 24 points à l'écran : assez pour 125 %, sans garder de grandes images.
const COTE: u32 = 32;

/// Ce que l'utilisateur vient de toucher dans un volet.
pub enum Toucher {
    Fermer,
    Revenir,
    /// tuile, bouton
    Bouton(String),
    Regler(String, i32),
    Reseau(i32),
    Passe(wifi::Secret),
    AnnulerPasse,
    Deplier(u32),
    OuvrirAppli(u32),
    Menu(i32, bool),
    Remonter,
    Reprendre(i32),
    Oublier(i32),
    ToutOublier,
}

pub struct UnVolet {
    pub ui: Volet,
    pub surface: Surface,
    reseaux: Rc<VecModel<LigneWifi>>,
    menu: Rc<VecModel<LigneMenu>>,
    copies: Rc<VecModel<LigneCopie>>,
}

/// Ce que les volets savent, ouvert ou non.
#[derive(Default)]
pub struct Etat {
    applis: Vec<LigneZone>,
    ouverte: u32,
    /// sous-menus traversés ; le dernier est affiché
    chemin: Vec<i32>,
    wifi: Option<wifi::Vue>,
    demande: Option<wifi::Reseau>,
    /// déjà touché une fois : le second toucher déconnecte
    a_deconnecter: bool,
    centre: Option<Val>,
    en_cours: HashSet<String>,
    glissieres: HashMap<String, centre::Glissiere>,
    luminosite: Option<i32>,
    profil: Option<String>,
    /// « Ne pas déranger » choisi à la main, jusqu'à la fin de la session
    pub derange_pas: bool,
    jetons: std::collections::VecDeque<zone::Ordre>,
}

impl Etat {
    pub fn nombre(&self) -> i32 {
        self.applis.len() as i32
    }
}

/// Moyenne de zones, opacité comprise : le dessin par le processeur ne lisse pas les images réduites.
fn reduire(l: u32, h: u32, p: &[u8]) -> SharedPixelBuffer<Rgba8Pixel> {
    let g = l.max(h).max(1);
    if g <= COTE {
        return SharedPixelBuffer::clone_from_slice(p, l, h);
    }
    let (nl, nh) = ((l * COTE / g).max(1), (h * COTE / g).max(1));
    let mut b = SharedPixelBuffer::<Rgba8Pixel>::new(nl, nh);
    for (i, o) in b.make_mut_slice().iter_mut().enumerate() {
        let (x, y) = (i as u32 % nl, i as u32 / nl);
        let mut s = [0u32; 4];
        let mut n = 0;
        for v in y * h / nh..((y + 1) * h / nh).max(y * h / nh + 1) {
            for u in x * l / nl..((x + 1) * l / nl).max(x * l / nl + 1) {
                let c = &p[((v * l + u) * 4) as usize..][..4];
                (0..3).for_each(|k| s[k] += c[k] as u32 * c[3] as u32);
                s[3] += c[3] as u32;
                n += 1;
            }
        }
        let a = s[3].max(1);
        *o = Rgba8Pixel::new((s[0] / a) as u8, (s[1] / a) as u8, (s[2] / a) as u8, (s[3] / n) as u8);
    }
    b
}

fn image(d: &Dessin) -> Option<Image> {
    let petite = |l, h, p: &[u8]| Image::from_rgba8(reduire(l, h, p));
    match d {
        Dessin::Points(l, h, p) => Some(petite(*l, *h, p)),
        Dessin::Svg(o) => Image::load_from_svg_data(o).ok(),
        Dessin::Png(o) => {
            let i = Image::load_from_data(o, Some("png")).ok()?;
            Some(i.to_rgba8().map_or(i, |b| petite(b.width(), b.height(), b.as_bytes())))
        }
    }
}

fn ligne_zone(e: &zone::Element) -> LigneZone {
    let icone = e.dessin.as_ref().and_then(image);
    LigneZone {
        cle: e.cle as i32, nom: e.nom.as_str().into(), initiale: e.nom.chars().next().map(|c| c.to_uppercase().collect::<String>()).unwrap_or_default().into(),
        avec_icone: icone.is_some(), icone: icone.unwrap_or_default(), symbole: e.symbole, attention: e.attention, ouvrable: e.ouvrable,
    }
}

/// Reste la même pour un réseau tant que la liste change sous le doigt.
fn cle(r: &wifi::Reseau) -> i32 {
    let mut h = DefaultHasher::new();
    (&r.ssid, r.securite).hash(&mut h);
    h.finish() as i32
}

fn ligne_wifi(r: &wifi::Reseau, a_deconnecter: bool) -> LigneWifi {
    let detail = match r.securite {
        _ if r.connecte && a_deconnecter => "Touche encore pour te déconnecter",
        _ if r.connecte => "Connecté",
        _ if r.en_cours => "Connexion…",
        _ if r.connu => "Enregistré",
        Securite::Libre => "Ouvert, sans mot de passe",
        Securite::Owe => "Ouvert, chiffré",
        Securite::Psk => "Protégé",
        Securite::Sae => "Protégé (WPA3)",
        Securite::Entreprise => "Identifiant et mot de passe",
        Securite::Ancienne => "Protection trop ancienne (WEP)",
    };
    LigneWifi {
        cle: cle(r), nom: r.nom.as_str().into(), detail: detail.into(), force: match r.force { 0..35 => 0, 35..65 => 1, _ => 2 }, connecte: r.connecte || r.en_cours,
        protege: !matches!(r.securite, Securite::Libre | Securite::Owe),
    }
}

fn ligne_menu(l: &zone::Ligne) -> LigneMenu {
    LigneMenu { id: l.id, texte: l.texte.as_str().into(), actif: l.actif, separation: l.trait_, case: l.coche.is_some(), coche: l.coche == Some(true), sous_menu: l.sous_menu }
}

impl Bureau {
    /// La surface qui reçoit le clavier.
    pub fn au_clavier(&self) -> Option<&Surface> {
        self.panneau.as_ref().map(|p| &p.1).or(self.volet.as_ref().map(|v| &v.surface))
    }

    pub fn texte_du_champ(&self) -> Option<String> {
        self.panneau.as_ref().map(|p| p.0.get_demande()).or(self.volet.as_ref().map(|v| v.ui.get_texte_saisi())).map(|t| t.to_string())
    }

    /// Champ de texte ouvert, pour le clavier tactile ; dans le lanceur, seulement une fois touché : il cacherait les applis.
    pub fn champ(&self) -> Option<Champ> {
        let cadre = |x: f32, y: f32, l: f32| (x as i32, y as i32, l as i32, 44);
        if let Some((p, _)) = &self.panneau {
            return (p.get_saisie() && self.recherche_touchee).then(|| Champ { secret: false, cadre: cadre(p.get_champ_x(), p.get_champ_y(), p.get_champ_large()) });
        }
        let v = &self.volet.as_ref()?.ui;
        v.get_saisie().then(|| Champ { secret: true, cadre: cadre(v.get_champ_x(), v.get_champ_y(), v.get_champ_large()) })
    }

    /// Un toucher sur le champ redemande le clavier tactile, même s'il a été replié.
    pub fn touche_ici(&mut self, x: f32, y: f32) {
        let ici = |a: f32, b: f32, l: f32| (a..a + l).contains(&x) && (b..b + 44.0).contains(&y);
        let dedans = match (&self.panneau, &self.volet) {
            (Some((p, _)), _) => p.get_genre() == 0 && ici(p.get_champ_x(), p.get_champ_y(), p.get_champ_large()),
            (_, Some(v)) => v.ui.get_saisie() && ici(v.ui.get_champ_x(), v.ui.get_champ_y(), v.ui.get_champ_large()),
            _ => false,
        };
        if dedans {
            self.recherche_touchee = true;
            self.saisie.redemander();
        }
    }

    pub fn fermer_volet(&mut self) {
        if self.volet.take().is_some() {
            let _ = self.vers_wifi.send(wifi::Ordre::Fermer);
            self.pousser_avis(12);
        }
        let e = &mut self.voletier;
        (e.ouverte, e.wifi, e.demande, e.a_deconnecter, e.centre, e.luminosite, e.profil) = (0, None, None, false, None, None, None);
        e.chemin.clear();
    }

    pub fn ouvrir_volet(&mut self, page: Page, qh: &QueueHandle<Bureau>) {
        let meme = self.volet.as_ref().is_some_and(|v| v.ui.get_page() == page);
        self.panneau = None;
        self.fermer_volet();
        if meme {
            return; // le même bouton ferme
        }
        let Ok((ui, toile)) = toile::avec_toile(Volet::new) else { return };
        let _ = ui.show();
        ui.set_classique(socle::fenetre::police_classique());
        let (reseaux, menu, copies) = (Rc::new(VecModel::default()), Rc::new(VecModel::default()), Rc::new(VecModel::default()));
        ui.set_reseaux(ModelRc::from(reseaux.clone()));
        ui.set_menu(ModelRc::from(menu.clone()));
        ui.set_copies(ModelRc::from(copies.clone()));
        brancher(&ui, &self.gestes);
        let place = Place { nom: "smoky-volet", couche: Layer::Overlay, ancres: Anchor::all(), reserve: 0, taille: (0, 0), flou: false, clavier: true };
        self.volet = Surface::new(&self.etats, qh, None, toile, place).map(|surface| UnVolet { ui, surface, reseaux, menu, copies });
        self.pousser_avis(crate::panneau::A_COTE);
        self.tourner(page, false);
    }

    fn pousser_avis(&self, droite: i32) {
        if let Some((_, s)) = &self.affiches {
            s.marge(12, droite);
        }
    }

    /// Change de page sans fermer.
    fn tourner(&mut self, page: Page, retour: bool) {
        let Some(v) = &self.volet else { return };
        v.ui.set_retour(retour);
        v.ui.set_message("".into());
        v.ui.set_page(page);
        v.ui.invoke_commencer();
        let _ = self.vers_wifi.send(if page == Page::Wifi { wifi::Ordre::Ouvrir } else { wifi::Ordre::Fermer });
        if page == Page::Centre {
            self.relire_centre();
        }
        self.accorder_volet();
    }

    /// Clé 0 : la liste ; sinon cette appli, dépliée.
    pub fn ouvrir_zone(&mut self, cle: u32, qh: &QueueHandle<Bureau>) {
        let autre = self.volet.as_ref().is_some_and(|v| v.ui.get_page() == Page::Zone) && cle != 0 && self.voletier.ouverte != cle;
        if !autre {
            self.ouvrir_volet(Page::Zone, qh);
        }
        // une seule appli : dépliée tout de suite
        let seule = if self.voletier.applis.len() == 1 { self.voletier.applis[0].cle as u32 } else { 0 };
        if self.volet.is_some() {
            self.deplier(if cle != 0 { cle } else { seule });
        }
    }

    fn deplier(&mut self, cle: u32) {
        self.voletier.ouverte = cle;
        self.voletier.chemin.clear();
        self.demander_menu(0);
        self.accorder_volet();
    }

    fn demander_menu(&mut self, parent: i32) {
        if let Some(v) = &self.volet {
            v.menu.set_vec(Vec::new());
            v.ui.set_etat_menu(EtatMenu::Lecture);
            v.ui.set_dans_un_sous_menu(!self.voletier.chemin.is_empty());
        }
        if self.voletier.ouverte != 0 {
            let _ = self.vers_zone.send(zone::Ordre::Menu { cle: self.voletier.ouverte, parent });
        }
    }

    fn relire_centre(&self) {
        let dire = self.dire.clone();
        std::thread::spawn(move || {
            let _ = dire.send(Nouvelle::Centre(centre::lire()));
        });
    }

    /// Met le volet ouvert à jour ; une valeur identique ne redessine rien.
    pub fn accorder_volet(&self) {
        let Some(v) = &self.volet else { return };
        let (e, ui) = (&self.voletier, &v.ui);
        let copies = self.copies.historique.nombre();
        let simple = |present, allume, detail: String| EtatTuile { present, allume, detail: detail.into() };
        ui.set_silence(simple(true, e.derange_pas, if e.derange_pas { "avis dans l'historique" } else if self.silence { "déjà demandé (jeu, cours)" } else { "désactivé" }.into()));
        ui.set_tuile_copies(if self.copies.possibles() { simple(true, false, match copies { 0 => "vide".into(), 1 => "1 texte".into(), n => format!("{n} textes") }) } else { simple(false, false, "indisponible".into()) });
        for (cle, poser) in [("wifi", Volet::set_wifi as fn(&Volet, EtatTuile)), ("bt", Volet::set_bluetooth), ("hz", Volet::set_ecran), ("tourner", Volet::set_rotation)] {
            poser(ui, centre::tuile(cle, e.centre.as_ref(), e.en_cours.contains(cle)));
        }
        ui.set_volume(self.son.map_or(-1, |s| s.0 as i32));
        ui.set_muet(self.son.is_some_and(|s| s.1));
        ui.set_luminosite(e.luminosite.unwrap_or(-1));
        let actuel = self.smokyd.as_ref().and_then(|x| x.get("helper")).and_then(|h| h.get("profile")).and_then(Val::texte).unwrap_or("");
        ui.set_profil(e.profil.as_deref().unwrap_or(actuel).into());
        ui.set_applis(ModelRc::new(VecModel::from(e.applis.clone())));
        ui.set_ouverte(e.ouverte as i32);
        socle::fenetre::accorder(&v.copies, self.copies.historique.apercus().into_iter().map(|(cle, t)| LigneCopie { cle, texte: t.into() }).collect());
    }

    fn montrer_wifi(&self) {
        let (Some(v), e) = (&self.volet, &self.voletier) else { return };
        let vue = e.wifi.clone().unwrap_or_default();
        v.ui.set_wifi_carte(vue.carte && !vue.bloque);
        v.ui.set_wifi_actif(vue.actif);
        v.ui.set_wifi_vide(match (&e.wifi, vue.carte, vue.bloque, vue.actif, vue.reseaux.is_empty()) {
            (None, ..) => "NetworkManager ne répond pas.",
            (_, false, ..) => "Aucune carte Wi-Fi.",
            (_, _, true, ..) => "Wi-Fi coupé par un interrupteur du PC.",
            (_, _, _, false, _) => "Le Wi-Fi est coupé.",
            (_, _, _, _, true) => "Recherche des réseaux…",
            _ => "",
        }.into());
        socle::fenetre::accorder(&v.reseaux, vue.reseaux.iter().map(|r| ligne_wifi(r, e.a_deconnecter)).collect());
        v.ui.set_reseau_demande(e.demande.as_ref().map(|r| r.nom.as_str()).unwrap_or("").into());
        v.ui.set_passe_minimum(if e.demande.as_ref().is_some_and(|r| r.securite == Securite::Sae) { 1 } else { 8 });
    }

    /// Luminosité changée au clavier, volet ouvert.
    pub fn luminosite_changee(&mut self, v: u32) {
        if self.voletier.luminosite.is_some() {
            self.voletier.luminosite = Some(v.min(100) as i32);
            self.accorder_volet();
        }
    }

    fn message(&mut self, m: String) {
        match &self.volet {
            Some(v) => v.ui.set_message(m.into()),
            None => self.propre_avis(crate::bus::numero(), "Bureau SMOKY", &m, &[]),
        }
    }

    pub fn apprendre_volet(&mut self, n: Nouvelle) {
        match n {
            Nouvelle::Zone(zone::Dite::Liste(l)) => {
                self.voletier.applis = l.iter().map(ligne_zone).collect();
                self.en_barre = l.iter().zip(&self.voletier.applis).filter(|(e, _)| !e.passif).map(|(_, l)| l.clone()).collect();
                if !l.iter().any(|e| e.cle == self.voletier.ouverte) {
                    self.voletier.ouverte = 0;
                }
                self.accorder_zone();
                self.accorder_volet();
            }
            Nouvelle::Zone(zone::Dite::Menu(cle, parent, lignes)) => {
                let e = &self.voletier;
                if let Some(v) = self.volet.as_ref().filter(|_| cle == e.ouverte && parent == e.chemin.last().copied().unwrap_or(0)) {
                    v.ui.set_etat_menu(if lignes.is_some() { EtatMenu::Pret } else { EtatMenu::Muet });
                    v.menu.set_vec(lignes.unwrap_or_default().iter().map(ligne_menu).collect::<Vec<_>>());
                }
            }
            Nouvelle::Zone(zone::Dite::Muette(nom)) => self.message(format!("{nom} n'a pas répondu.")),
            Nouvelle::Wifi(wifi::Dite::Vue(v)) => {
                if self.voletier.demande.is_none() || v.is_none() {
                    self.voletier.wifi = v;
                    self.montrer_wifi();
                }
            }
            Nouvelle::Wifi(wifi::Dite::Commence(nom)) => {
                // la fenêtre du trousseau, ou celle d'un mot de passe refusé, doit pouvoir passer devant
                self.fermer_volet();
                self.apprendre_bus(Nouvelle::Osd(format!("Connexion à {nom}…"), None));
            }
            Nouvelle::Wifi(wifi::Dite::Echec(m)) => self.message(m),
            Nouvelle::Centre(c) => {
                self.voletier.luminosite = c.as_ref().and_then(|c| c.get("brightness")).filter(|b| b.get("present").is_some_and(Val::vrai))
                    .and_then(|b| b.get("pct")).and_then(Val::nombre).map(|p| p as i32);
                self.voletier.centre = c;
                self.accorder_volet();
            }
            Nouvelle::Fait(cle, erreur) => {
                self.voletier.en_cours.remove(&cle);
                self.voletier.profil = None;
                if let Some(v) = self.voletier.glissieres.get_mut(&cle).and_then(centre::Glissiere::finie) {
                    self.envoyer_reglage(cle, v);
                }
                if let Some(m) = erreur {
                    self.message(m);
                    self.relire_centre(); // la glissière revient à la vraie valeur
                }
                self.accorder_volet();
            }
            _ => {}
        }
    }

    fn envoyer_reglage(&self, cle: String, v: i32) {
        let dire = self.dire.clone();
        std::thread::spawn(move || {
            let e = centre::agir(&[cle.clone(), v.to_string()]);
            let _ = dire.send(Nouvelle::Fait(cle, e));
        });
    }

    /// Une action, puis l'état relu : le Bluetooth met une à deux secondes à changer.
    fn action_centre(&mut self, cle: &str) {
        let Some(args) = centre::ordre(cle, self.voletier.centre.as_ref()) else { return };
        if !self.voletier.en_cours.insert(cle.into()) {
            return;
        }
        let (cle, avant, dire) = (cle.to_string(), self.voletier.centre.clone(), self.dire.clone());
        std::thread::spawn(move || {
            let e = centre::agir(&args);
            for essai in 0..3 {
                let c = centre::lire();
                let change = centre::tuile(&cle, c.as_ref(), false) != centre::tuile(&cle, avant.as_ref(), false);
                let _ = dire.send(Nouvelle::Centre(c));
                if change || e.is_some() || essai == 2 {
                    break;
                }
                std::thread::sleep(Duration::from_millis(900));
            }
            let _ = dire.send(Nouvelle::Fait(cle, e));
        });
    }

    fn bouton(&mut self, quoi: &str) {
        let parametres = |id: &str| match id {
            "" => ouvrir("systemsettings", &["systemsettings"]),
            m => ouvrir("systemsettings", &["systemsettings", m]),
        };
        match quoi {
            "wifi" => self.tourner(Page::Wifi, true),
            "copies" => self.tourner(Page::Copies, true),
            "silence" => {
                self.voletier.derange_pas ^= true;
                self.accorder();
                self.accorder_volet();
            }
            "wifi on" | "wifi off" => { let _ = self.vers_wifi.send(wifi::Ordre::Allumer(quoi == "wifi on")); }
            "helper" => {
                ouvrir("smoky-helper", &["smoky-helper"]);
                self.fermer_volet();
            }
            "parametres" | "parametres-reseau" => {
                parametres(if quoi == "parametres" { "" } else { "kcm_networkmanagement" });
                self.fermer_volet();
            }
            _ if quoi.starts_with("profil ") => {
                let p = quoi[7..].to_string();
                if self.voletier.en_cours.insert("profil".into()) {
                    self.voletier.profil = Some(p.clone()); // montré tout de suite ; smokyd confirme par son état
                    self.accorder_volet();
                    let dire = self.dire.clone();
                    std::thread::spawn(move || {
                        let e = centre::choisir_profil(&p);
                        if e.is_none() {
                            std::thread::sleep(Duration::from_millis(700));
                        }
                        let _ = dire.send(Nouvelle::Fait("profil".into(), e));
                    });
                }
            }
            _ => {
                self.action_centre(quoi);
                self.accorder_volet();
            }
        }
    }

    fn choisir_reseau(&mut self, c: i32) {
        let Some(r) = self.voletier.wifi.as_ref().and_then(|w| w.reseaux.iter().find(|r| cle(r) == c)).cloned() else { return };
        if let Some(v) = &self.volet {
            v.ui.set_message("".into());
        }
        let second = std::mem::take(&mut self.voletier.a_deconnecter);
        match r.securite {
            _ if r.connecte && second => { let _ = self.vers_wifi.send(wifi::Ordre::Deconnecter); }
            _ if r.connecte => self.voletier.a_deconnecter = true,
            _ if r.en_cours => {}
            Securite::Entreprise if !r.connu => {
                if r.nom.eq_ignore_ascii_case("eduroam") {
                    ouvrir("smoky-eduroam", &["smoky-eduroam"]);
                } else {
                    ouvrir("systemsettings", &["systemsettings", "kcm_networkmanagement"]);
                }
                return self.fermer_volet();
            }
            Securite::Ancienne if !r.connu => return self.message(format!("{} : protection WEP, trop ancienne pour être sûre. À régler dans les Paramètres.", r.nom)),
            Securite::Psk | Securite::Sae if !r.connu => self.voletier.demande = Some(r),
            s => { let _ = self.vers_wifi.send(wifi::Ordre::Connecter(r.ssid, s, None)); }
        }
        self.montrer_wifi();
    }

    /// Le jeton vient du compositeur ; l'ordre part avec lui.
    fn avec_jeton(&mut self, o: zone::Ordre, qh: &QueueHandle<Bureau>) {
        let Some(j) = &self.etats.jetons else {
            let _ = self.vers_zone.send(o);
            return;
        };
        self.voletier.jetons.push_back(o);
        j.request_token(qh, RequestData { app_id: None, seat_and_serial: self.etats.appui.clone(), surface: self.volet.as_ref().map(|v| v.surface.wl().clone()) });
    }

    pub fn toucher(&mut self, t: Toucher, qh: &QueueHandle<Bureau>) {
        match t {
            Toucher::Fermer => self.fermer_volet(),
            Toucher::Revenir => {
                (self.voletier.demande, self.voletier.a_deconnecter) = (None, false);
                self.montrer_wifi();
                self.tourner(Page::Centre, false);
            }
            Toucher::Bouton(q) => {
                if let Some(v) = &self.volet {
                    v.ui.set_message("".into());
                }
                self.bouton(&q);
            }
            Toucher::Regler(quoi, v) => {
                match (quoi.as_str(), &mut self.son) {
                    ("son", Some(s)) => *s = (v as u32, v == 0),
                    ("lum", _) => self.voletier.luminosite = Some(v),
                    _ => {}
                }
                if let Some(v) = self.voletier.glissieres.entry(quoi.clone()).or_default().bouger(v) {
                    self.envoyer_reglage(quoi, v);
                }
                self.accorder_volet();
            }
            Toucher::Reseau(c) => self.choisir_reseau(c),
            Toucher::Passe(p) => {
                if let Some(r) = self.voletier.demande.take() {
                    let _ = self.vers_wifi.send(wifi::Ordre::Connecter(r.ssid, r.securite, Some(p)));
                }
                self.montrer_wifi();
            }
            Toucher::AnnulerPasse => {
                self.voletier.demande = None;
                self.montrer_wifi();
            }
            Toucher::Deplier(c) => self.deplier(c),
            Toucher::Menu(id, true) => {
                self.voletier.chemin.push(id);
                self.demander_menu(id);
            }
            Toucher::Remonter => {
                self.voletier.chemin.pop();
                self.demander_menu(self.voletier.chemin.last().copied().unwrap_or(0));
            }
            Toucher::OuvrirAppli(cle) => {
                self.avec_jeton(zone::Ordre::Ouvrir { cle, jeton: String::new() }, qh);
                self.fermer_volet();
            }
            Toucher::Menu(id, false) => {
                self.avec_jeton(zone::Ordre::Choisir { cle: self.voletier.ouverte, id, jeton: String::new() }, qh);
                self.fermer_volet();
            }
            Toucher::Reprendre(c) => {
                self.copies.reprendre(c, qh);
                self.fermer_volet();
            }
            Toucher::Oublier(c) => self.copies.oublier(Some(c)),
            Toucher::ToutOublier => self.copies.oublier(None),
        }
    }
}

impl ActivationHandler for Bureau {
    type RequestData = RequestData;
    fn new_token(&mut self, t: String, _: &RequestData) {
        use zone::Ordre as O;
        if let Some(o) = self.voletier.jetons.pop_front() {
            let _ = self.vers_zone.send(match o {
                O::Ouvrir { cle, .. } => O::Ouvrir { cle, jeton: t },
                O::Choisir { cle, id, .. } => O::Choisir { cle, id, jeton: t },
                x => x,
            });
        }
    }
}
smithay_client_toolkit::delegate_activation!(Bureau);

fn brancher(ui: &Volet, gestes: &crate::Gestes) {
    use Toucher as T;
    macro_rules! lier {
        ($($m:ident ( $($a:ident),* ) => $v:expr;)*) => { $( { let g = gestes.clone(); ui.$m(move |$($a),*| g.faire(Geste::Volet($v))); } )* };
    }
    lier! {
        on_fermer() => T::Fermer;
        on_revenir() => T::Revenir;
        on_toucher(q) => T::Bouton(q.into());
        on_regler(q, v) => T::Regler(q.into(), v.clamp(0, 100));
        on_choisir_reseau(c) => T::Reseau(c);
        on_donner_passe(p) => T::Passe(wifi::Secret(p.into()));
        on_annuler_passe() => T::AnnulerPasse;
        on_deplier(c) => T::Deplier(c as u32);
        on_ouvrir_appli(c) => T::OuvrirAppli(c as u32);
        on_choisir_menu(i, s) => T::Menu(i, s);
        on_remonter() => T::Remonter;
        on_reprendre(c) => T::Reprendre(c);
        on_oublier(c) => T::Oublier(c);
        on_tout_oublier() => T::ToutOublier;
    }
}

/// Exemples, dessinés sans écran.
pub fn capture(ecran: &str) -> Option<Volet> {
    let ui = Volet::new().ok()?;
    let page = match ecran {
        "centre" => Page::Centre,
        "wifi" | "wifi-passe" => Page::Wifi,
        "zone" => Page::Zone,
        _ => Page::Copies,
    };
    ui.set_page(page);
    ui.set_retour(matches!(page, Page::Wifi | Page::Copies));
    let e = smokyd::json::lire(r#"{"wifi":{"present":true,"on":true,"ssid":"Maison"},"bt":{"present":true,"on":false},
        "screen":{"present":true,"hz":120,"rates":[60,120],"orientation":"portrait inversé"}}"#);
    ui.set_wifi(centre::tuile("wifi", e.as_ref(), false));
    ui.set_bluetooth(centre::tuile("bt", e.as_ref(), false));
    ui.set_ecran(centre::tuile("hz", e.as_ref(), false));
    ui.set_rotation(centre::tuile("tourner", e.as_ref(), false));
    ui.set_silence(EtatTuile { present: true, allume: true, detail: "avis dans l'historique".into() });
    ui.set_tuile_copies(EtatTuile { present: true, allume: false, detail: "3 textes".into() });
    ui.set_volume(45);
    ui.set_luminosite(70);
    ui.set_profil("auto".into());
    ui.set_wifi_carte(true);
    ui.set_wifi_actif(true);
    let r = |nom: &str, force, securite, connecte, connu| ligne_wifi(&wifi::exemple(nom, force, securite, connecte, connu), false);
    let v = [
        r("Maison", 90, Securite::Psk, true, true), r("eduroam", 60, Securite::Entreprise, false, true), r("Un nom de réseau de 32 lettres..", 80, Securite::Sae, false, false),
        r("Gare_WiFi", 50, Securite::Libre, false, false), r("<b>Voisin</b>", 12, Securite::Psk, false, false), r("Vieille box", 20, Securite::Ancienne, false, false),
    ];
    ui.set_reseaux(ModelRc::new(VecModel::from(v.to_vec())));
    if ecran == "wifi-passe" {
        ui.set_reseau_demande("Un nom de réseau de 32 lettres..".into());
        ui.set_message("Wi-Fi : ce mot de passe n'a pas la bonne longueur".into());
    }
    ui.set_applis(exemples_zone());
    ui.set_ouverte(1);
    ui.set_etat_menu(EtatMenu::Pret);
    let m = |id, texte: &str, actif, separation, case, coche, sous_menu| LigneMenu { id, texte: texte.into(), actif, separation, case, coche, sous_menu };
    ui.set_menu(ModelRc::new(VecModel::from(vec![
        m(1, "Bibliothèque", true, false, false, false, false), m(2, "Statut", true, false, false, false, true), m(3, "Lancer au démarrage", true, false, true, true, false),
        m(4, "Mode hors ligne", false, false, true, false, false), m(5, "", true, true, false, false, false), m(6, "Quitter Steam", true, false, false, false, false),
    ])));
    let c = |cle, t: &str| LigneCopie { cle, texte: t.into() };
    ui.set_copies(ModelRc::new(VecModel::from(vec![c(1, "https://moodle.exemple.fr/cours/42"), c(2, &"Un long paragraphe copié d'un cours, avec ses accents. ".repeat(3)), c(3, "sudo bootc upgrade")])));
    Some(ui)
}

pub fn exemples_zone() -> ModelRc<LigneZone> {
    let points: Vec<u8> = (0..48u32 * 48).flat_map(|i| [(i % 48 * 5) as u8, 120, (i / 48 * 5) as u8, 255]).collect();
    let e = |cle, nom: &str, dessin, attention| ligne_zone(&zone::Element { cle, nom: nom.into(), dessin, attention, ouvrable: cle != 2, ..Default::default() });
    ModelRc::new(VecModel::from(vec![e(1, "Steam", Some(Dessin::Points(48, 48, points.into())), false), e(2, "Lanceur Epic Games", None, true)]))
}

#[test]
fn icones_reduites() {
    let b = reduire(64, 32, &[200, 100, 0, 255].repeat(64 * 32));
    assert_eq!((b.width(), b.height()), (32, 16));
    assert!(b.as_slice().iter().all(|p| *p == Rgba8Pixel::new(200, 100, 0, 255)));
    let b = reduire(512, 1, &[9, 9, 9, 0].repeat(512));
    assert_eq!((b.width(), b.height(), b.as_slice()[0].a), (32, 1, 0));
    assert_eq!(reduire(2, 1, &[1, 2, 3, 4, 5, 6, 7, 8]).as_slice()[1], Rgba8Pixel::new(5, 6, 7, 8));
}
