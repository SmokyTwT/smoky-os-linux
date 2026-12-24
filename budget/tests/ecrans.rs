//! La vraie fenêtre, dessinée sans bureau : rien de coupé, gestes au doigt et au clavier. Un seul test : une plateforme par processus.

use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition};
use smoky_budget::demo::{ECRANS, installer, stabiliser};
use smoky_budget::interface::{Interface, Theme};
use smoky_socle::capture::{SansEcran, polices_du_depot, sans_ecran};
use smoky_socle::regard;

struct Doigts<'a>(&'a Interface, &'a SansEcran);

impl Doigts<'_> {
    fn touche(&self, k: impl Into<slint::SharedString>) {
        let k: slint::SharedString = k.into();
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyPressed { text: k.clone() });
        self.0.fenetre.window().dispatch_event(WindowEvent::KeyReleased { text: k });
        self.1.avancer(20); // sans dessiner : des centaines d'appuis
    }
    fn ecrire(&self, t: &str) {
        t.chars().for_each(|c| self.touche(c.to_string().as_str()));
    }
    fn toucher(&self, x: f32, y: f32) {
        let w = self.0.fenetre.window();
        let position = LogicalPosition::new(x, y);
        w.dispatch_event(WindowEvent::PointerMoved { position });
        w.dispatch_event(WindowEvent::PointerPressed { position, button: PointerEventButton::Left });
        w.dispatch_event(WindowEvent::PointerReleased { position, button: PointerEventButton::Left });
        stabiliser(self.1);
    }
    /// Tab jusqu'à l'élément nommé ainsi pour le lecteur d'écran
    fn jusqu_a(&self, nom: &str) {
        for _ in 0..80 {
            self.touche(Key::Tab);
            if regard::nom_du_focus(self.0.fenetre.window()).starts_with(nom) {
                return;
            }
        }
        panic!("« {nom} » jamais atteint, dernier : {}", self.focus());
    }
    fn focus(&self) -> String {
        regard::nom_du_focus(self.0.fenetre.window())
    }
    fn voit(&self, t: &str) -> bool {
        regard::texte(self.0.fenetre.window()).contains(t)
    }
}

#[test]
fn ecrans() {
    polices_du_depot();
    let e = sans_ecran(1.25);
    for nom in ECRANS {
        let (i, _banc) = installer(nom).unwrap();
        i.fenetre.show().unwrap();
        for classique in [false, true] {
            i.fenetre.global::<Theme>().set_classique(classique);
            for (l, h) in [(1180, 820), (760, 420), (768, 900), (960, 1400), (1536, 900)].into_iter().take(if classique { 2 } else { 5 }) {
                e.taille(l, h);
                stabiliser(&e);
                let mut coupes = regard::coupes(i.fenetre.window());
                // noms et libellés saisis, longs comme on veut : ils finissent par « … »
                let libre = ["Compte joint", "Resto U avec", "Resto & CROUS ·", "Virement : ", "Compte courant →", "Libellé", "Carte de bus", "Vacances d'été", "Permis de", "<b>Livre"];
                let deuxieme = [" · Compte courant", " · Livret A"];
                // la rangée des comptes défile au-delà du bord
                coupes.retain(|c| !["Compte courant", "Livret A", "Espèces"].contains(&c.as_str()));
                coupes.retain(|c| !libre.iter().any(|l| c.starts_with(l)) && !deuxieme.iter().any(|d| c.ends_with(d)));
                assert!(coupes.is_empty(), "{nom} {l}x{h}, classique {classique} : {coupes:?}");
            }
        }
    }
    assert!(installer("inconnu").is_none());

    let (i, banc) = installer("un-compte").unwrap();
    i.fenetre.show().unwrap();
    e.taille(1180, 820);
    stabiliser(&e);
    i.fenetre.window().dispatch_event(WindowEvent::WindowActiveChanged(true));
    let d = Doigts(&i, &e);
    let relu = || banc.budget();
    let n = relu().operations.len();

    // ajouter, tout au clavier
    d.jusqu_a("Montant");
    d.ecrire("12,5x");
    d.touche(Key::Return);
    assert!(d.voit("Montant illisible"), "message");
    assert_eq!(relu().operations.len(), n);
    d.touche(Key::Backspace);
    d.touche(Key::Tab);
    d.ecrire("<i>Pain</i>");
    d.touche(Key::Return);
    let b = relu();
    let o = b.operations.last().unwrap();
    assert_eq!((o.montant, o.libelle.as_str(), o.categorie.as_str(), o.date.as_str()), (1250, "<i>Pain</i>", "Courses", "2026-12-08"));
    let id = o.id.clone();
    assert!(d.voit("<i>Pain</i>") && d.voit("Dépense de 12,50\u{a0}€ ajoutée"));

    // la liste : un arrêt de Tab, flèches, Entrée ouvre la fiche, Échap la referme et rend le focus
    d.jusqu_a("Modifier : ");
    let premiere = d.focus();
    d.touche(Key::DownArrow);
    assert_ne!(d.focus(), premiere);
    d.touche(Key::Home);
    assert_eq!(d.focus(), premiere);
    d.touche(Key::Tab);
    assert!(!d.focus().starts_with("Modifier"), "une seule étape");
    d.touche(Key::Backtab);
    assert_eq!(d.focus(), premiere);
    d.touche(Key::Return);
    assert_eq!((i.pont().get_fiche().as_str(), d.focus().as_str()), ("operation", "Fermer sans enregistrer"));
    // Tab fait le tour de la fiche dans les deux sens, jamais la page derrière
    let mut vus = vec![];
    for _ in 0..40 {
        d.touche(Key::Tab);
        if d.focus() == "Fermer sans enregistrer" {
            break;
        }
        vus.push(d.focus());
    }
    assert!(vus.len() < 30 && !vus.iter().any(|v| ["Mois", "Exporter en CSV", "Mois précédent"].contains(&v.as_str())), "{vus:?}");
    assert!(["Dépense", "Montant", "Date", "Libellé", "Enregistrer"].iter().all(|a| vus.iter().any(|v| v == a)), "{vus:?}");
    d.touche(Key::Backtab);
    assert_eq!(d.focus(), "Enregistrer");
    // supprimer : un appui arme, Échap désarme sans fermer
    d.jusqu_a("Supprimer l'opération");
    d.touche(Key::Return);
    assert!(d.voit("Toucher encore pour supprimer"));
    d.touche(Key::Escape);
    assert!(!d.voit("Toucher encore") && i.pont().get_fiche() == "operation");
    d.touche(Key::Escape);
    assert_eq!((i.pont().get_fiche().as_str(), d.focus()), ("", premiere));
    assert_eq!(relu().operations.len(), n + 1);

    // corriger, puis supprimer pour de bon
    i.ouvrir(&id);
    stabiliser(&e);
    d.jusqu_a("Date");
    (0..10).for_each(|_| d.touche(Key::Backspace));
    d.ecrire("3/11");
    d.touche(Key::Return);
    assert_eq!(relu().operation(&id).unwrap().date, "2026-11-03");
    assert!(d.voit("déplacée en novembre 2026") && i.pont().get_fiche() == "");
    i.ouvrir(&id);
    stabiliser(&e);
    d.jusqu_a("Supprimer l'opération");
    d.touche(" ");
    d.touche(" ");
    assert!(relu().operation(&id).is_none());

    // dépenses fixes : deux appuis pour arrêter, un seul ne fait rien
    let arretees = || relu().fixes.iter().filter(|f| !f.fin.is_empty()).count();
    i.aller("fixes");
    stabiliser(&e);
    d.jusqu_a("Arrêter : ");
    d.touche(Key::Return);
    assert!(d.focus().starts_with("Activer encore pour arrêter") && arretees() == 0);
    // une touche gardée enfoncée n'est pas un second appui
    i.fenetre.window().dispatch_event(WindowEvent::KeyPressRepeated { text: Key::Return.into() });
    assert_eq!(arretees(), 0);
    d.touche(Key::Escape);
    assert!(d.focus().starts_with("Arrêter : "));
    d.touche(" ");
    d.touche(" ");
    assert_eq!(arretees(), 1);
    // au doigt : la première ligne
    d.toucher(400.0, 180.0);
    assert!(d.voit("Toucher encore pour arrêter"));

    // une page gardée retrouve sa saisie
    d.jusqu_a("Libellé");
    d.ecrire("Salle");
    i.aller("budgets");
    stabiliser(&e);
    i.aller("fixes");
    stabiliser(&e);
    assert!(d.voit("Salle"));

    // budgets : effacer un plafond, en quittant le champ
    i.aller("budgets");
    stabiliser(&e);
    d.jusqu_a("Budget par mois : Loyer");
    (0..6).for_each(|_| d.touche(Key::Backspace));
    assert_eq!(relu().budget("Loyer"), 41_000);
    d.touche(Key::Tab);
    assert_eq!(relu().budget("Loyer"), 0);

    // comptes : nom déjà pris, création, virement, suppression refusée
    i.aller("comptes");
    stabiliser(&e);
    d.jusqu_a("Nom du nouveau compte");
    d.ecrire("compte COURANT");
    d.touche(Key::Return);
    assert!(d.voit("Un compte s'appelle déjà"));
    (0..14).for_each(|_| d.touche(Key::Backspace));
    d.ecrire("Livret");
    d.touche(Key::Tab);
    d.ecrire("-20,5");
    d.touche(Key::Return);
    let livret = relu().comptes[1].clone();
    assert_eq!((livret.nom.as_str(), livret.depart), ("Livret", -2050));
    d.jusqu_a("Montant du virement");
    d.ecrire("50");
    d.touche(Key::Return);
    let b = relu();
    assert_eq!((b.virements.len(), b.solde(&livret.id)), (1, 2950));
    d.jusqu_a("Supprimer le compte Livret");
    d.touche(Key::Return);
    d.touche(Key::Return);
    assert!(d.voit("Impossible de supprimer « Livret » : il a encore 1 opération") && relu().comptes.len() == 2);

    // graphiques : flèches et doigt changent de colonne
    i.aller("graphiques");
    stabiliser(&e);
    assert_eq!(i.pont().get_colonne(), 5);
    d.jusqu_a("Revenus et dépenses, Décembre 2026");
    d.touche(Key::LeftArrow);
    assert!(d.focus().contains("Novembre 2026"), "{}", d.focus());
    d.toucher(330.0, 300.0);
    assert_eq!(i.pont().get_colonne(), 0);

    // jamais de bouton sans nom
    for page in smoky_budget::interface::PAGES {
        i.aller(page);
        stabiliser(&e);
        for _ in 0..45 {
            d.touche(Key::Tab);
            assert!(!d.focus().trim().is_empty(), "{page} : élément sans nom");
        }
    }

    // disque en panne : l'opération reste affichée et on le dit
    let panne = banc.0.join("budget.json.tmp");
    std::fs::create_dir(&panne).unwrap();
    i.aller("mois");
    stabiliser(&e);
    d.jusqu_a("Montant");
    d.ecrire("7,77");
    d.touche(Key::Return);
    assert!(d.voit("Enregistrement impossible : ") && d.voit("−7,77\u{a0}€"));
    std::fs::remove_dir(&panne).unwrap();

    // export
    let docs = banc.0.join("maison");
    // SAFETY : aucun autre fil ne lit l'environnement
    unsafe {
        std::env::set_var("HOME", &docs);
        std::env::remove_var("XDG_CONFIG_HOME");
    }
    i.ouvrir("export");
    stabiliser(&e);
    d.jusqu_a("Avec les virements");
    d.touche(Key::Return);
    d.jusqu_a("Exporter");
    d.touche(Key::Return);
    let csv = std::fs::read_to_string(docs.join("Documents/budget-2026-12.csv")).unwrap();
    assert!(csv.starts_with("\u{feff}Date;Type;Catégorie") && csv.contains("Virement vers Livret"));
    assert!(d.voit("Exporté : ") && i.pont().get_fiche() == "");
    // impossible : l'export précédent reste entier, la fiche reste ouverte
    std::fs::create_dir(docs.join("Documents/.budget-2026-12.csv.tmp")).unwrap();
    i.ouvrir("export");
    stabiliser(&e);
    d.jusqu_a("Exporter");
    d.touche(Key::Return);
    assert!(d.voit("Export impossible : ") && i.pont().get_fiche() == "export");
    assert_eq!(std::fs::read_to_string(docs.join("Documents/budget-2026-12.csv")).unwrap(), csv);
}
