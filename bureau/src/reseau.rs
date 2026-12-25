//! État du réseau (NetworkManager), reçu par signal : aucune relecture. Un seul fil pour tout le D-Bus.

use futures_util::StreamExt;
use std::time::Duration;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Reseau {
    Inconnu,
    Aucun,
    Wifi,
    Filaire,
}

#[zbus::proxy(interface = "org.freedesktop.NetworkManager", default_service = "org.freedesktop.NetworkManager",
              default_path = "/org/freedesktop/NetworkManager")]
trait NetworkManager {
    #[zbus(property)]
    fn primary_connection_type(&self) -> zbus::Result<String>;
}

fn genre(t: &str) -> Reseau {
    match t {
        "" => Reseau::Aucun,
        "802-11-wireless" => Reseau::Wifi,
        _ => Reseau::Filaire, // câble, téléphone en USB ou Bluetooth, VPN posé dessus
    }
}

async fn suivre(dire: &impl Fn(Reseau)) -> zbus::Result<()> {
    let bus = zbus::Connection::system().await?;
    let nm = NetworkManagerProxy::new(&bus).await?;
    let mut changements = nm.receive_primary_connection_type_changed().await;
    dire(genre(&nm.primary_connection_type().await?));
    // NetworkManager relancé : la valeur redevient illisible, puis revient par un nouveau signal
    while let Some(c) = changements.next().await {
        dire(c.get().await.map_or(Reseau::Inconnu, |t| genre(&t)));
    }
    Ok(())
}

pub async fn suivre_toujours(dire: impl Fn(Reseau)) {
    // le bureau peut démarrer avant NetworkManager ; ensuite, cinq minutes entre deux essais
    for attente in [2, 5, 15, 60].into_iter().chain(std::iter::repeat(300)) {
        if let Err(e) = suivre(&dire).await {
            eprintln!("SMOKY bureau : NetworkManager : {e}");
        }
        dire(Reseau::Inconnu);
        tokio::time::sleep(Duration::from_secs(attente)).await;
    }
}

#[test]
fn genres() {
    assert_eq!([genre(""), genre("802-11-wireless"), genre("802-3-ethernet"), genre("bluetooth")],
               [Reseau::Aucun, Reseau::Wifi, Reseau::Filaire, Reseau::Filaire]);
}
