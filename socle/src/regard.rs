//! Ce que montre une fenêtre, pour Claude : le texte visible et l'image, en mémoire seulement. Un champ de mot de passe
//! n'est jamais lu.
//!
//! Slint ne donne pas l'arbre d'une fenêtre par son interface publique : `i-slint-core` est figé à la version exacte.

use i_slint_core::accessibility::{AccessibilityAction, AccessibleStringProperty, SupportedAccessibilityAction};
use i_slint_core::item_tree::{ItemRc, ParentItemTraversalMode};
use i_slint_core::items::{ComplexText, InputType, Opacity, Orientation, SimpleText, TextInput};
use i_slint_core::window::WindowInner;
use slint::{Rgba8Pixel, SharedPixelBuffer, Window};
use std::ops::ControlFlow;

const LIGNES_MAX: usize = 1500;
/// 5 Mo au plus en base64 (limite d'Anthropic)
pub const IMAGE_MAX: usize = 3_700_000;
const COTE_MAX: u32 = 1600;

/// (texte, PNG). L'image peut manquer : le texte suffit.
pub fn regarder(w: &Window) -> (String, Vec<u8>) {
    (texte(w), w.take_snapshot().map(png).unwrap_or_default())
}

fn lu(i: &ItemRc) -> Option<String> {
    if let Some(t) = i.downcast::<ComplexText>() {
        return Some(t.as_pin_ref().text().to_string());
    }
    if let Some(t) = i.downcast::<SimpleText>() {
        return Some(t.as_pin_ref().text().to_string());
    }
    let t = i.downcast::<TextInput>()?;
    let t = t.as_pin_ref();
    (t.input_type() != InputType::Password).then(|| t.text().to_string())
}

fn montre(i: &ItemRc) -> bool {
    let mut parent = Some(i.clone());
    while let Some(p) = parent {
        if p.downcast::<Opacity>().is_some_and(|o| o.as_pin_ref().opacity() == 0.0) {
            return false;
        }
        parent = p.parent_item(ParentItemTraversalMode::FindAllParents);
    }
    i.is_visible()
}

pub fn texte(w: &Window) -> String {
    let w = WindowInner::from_pub(w);
    if w.try_component().is_none() {
        return String::new();
    }
    let mut lignes: Vec<String> = vec![];
    ItemRc::new_root(w.component()).visit_descendants(|i| {
        if let Some(t) = lu(i)
            && !t.trim().is_empty()
            && montre(i)
            && lignes.last() != Some(&t)
        {
            lignes.push(t);
        }
        if lignes.len() >= LIGNES_MAX { ControlFlow::Break(()) } else { ControlFlow::Continue(()) }
    });
    lignes.join("\n")
}

/// Un élément a-t-il le focus ? Non quand celui qui l'avait vient de disparaître : le clavier ne répondrait plus.
pub fn a_le_focus(w: &Window) -> bool {
    WindowInner::from_pub(w).focus_item.borrow().upgrade().is_some()
}

/// Pour les tests : le nom que le lecteur d'écran dit pour l'élément qui a le focus, vide s'il n'en a pas.
pub fn nom_du_focus(w: &Window) -> String {
    let mut i = WindowInner::from_pub(w).focus_item.borrow().upgrade();
    while let Some(e) = i {
        if let Some(nom) = e.accessible_string_property(AccessibleStringProperty::Label).filter(|n| !n.is_empty()) {
            return nom.into();
        }
        i = e.parent_item(ParentItemTraversalMode::StopAtPopups);
    }
    String::new()
}

/// Pour les tests : ce qui s'actionne, tel que le lecteur d'écran le voit.
pub struct Geste {
    pub nom: String,
    pub actif: bool,
    /// choisi ou non ; `None` si ce n'est pas un choix
    pub coche: Option<bool>,
    /// place dans la fenêtre : x, y, largeur, hauteur
    pub place: [f32; 4],
    element: ItemRc,
}

impl Geste {
    /// Comme le lecteur d'écran : même effet qu'un toucher.
    pub fn actionner(&self) {
        self.element.accessible_action(&AccessibilityAction::Default);
    }
}

pub fn gestes(w: &Window) -> Vec<Geste> {
    let mut l = vec![];
    ItemRc::new_root(WindowInner::from_pub(w).component()).visit_descendants(|i| {
        let dit = |p| i.accessible_string_property(p).map(String::from);
        if i.supported_accessibility_actions().contains(SupportedAccessibilityAction::Default) && montre(i) {
            let g = i.geometry();
            let p = i.map_to_window(g.origin);
            l.push(Geste {
                nom: dit(AccessibleStringProperty::Label).unwrap_or_default(),
                actif: dit(AccessibleStringProperty::Enabled).as_deref() != Some("false"),
                coche: (dit(AccessibleStringProperty::Checkable).as_deref() == Some("true"))
                    .then(|| dit(AccessibleStringProperty::Checked).as_deref() == Some("true")),
                place: [p.x, p.y, g.width(), g.height()],
                element: i.clone(),
            });
        }
        ControlFlow::<()>::Continue(())
    });
    l
}

/// Pour les tests : les textes montrés qui ne tiennent pas dans leur place ou sortent de la fenêtre.
pub fn coupes(w: &Window) -> Vec<String> {
    let interne = WindowInner::from_pub(w);
    let adaptateur = interne.window_adapter();
    let largeur = w.size().to_logical(w.scale_factor()).width;
    let mut coupes = vec![];
    ItemRc::new_root(interne.component()).visit_descendants(|i| {
        let texte = if i.downcast::<TextInput>().is_some() { None } else { lu(i) };
        if let Some(t) = texte
            && !t.trim().is_empty()
            && montre(i)
        {
            let g = i.geometry();
            let voulu = |o, travers| i.borrow().as_ref().layout_info(o, travers, &adaptateur, i);
            let l = voulu(Orientation::Horizontal, -1.0);
            // passe à la ligne : sa place minimale est bien plus petite que son texte, et sa hauteur suit sa largeur
            let h = voulu(Orientation::Vertical, g.width());
            let x = i.map_to_window(g.origin).x;
            let revient = h.preferred > voulu(Orientation::Vertical, 100_000.0).preferred + 1.0;
            if (!revient && l.preferred > g.width() + 1.0) || h.preferred > g.height() + 1.5 || x < -1.0 || x + g.width() > largeur + 1.0 {
                coupes.push(t);
            }
        }
        ControlFlow::<()>::Continue(())
    });
    coupes
}

/// Au plus 1 600 px et `IMAGE_MAX` octets : une image détaillée est réduite, pas oubliée.
pub fn png(image: SharedPixelBuffer<Rgba8Pixel>) -> Vec<u8> {
    let (mut l, mut h) = (image.width(), image.height());
    if l == 0 || h == 0 {
        return vec![];
    }
    let mut rvb: Vec<u8> = image.as_slice().iter().flat_map(|p| [p.r, p.g, p.b]).collect();
    if l.max(h) > COTE_MAX {
        let f = COTE_MAX as f64 / l.max(h) as f64;
        (rvb, l, h) = reduire(&rvb, l, h, f);
    }
    loop {
        let mut p = vec![];
        let ecrit = (|| {
            let mut e = png::Encoder::new(&mut p, l, h);
            e.set_color(png::ColorType::Rgb);
            e.write_header()?.write_image_data(&rvb)
        })();
        if ecrit.is_err() {
            return vec![];
        }
        if p.len() <= IMAGE_MAX {
            return p;
        }
        (rvb, l, h) = reduire(&rvb, l, h, 0.75);
    }
}

/// Moyenne des points couverts.
fn reduire(rvb: &[u8], l: u32, h: u32, f: f64) -> (Vec<u8>, u32, u32) {
    let (nl, nh) = (((l as f64 * f) as u32).max(1), ((h as f64 * f) as u32).max(1));
    let bornes = |n: u32, neuf: u32, vieux: u32| {
        let d = (n as u64 * vieux as u64 / neuf as u64) as usize;
        d..(((n + 1) as u64 * vieux as u64).div_ceil(neuf as u64) as usize).max(d + 1)
    };
    let mut s = Vec::with_capacity((nl * nh * 3) as usize);
    for y in 0..nh {
        for x in 0..nl {
            let (mut somme, mut n) = ([0u32; 3], 0);
            for yy in bornes(y, nh, h) {
                for xx in bornes(x, nl, l) {
                    let i = (yy * l as usize + xx) * 3;
                    (0..3).for_each(|c| somme[c] += rvb[i + c] as u32);
                    n += 1;
                }
            }
            s.extend(somme.map(|c| (c / n) as u8));
        }
    }
    (s, nl, nh)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn image_bornee() {
        let taille = |p: &[u8]| (u32::from_be_bytes(p[16..20].try_into().unwrap()), u32::from_be_bytes(p[20..24].try_into().unwrap()));
        // bruit : la compression n'y peut rien
        let mut n = 1u32;
        let mut bruit = SharedPixelBuffer::<Rgba8Pixel>::new(1900, 1200);
        for p in bruit.make_mut_slice() {
            n = n.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            *p = Rgba8Pixel { r: (n >> 8) as u8, g: (n >> 16) as u8, b: (n >> 24) as u8, a: 255 };
        }
        let p = png(bruit);
        assert!(p.starts_with(b"\x89PNG") && p.len() <= IMAGE_MAX, "{}", p.len());
        assert!(taille(&p).0 <= 1600 && taille(&p).0 > 300);
        let mut uni = SharedPixelBuffer::<Rgba8Pixel>::new(100, 50);
        uni.make_mut_slice().fill(Rgba8Pixel { r: 10, g: 20, b: 30, a: 255 });
        assert_eq!(taille(&png(uni)), (100, 50));
        assert_eq!(reduire(&[10, 20, 30].repeat(12), 4, 3, 0.5), (vec![10, 20, 30, 10, 20, 30], 2, 1));
        assert!(png(SharedPixelBuffer::new(0, 0)).is_empty());
    }
}
