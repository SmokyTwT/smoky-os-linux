//! Clavier tactile dans les champs de la barre : protocole standard `text-input-v3`. Le compositeur décide de montrer son clavier (KWin :
//! après un toucher au doigt ou au stylet) ; ici, on lui dit seulement qu'un champ attend du texte, et on pose ce qu'il envoie.

use crate::Bureau;
use smithay_client_toolkit::reexports::client::globals::GlobalList;
use smithay_client_toolkit::reexports::client::protocol::{wl_seat::WlSeat, wl_surface::WlSurface};
use smithay_client_toolkit::reexports::client::{Connection, Dispatch, QueueHandle};
use slint::platform::{Key, WindowEvent};
use wayland_protocols::wp::text_input::zv3::client::zwp_text_input_manager_v3::{self, ZwpTextInputManagerV3};
use wayland_protocols::wp::text_input::zv3::client::zwp_text_input_v3::{self, ChangeCause, ContentHint, ContentPurpose, ZwpTextInputV3};

/// Un champ qui attend du texte.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Champ {
    pub secret: bool,
    /// x, y, largeur, hauteur dans la surface
    pub cadre: (i32, i32, i32, i32),
}

#[derive(Debug, Default)]
struct Recu {
    /// octets à effacer avant le curseur
    avant: u32,
    pose: String,
    essai: String,
}

impl Recu {
    /// (retours arrière, texte à taper) ; `essai` : ce que le clavier montrait en attendant la fin du mot, déjà dans le champ.
    fn touches(&self, champ: &str, essai: &str) -> (usize, String) {
        let reste = champ.strip_suffix(essai).unwrap_or(champ);
        let mut debut = reste.len().saturating_sub(self.avant as usize);
        while !reste.is_char_boundary(debut) {
            debut += 1;
        }
        let propre = |t: &str| t.chars().filter(|c| !c.is_control()).take(500).collect::<String>();
        (essai.chars().count() + reste[debut..].chars().count(), propre(&self.pose) + &propre(&self.essai))
    }
}

#[derive(Default)]
pub struct Saisie {
    gestion: Option<ZwpTextInputManagerV3>,
    objet: Option<ZwpTextInputV3>,
    /// une surface de la barre a le clavier
    la: bool,
    actif: Option<Champ>,
    recu: Recu,
    essai: String,
}

impl Saisie {
    pub fn new(g: &GlobalList, qh: &QueueHandle<Bureau>) -> Saisie {
        Saisie { gestion: g.bind(qh, 1..=1, ()).ok(), ..Default::default() }
    }
    pub fn siege(&mut self, s: &WlSeat, qh: &QueueHandle<Bureau>) {
        if self.objet.is_none() {
            self.objet = self.gestion.as_ref().map(|g| g.get_text_input(s, qh, ()));
        }
    }
    /// Le champ vient d'être touché : le compositeur montre de nouveau son clavier.
    pub fn redemander(&mut self) {
        self.actif = None;
    }
    pub fn accorder(&mut self, voulu: Option<Champ>) {
        let voulu = voulu.filter(|_| self.la);
        let (Some(o), true) = (&self.objet, voulu != self.actif) else { return };
        match voulu {
            Some(c) => {
                if self.actif.is_none() {
                    o.enable();
                }
                let (indices, but) = if c.secret { (ContentHint::HiddenText | ContentHint::SensitiveData, ContentPurpose::Password) } else { (ContentHint::None, ContentPurpose::Normal) };
                o.set_content_type(indices, but);
                o.set_text_change_cause(ChangeCause::Other);
                o.set_cursor_rectangle(c.cadre.0, c.cadre.1, c.cadre.2, c.cadre.3);
            }
            None => o.disable(),
        }
        o.commit();
        self.actif = voulu;
        if voulu.is_none() {
            self.essai.clear();
        }
    }
}

impl Dispatch<ZwpTextInputV3, ()> for Bureau {
    fn event(b: &mut Self, _: &ZwpTextInputV3, e: zwp_text_input_v3::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        use zwp_text_input_v3::Event as E;
        let nous = |b: &mut Bureau, s: &WlSurface| b.surfaces().any(|x| x.est(s));
        match e {
            E::Enter { surface } => b.saisie.la = nous(b, &surface),
            E::Leave { .. } => {
                b.saisie.accorder(None);
                b.saisie.la = false;
            }
            E::PreeditString { text, .. } => b.saisie.recu.essai = text.unwrap_or_default(),
            E::CommitString { text } => b.saisie.recu.pose = text.unwrap_or_default(),
            E::DeleteSurroundingText { before_length, .. } => b.saisie.recu.avant = before_length,
            E::Done { .. } => {
                let recu = std::mem::take(&mut b.saisie.recu);
                let (true, Some(champ)) = (b.saisie.actif.is_some(), b.texte_du_champ()) else { return };
                let (arriere, texte) = recu.touches(&champ, &b.saisie.essai);
                b.saisie.essai = texte[texte.len() - texte.chars().rev().take(recu.essai.chars().filter(|c| !c.is_control()).count().min(500)).map(char::len_utf8).sum::<usize>()..].to_string();
                if texte == champ && arriere == champ.chars().count() {
                    return;
                }
                let Some(x) = b.au_clavier() else { return };
                let taper = |t: slint::SharedString| {
                    x.envoyer(WindowEvent::KeyPressed { text: t.clone() });
                    x.envoyer(WindowEvent::KeyReleased { text: t });
                };
                (0..arriere).for_each(|_| taper(Key::Backspace.into()));
                if !texte.is_empty() {
                    taper(texte.into());
                }
            }
            _ => {}
        }
    }
}

impl Dispatch<ZwpTextInputManagerV3, ()> for Bureau {
    fn event(_: &mut Self, _: &ZwpTextInputManagerV3, _: zwp_text_input_manager_v3::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

#[test]
fn texte_du_clavier_tactile() {
    let r = |avant, pose: &str, essai: &str| Recu { avant, pose: pose.into(), essai: essai.into() };
    assert_eq!(r(0, "", "no").touches("n", "n"), (1, "no".into()), "le mot en cours remplace sa version d'avant");
    assert_eq!(r(0, "notes ", "").touches("mes not", "not"), (3, "notes ".into()));
    assert_eq!(r(2, "", "").touches("été", ""), (1, String::new()), "deux octets, une lettre");
    assert_eq!(r(99, "a", "").touches("é", ""), (1, "a".into()));
    assert_eq!(r(1, "", "").touches("é", ""), (0, String::new()), "jamais une moitié de lettre");
    assert_eq!(r(0, "a\u{8}\nb", "").touches("", ""), (0, "ab".into()));
}
