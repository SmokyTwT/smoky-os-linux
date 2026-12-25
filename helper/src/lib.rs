//! SMOKY Helper : le panneau de contrôle du PC. La fenêtre demande, smokyd et les outils du système font ; rien ici n'a besoin
//! des droits root.
//!
//! - `modele` : état publié, commandes envoyées à smokyd, programmes lancés, nouveautés, parcours « À essayer » ;
//! - `automatique`, `sauvegarde` : ce que disent ces deux cartes ;
//! - `interface` : la fenêtre ; aucune attente dans son fil ;
//! - `xg` : la fenêtre « XG Mobile détecté » (`smoky-helper --xg`, lancée par le service de session) ;
//! - `demo`, `essais` : un faux PC pour les captures, et le pont des tests.

pub mod automatique;
pub mod demo;
pub mod essais;
pub mod interface;
pub mod modele;
pub mod sauvegarde;
pub mod xg;
