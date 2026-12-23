"""Base « maison » : correctifs de Fedora sans toucher au noyau ni au pilote, ensemble cohérent, publiée une fois par recette.

Faux rpm, dnf5 et podman : ces tests prouvent les décisions (refuser, réutiliser, construire), pas les paquets réels.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
MAJ = DEPOT / "build/base/maj-paquets.sh"
SAIN = {"kernel-core": "7.2.15", "nvidia-driver": "620.70.06", "nvidia-driver-libs": "620.70.06", "kmod-nvidia": "620.70.06",
        "qt6-qtbase": "6.11.3", "qt6-qtdeclarative": "6.11.3", "qt6-qtwayland": "6.11.3", "python3-pyside6": "6.11.2",
        "kwin": "6.8.4", "plasma-workspace": "6.8.4", "plasma-desktop": "6.8.4", "libplasma": "6.8.4",
        "kscreenlocker": "6.8.4", "firefox": "146.0", "openssl-libs": "3.5.9", "glibc": "2.43", "systemd": "259.10"}

SUBS = "etc/selinux/targeted/contexts/files/file_contexts.subs_dist"
# {fichier: (texte dans la base, texte du paquet mis à jour)}
ADAPTES = {SUBS: ("# /var/home            /home\n/home /var/home\n", "/var/home            /home\n"),
           "usr/lib/os-release": ("NAME=Kinoite\nVERSION=44.20261107.0\n", "NAME=Fedora\n"),
           "usr/lib/python3.14/__pycache__/x.cpython-314.pyc": ("ancien", "neuf")}

RPM = r"""#!/usr/bin/python3
import json, sys
from pathlib import Path
ici = Path(__file__).resolve().parents[1]
PAQUET = json.loads((ici / "paquet.json").read_text())
base = json.loads((ici / "paquets.json").read_text())
a = sys.argv[1:]
if a[0] == "-Va":
    if (ici / "usr/bin/chsh").exists() is False: print("missing     /usr/bin/chsh")
    for f in json.loads((ici / "adaptes.json").read_text()):                # adapté = différent du texte du paquet
        if (ici / f).read_text() != PAQUET.get(f, "paquet"): print(f"S.5....T.    /{f}")
    sys.exit(1)
if a[0] == "-qa":
    print("\n".join(f"{n}-{v}-1.fc44.x86_64" for n, v in base.items())); sys.exit(0)
nom, v = a[-1], base.get(a[-1])
if v is None:
    print(f"package {nom} is not installed"); sys.exit(1)
for x in v.split("+"):                       # « a+b » : deux versions installées
    if "--qf" not in a: print(f"{nom}-{x}-200.fc44.x86_64")
    elif "RELEASE" in a[a.index("--qf") + 1]: print(f"{x}-200.fc44.x86_64", end="")
    else: print(x)
"""
DNF = r"""#!/usr/bin/python3
import json, os, sys
from pathlib import Path
ici = Path(__file__).resolve().parents[1]
with open(ici / "dnf.log", "a") as f: f.write(json.dumps(sys.argv[1:]) + "\n")
if "upgrade" in sys.argv:
    if os.environ.get("PANNE"): sys.exit(1)
    p = json.loads((ici / "paquets.json").read_text()); p.update(json.loads(os.environ.get("APRES", "{}")))
    (ici / "paquets.json").write_text(json.dumps(p))
    for f, texte in json.loads((ici / "paquet.json").read_text()).items(): (ici / f).write_text(texte)
    (ici / "usr/bin/chsh").touch()                                      # le paquet mis à jour remet ses fichiers
    (ici / "usr/lib/systemd/system/flatpak-add-fedora-repos.service").write_text("fedora")
if "check-upgrade" in sys.argv: sys.exit(int(os.environ.get("RESTE", "0")))
"""
MATCHPATHCON = """#!/bin/bash
grep -q '^/var/home' "$(dirname "$0")/../etc/selinux/targeted/contexts/files/file_contexts.subs_dist" 2>/dev/null && echo default_t || echo user_home_dir_t
[[ -z $CONTEXTES_CHANGES ]] || grep -c upgrade "$(dirname "$0")/../dnf.log" 2>/dev/null
exit 0
"""
PYTHON = """#!/bin/bash
if [[ $1 == -c ]]; then [[ -z $PYSIDE_CASSE ]] || exit 1; echo "${PYSIDE:-6.11.2 6.11.3}"; else exec /usr/bin/env -S PATH=/usr/local/bin:/usr/bin:/bin python3 "$@"; fi
"""


@unittest.skipUnless(MAJ.exists(), "dépôt absent (tests lancés dans l'image)")
class MiseAJour(unittest.TestCase):
    def lancer(self, action="installer", paquets=None, adaptes=ADAPTES, **env):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        d = Path(d.name)
        for x in ("bin", "usr/bin", "usr/lib/systemd/system"):
            (d / x).mkdir(parents=True)
        for nom, texte in (("rpm", RPM), ("dnf5", DNF), ("python3", PYTHON),
                           ("matchpathcon", MATCHPATHCON)):
            (d / "bin" / nom).write_text(texte.replace("#!/usr/bin/python3", "#!" + shutil.which("python3")))
            (d / "bin" / nom).chmod(0o755)
        for f, (base, _) in adaptes.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(base)
        (d / "adaptes.json").write_text(json.dumps(list(adaptes)))
        (d / "paquet.json").write_text(json.dumps({f: p for f, (_, p) in adaptes.items()}))
        (d / "etc/selinux").mkdir(parents=True, exist_ok=True)
        (d / "etc/selinux/semanage.conf").write_text("module-store = direct\n\nstore-root=/etc/selinux\n")
        (d / "var/lib/selinux/targeted").mkdir(parents=True)
        (d / "paquets.json").write_text(json.dumps({k: v for k, v in (SAIN | (paquets or {})).items() if v}))
        (d / "usr/lib/systemd/system/flatpak-add-fedora-repos.service").write_text("flathub")
        r = subprocess.run(["bash", str(MAJ), action], capture_output=True, text=True,
                           env={"PATH": f"{d}/bin:/usr/local/bin:/usr/bin:/bin", "SMOKY_RACINE": str(d), "BASE": "ghcr.io/x@sha256:1",
                                "RENOUVELEE": "2026-12-23"} | {k: json.dumps(v) if isinstance(v, dict) else v for k, v in env.items()})
        return r, d

    def refuse(self, motif, *a, **k):
        r, d = self.lancer(*a, **k)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stderr, motif)
        self.assertFalse((d / "usr/share/smoky/base.json").exists())

    def test_correctifs_appliques_et_versions_relevees(self):
        r, d = self.lancer(APRES={"firefox": "147.0"})
        self.assertEqual(r.returncode, 0, r.stderr)
        bilan = json.loads((d / "usr/share/smoky/base.json").read_text())
        self.assertEqual((bilan["firefox"], bilan["renouvelee"], bilan["noyau"]), ("147.0", "2026-12-23", "7.2.15-200.fc44.x86_64"))
        self.assertIn("firefox-147.0", (d / "usr/share/smoky/base-paquets.txt").read_text())
        # adaptations d'Universal Blue gardées
        self.assertEqual((d / "usr/lib/systemd/system/flatpak-add-fedora-repos.service").read_text(), "flathub")
        self.assertFalse((d / "usr/bin/chsh").exists())

    def test_adaptations_ostree_gardees(self):
        """Vu dans la CI le 23 déc. : le paquet selinux-policy remettait « /var/home /home » à l'envers."""
        r, d = self.lancer()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for f in (SUBS, "usr/lib/os-release"):
            self.assertEqual((d / f).read_text(), ADAPTES[f][0])
        self.assertFalse((d / "var/lib/selinux").exists())

    def test_adaptation_inconnue_perdue_arrete(self):
        self.refuse("adapté par la base et revenu.*usr/lib/autre.conf", adaptes=ADAPTES | {"usr/lib/autre.conf": ("ublue", "fedora")})

    def test_base_sans_la_regle_de_var_home(self):
        self.refuse("étiquettes SELinux de /var/home", adaptes={SUBS: ("/var/home   /home\n", "/var/home   /home\n")})

    def test_etiquettes_differentes_apres_la_mise_a_jour(self):
        self.refuse("étiquettes SELinux changées", CONTEXTES_CHANGES="1")

    def test_jamais_noyau_pilote_ni_chaine_de_demarrage(self):
        _, d = self.lancer()
        appels = [json.loads(x) for x in (d / "dnf.log").read_text().splitlines()]
        self.assertTrue(any("upgrade" in a for a in appels))
        for a in appels:
            exclus = next(x for x in a if x.startswith("--exclude=")).removeprefix("--exclude=").split(",")
            for p in ("kernel", "kernel-core", "kernel-modules*", "kmod-*", "nvidia-driver*", "shim*", "grub2*", "bootupd"):
                self.assertIn(p, exclus)
            self.assertIn("--setopt=*.skip_if_unavailable=false", a)

    def test_depot_injoignable(self):
        self.refuse("mise à jour impossible", PANNE="1")

    def test_correctif_essentiel_en_attente(self):
        self.refuse("correctifs non appliqués", RESTE="100")

    def test_noyau_ou_pilote_change(self):
        self.refuse("le noyau a changé", APRES={"kernel-core": "7.2.15+7.3.10"})
        self.refuse("le pilote NVIDIA a changé", APRES={"nvidia-driver": "625.10"})

    def test_qt_et_pyside_doivent_se_suivre(self):
        self.refuse("Qt incohérent : python3-pyside6 en 6.11, qt6-qtbase en 6.12", APRES={
            "qt6-qtbase": "6.12.0", "qt6-qtdeclarative": "6.12.0", "qt6-qtwayland": "6.12.0"})
        self.refuse("PySide6 ne se charge plus", PYSIDE_CASSE="1")
        self.refuse("PySide6 fait pour Qt 6.11.2, Qt installé 6.12.0", PYSIDE="6.11.2 6.12.0")

    def test_plasma_a_moitie_a_jour(self):
        self.refuse("Plasma incohérent : plasma-workspace en 6.8.4, kwin en 6.8.5", APRES={"kwin": "6.8.5"})
        self.refuse("Plasma incohérent", action="verifier", paquets={"plasma-workspace": "6.8.5"})      # même contrôle en fin de build.sh

    def test_pilote_et_module_de_versions_differentes(self):
        self.refuse("kmod-nvidia en 625.10, nvidia-driver en 620.70.06", action="verifier", paquets={"kmod-nvidia": "625.10"})
        self.refuse("nvidia-driver-libs en", action="verifier", paquets={"nvidia-driver-libs": "620.70.06+625.10"})

    def test_sans_pilote_nvidia(self):
        r, _ = self.lancer(paquets=dict.fromkeys(("nvidia-driver", "nvidia-driver-libs", "kmod-nvidia")))
        self.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless((DEPOT / "build/maison.sh").exists(), "dépôt absent (tests lancés dans l'image)")
class Maison(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        (self.d / "build").mkdir()
        shutil.copy(DEPOT / "build/maison.sh", self.d / "build")
        shutil.copytree(DEPOT / "build/base", self.d / "build/base")
        shutil.copy(DEPOT / "Containerfile.base", self.d)
        (self.d / "bin").mkdir()
        (self.d / "bin/sleep").write_text("#!/bin/bash\n")
        (self.d / "bin/podman").write_text(f"""#!/bin/bash
echo "$*" >> {self.d}/podman.log
case "$1" in
  pull) if [[ $3 == *smoky-os-linux:* ]]; then echo "Error: $MAISON_REPOND" >&2; [[ -z "$MAISON_REPOND" ]]
        else [[ -z "$SOURCE_CASSEE" ]]; fi ;;
  push) echo sha256:abc > "$3" ;;
  image) echo sha256:def ;;
esac
""")
        for f in (self.d / "bin").iterdir():
            f.chmod(0o755)

    def maison(self, action, **env):
        r = subprocess.run(["bash", str(self.d / "build/maison.sh"), action], capture_output=True, text=True, env={
            "PATH": f"{self.d}/bin:/usr/bin:/bin", "PODMAN": "podman", "IMAGE": "ghcr.io/smokytwt/smoky-os-linux",
            "GITHUB_ENV": str(self.d / "env"), "FICHIER_DIGEST": str(self.d / "digest")} | env)
        lire = lambda n: (self.d / n).read_text() if (self.d / n).exists() else ""
        return r, lire("env"), lire("podman.log")

    def test_etiquette_suit_la_recette(self):
        a = self.maison("etiquette")[0].stdout
        self.assertRegex(a, r"^base-[0-9a-f]{12}\n$")
        self.assertEqual(self.maison("etiquette")[0].stdout, a)
        f = self.d / "Containerfile.base"
        f.write_text(re.sub(r"(?m)^ARG RENOUVELEE=.*", "ARG RENOUVELEE=2027-01-20", f.read_text()))      # renouvellement
        b = self.maison("etiquette")[0].stdout
        self.assertNotEqual(a, b)
        with (self.d / "build/base/maj-paquets.sh").open("a") as g:
            g.write("# autre\n")
        self.assertNotEqual(self.maison("etiquette")[0].stdout, b)

    def test_reutilisee_si_deja_publiee(self):
        r, env, _ = self.maison("chercher")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("MAISON_ETAT=publiee\nMAISON_DIGEST=sha256:def", env)

    def test_a_construire_seulement_si_le_registre_dit_absente(self):
        r, env, _ = self.maison("chercher", MAISON_REPOND="reading manifest: manifest unknown")
        self.assertEqual((r.returncode, "MAISON_ETAT=absente" in env), (0, True), r.stdout)

    def test_registre_injoignable(self):
        r, env, journal = self.maison("chercher", MAISON_REPOND="dial tcp: i/o timeout")
        self.assertEqual((r.returncode, env), (1, ""))
        self.assertIn("Registre injoignable", r.stdout)
        self.assertEqual(journal.count("pull"), 3)

    def test_source_injoignable_ou_non_figee(self):
        r, _, journal = self.maison("construire", SOURCE_CASSEE="1")
        self.assertEqual((r.returncode, "build" in journal.split()), (1, False))
        f = self.d / "Containerfile.base"
        f.write_text(re.sub(r"(?m)^ARG BASE=.*", "ARG BASE=ghcr.io/blue-build/base:latest", f.read_text()))
        r, _, _ = self.maison("construire")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Source non figée ou d'une autre clé", r.stdout)

    def test_jamais_latest_ni_test(self):
        for prefixe in ("latest", "test", "base:latest", ""):
            r, _, journal = self.maison("construire", PREFIXE=prefixe) if prefixe else self.maison("etiquette", PREFIXE="x")
            self.assertEqual((r.returncode, journal), (1, ""), prefixe)
        r, _, journal = self.maison("construire")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        envois = [l.split()[-1] for l in journal.splitlines() if l.startswith("push")]
        self.assertEqual(len(envois), 1)
        self.assertRegex(envois[0], r"^docker://ghcr\.io/smokytwt/smoky-os-linux:base-[0-9a-f]{12}$")


if __name__ == "__main__":
    unittest.main()
