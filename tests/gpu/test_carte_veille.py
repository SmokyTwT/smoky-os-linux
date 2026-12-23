"""smokyctl carte (barre du haut, panneau Énergie ; script Python « stats » avant la v1.23) ne réveille jamais une carte NVIDIA endormie (v1.06).

Mesuré sur le Z13 le 20 déc. : en BEAST sans XG Mobile, la RTX 3050 Ti restait en D0 au repos (P8, 4,4 W) parce que la
barre et le panneau lançaient nvidia-smi toutes les 3 à 10 s. Faux /sys et faux nvidia-smi qui note ses arguments.
    python3 -m unittest discover -s tests/gpu
"""
import json, os, shutil, subprocess, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_construits = [HERE.parents[1] / "smokyd/target" / p / "smokyctl" for p in ("debug", "release")]
SMOKYCTL = os.environ.get("SMOKY_CTL") or max((str(p) for p in _construits if p.is_file()), default=None,
                                              key=os.path.getmtime) or shutil.which("smokyctl")
XML = """<?xml version="1.0"?><nvidia_smi_log><gpu id="00000000:01:00.0">
<product_name>NVIDIA GeForce RTX 3050 Ti Laptop GPU</product_name><temperature><gpu_temp>61 C</gpu_temp></temperature>
<gpu_power_readings><power_draw>9.50 W</power_draw></gpu_power_readings><clocks><graphics_clock>1035 MHz</graphics_clock></clocks>
<utilization><gpu_util>3 %</gpu_util></utilization><fb_memory_usage><total>4096 MiB</total><used>12 MiB</used></fb_memory_usage>
<processes></processes></gpu></nvidia_smi_log>"""


@unittest.skipUnless(SMOKYCTL, "smokyctl pas construit (cd smokyd && cargo build)")
class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.pci = self.t / "pci"
        self.journal = self.t / "appels"
        smi = self.t / "nvidia-smi"
        smi.write_text(f"#!/bin/sh\necho \"$*\" >> '{self.journal}'\ncat <<'X'\n{XML}\nX\n")
        smi.chmod(0o755)
        self.env = {**os.environ, "SMOKY_PCI": str(self.pci), "SMOKY_NVIDIA_SMI": str(smi),
                    "XDG_RUNTIME_DIR": str(self.t)}

    def carte(self, nom, vendeur, classe, etat):
        d = self.pci / nom
        (d / "power").mkdir(parents=True)
        (d / "vendor").write_text(vendeur + "\n")
        (d / "class").write_text(classe + "\n")
        if etat is not None:
            (d / "power/runtime_status").write_text(etat + "\n")

    def carte_lue(self):
        r = subprocess.run([SMOKYCTL, "carte"], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)["gpu"]

    def appels(self):
        return self.journal.read_text().splitlines() if self.journal.exists() else []

class Veille(Base):
    def test_carte_endormie_jamais_interrogee(self):
        self.carte("0000:00:02.0", "0x8086", "0x030000", "active")
        self.carte("0000:01:00.0", "0x10de", "0x030200", "suspended")
        self.carte("0000:01:00.1", "0x10de", "0x040300", "active")       # fonction son : pas une carte
        g = self.carte_lue()
        self.assertEqual(self.appels(), [])
        self.assertTrue(g["veille"])
        self.assertEqual(g["procs"], [])

    def test_carte_eveillee_interrogee_seule(self):
        self.carte("0000:01:00.0", "0x10de", "0x030200", "active")
        self.carte("0000:3c:00.0", "0x10de", "0x030000", "suspended")    # l'autre carte dort : on ne la touche pas
        g = self.carte_lue()
        self.assertEqual(self.appels(), ["-q -x -i 00000000:01:00.0"])
        self.assertNotIn("veille", g)
        self.assertEqual(g["name"], "RTX 3050 Ti Laptop GPU")
        self.assertEqual(g["temp"], 61.0)

    def test_sans_gestion_energie_interrogee_comme_avant(self):
        self.carte("0000:01:00.0", "0x10de", "0x030200", None)
        self.carte_lue()
        self.assertEqual(self.appels(), ["-q -x -i 00000000:01:00.0"])

    def test_sans_carte_nvidia(self):
        self.carte("0000:00:02.0", "0x8086", "0x030000", "active")
        self.assertIsNone(self.carte_lue())
        self.assertEqual(self.appels(), [])

    def test_nvidia_smi_absent_ou_fige(self):
        """Pilote figé : abandon au bout de 4 s, la barre n'empile pas des commandes sans fin."""
        self.carte("0000:01:00.0", "0x10de", "0x030200", "active")
        self.env["SMOKY_NVIDIA_SMI"] = "/nulle-part"
        self.assertIsNone(self.carte_lue())
        (self.t / "smoky-carte.json").unlink()
        fige = self.t / "fige"
        fige.write_text("#!/bin/sh\nexec sleep 30\n")
        fige.chmod(0o755)
        self.env["SMOKY_NVIDIA_SMI"] = str(fige)
        t = time.monotonic()
        self.assertIsNone(self.carte_lue())
        self.assertLess(time.monotonic() - t, 8)


class Repos(Base):
    """v1.10 : une carte éveillée mais inoccupée n'est plus réinterrogée toutes les 3 s (elle doit pouvoir dormir)."""

    def vieillir(self, secondes):
        cache = self.t / "smoky-carte.json"
        t = cache.stat().st_mtime - secondes
        os.utime(cache, (t, t))

    def charge(self, pourcent):
        self.env["SMOKY_NVIDIA_SMI"] = str(self.t / "nvidia-smi")
        (self.t / "nvidia-smi").write_text((self.t / "nvidia-smi").read_text().replace("3 %", f"{pourcent} %"))

    def test_au_repos_pas_de_question_avant_30_s(self):
        self.carte("0000:01:00.0", "0x10de", "0x030200", "active")
        self.charge(0)
        self.carte_lue(); self.vieillir(10)
        self.carte_lue()
        self.assertEqual(len(self.appels()), 1, "carte au repos réinterrogée après 10 s")
        self.vieillir(30)
        self.carte_lue()
        self.assertEqual(len(self.appels()), 2)

    def test_en_jeu_suivie_de_pres(self):
        self.carte("0000:01:00.0", "0x10de", "0x030200", "active")
        self.charge(87)
        self.carte_lue(); self.vieillir(3)
        self.assertEqual(self.carte_lue()["util"], 87.0)
        self.assertEqual(len(self.appels()), 2)

    def test_endormie_entre_temps_pas_de_vieille_lecture(self):
        self.carte("0000:01:00.0", "0x10de", "0x030200", "active")
        self.charge(0)
        self.carte_lue()
        (self.pci / "0000:01:00.0/power/runtime_status").write_text("suspended\n")
        self.assertTrue(self.carte_lue()["veille"])
        self.assertEqual(len(self.appels()), 1)


class Pastille(unittest.TestCase):
    def test_barre_affiche_la_veille(self):
        qml = (HERE.parents[1] / "system/usr/share/plasma/plasmoids/org.smoky.mode/contents/ui/main.qml")
        if not qml.exists():
            self.skipTest("sources absentes (test lancé dans l'image)")
        self.assertIn('gpu.veille ? "GPU en veille"', qml.read_text())


if __name__ == "__main__":
    unittest.main()
