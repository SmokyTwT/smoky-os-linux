"""Ménage des paquets (build/apps.py, v1.04) avec un faux rpm : un groupe n'est retiré que d'un coup et seulement si
« rpm -e --test » passe ; sinon il est gardé ; jamais de retrait en cascade.
    python3 -m unittest discover -s tests/menage
"""
import importlib.util, io, json, os, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "build/apps.py"

FAUX_RPM = r'''#!/usr/bin/python3
import json, sys
etat = json.load(open(sys.argv[0] + ".json"))
inst, dep = set(etat["installes"]), etat["requiert"]      # dep : paquet -> paquets qui en ont besoin
a = sys.argv[1:]
open(sys.argv[0] + ".log", "a").write(" ".join(a) + "\n")
if a[0] == "-q":
    sys.exit(0 if a[-1] in inst else 1)
if a[0] == "-ql":
    sys.exit(0)
if a[0] == "-e":
    test = a[1] == "--test"
    cibles = a[2:] if test else a[1:]
    manque = [c for c in cibles if c not in inst]
    if manque:
        print("error: package %s is not installed" % manque[0], file=sys.stderr); sys.exit(1)
    besoin = [(c, u) for c in cibles for u in dep.get(c, []) if u in inst and u not in cibles]
    if besoin:
        for c, u in besoin:
            print("\t%s is needed by (installed) %s" % (c, u), file=sys.stderr)
        sys.exit(1)
    if not test:
        etat["installes"] = sorted(inst - set(cibles)); json.dump(etat, open(sys.argv[0] + ".json", "w"))
    sys.exit(0)
sys.exit(2)
'''


@unittest.skipUnless(APPS.is_file(), "build/apps.py absent (image)")
class Menage(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.rpm = self.d / "rpm"
        self.rpm.write_text(FAUX_RPM); self.rpm.chmod(0o755)
        self.ancien_path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.d}:{self.ancien_path}"
        spec = importlib.util.spec_from_file_location("apps_menage", APPS)
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)

    def tearDown(self):
        os.environ["PATH"] = self.ancien_path

    def etat(self, installes, requiert=None):
        (self.d / "rpm.json").write_text(json.dumps({"installes": installes, "requiert": requiert or {}}))

    def installes(self):
        return set(json.loads((self.d / "rpm.json").read_text())["installes"])

    def appel(self, groupe):
        sortie = io.StringIO()
        with redirect_stdout(sortie):
            ok = self.m.menage(groupe, "raison")
        return ok, sortie.getvalue()

    def test_groupe_retire_ensemble(self):
        # open-vm-tools-desktop a besoin d'open-vm-tools : séparément, aucun ne partirait
        self.etat(["open-vm-tools", "open-vm-tools-desktop", "kwin"], {"open-vm-tools": ["open-vm-tools-desktop"]})
        ok, out = self.appel(("open-vm-tools-desktop", "open-vm-tools"))
        self.assertTrue(ok, out)
        self.assertEqual(self.installes(), {"kwin"})
        self.assertIn("retiré   open-vm-tools-desktop + open-vm-tools", out)

    def test_garde_si_un_autre_paquet_en_a_besoin(self):
        self.etat(["mariadb-server", "akonadi-server-mysql", "kdepim-runtime"],
                  {"akonadi-server-mysql": ["kdepim-runtime"], "mariadb-server": ["akonadi-server-mysql"]})
        ok, out = self.appel(("akonadi-server-mysql", "mariadb-server"))
        self.assertFalse(ok)
        self.assertEqual(self.installes(), {"mariadb-server", "akonadi-server-mysql", "kdepim-runtime"})
        self.assertIn("gardé", out)
        self.assertIn("kdepim-runtime", out)
        # aucun « rpm -e » réel n'a été lancé : seulement le test
        lignes = (self.d / "rpm.log").read_text().splitlines()
        self.assertFalse([l for l in lignes if l.startswith("-e ") and not l.startswith("-e --test")])

    def test_seulement_les_paquets_presents(self):
        self.etat(["kf6-kio-doc"])
        ok, out = self.appel(("kf5-kio-doc", "kf6-kio-doc", "git-core-doc"))
        self.assertTrue(ok, out)
        self.assertEqual(self.installes(), set())

    def test_langues_gardees_si_le_francais_manque(self):
        # rpm accepterait l'anglais seul (glibc demande « une » langue) : le français doit être là aussi
        self.etat(["glibc", "glibc-all-langpacks", "glibc-langpack-en"])
        ok, out = self.appel(("glibc-all-langpacks",))
        self.assertFalse(ok)
        self.assertIn("il manque : glibc-langpack-fr", out)
        self.assertIn("glibc-all-langpacks", self.installes())
        self.assertFalse((self.d / "rpm.log").read_text().count("-e "))

    def test_langues_retirees_avec_francais_et_anglais(self):
        self.etat(["glibc", "glibc-all-langpacks", "glibc-langpack-en", "glibc-langpack-fr"])
        ok, out = self.appel(("glibc-all-langpacks",))
        self.assertTrue(ok, out)
        self.assertEqual(self.installes(), {"glibc", "glibc-langpack-en", "glibc-langpack-fr"})
        self.assertIn(("glibc-all-langpacks",), [g for g, _ in self.m.MENAGE])

    def test_jamais_le_doublon_sans_celui_qui_reste(self):
        """Polices CJK, vim, accélération vidéo : retirés seulement si le remplaçant est installé."""
        for paquet, reste in (("google-noto-sans-cjk-fonts", "google-noto-sans-cjk-vf-fonts"),
                              ("vim-common", "vim-minimal"), ("intel-mediasdk", "intel-vpl-gpu-rt")):
            groupe = next(g for g, _ in self.m.MENAGE if paquet in g)
            with self.subTest(paquet):
                self.etat([paquet])
                ok, out = self.appel(groupe)
                self.assertFalse(ok)
                self.assertIn(f"il manque : {reste}", out)
                self.etat([paquet, reste])
                self.assertTrue(self.appel(groupe)[0])
                self.assertEqual(self.installes(), {reste})

    def test_un_groupe_garde_ne_bloque_pas_les_autres(self):
        # saisie prédictive gardée par un paquet inattendu : ses grosses données aussi, le reste part quand même
        self.etat(["ibus", "ibus-typing-booster", "cldr-emoji-annotation", "unicode-ucd", "inconnu", "cosign"],
                  {"ibus-typing-booster": ["inconnu"], "cldr-emoji-annotation": ["ibus-typing-booster"]})
        with redirect_stdout(io.StringIO()):
            for groupe, why in self.m.MENAGE:
                self.m.menage(groupe, why)
        self.assertEqual(self.installes(), {"ibus", "ibus-typing-booster", "cldr-emoji-annotation", "inconnu"})

    def test_rien_d_installe(self):
        self.etat(["kwin"])
        ok, out = self.appel(("qemu-guest-agent",))
        self.assertTrue(ok)
        self.assertIn("absent", out)
        self.assertEqual(self.installes(), {"kwin"})

    def test_liste_ne_touche_pas_au_vital(self):
        vital = {"kernel", "kernel-core", "glibc", "glibc-langpack-fr", "ibus", "shim-x64", "grub2-efi-x64", "bootc", "rpm-ostree", "ostree", "systemd",
                 "NetworkManager", "pipewire", "cups", "firefox", "nvidia-driver", "mesa-dri-drivers", "kwin",
                 "plasma-workspace", "sddm", "linux-firmware", "flatpak", "podman", "skopeo", "fwupd",
                 # verification des signatures sur le PC, et ce qui remplace un paquet retiré
                 "openssl", "gnupg2", "containers-common", "podman-sequoia", "vim-minimal", "intel-vpl-gpu-rt",
                 "google-noto-sans-cjk-vf-fonts", "libva-intel-media-driver", "git", "git-core"}
        tous = {p for groupe, _ in self.m.MENAGE for p in groupe}
        self.assertEqual(tous & vital, set())
        for groupe, why in self.m.MENAGE:
            self.assertTrue(why.strip(), groupe)


if __name__ == "__main__":
    unittest.main()
