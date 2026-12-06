"""Faux serveur Moodle pour les tests de SMOKY CAMPUS (mêmes adresses et réponses que Moodle 4.x)."""
import json, threading, time, urllib.parse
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
            {"id": 2, "name": "Semaine 2", "modules": []}],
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
            st = server_state(base)
            key = fn
            if fn in ("core_course_get_contents", "gradereport_user_get_grade_items"):
                key = f"{fn}:{form.get('courseid')}"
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
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(PDF)))
            self.end_headers()
            self.wfile.write(PDF)
            return
        self.send_response(404); self.end_headers()


def start(typeoflogin=1):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.typeoflogin = typeoflogin
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"
