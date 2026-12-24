"""Centre de contrôle avec de vraies commandes : lentes, absentes ou en erreur (faux nmcli, bluetoothctl, wpctl,
kscreen-doctor, busctl, smokyctl et SMOKY Helper ; vrai « smokyctl centre » ; moteur « executable » fidèle à Plasma).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/plasma
"""
import json, os, shutil, tempfile, time, unittest
from pathlib import Path
import test_widgets as tw
from test_widgets import HERE, PLASMOIDS, QML_UI, QColor, QPointF, QQuickView, QTest, QTimer, QUrl, Qt, find_text, textes
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal, Slot

_construits = [HERE.parents[1] / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")

ETAT = {"wifi": "enabled", "ssid": "eduroam", "bt": "yes", "vol": "0.40", "muet": "", "rot": "1", "mode": "1"}
# Chaque fausse commande note son appel, attend « <nom>.lent » secondes, sort avec « <nom>.code », sinon change l'état.
TETE = '''#!/bin/sh
cd {d}
case "$*" in *get-volume*|*" list "*|*general*|show|devices*|-j) ;; *) echo "{nom} $*" >> log; sleep "$(cat {nom}.lent 2>/dev/null || echo 0)"
  c=$(cat {nom}.code 2>/dev/null) && {{ [ "$c" = muet ] && exit 0; echo "{erreur}" >&2; exit "$c"; }} ;; esac
'''
CORPS = {
    "nmcli": '''case "$*" in
  *"device wifi"*) echo "yes:$(cat ssid)" ;;
  *WIFI-HW*general*) echo "enabled:$(cat wifi)" ;; *general*) cat wifi ;;
  "radio wifi on") echo enabled > wifi ;; "radio wifi off") echo disabled > wifi ;; esac''',
    "bluetoothctl": '''case "$*" in
  show) echo "Controller AA:BB (public)"; echo "Powered: $(cat bt)" ;;
  "power on") echo yes > bt ;; "power off") echo no > bt ;; esac''',
    "rfkill": "",
    "wpctl": '''case "$*" in
  *get-volume*) echo "Volume: $(cat vol)$(cat muet)" ;;
  *set-volume*) echo "$5" > vol ;; *set-mute*1) echo " [MUTED]" > muet ;; *set-mute*0) printf "" > muet ;; esac''',
    "kscreen-doctor": '''case "$*" in
  -j) echo "{\\"outputs\\":[{\\"name\\":\\"eDP-1\\",\\"enabled\\":true,\\"currentModeId\\":\\"$(cat mode)\\",\\"rotation\\":$(cat rot),\\"modes\\":[{\\"id\\":\\"1\\",\\"refreshRate\\":120,\\"size\\":{\\"width\\":1920}},{\\"id\\":\\"2\\",\\"refreshRate\\":60,\\"size\\":{\\"width\\":1920}}]}]}" ;;
  *.mode.*) echo "${1##*.}" > mode ;;
  *.left) echo 2 > rot ;; *.inverted) echo 4 > rot ;; *.right) echo 8 > rot ;; *.none) echo 1 > rot ;; esac''',
    "busctl": "",
    "smokyctl": 'echo "OK : fait"',
    "smoky-helper": "",
}


class Moteur(QObject):
    """Les « conteneurs » du moteur executable : une commande par nom de source, gardée 10 ms après la déconnexion."""
    donnees = Signal(str, "QVariantMap")

    def __init__(self, scene):
        super().__init__()
        self.scene, self.c = scene, {}

    @Slot(str, result="QVariantMap")
    def connecter(self, s):
        c = self.c.get(s)
        if c is None:
            c = self.c[s] = {"n": 0, "data": {}, "p": None}
            self.relancer(s)
        c["n"] += 1
        return c["data"]

    @Slot(str)
    def deconnecter(self, s):
        c = self.c.get(s)
        if c is None:
            return
        c["n"] -= 1
        QTimer.singleShot(10, lambda: c["n"] == 0 and self.c.get(s) is c and self.oublier(s))

    def oublier(self, s):
        p = self.c.pop(s)["p"]
        if p and p.state() != QProcess.NotRunning:
            p.finished.disconnect()
            p.kill()
            p.waitForFinished(1000)

    @Slot(str)
    def relancer(self, s):
        c = self.c.get(s)
        if c is None or c["p"] and c["p"].state() != QProcess.NotRunning:
            return
        p = c["p"] = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PATH", getattr(self.scene, "chemin", f"{self.scene.d}/bin:/usr/bin:/bin"))
        env.insert("SMOKY_CENTRE_DELAI", str(self.scene.delai))
        for k in ("SMOKY_SYSFS_ROOT", "SMOKY_RUN_DIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME"):
            env.insert(k, str(self.scene.d))
        p.setProcessEnvironment(env)

        def fini(code, _statut):
            c["data"] = {"stdout": bytes(p.readAllStandardOutput()).decode(), "exit code": code,
                         "stderr": bytes(p.readAllStandardError()).decode(), "exit status": 0}
            self.donnees.emit(s, c["data"])
        p.finished.connect(fini)
        self.scene.lancees.append(s)
        p.start("/bin/sh", ["-c", s.replace("smokyctl centre", f"{SMOKYCTL} centre")
                            .replace("/run/smoky/state.json", f"{self.scene.d}/state.json")])


class Scene:
    def __init__(self, delai=1.0, absentes=(), etat=None, panneau=(340, 760), avant=None):
        self.d, self.delai, self.lancees = Path(tempfile.mkdtemp()), delai, []
        (self.d / "bin").mkdir()
        for nom, corps in CORPS.items():
            if nom in absentes:
                continue
            erreur = "Fichier de smokyd : valeur refusée" if nom == "smokyctl" else "Error: not authorized"
            f = self.d / "bin" / nom
            f.write_text(TETE.format(d=self.d, nom=nom, erreur=erreur) + corps + "\n")
            f.chmod(0o755)
        # Absente veut dire introuvable : l'image de SMOKY OS a les vraies commandes dans /usr/bin (la CI du 23 déc. a lu
        # le vrai nmcli). Le chemin des commandes devient donc une copie de liens de /usr/bin, sans elles.
        self.chemin = f"{self.d}/bin:/usr/bin:/bin"
        if absentes:
            (self.d / "usr").mkdir()
            for dossier in ("/bin", "/usr/bin"):
                for f in os.scandir(dossier):
                    lien = self.d / "usr" / f.name
                    if f.name not in absentes and not lien.is_symlink():
                        lien.symlink_to(f.path)
            self.chemin = f"{self.d}/bin:{self.d}/usr"
        for k, v in ETAT.items():
            (self.d / k).write_text(v)
        b = self.d / "sys/class/backlight/intel_backlight"
        b.mkdir(parents=True)
        (b / "brightness").write_text("55"); (b / "max_brightness").write_text("100")
        (self.d / "state.json").write_text(json.dumps(etat or tw.STATE))
        if avant:
            avant(self)
        self.moteur = Moteur(self)
        v = self.v = QQuickView()
        for i in (QML_UI, str(HERE / "stubs"), str(HERE / "stubs_moteur")):
            v.engine().addImportPath(i)
        v.setResizeMode(QQuickView.SizeRootObjectToView)
        v.setColor(QColor("#101014"))
        v.rootContext().setContextProperty("stubForm", "desktop")
        v.rootContext().setContextProperty("moteur", self.moteur)
        self.erreurs = []
        v.engine().warnings.connect(lambda ws: self.erreurs.extend(x.toString() for x in ws))
        v.setSource(QUrl.fromLocalFile(str(PLASMOIDS / "org.smoky.centre/contents/ui/main.qml")))
        v.resize(*panneau); v.show()
        self.affiche = time.time()
        self.r = v.rootObject()

    def fermer(self):
        self.v.close()
        self.v.setSource(QUrl())            # détruit le widget : ses minuteries s'arrêtent
        for s in list(self.moteur.c):
            self.moteur.oublier(s)

    def regler(self, nom, valeur):
        (self.d / nom).write_text(str(valeur))

    def attendre(self, condition, delai=12):
        fin = time.time() + delai
        while not condition() and time.time() < fin:
            QTest.qWait(20)
        return condition()

    def detail(self, titre):
        """Deuxième ligne de la tuile."""
        t = find_text(self.r, titre)
        return [x for x in t.parentItem().childItems() if x is not t and x.property("text") is not None][0].property("text")

    def panneau_pose(self):
        """Un toucher pendant les toutes premières images de la fenêtre se perd (2 sur 200 mesurés, machine chargée). L'état
        arrive maintenant plus vite que cela ; une main, jamais."""
        QTest.qWait(max(1, int(300 - (time.time() - self.affiche) * 1000)))

    def toucher(self, texte):
        self.panneau_pose()
        t = find_text(self.r, texte)
        QTest.mouseClick(self.v, Qt.LeftButton, Qt.NoModifier, t.mapToScene(QPointF(t.width() / 2, t.height() / 2)).toPoint())

    def glisser(self, nom, part):
        from PySide6.QtQuick import QQuickItem
        self.panneau_pose()
        p = self.r.findChild(QQuickItem, nom)
        QTest.mouseClick(self.v, Qt.LeftButton, Qt.NoModifier, p.mapToScene(QPointF(p.width() * part, p.height() / 2)).toPoint())

    def log(self, debut=""):
        f = self.d / "log"
        return [l for l in f.read_text().splitlines() if l.startswith(debut)] if f.exists() else []

    def ecrits(self):
        return [t.property("text") for t in textes(self.r)]

    def photo(self, nom):
        if os.environ.get("SMOKY_WIDGETS_CAPTURE"):
            QTest.qWait(200)
            self.v.grabWindow().save(f"{os.environ['SMOKY_WIDGETS_CAPTURE']}/{nom}.png")


@unittest.skipUnless(SMOKYCTL, "smokyctl pas construit (cd smokyd && cargo build)")
class Actions(unittest.TestCase):
    TUILES = {"Wi-Fi": ("nmcli", "nmcli radio wifi off", "désactivé"), "Bluetooth": ("bluetoothctl", "bluetoothctl power off", "désactivé"),
              "Écran": ("kscreen-doctor", "kscreen-doctor output.eDP-1.mode.2", "60 Hz avec chargeur"),
              "Rotation": ("kscreen-doctor", "kscreen-doctor output.eDP-1.rotation.left", "portrait"),
              "Son": ("wpctl", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 1", "coupé")}

    def scene(self, **k):
        s = Scene(**k)
        self.addCleanup(s.fermer)
        self.assertEqual([e for e in s.erreurs if "propagateSizeHints" not in e], [])
        return s

    def prete(self, **k):
        s = self.scene(**k)
        self.assertTrue(s.attendre(lambda: find_text(s.r, "eduroam")), s.ecrits())
        return s

    def test_reussite_vue_des_la_fin_de_la_commande(self):
        """L'état relu après une action était l'ancien (le moteur le ressert) : la tuile changeait jusqu'à 3 s plus tard."""
        for titre, (_, commande, apres) in self.TUILES.items():
            with self.subTest(titre):
                s = self.prete()
                s.toucher(titre)
                t = time.time()
                self.assertTrue(s.attendre(lambda: s.detail(titre) == apres), s.detail(titre))
                self.assertLess(time.time() - t, 2.0)
                self.assertEqual(s.log(commande), [commande])
                self.assertEqual([x for x in s.ecrits() if "réessaie" in x or "refusé" in x], [])

    def test_touchers_rapides_une_seule_commande(self):
        for titre, (nom, commande, apres) in self.TUILES.items():
            with self.subTest(titre):
                s = self.prete(delai=3)
                s.regler(f"{nom}.lent", 0.9)          # plus long que les 10 touchers
                for _ in range(10):
                    s.toucher(titre); QTest.qWait(60)
                self.assertTrue(s.attendre(lambda: s.detail(titre) == apres), s.detail(titre))
                QTest.qWait(500)
                self.assertEqual(len(s.log(commande.rsplit(" ", 1)[0].rsplit(".", 1)[0])), 1, s.log())

    def test_commande_en_erreur_dite_sur_la_tuile_et_en_bas(self):
        for titre, (nom, commande, apres) in self.TUILES.items():
            with self.subTest(titre):
                s = self.prete()
                s.regler(f"{nom}.code", 1)
                s.toucher(titre)
                self.assertTrue(s.attendre(lambda: s.detail(titre) == "échec, réessaie"), s.detail(titre))
                self.assertIn(f"{titre} : le système a refusé", s.ecrits())
                (s.d / f"{nom}.code").unlink()
                QTest.qWait(50)                                        # le moteur garde l'ancien résultat 10 ms
                s.toucher(titre)                                       # pas bloquée : le second essai passe
                self.assertTrue(s.attendre(lambda: s.detail(titre) == apres), s.detail(titre))
                self.assertNotIn(f"{titre} : le système a refusé", s.ecrits())

    def test_commande_qui_ne_repond_pas(self):
        s = self.prete()
        s.regler("nmcli.lent", 60)
        s.toucher("Wi-Fi")
        self.assertTrue(s.attendre(lambda: s.detail("Wi-Fi") == "en cours…", 1), s.detail("Wi-Fi"))
        s.photo("centre-en-cours")
        self.assertTrue(s.attendre(lambda: s.detail("Wi-Fi") == "échec, réessaie"), s.detail("Wi-Fi"))
        self.assertIn("Wi-Fi : pas de réponse, réessaie", s.ecrits())
        s.photo("centre-echec")

    def test_commande_sans_effet(self):
        """La commande dit « réussi » mais rien ne change : la tuile le dit au lieu de rester « en cours »."""
        s = self.prete()
        s.regler("bluetoothctl.code", "muet")
        s.toucher("Bluetooth")
        self.assertTrue(s.attendre(lambda: s.detail("Bluetooth") == "échec, réessaie"), s.detail("Bluetooth"))
        self.assertIn("Bluetooth : rien n'a changé", s.ecrits())

    def test_frequence_provisoire_dite(self):
        """La tuile et le bas du panneau disent jusqu'à quand tient le taux choisi ici ; le reposer efface la mention."""
        for secteur, avant, apres, phrase in (
                (True, "120 Hz · fluide", "60 Hz avec chargeur", "Écran à 60 Hz jusqu'au prochain débranchement du chargeur, puis automatique"),
                (False, "60 Hz · économie", "120 Hz sans chargeur", "Écran à 120 Hz jusqu'au prochain branchement du chargeur, puis automatique")):
            with self.subTest(secteur):
                s = self.prete(etat=dict(tw.STATE, mode="SECTEUR" if secteur else "SILENT", on_ac=secteur),
                               avant=lambda s: s.regler("mode", 1 if secteur else 2))
                self.assertEqual(s.detail("Écran"), avant)
                s.toucher("Écran")
                self.assertTrue(s.attendre(lambda: s.detail("Écran") == apres), s.detail("Écran"))
                self.assertIn(phrase, s.ecrits())
                self.assertEqual([t.property("text") for t in textes(s.r) if t.property("truncated")], [])
                s.photo(f"centre-ecran-{'branche' if secteur else 'batterie'}")
                QTest.qWait(50)
                s.toucher("Écran")
                self.assertTrue(s.attendre(lambda: s.detail("Écran") == avant), s.detail("Écran"))
                self.assertNotIn(phrase, s.ecrits())

    def test_120_hz_de_helper_dit_sur_batterie(self):
        def helper(s):
            (s.d / "smoky").mkdir(); (s.d / "smoky/hz-auto").write_text("non\n")
        s = self.prete(etat=dict(tw.STATE, mode="SILENT", on_ac=False), avant=helper)
        self.assertTrue(any("écran à 120 Hz (choisi dans SMOKY Helper)" in x for x in s.ecrits()), s.ecrits())

    def test_services_absents(self):
        """Rien d'installé : chaque tuile le dit (avant : « … » pour toujours), un toucher ne lance rien."""
        s = self.scene(absentes=tuple(CORPS))
        for titre in self.TUILES:
            self.assertTrue(s.attendre(lambda: s.detail(titre) == "non installé"), f"{titre} : {s.detail(titre)}")
        n = len([x for x in s.lancees if "etat" not in x and "state.json" not in x])
        s.photo("centre-absent")
        s.toucher("Wi-Fi"); QTest.qWait(100)
        self.assertIn("Wi-Fi : non installé, rien à régler ici", s.ecrits())
        self.assertEqual(len([x for x in s.lancees if "etat" not in x and "state.json" not in x]), n)
        s.toucher("Mode")
        self.assertTrue(s.attendre(lambda: "SMOKY Helper : programme introuvable" in s.ecrits()), s.ecrits())

    def test_un_service_muet_ne_retarde_pas_les_autres(self):
        """bluetoothctl attend sans fin quand le service Bluetooth est arrêté : les autres tuiles s'affichent quand même."""
        def muet(s):
            f = s.d / "bin/bluetoothctl"
            f.write_text("#!/bin/sh\nexec sleep 60\n")
        t = time.time()
        s = self.scene(avant=muet)
        self.assertTrue(s.attendre(lambda: s.detail("Bluetooth") == "pas de réponse"), s.detail("Bluetooth"))
        self.assertEqual(s.detail("Wi-Fi"), "eduroam")
        self.assertLess(time.time() - t, 2.5)

    def test_smokyd_arrete(self):
        s = self.prete(avant=lambda s: (s.d / "state.json").unlink())
        self.assertTrue(s.attendre(lambda: s.detail("Mode") == "indisponible"), s.detail("Mode"))

    def test_limite_de_charge_refusee(self):
        """smokyctl écrit son refus sur la sortie d'erreur : il n'était jamais montré, 80 % restait allumé 6 s."""
        s = self.prete(avant=lambda s: s.regler("smokyctl.code", 1))
        self.assertTrue(s.attendre(lambda: s.r.property("chargeAffichee") == "60"))
        s.toucher("80 %")
        self.assertTrue(s.attendre(lambda: "Limite de charge : Fichier de smokyd : valeur refusée" in s.ecrits(), 3), s.ecrits())
        self.assertEqual(s.r.property("chargeAffichee"), "60")

    def test_limite_de_charge_le_dernier_choix_gagne(self):
        s = self.prete(avant=lambda s: s.regler("smokyctl.lent", 0.4))
        for v in ("80 %", "100 %", "60 %", "80 %", "100 %"):
            s.toucher(v); QTest.qWait(30)
        self.assertTrue(s.attendre(lambda: len(s.log("smokyctl")) == 2))
        QTest.qWait(900)
        self.assertEqual(s.log("smokyctl"), ["smokyctl charge 80", "smokyctl charge 100"])

    def test_glissiere_le_dernier_volume_gagne(self):
        """Deux réglages lancés en même temps pouvaient finir dans le désordre : un seul à la fois, le dernier gagne."""
        s = self.prete(delai=3)
        s.regler("wpctl.lent", 0.2)
        for part in (0.2, 0.9, 0.3, 0.7, 0.5):
            s.glisser("pisteSon", part); QTest.qWait(40)
        self.assertTrue(s.attendre(lambda: s.detail("Son") == "50 %"), s.detail("Son"))
        QTest.qWait(900)
        volumes = s.log("wpctl set-volume")
        self.assertEqual(len(volumes), 2, volumes)
        self.assertTrue(volumes[-1].endswith("0.50"), volumes)

    def test_retrait_du_xg_refuse_ne_dit_pas_d_ouvrir_le_verrou(self):
        """Sécurité : « Redémarre, puis ouvre le verrou » s'affichait même quand smokyd avait refusé."""
        for code in (1, None):
            with self.subTest(code):
                s = self.prete(avant=lambda s: code and s.regler("smokyctl.code", code))
                self.assertTrue(s.attendre(lambda: find_text(s.r, "Retirer le XG Mobile en sécurité")))
                s.toucher("Retirer le XG Mobile en sécurité"); QTest.qWait(80)
                s.toucher("Toucher encore : repasser sur la 3050 Ti au redémarrage")
                self.assertTrue(s.attendre(lambda: s.log("smokyctl gpu standard")))
                QTest.qWait(400)
                self.assertEqual(any("ouvre le verrou" in x for x in s.ecrits()), code is None, s.ecrits())
                self.assertEqual("Retrait du XG Mobile : Fichier de smokyd : valeur refusée" in s.ecrits(), code == 1)

    def test_helper_rouvrable_pendant_qu_il_tourne(self):
        """Helper lancé par le widget gardait la commande occupée : le toucher suivant ne faisait plus rien."""
        s = self.prete(avant=lambda s: s.regler("smoky-helper.lent", 3))
        for i in (1, 2):
            s.r.setProperty("expanded", True); QTest.qWait(60)
            s.toucher("Mode")
            self.assertTrue(s.attendre(lambda: len(s.log("smoky-helper")) == i, 2), s.log())
            self.assertTrue(s.attendre(lambda: not s.r.property("expanded"), 2))

    def test_erreur_oubliee_a_la_reouverture(self):
        s = self.prete()
        s.regler("nmcli.code", 1)
        s.toucher("Wi-Fi")
        self.assertTrue(s.attendre(lambda: "Wi-Fi : le système a refusé" in s.ecrits()))
        s.r.setProperty("expanded", False); s.r.setProperty("expanded", True); QTest.qWait(100)
        self.assertNotIn("Wi-Fi : le système a refusé", s.ecrits())
        self.assertNotEqual(s.detail("Wi-Fi"), "échec, réessaie")

    def test_aucun_texte_coupe_dans_tous_les_etats(self):
        etats = {"absent": dict(absentes=tuple(CORPS)), "batterie": dict(etat=dict(tw.STATE, mode="SILENT", on_ac=False))}
        etats["une fréquence"] = dict(avant=lambda s: (s.d / "bin/kscreen-doctor").write_text(
            (s.d / "bin/kscreen-doctor").read_text().replace('"60,', '60,').replace('\\"refreshRate\\":60', '\\"refreshRate\\":120')))
        etats["sans carte"] = dict(avant=lambda s: [
            (s.d / "bin/nmcli").write_text("#!/bin/sh\necho missing:enabled\n"),
            (s.d / "bin/bluetoothctl").write_text("#!/bin/sh\necho 'No default controller available'\n"),
            (s.d / "bin/wpctl").write_text("#!/bin/sh\nexit 1\n")])
        for nom, k in etats.items():
            with self.subTest(nom):
                s = self.scene(**k)
                self.assertTrue(s.attendre(lambda: s.detail("Rotation") != "…"))
                for titre in self.TUILES:
                    self.assertNotEqual(s.detail(titre), "…")
                self.assertEqual([t.property("text") for t in textes(s.r) if t.property("truncated")], [])
                s.photo(f"centre-{nom.replace(' ', '-')}")

    def test_noms_accessibles_et_action(self):
        """Lecteur d'écran : chaque zone qui se touche a un nom, un rôle, et répond à « appuyer »."""
        texte = (PLASMOIDS / "org.smoky.centre/contents/ui/main.qml").read_text()
        self.assertGreaterEqual(texte.count("Accessible.onPressAction"), 3)       # bouton de barre, tuile, limite de charge
        self.assertIn("Accessible.onIncreaseAction", texte)
        self.assertIn("Accessible.onDecreaseAction", texte)
        for jargon in ("dGPU", "smokyd"):
            self.assertNotIn(jargon, " ".join(l.split("//")[0] for l in texte.splitlines() if "text:" in l or "detail:" in l))


if __name__ == "__main__":
    unittest.main()
