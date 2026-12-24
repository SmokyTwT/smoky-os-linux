use slint::winit_030::{EventResult, WinitWindowAccessor, winit::event::WindowEvent};

/// Fenêtre Wayland, dessinée par le processeur : aucun contexte graphique, donc aucune carte NVIDIA réveillée.
/// À appeler avant de créer la première fenêtre.
pub fn preparer(identifiant: &'static str) -> Result<(), slint::PlatformError> {
    slint::BackendSelector::new().backend_name("winit".into()).renderer_name("software".into()).select()?;
    slint::set_xdg_app_id(identifiant) // icône et nom dans la barre des tâches
}

/// Police « classique » choisie dans Helper → Apparence (Nunito partout) ; sinon Inter et Unbounded.
pub fn police_classique() -> bool {
    std::fs::read_to_string(crate::fichiers::config().join("police")).is_ok_and(|t| t.trim() == "classique")
}

/// Appelle `dessinee` à chaque dessin. Sous Wayland, winit 0.30 ne dit pas qu'une fenêtre est cachée (`Occluded` n'est
/// jamais envoyé), mais le bureau ne redemande aucun dessin à une fenêtre réduite, recouverte ou sur un autre bureau :
/// un changement resté sans dessin veut dire « cachée », et le dessin suivant « revenue ».
pub fn suivre_dessins(w: &slint::Window, mut dessinee: impl FnMut() + 'static) {
    w.on_winit_window_event(move |_, e| {
        if let WindowEvent::RedrawRequested = e {
            dessinee();
        }
        EventResult::Propagate
    });
}

/// Demande à être vue : Plasma met la fenêtre devant, ou la signale dans la barre des tâches.
pub fn demander_attention(w: &slint::Window) {
    w.with_winit_window(|w| {
        w.focus_window();
        w.request_user_attention(Some(slint::winit_030::winit::window::UserAttentionType::Informational));
    });
}

/// Mesuré : le lecteur d'écran et les réglages du bureau passent par la bibliothèque `blocking`, dont le dernier fil se
/// réveille deux fois par seconde pour toujours. Une fois l'appli ouverte, on lui donne une tâche qui dort sans fin ; un
/// autre fil naîtra s'il faut encore travailler.
pub fn endormir_les_aides() {
    slint::Timer::single_shot(std::time::Duration::from_secs(5), || {
        blocking::unblock(|| {
            loop {
                std::thread::park();
            }
        })
        .detach();
    });
}

/// « Moins d'animations » (Helper → Apparence) ou animations coupées dans les réglages de Plasma.
pub fn animations_reduites() -> bool {
    let c = crate::fichiers::config();
    std::fs::read_to_string(c.join("animations")).is_ok_and(|t| t.trim() == "reduites")
        || std::fs::read_to_string(c.with_file_name("kdeglobals")).is_ok_and(|t| sans_animation(&t))
}

fn sans_animation(kdeglobals: &str) -> bool {
    let facteur = |l: &str| l.strip_prefix("AnimationDurationFactor=").and_then(|v| v.trim().parse::<f32>().ok());
    kdeglobals.lines().filter_map(facteur).next_back() == Some(0.0)
}

#[test]
fn facteur_de_plasma() {
    assert!(sans_animation("[KDE]\nAnimationDurationFactor=0\n"));
    assert!(!sans_animation("[KDE]\nAnimationDurationFactor=0.7\n") && !sans_animation(""));
}

/// Met un modèle à jour sans redessiner les lignes qui n'ont pas changé.
pub fn accorder<T: Clone + PartialEq + 'static>(m: &slint::VecModel<T>, neuf: Vec<T>) {
    use slint::Model;
    while m.row_count() > neuf.len() {
        m.remove(m.row_count() - 1);
    }
    for (i, n) in neuf.into_iter().enumerate() {
        match m.row_data(i) {
            None => m.push(n),
            Some(v) if v != n => m.set_row_data(i, n),
            _ => {}
        }
    }
}
