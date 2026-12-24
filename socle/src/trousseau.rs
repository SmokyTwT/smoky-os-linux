//! Trousseau du système (Secret Service : KWallet chez SMOKY). Le secret voyage chiffré sur le bus.

pub use secret_service::Error;
use secret_service::{EncryptionType, SecretService};
use std::collections::HashMap;

fn attributs<'a>(appli: &'a str, cle: &'a str) -> HashMap<&'a str, &'a str> {
    HashMap::from([("application", appli), ("cle", cle)])
}

/// Secret enregistré, `None` s'il n'y en a pas. Un trousseau verrouillé demande son mot de passe à l'utilisateur.
pub async fn lire(appli: &str, cle: &str) -> Result<Option<Vec<u8>>, Error> {
    let s = SecretService::connect(EncryptionType::Dh).await?;
    let trouves = s.search_items(attributs(appli, cle)).await?;
    let Some(objet) = trouves.unlocked.first().or(trouves.locked.first()) else { return Ok(None) };
    if objet.is_locked().await? {
        objet.unlock().await?;
    }
    objet.get_secret().await.map(Some)
}

pub async fn ecrire(appli: &str, cle: &str, titre: &str, secret: &[u8]) -> Result<(), Error> {
    let s = SecretService::connect(EncryptionType::Dh).await?;
    let c = match s.get_default_collection().await {
        Ok(c) => c,
        Err(_) => s.get_any_collection().await?,
    };
    if c.is_locked().await? {
        c.unlock().await?;
    }
    c.create_item(titre, attributs(appli, cle), secret, true, "text/plain").await?;
    Ok(())
}

pub async fn effacer(appli: &str, cle: &str) -> Result<(), Error> {
    let s = SecretService::connect(EncryptionType::Dh).await?;
    let trouves = s.search_items(attributs(appli, cle)).await?;
    for objet in trouves.unlocked.iter().chain(&trouves.locked) {
        objet.delete().await?;
    }
    Ok(())
}
