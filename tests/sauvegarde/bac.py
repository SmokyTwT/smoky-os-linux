"""Bac à sable des tests de smoky-sauvegarde : un faux compte dans un dossier temporaire, rempli par les VRAIES applis
(leurs modules d'enregistrement), jamais le vrai HOME."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SYSTEME = ROOT / "system" if (ROOT / "system/usr/lib/smoky-ui").is_dir() else Path("/")     # dépôt, ou image
LIBS = SYSTEME / "usr/lib"
for _a in ("sauvegarde", "notes", "budget", "planner"):
    sys.path.insert(0, str(LIBS / f"smoky-{_a}"))
# Campus (Rust) : l'ancien moteur écrit les mêmes fichiers (campus/tests/croise.rs)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "campus/anciens"))
sys.path.insert(0, str(SYSTEME / "usr/libexec/smoky-helper"))

PDF = b"%PDF-1.4\n" + bytes(range(256)) * 900 + b"\n%%EOF\n"
SECRETS = ("JETONSSO", "JETONMOODLE", "MOTDEPASSENAS", "CLEPERSO", "JETONCOPIE", "JETONCHEMIN")


def executable(p: Path, texte: str) -> Path:
    p.write_text(texte)
    p.chmod(0o755)
    return p


class Bac(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="bac-")
        self.addCleanup(t.cleanup)
        self.d = Path(t.name).resolve()
        self.home = self.d / "home"
        for x in ("home/Documents", "proc", "alim", "medias", "bin"):
            (self.d / x).mkdir(parents=True)
        self.journal = self.d / "journal-systemctl"
        executable(self.d / "bin/systemctl", f'#!/bin/sh\necho "$@" >> "{self.journal}"\nexit ${{FAUX_CODE:-0}}\n')
        for outil in ("notify-send", "secret-tool"):
            executable(self.d / "bin" / outil, f'#!/bin/sh\nprintf "%s|" "$@" >> "{self.d}/{outil}.log"\n')
        self.montages()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SMOKY_", "XDG_"))}
        env.update(HOME=str(self.home), PATH=f"{self.d}/bin:{env['PATH']}", SMOKY_PROC=str(self.d / "proc"),
                   SMOKY_POWER_SUPPLY=str(self.d / "alim"), SMOKY_MOUNTS=str(self.d / "mounts"), SMOKY_MEDIAS=f"{self.d}/medias/",
                   SMOKY_SYSTEMCTL=str(self.d / "bin/systemctl"), SMOKY_BUDGET_TODAY="2026-12-15",
                   PYTHONDONTWRITEBYTECODE="1")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    # -------------------------------------------------------------- décor
    def montages(self, *cles):
        (self.d / "mounts").write_text("/dev/nvme0n1p6 / btrfs rw 0 0\n" + "".join(
            "/dev/sda1 " + str(self.d / "medias" / c).replace(" ", "\\040") + " vfat rw 0 0\n" for c in cles))

    def cle(self, nom="MA CLÉ"):
        p = self.d / "medias" / nom
        p.mkdir(exist_ok=True)
        self.montages(nom)
        return p

    def batterie(self, niveau, secteur):
        for nom, contenu in {"BAT0": {"type": "Battery", "capacity": niveau}, "AC0": {"type": "Mains", "online": int(secteur)},
                             "stylet": {"type": "Battery", "scope": "Device", "capacity": 3}}.items():
            (self.d / "alim" / nom).mkdir(exist_ok=True)
            for k, v in contenu.items():
                (self.d / "alim" / nom / k).write_text(f"{v}\n")

    def appli_ouverte(self, *argv, pid=4242):
        (self.d / f"proc/{pid}").mkdir()
        (self.d / f"proc/{pid}/cmdline").write_bytes("\0".join(argv).encode() + b"\0")

    def remplir(self):
        """De vraies données, écrites par le code de chaque appli."""
        import essais
        from smoky_budget import model as budget
        from smoky_campus import echeances, store
        from smoky_notes import model as notes
        from smoky_planner import model as planner
        # Notes : deux cahiers (traits, formule, page infinie, PDF importé) et un dossier
        nb = notes.Notebook.create("Maths L1 : é & œ")
        nb.pages[0].strokes.append(notes.Stroke("stylo", "#f2f2f4", 2.0, [(10, 10, .5), (30, 42, .8)]))
        nb.pages[0].formulas.append(notes.Formula(r"\int_0^1 x^2", 40, 60))
        nb.add_page(infinite=True).strokes.append(notes.Stroke("surligneur", "#ffcc00", 12.0, [(5, 900, 1), (8, 950, 1)]))
        pdf = self.d / "cours.pdf"
        pdf.write_bytes(PDF)
        nb.import_pdf_file(pdf, 2, replace_blank=False)
        for p in nb.pages:
            p.dirty = True
        nb.save()
        nb.save(only_dirty=False)                         # crée les .bak
        notes.Notebook.create("Physique")
        fo = notes.Folders.load()
        fo.place(nb.path, fo.create("Semestre 1"))
        fo.save()
        self.cahier = nb.path
        # Budget : opérations, comptes, virement, épargne
        b = budget.Budget.load()
        b.add("revenu", 45000, "Bourse", "Décembre", "2026-12-05")
        b.add("depense", 1250, "Courses", "Marché", "2026-12-08")
        livret = b.add_account("Livret A", 10000)
        b.transfer(b.accounts[0].id, livret.id, 5000, "2026-12-09")
        b.add_goal("Vélo", 30000)
        b.save()
        # Planner : un cours à la main (avec un lien Zoom), un devoir, deux emplois du temps suivis dont un à clé
        p = planner.Planner()
        p.add_session(title="Analyse CM", start="2026-12-15T08:00", end="2026-12-15T10:00", room="A12",
                      notes="https://zoom.us/j/123?pwd=lienducours")
        p.homework.append(planner.Homework(id="h1", title="DM 3", course="Analyse", due="2026-12-18"))
        fac = p.new_source("Fac", "https://moodle.fac.fr/calendar/export_execute.php?userid=4&authtoken=CLEPERSO9f8e7d&preset=all")
        ade = p.new_source("ADE", "https://ade.fac.fr/jsp/custom/modules/plannings/anonymous_cal.jsp?resources=12,45&projectId=3")
        p.sources += [fac, ade]
        p.save()
        p.save()
        # Campus : copie hors ligne et échéances ; une connexion en attente et un fichier téléchargé, qui ne sont pas pris
        c = store.Cache()
        c.data.update(site="https://moodle.fac.fr", courses=[{"id": 1, "fullname": "Analyse", "files": [
            {"name": "TD1.pdf", "url": "https://moodle.fac.fr/pluginfile.php/9/TD1.pdf?forcedownload=1&token=JETONCOPIE77"},
            {"name": "TD2.pdf", "url": "https://moodle.fac.fr/tokenpluginfile.php/JETONCHEMIN88/9/TD2.pdf"}]}])
        c.save()
        e = echeances.Echeances()
        store.ecrire_sur(e.path, {"version": 1, "sites": {"https://moodle.fac.fr": {"devoirs": {"7": {"etat": "envoye"}}}}})
        (store.data_dir() / "sso.json").write_text('{"passport": "JETONSSO12"}')
        (store.files_dir() / "Analyse").mkdir(parents=True)
        (store.files_dir() / "Analyse/TD1.pdf").write_bytes(PDF)
        # Réglages : NAS (avec un mot de passe en clair d'une très vieille version), essais, écran, favoris de Fichiers
        nas = self.home / ".config/smoky/nas.json"
        nas.parent.mkdir(parents=True, exist_ok=True)
        nas.write_text(json.dumps({"adresse": "192.168.1.20", "utilisateur": "moi", "paires": [], "mot_de_passe": "MOTDEPASSENAS"}, indent=2))
        nas.chmod(0o600)
        essais.CATALOGUE = SYSTEME / "usr/share/smoky/essais.json"
        essais.marquer("beast", "ok", "SMOKY OS 1.16")
        cfg = self.home / ".config"
        (cfg / "smoky/hz-auto").write_text("non\n")
        (cfg / "smoky/police").write_text("maquette\n")
        (cfg / "smoky-fichiers.json").write_text(json.dumps({"hidden": True, "pins": [str(self.home / "Documents")]}))

    def photo(self, *racines) -> dict:
        """{chemin: contenu} des données, sans ce que la sauvegarde gère elle-même."""
        out = {}
        for r in racines or (self.home,):
            for f in sorted(r.rglob("*")):
                rel = f.relative_to(self.home).as_posix() if f.is_relative_to(self.home) else str(f)
                if f.is_file() and not f.is_symlink() and not any(x in rel for x in ("sauvegarde", "Sauvegardes", ".lock")):
                    out[rel] = f.read_bytes()
        return out

    def cli(self, *args, code=0, **env):
        r = subprocess.run([sys.executable, "-m", "smoky_sauvegarde.app", *args], capture_output=True, text=True, timeout=90,
                           stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": str(LIBS / "smoky-sauvegarde"), **env})
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr
