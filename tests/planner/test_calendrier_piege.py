"""SMOKY PLANNER : calendrier piégé ou démesuré (v1.20). Un .ics de quelques Mo figeait Planner et le service de rappels
(un cœur à 100 %, aussi sur batterie), ou les arrêtait à chaque relance.
    python3 -m unittest discover -s tests/planner
"""
import os, stat, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
sys.path.insert(0, LIB)
from smoky_planner import ics, model as m, reminders as r


def cal(*lignes, n=1):
    ev = "\n".join(["BEGIN:VEVENT", "DTSTART:20261207T080000", "DTEND:20261207T100000", *lignes, "END:VEVENT"])
    return "BEGIN:VCALENDAR\n" + "\n".join([ev] * n) + "\nEND:VCALENDAR\n"


class Piege(unittest.TestCase):
    def borne(self, code, secondes=20):
        """Exécute `code` à part : avant correction il ne finissait pas (ou remplissait la mémoire)."""
        essai = ("import resource; resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))\n"
                 "from smoky_planner import ics, model as m\nfrom test_calendrier_piege import cal\n") + code
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([LIB, str(Path(__file__).parent)]), PYTHONDONTWRITEBYTECODE="1")
        try:
            p = subprocess.run([sys.executable, "-c", essai], env=env, capture_output=True, text=True, timeout=secondes)
        except subprocess.TimeoutExpired:
            self.fail(f"toujours pas fini après {secondes} s")
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        return p.stdout.strip()

    def test_lignes_repliees_sans_fin(self):
        self.assertEqual(self.borne("print(len(ics.parse(cal('DESCRIPTION:' + 'a' * 3_000_000 + '\\n a' * 2_000_000))))"), "1")

    def test_repetition_sans_fin(self):
        code = ("try: ics.parse(cal('RRULE:FREQ=DAILY;COUNT=999999999;UNTIL=99991231', n=1000))\n"
                "except ValueError as e: print(e)")
        self.assertIn("trop gros", self.borne(code))

    def test_fiche_d_une_seance_repetee_jusqu_en_9999(self):
        """L'ouvrir calculait 416 000 semaines puis levait OverflowError."""
        p = m.Planner(Path("/nexiste/pas/planner.json"))
        p.import_events(p.new_source("x"), ics.parse(cal("RRULE:FREQ=WEEKLY;UNTIL=99991231")))
        self.assertEqual(p.chevauchements(p.sessions[0]), [])
        self.assertLess(p.sessions[0].weekly_until, "2037")

    def test_textes_bornes_et_sans_caractere_de_controle(self):
        s = ics.parse(cal("SUMMARY:TD\x00 Ma\x1bths" + "x" * 100_000, "DESCRIPTION:a\\nb\\, c\td" + "y" * 100_000))[0]
        self.assertTrue(s["title"].startswith("TD Maths"))
        self.assertLessEqual(len(s["title"]), 500)
        self.assertTrue(s["notes"].startswith("a\nb, c\td"))
        self.assertLessEqual(len(s["notes"]), 20_000)

    def test_calendrier_trop_gros_refuse(self):
        with self.assertRaisesRegex(ValueError, "trop gros"):
            ics.parse("BEGIN:VCALENDAR\n" + "X" * ics.TAILLE_MAX)

    def test_vrai_emploi_du_temps_inchange(self):
        """Une année chargée : tout passe, texte compris."""
        ev = ics.parse(cal("SUMMARY:CM Analyse", "LOCATION:Amphi A", "UID:42", "DESCRIPTION:Groupe 1\\nDUPONT Jean", n=2000))
        self.assertEqual(len(ev), 2000)
        self.assertEqual((ev[0]["title"], ev[0]["room"], ev[0]["uid"], ev[0]["teacher"]), ("CM Analyse", "Amphi A", "42", "DUPONT Jean"))
        ev = ics.parse(cal("SUMMARY:Club", "RRULE:FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20280630T000000"))
        self.assertGreater(len(ev), 150)

    def test_rappel_au_titre_illisible(self):
        """Titre déjà enregistré avec un caractère nul : subprocess lève ValueError, le service s'arrêtait en boucle."""
        with mock.patch.object(r.subprocess, "run", side_effect=ValueError("embedded null byte")):
            r.notify("Dans 5 min : TD\0", "")

    def test_fichier_lisible_par_soi_seul(self):
        """Il contient l'adresse privée de l'agenda en ligne (Google, ADE), qui suffit à le lire."""
        ancien = os.umask(0o022)
        self.addCleanup(os.umask, ancien)
        with tempfile.TemporaryDirectory() as t:
            p = m.Planner(Path(t) / "planner.json")
            p.new_source("Google", "https://calendar.example/private-abc/basic.ics")
            p.save()
            self.assertEqual(stat.S_IMODE(p.path.stat().st_mode), 0o600)

    def test_tout_change_dans_un_calendrier_enorme(self):
        """20 000 séances remplacées d'un coup : la comparaison (carré du nombre) figeait la fenêtre et les rappels."""
        code = ("from smoky_planner import changements as c\nfrom datetime import datetime, timedelta\n"
                "h = timedelta(hours=1); t = datetime(2026, 12, 7)\n"
                "f = lambda k: [c.Seance(f'{k}{i}', f'{k}{i}', t + i * h / 20, t + i * h / 20 + h, 'A') for i in range(20_000)]\n"
                "print(len(c.messages(c.comparer(f('a'), f('b')))))")
        self.assertEqual(self.borne(code), "0")


if __name__ == "__main__":
    unittest.main()
