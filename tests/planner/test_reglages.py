"""SMOKY PLANNER v1.15 : délai du rappel au choix, notes d'un cours dans sa fiche, modification d'un devoir.
Aucune clé nouvelle dans planner.json (« reminder_minutes », « notes », « title/course/due » y étaient déjà) : une
version plus ancienne relit et réécrit tout sans rien perdre (testé avec les classes de la v1.11, test_devoirs.py).
    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests/planner
"""
import json, os, re, shutil, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
LIB = os.environ.get("SMOKY_PLANNER_LIB", str(ICI.parents[1] / "system/usr/lib/smoky-planner"))
sys.path[:0] = [LIB, str(ICI)]
from smoky_planner import ics, model as m, reminders as r  # noqa: E402
import test_ergonomie as erg  # noqa: E402  (fenêtre ouverte aux largeurs du Z13, détecteur partagé)
from test_devoirs import relire_et_reecrire_en_v111  # noqa: E402

NOTES = ("Groupe L1-INFO-A2\nM. BERNARD Paul\n<b>Apporter la blouse</b> & le polycopié\n"
         "Visio : https://univ-exemple.fr/salle/B012?groupe=A2&jeton=" + "x" * 90 + "\n"
         + "\n".join(f"Séance {i} : lire le chapitre {i} avant de venir." for i in range(1, 15)))


def semaine_avec_notes(d):
    erg.semaine_chargee(d)
    p = m.Planner(Path(d) / "planner.json")
    p.sessions[2].notes = NOTES
    p.save()


class Base(unittest.TestCase):
    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtGui import QGuiApplication
        self.app = QGuiApplication.instance() or QGuiApplication([])
        from smoky_planner import app as a
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.avant = {k: os.environ.get(k) for k in ("SMOKY_PLANNER_NOW", "SMOKY_PLANNER_DIR")}
        os.environ.update(SMOKY_PLANNER_NOW="2026-12-15T09:00", SMOKY_PLANNER_DIR=str(self.d))
        self.p = m.Planner()
        self.td = self.p.add_session(title="TD Allemand", start="2026-12-15T10:15", end="2026-12-15T12:15",
                                     weekly_until="2027-01-19", notes=NOTES)
        self.h = self.p.add_homework("Exercices 3 à 7", "TD Allemand", "2026-12-16")
        self.p.save()
        self.b = a.Backend(self.p)
        # notifications retenues au lieu d'être envoyées
        self.notifs = []
        self.notify, r.notify = r.notify, lambda titre, *_: self.notifs.append(titre)

    def tearDown(self):
        r.notify = self.notify
        for k, v in self.avant.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.tmp.cleanup()

    def relu(self):
        return m.Planner(self.p.path)


class DelaiRappel(Base):
    def rappels_entre(self, delai):
        """Minutes avant le cours de 10 h 15 où le rappel part, en regardant chaque minute de 9 h à 10 h 15."""
        self.b.setReminder(delai)
        p, sent, out = self.relu(), {}, []
        for minute in range(0, 76):
            os.environ["SMOKY_PLANNER_NOW"] = f"2026-12-15T{9 + minute // 60:02d}:{minute % 60:02d}"
            if r.check(p, sent):
                out.append(75 - minute)
        return out

    def test_chaque_delai_propose(self):
        self.assertEqual(self.b.reminderChoices, [0, 5, 10, 15, 30, 60])
        self.assertEqual(self.b.reminderMinutes, 15)                      # valeur de départ inchangée
        for delai in (5, 10, 15, 30, 60):
            self.assertEqual(self.rappels_entre(delai), [delai], delai)   # une seule fois, à l'heure dite
        self.assertEqual(self.rappels_entre(0), [])                       # aucun

    def test_enregistre_annonce_et_refuse_le_reste(self):
        self.b.setReminder(30)
        self.assertEqual((self.relu().reminder_minutes, self.b.message), (30, "Rappel 30 min avant chaque cours"))
        self.b.setReminder(7)                                             # pas proposé
        self.assertEqual(self.relu().reminder_minutes, 30)
        self.b.setReminder(0)
        self.assertEqual((self.relu().reminder_minutes, self.b.message), (0, "Plus de rappel avant les cours"))

    def test_sans_rappel_le_partiel_et_les_devoirs_restent_annonces(self):
        self.p.add_session(title="Partiel Allemand", start="2026-12-16T09:00", end="2026-12-16T11:00")
        self.b.setReminder(0)
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T18:30"
        r.check(self.relu(), {})
        self.assertEqual(self.notifs, ["Demain : Partiel Allemand", "Pour demain : 1 devoir"])
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-16T08:50"
        self.assertEqual([k for k in r.check(self.relu(), {}) if k.startswith("cours:")], [])

    def test_delai_raccourci_apres_un_premier_rappel(self):
        sent = {}
        self.b.setReminder(60)
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T09:20"
        self.assertEqual(len(r.check(self.relu(), sent)), 1)
        self.b.setReminder(5)                                             # rappelé 55 min avant, il en veut un à 5 min
        self.assertEqual(r.check(self.relu(), sent), [])
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T10:11"
        self.assertEqual(len(r.check(self.relu(), sent)), 1)
        self.assertEqual(r.check(self.relu(), sent), [])

    def test_service_en_marche_prend_le_nouveau_delai_sans_relance_ni_reveil_de_plus(self):
        """La boucle du service tourne (une seule fois lancée) ; l'appli change le délai entre deux passages."""
        os.environ["SMOKY_PLANNER_NOW"] = "2026-12-15T09:50"               # 25 min avant : rien avec 15 min
        pauses, lectures, test = [], [], self

        class Fini(Exception):
            pass

        class PlannerCompte(m.Planner):
            def load(self):
                lectures.append(1)
                super().load()

        class Horloge:
            time = staticmethod(lambda: 0.0)

            @staticmethod
            def sleep(s):
                pauses.append((s, len(lectures), list(test.notifs)))
                if len(pauses) == 3:
                    test.b.setReminder(30)
                if len(pauses) == 5:
                    raise Fini

        # état des rappels : dossier de l'essai (SMOKY_PLANNER_DIR)
        vraie_horloge, vrai_planner = r.time, m.Planner
        r.time, m.Planner = Horloge, PlannerCompte
        try:
            with self.assertRaises(Fini):
                r.main()
        finally:
            r.time, m.Planner = vraie_horloge, vrai_planner
        self.assertEqual({round(s) for s, _, _ in pauses}, {60})           # un réveil par minute, pas un de plus
        self.assertEqual([n for _, n, _ in pauses], [1, 1, 1, 2, 2])       # fichier relu une fois, au changement
        self.assertEqual(pauses[2][2], [])
        self.assertEqual(pauses[3][2], ["Dans 25 min : TD Allemand"])      # dès le passage suivant
        self.assertEqual(pauses[4][2], pauses[3][2])                       # et une seule fois


class Notes(Base):
    def test_description_ade_jusqu_a_la_fiche(self):
        texte = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:a\nDTSTART:20261216T080000\nDTEND:20261216T100000\nSUMMARY:CM Droit\n"
                 "DESCRIPTION:\\n\\nL1 Groupe 2\\nMARTIN Zoé\\nhttps://univ-exemple.fr/a?b=1\\, salle\\n\\n\nEND:VEVENT\nEND:VCALENDAR\n")
        self.p.import_events(self.p.new_source("ADE"), ics.parse(texte))
        ev = next(e for e in self.b.events if e["title"] == "CM Droit")
        self.assertEqual(ev["notes"], "L1 Groupe 2\nMARTIN Zoé\nhttps://univ-exemple.fr/a?b=1, salle")

    def test_modifier_le_cours_garde_ses_notes(self):
        i = self.b.sessionInfo(self.td.id)
        self.assertTrue(self.b.saveSession({**i, "room": "C12", "date": self.b.dateFor(self.td.id, 1)}))
        self.assertEqual((self.relu().sessions[0].room, self.relu().sessions[0].notes), ("C12", NOTES))


class ModifierDevoir(Base):
    def test_titre_date_et_cours(self):
        self.assertEqual(self.b.homeworkInfo(self.h.id), {"id": self.h.id, "title": "Exercices 3 à 7",
                                                          "course": "TD Allemand", "due": "2026-12-16"})
        self.h.done = True
        self.assertTrue(self.b.updateHomework(self.h.id, "  Exercices 3 à 9 ", "CM Maths", "2026-12-18"))
        self.assertEqual(self.b.message, "« Exercices 3 à 9 » modifié")
        h, = self.relu().homework                                          # même devoir, pas un deuxième
        self.assertEqual((h.id, h.title, h.course, h.due, h.done),
                         (self.h.id, "Exercices 3 à 9", "CM Maths", "2026-12-18", True))

    def test_heure_limite_gardee_et_sans_date(self):
        self.h.due = "2026-12-16T18:00"
        self.assertEqual(self.b.homeworkInfo(self.h.id)["due"], "2026-12-16")
        self.b.updateHomework(self.h.id, "Exercices", "", "2026-12-17")
        self.assertEqual(self.relu().homework[0].due, "2026-12-17T18:00")
        self.b.updateHomework(self.h.id, "Exercices", "", "")
        self.assertEqual((self.relu().homework[0].due, self.b.homework[0]["due"]), ("", ""))
        self.b.updateHomework(self.h.id, "Exercices", "", "2026-12-17")
        self.assertEqual(self.relu().homework[0].due, "2026-12-17")

    def test_titre_vide_refuse_et_devoir_disparu(self):
        avant = self.p.path.read_bytes()
        self.assertFalse(self.b.updateHomework(self.h.id, "   ", "", "2026-12-18"))
        self.assertEqual(self.b.message, "Donne un nom au devoir.")
        self.assertTrue(self.b.updateHomework("inconnu", "X", "", ""))     # la fiche se ferme, avec un message
        self.assertEqual(self.b.message, "Ce devoir n'existe plus.")
        self.assertEqual(self.b.homeworkInfo("inconnu"), {})
        self.assertEqual(self.p.path.read_bytes(), avant)                  # rien d'écrit

    def test_changer_la_date_au_doigt(self):
        s = self.b.shiftDate
        self.assertEqual(s("2026-12-16", 7), "2026-12-23")
        self.assertEqual(s("2026-12-16", -7), "2026-12-15")                # pas avant aujourd'hui
        self.assertEqual((s("", 1), s("", -1)), ("2026-12-16", "2026-12-15"))
        self.assertEqual((s("2026-12-10", -1), s("2026-12-10", 1)), ("2026-12-10", "2026-12-11"))   # déjà en retard
        self.assertEqual([self.b.dateLabel(x) for x in ("", "2026-12-15", "2026-12-16", "2026-12-10")],
                         ["sans date", "aujourd'hui", "demain", "jeu. 10 déc."])


class RetourArriere(Base):
    def test_la_v111_garde_le_delai_les_notes_et_le_devoir_modifie(self):
        self.b.setReminder(30)
        self.b.updateHomework(self.h.id, "Exercices 3 à 9", "CM Maths", "2026-12-18")
        avant = json.loads(self.p.path.read_text())
        relire_et_reecrire_en_v111(self.p.path)
        self.assertEqual(json.loads(self.p.path.read_text()), avant)       # identique : aucune clé inconnue d'elle
        self.b.setReminder(0)
        relire_et_reecrire_en_v111(self.p.path)
        self.assertEqual(self.relu().reminder_minutes, 0)                  # 0 y veut déjà dire « jamais »
        self.assertTrue(self.p.path.with_suffix(".json.bak").is_file())


class Fenetre(Base):
    def test_sans_defaut_aux_largeurs_du_z13(self):
        """Fiche avec notes (fenêtre la plus basse comprise), devoir à modifier, délais : quatre fenêtres à la fois
        (chacune attend surtout que l'affichage soit posé), pour ne pas allonger la suite."""
        cas = [(etat, largeur, hauteur, police)
               for etat, tailles in (("ficheNotes", ((erg.MINI, 560), (1180, 820))),
                                     ("modifierDevoir", ((erg.MINI, 560), (1180, 820))),
                                     ("choisirRappel", ((erg.MINI, 560), (1180, 820))))
               for largeur, hauteur in tailles for police in ("maquette", "classique")]
        outil = erg.Ergonomie()
        modele = Path(tempfile.mkdtemp(dir=self.d))                        # préparé une fois, copié pour chaque fenêtre
        semaine_avec_notes(modele)

        def ouvrir(c):
            etat, largeur, hauteur, police = c
            return outil.ouvrir(largeur, police, volet=etat != "ficheNotes", sortie=True,
                                donnees=lambda d: shutil.copy(modele / "planner.json", d),
                                SMOKY_PLANNER_OUVRIR=etat, SMOKY_PLANNER_HEIGHT=str(hauteur))

        with ThreadPoolExecutor(4) as pool:
            resultats = list(pool.map(ouvrir, cas))
        for c, (defauts, err) in zip(cas, resultats):
            with self.subTest(etat=c[0], largeur=c[1], hauteur=c[2], police=c[3]):
                self.assertEqual(defauts, [])
                self.assertNotIn("Error", err)
                if c[0] == "ficheNotes":
                    h, contenu = map(int, re.search(r"notes : hauteur=(\d+) contenu=(\d+)", err).groups())
                    self.assertGreaterEqual(h, 60)                         # quelques lignes, et la suite défile
                    self.assertGreater(contenu, h)
                elif c[0] == "modifierDevoir":
                    self.assertIn("devoirTitre : Exercices 3 à 7 du polycopié chapitre 4", err)
                    self.assertIn("devoirCours : TD Algèbre linéaire", err)
                    self.assertIn("devoirDate : pour demain", err)
                else:
                    self.assertEqual(err.count("delai : "), 6)
                    self.assertIn("delai : 15 min actif=True", err)

    def test_au_doigt(self):
        """Vraie fenêtre, vrais clics : délai, puis devoir (date et cours), puis notes en texte brut."""
        self.p.add_session(title="CM Maths", start="2026-12-15T11:15", end="2026-12-15T12:15")
        from PySide6.QtCore import QPointF, Qt, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtTest import QTest
        from smoky_ui import capture
        moteur = QQmlApplicationEngine()
        moteur.addImportPath(next(str(q) for q in (erg.ROOT / "system/usr/lib/smoky-ui/qml", Path("/usr/lib/smoky-ui/qml"))
                                  if (q / "Smoky/qmldir").is_file()))
        moteur.rootContext().setContextProperty("planner", self.b)
        moteur.rootContext().setContextProperty("logoUrl", "")
        moteur.load(QUrl.fromLocalFile(str(Path(LIB) / "smoky_planner/main.qml")))
        fen = capture.fenetre(moteur.rootObjects()[0])

        def trouver(nom, texte=None):
            for _ in range(40):                                            # le temps qu'une fiche s'ouvre
                QTest.qWait(25)
                for it in capture._tous(fen.contentItem()):
                    if (it.objectName() == nom and it.isVisible() and it.width() > 0 and capture._opaque(it)
                            and (texte is None or it.property("text") == texte or it.property("modelData") == texte)):
                        return it
            self.fail(f"introuvable : {nom} {texte or ''}")

        def toucher(nom, texte=None):
            it = trouver(nom, texte)
            QTest.qWait(200)                                               # fin de l'animation d'ouverture
            QTest.mouseClick(fen, Qt.LeftButton, Qt.NoModifier,
                             it.mapToScene(QPointF(it.width() / 2, it.height() / 2)).toPoint())
            QTest.qWait(200)

        def ouverts():
            """Textes affichés : « Nouveau cours » s'ouvrait derrière la liste (le clic traversait jusqu'à la grille)."""
            return {it.property("text") for it in capture._tous(fen.contentItem())
                    if it.inherits("QQuickText") and it.isVisible() and capture._opaque(it)}

        toucher("boutonRappel", "Rappel 15 min")
        toucher("delaiRappel", "30 min")
        self.assertEqual(self.relu().reminder_minutes, 30)
        trouver("boutonRappel", "Rappel 30 min")
        toucher("modifierDevoir")
        toucher("devoirCours")
        toucher("coursPropose", "")                                        # « Aucun cours »
        self.assertNotIn("Nouveau cours", ouverts())
        toucher("devoirPlus7")
        toucher("devoirPlus1")
        trouver("devoirTitre").setProperty("text", "Exercices 3 à 9")
        toucher("devoirEnregistrer")
        h, = self.relu().homework
        self.assertEqual((h.title, h.course, h.due), ("Exercices 3 à 9", "", "2026-12-24"))
        trouver("modifierDevoir")
        # le cours choisi pour le devoir modifié ne va pas dans le formulaire « Nouveau devoir »
        self.assertEqual(trouver("coursDevoir").property("cours"), "")
        toucher("seance")
        notes = trouver("notesCours")
        toucher("notesCours")                                              # toucher les notes n'ouvre rien
        self.assertNotIn("Nouveau cours", ouverts())
        toucher("autreCours")                                              # fiche de l'autre cours, sans notes
        self.assertIn("CM Maths", ouverts())
        self.assertFalse(ouverts() & {"Nouveau cours", "NOTES"})
        toucher("autreCours")
        texte = next(c for c in capture._tous(notes) if c.inherits("QQuickText"))
        self.assertIn("<b>Apporter la blouse</b>", texte.property("text"))
        self.assertGreater(texte.property("lineCount"), 17)                # balise affichée telle quelle, lien replié
        self.assertLessEqual(texte.property("contentWidth"), texte.width())
        toucher("", "Fermer")
        td = trouver("seance")
        while td.property("modelData")["title"] != "TD Allemand":           # à gauche du TD de mardi : lundi, vide
            td = next(i for i in capture._tous(fen.contentItem()) if i.objectName() == "seance" and i is not td)
        QTest.mouseClick(fen, Qt.LeftButton, Qt.NoModifier, td.mapToScene(QPointF(-60, 40)).toPoint())
        QTest.qWait(300)
        self.assertIn("Nouveau cours", ouverts())                          # une case vide ouvre toujours un nouveau cours
        fen.close()
        del moteur


if __name__ == "__main__":
    unittest.main()
