//! Avec un vrai trousseau (Secret Service). Ignoré par défaut : il faut un bus de session et un trousseau ouvert.
//!     dbus-run-session -- sh -c 'printf x | gnome-keyring-daemon --unlock --components=secrets; cargo test -p smoky-socle -- --ignored'

use smoky_socle::trousseau::{ecrire, effacer, lire};

const APPLI: &str = "smoky-essai";

#[tokio::test(flavor = "current_thread")]
#[ignore = "demande un trousseau ouvert"]
async fn aller_retour() {
    effacer(APPLI, "compte").await.unwrap();
    assert_eq!(lire(APPLI, "compte").await.unwrap(), None);
    ecrire(APPLI, "compte", "essai", b"un").await.unwrap();
    ecrire(APPLI, "compte", "essai", b"deux").await.unwrap();
    ecrire(APPLI, "recherche", "essai", b"trois").await.unwrap();
    assert_eq!(lire(APPLI, "compte").await.unwrap().as_deref(), Some(&b"deux"[..]), "remplacé, pas doublé");
    effacer(APPLI, "compte").await.unwrap();
    assert_eq!(lire(APPLI, "compte").await.unwrap(), None);
    assert_eq!(lire(APPLI, "recherche").await.unwrap().as_deref(), Some(&b"trois"[..]));
    effacer(APPLI, "recherche").await.unwrap();
}
