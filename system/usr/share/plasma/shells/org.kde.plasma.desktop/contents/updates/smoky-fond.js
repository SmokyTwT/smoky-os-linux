// SMOKY OS : pose le fond d'écran SMOKY une seule fois par utilisateur.
// Plasma exécute chaque script de ce dossier une fois (il retient son nom) : si l'utilisateur
// change ensuite de fond, son choix est respecté.
desktops().forEach(function (d) {
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    d.writeConfig("Image", "file:///usr/share/wallpapers/Smoky/");
    d.writeConfig("FillMode", "2"); // recadrer pour remplir l'écran
});
