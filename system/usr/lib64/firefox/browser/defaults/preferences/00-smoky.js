// SMOKY OS : réglages de départ de Firefox (v1.20). Ce sont des valeurs PAR DÉFAUT, comme celles de Fedora à côté : rien
// n'est verrouillé, pas de bandeau « géré par votre organisation », et un choix fait dans Firefox passe toujours avant.
// Retour arrière d'un réglage : le changer dans Paramètres, ou dans about:config.
// Le « 00- » compte : Firefox lit ce dossier de Z à A (Preferences.cpp, pref_CompareFileNames) et le dernier lu gagne.
// Noms et valeurs d'origine relevés dans Firefox 162 (branche « release » de github.com/mozilla-firefox/firefox), valeurs
// relues dans un vrai Firefox 162.0. Documentation de Mozilla citée à chaque réglage.
//
// Volontairement absents, car déjà réglés ainsi par Firefox 162 : décodage vidéo matériel
// (media.hardware-video-decoding.enabled ; pilote Intel iHD chargé et RTX endormie, mesuré sur le Z13), HTTPS d'abord avec
// repli en HTTP (dom.security.https_first), cookies isolés par site, mineurs et empreintes bloqués, onglets en
// arrière-plan ralentis, vidéo d'un onglet caché suspendue. DRM et détection des portails captifs : pas touchés.

// Pages préparées d'avance (<link rel="prefetch">) : Firefox les télécharge en entier sans savoir si elles seront lues.
// support.mozilla.org/kb/how-stop-firefox-making-automatic-connections
pref("network.prefetch-next", false);                          // origine : true (all.js)

// Mémoire presque pleine (5 % ou 200 Mo libres) : mettre en veille l'onglet utilisé il y a le plus longtemps. Il se
// recharge au clic. Jamais un onglet qui joue un média, est en appel, ou demande confirmation avant de se fermer. Déjà
// fait par défaut sous Windows et macOS ; sous Linux, Firefox surveille la mémoire mais n'agit pas.
// firefox-source-docs.mozilla.org/browser/tabunloader ; à la main : clic droit sur l'onglet, ou about:unloads.
pref("browser.tabs.unloadOnLowMemory", true);                  // origine sous Linux : false (firefox.js)

// Traceurs connus bloqués dans toutes les fenêtres, et plus seulement en navigation privée : moins de scripts à exécuter.
// Les exceptions tenues par Mozilla pour les sites qui casseraient restent actives. Un site gêné : bouclier à gauche de
// l'adresse → désactiver pour ce site. mozilla.github.io/policy-templates, « EnableTrackingProtection ».
pref("privacy.trackingprotection.enabled", true);              // origine : false (StaticPrefList.yaml)

// Télémétrie : décochée au départ dans Paramètres → Vie privée et sécurité.
// mozilla.github.io/policy-templates, « DisableTelemetry » et « DisableFirefoxStudies » (mais sans les verrouiller).
pref("datareporting.healthreport.uploadEnabled", false);       // données techniques ; origine : true (all.js)
pref("datareporting.usage.uploadEnabled", false);              // signal d'utilisation quotidien ; origine : true (all.js)
pref("app.shield.optoutstudies.enabled", false);               // études ; origine : true (firefox.js)
