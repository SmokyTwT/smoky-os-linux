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
