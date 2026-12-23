"""Faux serveur Moodle pour les tests de SMOKY CAMPUS (mêmes adresses et réponses que Moodle 4.x)."""
import hashlib, json, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "tok123"
PDF = b"%PDF-1.4\n% faux cours\n" + b"x" * 5000


def server_state(base):
    now = int(time.time())
    return {
        "core_webservice_get_site_info": {"userid": 42, "fullname": "Smoky Test", "sitename": "Moodle Test"},
        "core_enrol_get_users_courses": [
            {"id": 7, "fullname": "Automatique L1", "shortname": "AUTO", "lastaccess": now - 100},
            {"id": 9, "fullname": "Allemand", "shortname": "ALL", "lastaccess": now - 5000}],
        "core_course_get_contents:7": [
            {"id": 1, "name": "Semaine 1", "modules": [
                {"id": 11, "name": "Cours chapitre 1", "modname": "resource", "contents": [
                    {"type": "file", "filename": "chapitre1.pdf", "filesize": len(PDF), "timemodified": now,
                     "fileurl": base + "/webservice/pluginfile.php/11/mod_resource/content/0/chapitre1.pdf?forcedownload=1"}]},
                {"id": 12, "name": "TD 1 à rendre", "modname": "assign"},
                {"id": 13, "name": "Site du labo", "modname": "url", "contents": [{"type": "url", "fileurl": "https://example.org"}]}]},
            {"id": 2, "name": "Semaine 2", "modules": [
                # v1.12 « Tout télécharger » : un dossier de deux fichiers, et un fichier hors de la Moodle (refusé)
                {"id": 14, "name": "TD de la semaine 2", "modname": "folder", "contents": [
                    {"type": "file", "filename": f"td{i}.pdf", "filesize": len(PDF), "timemodified": now,
                     "fileurl": base + f"/webservice/pluginfile.php/14/mod_folder/content/0/td{i}.pdf"} for i in (1, 2)]},
                {"id": 15, "name": "Annexe", "modname": "resource", "contents": [
                    {"type": "file", "filename": "annexe.pdf", "filesize": 10, "fileurl": "https://ailleurs.example/annexe.pdf"}]}]}],
        "core_course_get_contents:9": [{"id": 3, "name": "Généralités", "modules": [
            {"id": 21, "name": "Vocabulaire", "modname": "page"}]}],
        "mod_assign_get_assignments": {"courses": [
            {"id": 7, "fullname": "Automatique L1", "assignments": [
                {"id": 501, "cmid": 12, "name": "TD 1 à rendre", "duedate": now + 2 * 86400, "intro": "Exercices 1 à 4"}]},
            {"id": 9, "fullname": "Allemand", "assignments": [
                {"id": 502, "cmid": 22, "name": "Rédaction", "duedate": now + 6 * 86400}]}]},
        "gradereport_user_get_grade_items:7": {"usergrades": [{"courseid": 7, "gradeitems": [
            {"itemname": "Partiel 1", "itemtype": "mod", "gradeformatted": "14,50", "grademax": 20, "percentageformatted": "72,50 %"},
            {"itemname": None, "itemtype": "course", "gradeformatted": "14,50", "grademax": 20}]}]},
        "gradereport_user_get_grade_items:9": {"usergrades": [{"courseid": 9, "gradeitems": []}]},
        # v1.12 : état des dépôts (réponses de Moodle 4.x pour un étudiant)
        "mod_assign_get_submission_status:501": {
            "lastattempt": {"submission": {"id": 1, "status": "draft", "timemodified": now - 3600},
                            "submissionsenabled": True, "canedit": True, "graded": False, "gradingstatus": "notgraded",
                            "extensionduedate": None},
            "warnings": []},
        "mod_assign_get_submission_status:502": {
            "lastattempt": {"submission": {"id": 2, "status": "submitted", "timemodified": now - 7200},
                            "submissionsenabled": True, "canedit": False, "graded": True, "gradingstatus": "graded"},
            "feedback": {"grade": {"grade": "16.00000"}, "gradefordisplay": "<span>16,00</span>&nbsp;/&nbsp;20,00"},
            "warnings": []},
        "core_calendar_get_action_events_by_timesort": {"events": [
            {"id": 77, "name": "Quiz 1 ferme", "activityname": "Quiz 1", "modulename": "quiz", "eventtype": "close",
             "timesort": now + 3 * 86400, "timestart": now + 3 * 86400,
             "course": {"id": 7, "fullname": "Automatique L1", "shortname": "AUTO"},
             "action": {"name": "Faire le test", "url": base + "/mod/quiz/view.php?id=40", "actionable": True},
             "url": base + "/mod/quiz/view.php?id=40"},
            {"id": 78, "name": "TD 1 à rendre est à remettre", "activityname": "TD 1 à rendre", "modulename": "assign",
             "timesort": now + 2 * 86400, "course": {"id": 7, "fullname": "Automatique L1"},
             "action": {"name": "Remettre le travail", "url": base + "/mod/assign/view.php?id=12"}},
            {"id": 79, "name": "Leçon piégée", "activityname": "Leçon piégée", "modulename": "lesson",
             "timesort": now + 9 * 86400, "course": {"id": 9, "fullname": "Allemand"},
             "action": {"name": "Faire la leçon", "url": "file:///etc/passwd"}, "url": "https://ailleurs.example/x"}],
            "firstid": 77, "lastid": 78},
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        base = f"http://127.0.0.1:{self.server.server_port}"
        path = self.path.split("?")[0]
        if path == "/lib/ajax/service-nologin.php":
            return self._json([{"error": False, "data": {"typeoflogin": self.server.typeoflogin, "sitename": "Moodle Test"}}])
        form = dict(urllib.parse.parse_qsl(raw.decode()))
        if path == "/login/token.php":
            if form.get("username") == "etudiant" and form.get("password") == "secret" and form.get("service") == "moodle_mobile_app":
                return self._json({"token": TOKEN})
            return self._json({"error": "Invalid login", "errorcode": "invalidlogin"})
        if path == "/webservice/rest/server.php":
            if form.get("wstoken") != TOKEN:
                return self._json({"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Invalid token"})
            fn = form.get("wsfunction")
            self.server.appels.append(fn)
            if fn in self.server.refus:        # fonction fermée par la Moodle (absente du service mobile)
                return self._json({"exception": "webservice_access_exception", "errorcode": "accessexception",
                                   "message": "Access control exception"})
            if fn in self.server.pannes:
                return self._json({"exception": "dml_read_exception", "errorcode": "dmlreadexception",
                                   "message": "Error reading from database"})
            st = server_state(base)
            self.server.retouche(st, base)
            key = fn
            if fn in ("core_course_get_contents", "gradereport_user_get_grade_items"):
                key = f"{fn}:{form.get('courseid')}"
            if fn == "mod_assign_get_submission_status":
                key = f"{fn}:{form.get('assignid')}"
            if fn == "core_calendar_get_action_events_by_timesort":
                assert int(form["timesortfrom"]) < time.time() and form.get("limitnum"), form
            if fn == "mod_assign_get_assignments":
                assert form.get("courseids[0]") and form.get("courseids[1]"), form
            if key in st:
                return self._json(st[key])
            return self._json({"exception": "invalid_parameter_exception", "errorcode": "invalidparameter", "message": fn})
        self.send_response(404); self.end_headers()

    def do_GET(self):
        if self.path.startswith("/webservice/pluginfile.php/"):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if q.get("token") != TOKEN:
                return self._json({"error": "Invalid token", "errorcode": "invalidtoken"})
            nom = self.path.split("?")[0].rsplit("/", 1)[-1]
            with self.server.verrou:
                self.server.telecharges.append(nom)
                self.server.en_cours += 1
                self.server.max_en_cours = max(self.server.max_en_cours, self.server.en_cours)
            try:
                time.sleep(self.server.lenteur.get(nom, 0))
            finally:
                with self.server.verrou:
                    self.server.en_cours -= 1
            corps = self.server.corps.get(self.path.split("?")[0].removeprefix("/webservice/pluginfile.php"), PDF)
            debut, plage = 0, self.headers.get("Range", "")
            self.server.plages.append((nom, plage))
            if plage and self.server.reprise:                    # comme Moodle : If-Range n'est pas regardé
                debut = int(plage.removeprefix("bytes=").rstrip("-"))
            if debut >= len(corps):
                self.send_response(416); self.end_headers()
                return
            self.send_response(206 if debut else 200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(corps) - debut))
            if debut:
                self.send_header("Content-Range", f"bytes {debut}-{len(corps) - 1}/{len(corps)}")
            if self.server.etag:
                self.send_header("ETag", '"' + hashlib.sha1(corps).hexdigest() + '"')
            self.end_headers()
            try:
                # connexion coupée en route : moins d'octets que le Content-Length annoncé
                reste = corps[debut:]
                self.wfile.write(reste[:len(reste) // 2] if nom in self.server.coupes else reste)
            except (BrokenPipeError, ConnectionResetError):
                pass                       # téléchargement annulé, ou appli fermée pendant l'envoi
            return
        self.send_response(404); self.end_headers()


def start(typeoflogin=1):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.typeoflogin = typeoflogin
    srv.appels = []          # fonctions appelées, dans l'ordre
    srv.refus = set()        # fonctions refusées (« accessexception »)
    srv.pannes = set()       # fonctions en erreur côté serveur
    srv.lenteur = {}         # nom de fichier → secondes d'attente avant de l'envoyer
    srv.coupes = ()          # fichiers dont l'envoi s'arrête à la moitié
    srv.corps = {}           # « /14/mod_folder/content/0/td1.pdf » → contenu (PDF sinon)
    srv.reprise, srv.etag = True, True       # le serveur accepte Range, annonce un ETag
    srv.plages = []          # (fichier, en-tête Range reçu)
    srv.retouche = lambda etat, base: None   # change les réponses de la Moodle avant l'envoi
    srv.telecharges = []     # fichiers demandés, dans l'ordre
    srv.en_cours = srv.max_en_cours = 0
    srv.verrou = threading.Lock()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"
