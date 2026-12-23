"""SMOKY CAMPUS — client du service web Moodle (le même que l'appli mobile officielle).

Connexion :
- identifiant + mot de passe → /login/token.php (service « moodle_mobile_app ») ;
- connexion par la page de l'université (CAS, Shibboleth…) → /admin/tool/mobile/launch.php,
  qui renvoie à l'adresse smokycampus://token=… une fois connecté.
Dans les deux cas, on ne garde que le jeton ; le mot de passe n'est jamais enregistré.
"""

from __future__ import annotations

import base64
import errno
import filecmp
import hashlib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

# urllib.request et urllib.error sont importés dans _post() et download(), à la première requête : ils tirent
# http.client, ssl et email (lancement de Campus ≈ 60 ms de processeur plus court, mesuré en v1.16), inutiles pour
# ouvrir la fenêtre et montrer les cours gardés hors ligne (test tests/campus/test_demarrage.py).

SERVICE = "moodle_mobile_app"
SCHEME = "smokycampus"
UA = "SMOKY-CAMPUS/0.7 (MoodleMobile compatible)"
REPONSE_MAX = 64 * 1024 * 1024          # une réponse du service web tient en mémoire : jamais sans limite


class MoodleError(Exception):
    pass


class AuthError(MoodleError):
    """Jeton refusé ou expiré : il faut se reconnecter."""


def normalize_site(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url:
        raise MoodleError("adresse de la Moodle manquante")
    if "://" not in url:
        url = "https://" + url
    parsed = urllib.parse.urlparse(url)
    local = parsed.hostname in ("127.0.0.1", "localhost")
    if parsed.scheme != "https" and not local:
        raise MoodleError("adresse attendue en https:// (connexion chiffrée)")
    # On retire une page éventuellement collée (…/login/index.php, …/my/)
    path = re.sub(r"/(login|my|course)(/.*)?$", "", parsed.path)
    return f"{parsed.scheme}://{parsed.netloc}{path}".rstrip("/")


def flatten(params: dict, prefix="") -> list:
    """Paramètres Moodle : listes et dictionnaires deviennent courseids[0]=…, options[0][name]=…"""
    out = []
    for k, v in params.items():
        key = f"{prefix}[{k}]" if prefix else str(k)
        if isinstance(v, dict):
            out += flatten(v, key)
        elif isinstance(v, (list, tuple)):
            out += flatten({i: x for i, x in enumerate(v)}, key)
        elif isinstance(v, bool):
            out.append((key, "1" if v else "0"))
        elif v is not None:
            out.append((key, str(v)))
    return out


class Moodle:
    def __init__(self, site: str, token: str | None = None, timeout=25):
        self.site = normalize_site(site)
        self.token = token
        self.timeout = timeout
        self.gardes = 0                  # anciens fichiers gardés à côté (voir garder_ancien)

    # ------------------------------------------------------------ requêtes
    def _ouvrir(self, req):
        """urlopen, sauf les redirections qui quittent le chiffrement (https → http) ou emportent le jeton hors de la
        Moodle (il est dans l'adresse d'un fichier, et un serveur recopie souvent l'adresse entière en redirigeant).
        Une redirection sans jeton vers un autre serveur en https reste suivie : fichiers rangés chez un hébergeur."""
        import urllib.request
        moodle = self

        class Redirections(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                if urllib.parse.urlsplit(newurl).scheme not in ("https", urllib.parse.urlsplit(moodle.site).scheme):
                    raise MoodleError("redirection vers une adresse non chiffrée : refusée")
                if moodle.token and moodle.token in urllib.parse.unquote(newurl) and not moodle.meme_site(newurl):
                    raise MoodleError("redirection hors de la Moodle : refusée")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        return urllib.request.build_opener(Redirections).open(req, timeout=self.timeout)

    def _post(self, path, data, raw=False):
        import http.client
        import urllib.error
        import urllib.request
        body = urllib.parse.urlencode(data).encode() if not isinstance(data, bytes) else data
        req = urllib.request.Request(self.site + path, data=body, headers={"User-Agent": UA})
        if isinstance(data, bytes):
            req.add_header("Content-Type", "application/json")
        try:
            with self._ouvrir(req) as r:
                payload = r.read(REPONSE_MAX + 1)
        except urllib.error.HTTPError as e:
            raise MoodleError(f"la Moodle a répondu {e.code}") from e
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:       # HTTPException : réponse coupée
            raise MoodleError(f"Moodle injoignable ({getattr(e, 'reason', e)})") from e
        if len(payload) > REPONSE_MAX:
            raise MoodleError("réponse de la Moodle trop grosse")
        if raw:
            return payload
        try:
            return json.loads(payload)
        except ValueError as e:
            raise MoodleError("réponse inattendue : est-ce bien l'adresse d'une Moodle ?") from e

    def public_config(self) -> dict:
        """Type de connexion de la Moodle (1 = appli, 2 = navigateur / SSO, 3 = page intégrée)."""
        body = json.dumps([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}]).encode()
        res = self._post("/lib/ajax/service-nologin.php?info=tool_mobile_get_public_config", body)
        if isinstance(res, list) and res and not res[0].get("error"):
            return res[0].get("data", {})
        raise MoodleError("cette Moodle n'a pas activé l'accès pour l'appli mobile")

    def login(self, username: str, password: str) -> str:
        res = self._post("/login/token.php", {"username": username, "password": password, "service": SERVICE})
        if "token" in res:
            self.token = res["token"]
            return self.token
        code = res.get("errorcode", "")
        if code == "invalidlogin":
            raise AuthError("identifiant ou mot de passe incorrect")
        if code in ("enablewsdescription", "servicenotavailable"):
            raise MoodleError("l'accès appli mobile n'est pas activé sur cette Moodle")
        raise MoodleError(res.get("error") or "connexion refusée")

    def sso_url(self, passport: str) -> str:
        q = urllib.parse.urlencode({"service": SERVICE, "passport": passport, "urlscheme": SCHEME})
        return f"{self.site}/admin/tool/mobile/launch.php?{q}"

    @staticmethod
    def parse_sso(url: str, site: str, passport: str) -> str:
        """smokycampus://token=<base64(md5(site+passport):::jeton[:::jeton privé])> → jeton (signature vérifiée)."""
        m = re.search(r"token=([A-Za-z0-9+/=_-]+)", url)
        if not m:
            raise AuthError("retour de connexion sans jeton")
        raw = m.group(1)
        raw += "=" * (-len(raw) % 4)
        try:
            parts = base64.b64decode(raw.replace("-", "+").replace("_", "/")).decode().split(":::")
        except Exception as e:
            raise AuthError("jeton de connexion illisible") from e
        if len(parts) < 2:
            raise AuthError("jeton de connexion incomplet")
        site = normalize_site(site)
        expected = {hashlib.md5((s + passport).encode()).hexdigest() for s in (site, site + "/")}
        if parts[0] not in expected:
            raise AuthError("signature du retour de connexion invalide (autre site ?)")
        return parts[1]

    def call(self, function: str, **params):
        if not self.token:
            raise AuthError("pas connecté")
        data = [("wstoken", self.token), ("wsfunction", function), ("moodlewsrestformat", "json")] + flatten(params)
        res = self._post("/webservice/rest/server.php", data)
        if isinstance(res, dict) and res.get("exception"):
            if res.get("errorcode") in ("invalidtoken", "accessexception"):
                raise AuthError("connexion expirée, reconnecte-toi")
            raise MoodleError(res.get("message") or res.get("errorcode") or "erreur Moodle")
        return res

    # ------------------------------------------------------------ fonctions utilisées
    def site_info(self):
        return self.call("core_webservice_get_site_info")

    def courses(self, userid):
        return self.call("core_enrol_get_users_courses", userid=userid)

    def contents(self, courseid):
        return self.call("core_course_get_contents", courseid=courseid)

    def assignments(self, courseids):
        return self.call("mod_assign_get_assignments", courseids=list(courseids)).get("courses", [])

    def grades(self, courseid, userid):
        return self.call("gradereport_user_get_grade_items", courseid=courseid, userid=userid).get("usergrades", [])

    def meme_site(self, url: str) -> bool:
        """Vrai si l'adresse est sur la Moodle elle-même : même schéma, même hôte, même port, sous son chemin.
        Audit v0.95 : un simple « commence par » laissait partir le jeton vers moodle.univ.fr.evil.example
        ou moodle.univ.fr@evil.example."""
        try:
            u, s = urllib.parse.urlsplit(url), urllib.parse.urlsplit(self.site)
            if u.username or u.password or u.scheme != s.scheme or (u.hostname or "") != (s.hostname or ""):
                return False
            if u.port != s.port:
                return False
        except ValueError:                      # port illisible, adresse mal formée
            return False
        base = s.path.rstrip("/")
        return u.path == base or u.path.startswith(base + "/")

    def download(self, fileurl: str, dest: Path, stop=None, ranger=None) -> Path:
        """Télécharge un fichier de cours (jeton ajouté à l'adresse), écrit à côté (caché) puis renommé.
        `stop` (threading.Event, facultatif) : annulation entre deux morceaux ; ce qui est reçu est alors effacé.
        `ranger` (facultatif) : met le fichier reçu à sa place (voir horsligne.py) ; sinon garder_ancien puis renommage.

        Coupé en route (Wi-Fi, veille, fenêtre fermée), ce qui est reçu est gardé et le prochain essai demande la suite
        (Range). Elle n'est ajoutée que si le serveur prouve que c'est le même fichier : même ETag (ou même date) et même
        taille totale. Sinon tout est recommencé : jamais la moitié de deux versions."""
        import http.client
        import urllib.error
        import urllib.request
        if not self.meme_site(fileurl):
            raise MoodleError("fichier hors de la Moodle : refusé")
        sep = "&" if "?" in fileurl else "?"
        url = f"{fileurl}{sep}token={urllib.parse.quote(self.token or '')}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        part, info = partiels(dest)
        repere, debut = _lire_repere(part, info)

        def effacer():
            info.unlink(missing_ok=True)
            part.unlink(missing_ok=True)

        try:
            while True:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                if debut:
                    req.add_header("Range", f"bytes={debut}-")
                    req.add_header("If-Range", repere["etag"] or repere["date"])
                try:
                    r = self._ouvrir(req)
                except urllib.error.HTTPError as e:
                    if debut and e.code in (412, 416):
                        debut = 0
                        continue
                    raise
                if debut and r.status == 206 and not _est_la_suite(r.headers, repere, debut):
                    r.close()
                    debut = 0
                    continue
                break
            with r:
                if r.status != 206:
                    debut = 0                    # le serveur renvoie tout : Range ignoré, ou fichier changé
                head = r.read(4096)
                if not debut and head.lstrip().startswith(b"{") and b"errorcode" in head:
                    raise MoodleError(json.loads(head + r.read(REPONSE_MAX)).get("error", "téléchargement refusé"))
                attendu = r.headers.get("Content-Length", "")
                total = debut + int(attendu) if attendu.isdecimal() else None
                if not debut:
                    info.unlink(missing_ok=True)
                with open(part, "ab" if debut else "wb") as f:
                    if not debut:
                        _ecrire_repere(info, r.headers, total)
                    recu = debut + f.write(head)
                    while chunk := r.read(1 << 16):
                        if stop is not None and stop.is_set():
                            effacer()
                            raise MoodleError("téléchargement annulé")
                        recu += f.write(chunk)
                    if total is not None and recu != total:      # coupé en route : http.client ne lève rien
                        raise http.client.IncompleteRead(b"")
                    f.flush()
                    os.fsync(f.fileno())  # sinon une coupure laisse un fichier vide sous le bon nom, « déjà hors ligne »
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:       # HTTPException : réponse coupée
            if getattr(e, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
                effacer()
                raise MoodleError("disque plein") from e
            if not info.exists():                # rien ne prouverait que la suite est celle du même fichier
                effacer()
            if isinstance(e, http.client.IncompleteRead):
                raise MoodleError("connexion coupée, le prochain essai reprendra la suite" if info.exists()
                                  else "fichier reçu incomplet, réessaie") from e
            raise MoodleError(f"téléchargement impossible ({getattr(e, 'reason', e)})") from e
        info.unlink(missing_ok=True)
        if ranger is not None:
            self.gardes += ranger(part)
        else:
            self.gardes += garder_ancien(dest, part)
            os.replace(part, dest)
        return dest


def partiels(dest: Path) -> tuple[Path, Path]:
    """Fichier en cours de réception et ce qui permet de le reprendre. Cachés, et en .tmp : SMOKY NAS ne les copie pas."""
    return dest.with_name(f".{dest.name}.part.tmp"), dest.with_name(f".{dest.name}.part.i.tmp")


def _reperes(entetes) -> dict:
    etag = entetes.get("ETag", "")
    return {"etag": "" if etag.startswith("W/") else etag, "date": entetes.get("Last-Modified", "")}


def _ecrire_repere(info: Path, entetes, total):
    r = _reperes(entetes)
    if total and (r["etag"] or r["date"]):
        info.write_text(json.dumps({**r, "total": total}))


def _lire_repere(part: Path, info: Path) -> tuple[dict, int]:
    """(repères, octets déjà reçus) ; 0 : tout est à demander."""
    try:
        r, n = json.loads(info.read_text()), part.stat().st_size
        if isinstance(r["etag"], str) and isinstance(r["date"], str) and (r["etag"] or r["date"]) and 0 < n < r["total"] \
                and (r["etag"] + r["date"]).isprintable():
            return r, n
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}, 0


def _est_la_suite(entetes, repere: dict, debut: int) -> bool:
    m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", entetes.get("Content-Range", "").strip())
    cle = "etag" if repere["etag"] else "date"
    return bool(m) and int(m[1]) == debut and int(m[2]) + 1 == int(m[3]) == repere["total"] and _reperes(entetes)[cle] == repere[cle]


def garder_ancien(dest: Path, nouveau: Path) -> bool:
    """Un fichier déjà là et différent (sujet annoté, puis « Tout télécharger ») est renommé à côté, jamais remplacé :
    « td1.pdf » devient « td1 (gardé du 23-12-2026).pdf »."""
    if not dest.exists() or filecmp.cmp(dest, nouveau, shallow=False):
        return False
    jour = time.strftime("%d-%m-%Y", time.localtime(dest.stat().st_mtime))
    n = 1
    while True:
        libre = dest.with_name(f"{dest.stem} (gardé du {jour}{f', {n}' if n > 1 else ''}){dest.suffix}")
        if not libre.exists():
            os.rename(dest, libre)
            return True
        n += 1
