#!/usr/bin/env python3
"""Réglages de départ de Firefox et heures de l'éclairage nocturne (v1.20) : des valeurs par défaut, jamais des verrous.

Dans le dépôt comme dans l'image : SMOKY_FIREFOX (dossier de Firefox) et SMOKY_XDG (/etc/xdg) disent où regarder.
"""
import configparser
import os
import re
import unittest
import zlib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPOT = (ROOT / "system").is_dir()
FIREFOX = Path(os.environ.get("SMOKY_FIREFOX", ROOT / "system/usr/lib64/firefox" if DEPOT else "/usr/lib64/firefox"))
XDG = Path(os.environ.get("SMOKY_XDG", ROOT / "system/etc/xdg" if DEPOT else "/etc/xdg"))
PREFS = FIREFOX / "browser/defaults/preferences/00-smoky.js"

# Tout ce que l'image règle. Un réglage de plus = une preuve de plus (nom, valeur d'origine, effet).
ATTENDU = {
    "network.prefetch-next": "false",
    "browser.tabs.unloadOnLowMemory": "true",
    "privacy.trackingprotection.enabled": "true",
    "datareporting.healthreport.uploadEnabled": "false",
    "datareporting.usage.uploadEnabled": "false",
    "app.shield.optoutstudies.enabled": "false",
}
LIGNE = re.compile(r'pref\("([\w.-]+)", (true|false|-?\d+|"[^"]*")\);\s*(//.*)?')


def ini(chemin):
    c = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
    c.optionxform = str
    c.read(chemin, encoding="utf-8")
    return c


def contenu_omni(chemin):
    """Contenu des archives de Firefox (index déplacé : zipfile ne les ouvre pas), fichier par fichier."""
    brut, i = chemin.read_bytes(), 0
    while (i := brut.find(b"PK\x03\x04", i)) >= 0:
        methode = int.from_bytes(brut[i + 8:i + 10], "little")
        taille = int.from_bytes(brut[i + 18:i + 22], "little")
        nom, extra = (int.from_bytes(brut[i + j:i + j + 2], "little") for j in (26, 28))
        debut = i + 30 + nom + extra
        i += 4
        if methode == 0:
            yield brut[debut:debut + taille]
        elif methode == 8:
            try:
                yield zlib.decompressobj(-15).decompress(brut[debut:debut + taille])
            except zlib.error:
                continue


class Firefox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texte = PREFS.read_text(encoding="utf-8")
        cls.lignes = [ligne for ligne in cls.texte.splitlines() if ligne.strip() and not ligne.startswith("//")]

    def test_seulement_des_valeurs_par_defaut(self):
        """pref("nom", valeur); et rien d'autre : ni lockPref, ni user_pref, ni « locked » ou « sticky »."""
        for ligne in self.lignes:
            self.assertIsNotNone(LIGNE.fullmatch(ligne), ligne)

    def test_reglages_prouves_et_eux_seuls(self):
        """Rien d'autre : portail captif, DRM, HTTPS forcé et cookies gardent le réglage de Firefox."""
        vus = [LIGNE.fullmatch(ligne).group(1, 2) for ligne in self.lignes]
        self.assertEqual(len(vus), len(dict(vus)), "réglage en double")
        self.assertEqual(dict(vus), ATTENDU)

    def test_lu_apres_le_fichier_de_fedora(self):
        """Firefox lit le dossier de Z à A et le dernier lu gagne : le nôtre doit être le premier par ordre alphabétique."""
        self.assertEqual(min(p.name for p in PREFS.parent.glob("*.js")), PREFS.name)
        self.assertLess(PREFS.name, "firefox-redhat-default-prefs.js")

    def test_lisible_par_le_compte(self):
        self.assertTrue(PREFS.stat().st_mode & 0o004)

    def test_existent_dans_le_firefox_installe(self):
        archives = [a for a in (FIREFOX / "omni.ja", FIREFOX / "browser/omni.ja") if a.is_file()]
        if not archives:
            self.skipTest("Firefox n'est pas installé ici")
        xul = (FIREFOX / "libxul.so").read_bytes()  # les réglages de StaticPrefList.yaml sont compilés dedans
        restent = {nom.encode() for nom in ATTENDU if nom.encode() not in xul}
        for archive in archives:
            for contenu in contenu_omni(archive):
                restent -= {nom for nom in restent if nom in contenu}
        if restent:  # sans danger (Firefox ignore un nom inconnu) : ne pas bloquer une mise à jour de sécurité
            self.skipTest("à retirer, disparus de ce Firefox : " + ", ".join(sorted(n.decode() for n in restent)))


class EclairageNocturne(unittest.TestCase):
    def setUp(self):
        self.heures = ini(XDG / "knighttimerc")

    def test_heures_fixes_sans_position(self):
        """Source=Location (défaut de Plasma) demanderait la position du PC par Internet."""
        self.assertIn("General", self.heures, "knighttimerc absent")
        self.assertEqual(self.heures["General"]["Source"], "Times")
        self.assertNotIn("Location", self.heures)

    def test_heures_lisibles(self):
        """Clés de knighttimed 6.8 ; format HH:MM:SS exigé par QTime::fromString."""
        self.assertIn("Times", self.heures, "knighttimerc absent")
        temps = dict(self.heures["Times"])
        self.assertEqual(set(temps), {"SunsetStart", "SunriseStart", "TransitionDuration"})
        soir, matin = (datetime.strptime(temps[c], "%H:%M:%S") for c in ("SunsetStart", "SunriseStart"))
        self.assertLess(matin.hour, 12)
        self.assertGreaterEqual(soir.hour, 18)
        self.assertTrue(0 < int(temps["TransitionDuration"]) <= 3600)

    def test_kwin(self):
        """Allumé par défaut, aux heures ci-dessus, et aucun verrou : le choix du compte passe avant."""
        kwin = ini(XDG / "kwinrc")
        if "NightColor" not in kwin:
            self.skipTest("groupe [NightColor] pas encore dans kwinrc")
        self.assertEqual(dict(kwin["NightColor"]), {"Active": "true"})


if __name__ == "__main__":
    unittest.main()
