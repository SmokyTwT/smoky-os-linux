// SMOKY OS : pose le fond d’écran SMOKY (chrome liquide sombre, v0.82) une seule fois par utilisateur.
// Les comptes déjà créés passent au chrome liquide via le service de session (marque fond-liquide-v1).
// Plasma exécute chaque script de ce dossier une fois (il retient son nom) : si l'utilisateur
// change ensuite de fond, son choix est respecté.
desktops().forEach(function (d) {
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    d.writeConfig("Image", "file:///usr/share/wallpapers/SmokyLiquide/");
    d.writeConfig("FillMode", "2"); // recadrer pour remplir l'écran
});
