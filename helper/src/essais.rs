//! « smoky-helper --essais » : le pont des tests (tests/helper/pont.py). La vraie fenêtre, dessinée sans bureau, avec l'environnement
//! de celui qui la lance ; un ordre JSON par ligne, une réponse par ligne. Les tests touchent un bouton par son nom et comparent ce
//! que montrent et envoient l'ancienne et la nouvelle fenêtre.

use crate::interface::{Interface, Lectures};
use slint::ComponentHandle;
use slint::platform::{Key, WindowEvent};
use smoky_session::ecrit::{faire, json, t, texte};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;
use smokyd::json::{Val, lire};
use std::io::{BufRead, Write};
use std::path::Path;
use std::process::ExitCode;
use std::rc::Rc;
use std::time::{Duration, Instant};

/// Laisse finir commandes et minuteries, au moins `ms`.
pub fn passer(e: &SansEcran, i: &Rc<Interface>, ms: u64) {
    let (debut, duree) = (Instant::now(), Duration::from_millis(ms));
    while debut.elapsed() < duree || i.occupee() || i.sauvegarde() {
        e.avancer(10);
        i.relever();
        e.fenetre.draw_if_needed(|_| {});
    }
    e.avancer(0);
}

pub fn servir(l: u32, h: u32) -> ExitCode {
    polices_du_depot();
    let e = sans_ecran(1.25);
    let i = Interface::nouvelle(Lectures::lancer()).expect("fenêtre");
    // tout à la suite : chaque bouton est là ; « page » passe à la vraie disposition
    i.pont().set_page("tout".into());
    i.fenetre.show().expect("fenêtre");
    e.taille(l, h); // d'ordinaire assez haute pour que tout soit à l'écran
    passer(&e, &i, 300);
    let w = i.fenetre.window();
    for ligne in std::io::stdin().lock().lines().map_while(Result::ok) {
        let Some(o) = lire(&ligne) else { return ExitCode::from(2) };
        let (a, n) = (texte(o.get("a")), |c| o.get(c).and_then(Val::nombre).unwrap_or(0.0) as u32);
        let r = match texte(o.get("f")).as_str() {
            "passer" => {
                passer(&e, &i, n("ms").into());
                Val::Nul
            }
            "relire" => {
                i.relire();
                passer(&e, &i, 0);
                Val::Nul
            }
            // un vrai toucher au milieu du bouton ; « clic » n'attend pas ce qu'il a lancé
            "toucher" | "clic" => match regard::gestes(w).into_iter().find(|g| g.nom == a) {
                None => t("absent"),
                Some(g) => {
                    let [x, y, l, h] = g.place;
                    let position = slint::LogicalPosition::new(x + l / 2.0, y + h / 2.0);
                    let button = slint::platform::PointerEventButton::Left;
                    w.dispatch_event(WindowEvent::PointerMoved { position });
                    w.dispatch_event(WindowEvent::PointerPressed { position, button });
                    w.dispatch_event(WindowEvent::PointerReleased { position, button });
                    if texte(o.get("f")) == "toucher" {
                        passer(&e, &i, n("ms").into());
                    }
                    t(if g.actif { "touché" } else { "inactif" })
                }
            },
            // sans attendre la fin des commandes : la fenêtre vit-elle pendant qu'une réponse traîne ?
            "vivre" => {
                let fin = Instant::now() + Duration::from_millis(n("ms").into());
                while Instant::now() < fin {
                    e.avancer(10);
                    i.relever();
                    e.fenetre.draw_if_needed(|_| {});
                }
                Val::Bool(i.occupee())
            }
            "touche" => {
                let k = match a.as_str() {
                    "Tab" => Key::Tab,
                    "Entrée" => Key::Return,
                    "Espace" => Key::Space,
                    "Fin" => Key::End,
                    "Échap" => Key::Escape,
                    _ => Key::Home,
                };
                w.dispatch_event(WindowEvent::WindowActiveChanged(true));
                w.dispatch_event(WindowEvent::KeyPressed { text: k.into() });
                w.dispatch_event(WindowEvent::KeyReleased { text: k.into() });
                passer(&e, &i, 0);
                t(regard::nom_du_focus(w))
            }
            "page" => {
                i.aller(&a);
                for _ in 0..4 {
                    regard::gestes(w);
                    passer(&e, &i, 60);
                }
                Val::Nul
            }
            "ou" => t(i.pont().get_page()),
            "visee" => t(i.pont().get_visee()),
            "ecrire" => {
                i.pont().set_mot(a.into());
                passer(&e, &i, 0);
                Val::Nul
            }
            "gestes" => Val::Liste(
                regard::gestes(w)
                    .iter()
                    .map(|g| {
                        let coche = g.coche.map_or(Val::Nul, Val::Bool);
                        let place = Val::Liste(g.place.iter().map(|v| Val::Nombre(v.to_string())).collect());
                        faire([("nom", t(&g.nom)), ("actif", Val::Bool(g.actif)), ("coche", coche), ("place", place)])
                    })
                    .collect(),
            ),
            "textes" => Val::Liste(regard::texte(w).lines().map(t).collect()),
            "coupes" => Val::Liste(regard::coupes(w).into_iter().map(t).collect()),
            "taille" => {
                e.taille(n("l"), n("h"));
                passer(&e, &i, 50);
                Val::Nul
            }
            "ouvrir" => {
                i.ouvrir(&a);
                for _ in 0..10 {
                    // les cartes naissent au dessin ; ici, quand on les regarde
                    regard::gestes(w);
                    passer(&e, &i, 100);
                }
                Val::Nul
            }
            "capture" => Val::Bool(e.png(Path::new(&a)).is_ok()),
            _ => return ExitCode::from(2),
        };
        println!("={}", json(&r));
        let _ = std::io::stdout().flush();
    }
    i.finir();
    ExitCode::SUCCESS
}
