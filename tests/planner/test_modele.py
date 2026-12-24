"""SMOKY PLANNER, le modèle Python gardé pour Campus et la sauvegarde : jamais une perte, même coupé ou écrit à deux.
L'égalité avec l'appli en Rust est prouvée par planner/tests/croise.rs (ancien module complet, données au hasard).
    python3 tests/lancer.py discover -s tests/planner
"""
import importlib.util, json, os, stat, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

LIB = os.environ.get("SMOKY_PLANNER_LIB", str(Path(__file__).resolve().parents[2] / "system/usr/lib/smoky-planner"))
# celui de l'image, sous un autre nom : les autres essais du dossier prennent l'ancien module complet
_spec = importlib.util.spec_from_file_location("modele_installe", Path(LIB) / "smoky_planner/model.py")
m = sys.modules["modele_installe"] = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.f = self.d / "planner.json"
        p = mock.patch.dict(os.environ, SMOKY_PLANNER_DIR=str(self.d))
        p.start()
        self.addCleanup(p.stop)

    def planner(self):
        p = m.Planner()
        p.sources.append(p.new_source("ADE", "https://ade.exemple.fr/cal.ics"))
        for titre, jour in (("TD Allemand", 10), ("CM Maths", 11)):
            p.add_session(title=titre, start=f"2026-12-{jour}T08:00", end=f"2026-12-{jour}T10:00", source=f"ics:{p.sources[0].id}")
        p.save()
        return p

    def titres(self):
        p = m.Planner()
        return sorted(s.title for s in p.sessions), sorted(h.title for h in p.homework)


class Fichier(Base):
    def test_donnees_sur_le_disque_avant_le_renommage(self):
        """Sans fsync, une coupure juste après laisse sur btrfs un fichier vide sous le bon nom."""
        ordre, vrai_fsync, vrai_replace = [], os.fsync, Path.replace
        with mock.patch("os.fsync", lambda fd: (ordre.append("fsync"), vrai_fsync(fd))[1]), \
             mock.patch.object(Path, "replace", lambda s, c: (ordre.append(s.name), vrai_replace(s, c))[1]):
            self.planner()
        self.assertIn("fsync", ordre)
        self.assertLess(ordre.index("fsync"), ordre.index("planner.json.tmp"))

    def test_deux_fichiers_abimes_jamais_ecrases(self):
        self.planner().save()
        self.f.write_text('{"sessions": [{"id": "a", "title": "TD All')
        self.f.with_suffix(".json.bak").write_text("")
        p = m.Planner()
        self.assertEqual(p.sessions, [])
        p.add_homework("Exercices", "Maths", "2026-12-09")
        p.save()
        gardes = [f.read_text() for f in self.d.iterdir() if ".abime" in f.name]
        self.assertTrue(any("TD All" in g for g in gardes), "le fichier abîmé a été écrasé")
        self.assertEqual(len(m.Planner().homework), 1)

    def test_la_bonne_copie_n_est_pas_remplacee_par_le_fichier_abime(self):
        self.planner().save()
        self.f.write_text("{")
        p = m.Planner()
        self.assertEqual(len(p.sessions), 2)                          # relu dans la copie de secours
        p.save()
        self.assertEqual(len(json.loads(self.f.with_suffix(".json.bak").read_text())["sessions"]), 2)

    def test_json_valide_mais_pas_un_emploi_du_temps(self):
        for contenu in ("[]", "null", '{"sessions": 3}', '{"sessions": ["x"]}'):
            self.f.write_text(contenu)
            self.assertEqual(m.Planner().sessions, [], contenu)

    def test_cle_inconnue_ajoutee_par_une_version_plus_recente(self):
        """Retour arrière ostree : l'ancienne version doit s'ouvrir sur le fichier de la nouvelle."""
        self.planner()
        d = json.loads(self.f.read_text())
        d["sessions"][0]["couleur"] = "x"
        self.f.write_text(json.dumps(d))
        self.assertEqual(len(m.Planner().sessions), 2)

    def test_fichier_lisible_par_soi_seul(self):
        """Il contient l'adresse privée de l'agenda en ligne (Google, ADE), qui suffit à le lire."""
        self.addCleanup(os.umask, os.umask(0o022))
        self.assertEqual(stat.S_IMODE(self.planner().path.stat().st_mode), 0o600)


class Ensemble(Base):
    def test_deux_ecritures_croisees(self):
        p = m.Planner()
        h = p.add_homework("Lire", "", "2026-12-10")
        p.save()
        x, y = m.Planner(), m.Planner()
        x.add_homework("Exercices", "", "2026-12-09")
        x.get_homework(h.id).done = True
        x.save()
        y.add_homework("Exposé", "", "2026-12-11")
        y.save()
        self.assertEqual(self.titres()[1], ["Exercices", "Exposé", "Lire"])
        self.assertTrue(m.Planner().get_homework(h.id).done)

    def test_supprime_ici_modifie_la_bas(self):
        p = m.Planner()
        s = p.add_session(title="TD", start="2027-01-13T18:00", end="2027-01-13T19:00")
        t = p.add_session(title="CM", start="2027-01-14T18:00", end="2027-01-14T19:00")
        p.save()
        x, y = m.Planner(), m.Planner()
        x.sessions = [z for z in x.sessions if z.id not in (s.id, t.id)]
        x.save()
        y.sessions[0].room = "B12"
        y.save()
        self.assertEqual([(z.title, z.room) for z in m.Planner().sessions], [("TD", "B12")])

    def test_fichier_abime_pendant_que_la_fenetre_est_ouverte(self):
        """La bonne copie .bak était remplacée par le fichier vide."""
        p = m.Planner()
        p.add_homework("Lire")
        p.save()
        p.save()
        copie = self.f.with_suffix(".json.bak").read_text()
        self.f.write_text("")
        p.add_homework("Exposé")
        p.save()
        self.assertEqual(self.f.with_suffix(".json.bak").read_text(), copie)
        self.assertEqual(self.titres()[1], ["Exposé", "Lire"])


class Coupure(Base):
    def test_avant_chaque_appel(self):
        for panne in ("coupure", "plein"):
            k = 0
            while True:
                k += 1
                for f in self.d.iterdir():
                    f.unlink()
                p = m.Planner()
                p.add_homework("Lire")
                p.save()
                p.save()
                p.add_homework("Exposé")
                pid = os.fork()
                if not pid:
                    reste = [k]

                    def pannes(vrai):
                        def g(*x, **kw):
                            reste[0] -= 1
                            if not reste[0]:
                                if panne == "coupure":
                                    os._exit(77)
                                raise OSError(28, "Aucun espace disponible")
                            return vrai(*x, **kw)
                        return g
                    for o, n in ((os, "replace"), (os, "rename"), (os, "fsync"), (os, "open"), (Path, "replace")):
                        setattr(o, n, pannes(getattr(o, n)))
                    try:
                        p.save()
                        os._exit(0)
                    except OSError:
                        os._exit(77)
                code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                q = m.Planner()
                self.assertFalse(q.perdu)
                self.assertIn([h.title for h in q.homework], (["Lire"], ["Lire", "Exposé"]), f"{panne} avant l'appel {k}")
                if code == 0:
                    break
            self.assertGreater(k, 3)


if __name__ == "__main__":
    unittest.main()
