"""Lanceur Claude Code (smoky-claude) : l'installateur officiel n'est exécuté que s'il est arrivé en entier, par
HTTPS seulement (v1.13 : plus de « curl | bash »). curl et konsole sont remplacés par des faux ; aucun réseau.
    python3 -m unittest discover -s tests/applis
"""
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-claude"
SCRIPT = os.environ.get("SMOKY_CLAUDE_SCRIPT") or (str(_REPO) if _REPO.exists() else "/usr/bin/smoky-claude")

# faux konsole : lance la commande donnée après « -e », sans profil de connexion (un profil pourrait remettre
# dans PATH un vrai « claude » ou un vrai curl de la machine qui teste)
FAUX_KONSOLE = '''#!/bin/sh
while [ $# -gt 0 ] && [ "$1" != "-e" ]; do shift; done
shift
[ "$1" = bash ] && [ "$2" = -lc ] && exec bash --noprofile --norc -c "$3"
exec "$@"
'''


@unittest.skipIf(shutil.which("claude", path="/usr/bin:/bin"), "un vrai « claude » est installé dans /usr/bin")
class Claude(unittest.TestCase):
    def lancer(self, installateur, code_curl=0):
        """installateur : texte du script que le faux curl « télécharge » ; code_curl : son code de sortie."""
        d = Path(tempfile.mkdtemp()); b = d / "bin"; b.mkdir()
        local = d / ".local/bin"; local.mkdir(parents=True)
        tmp = d / "tmp"; tmp.mkdir()
        (d / "installateur.sh").write_text(installateur)
        # le faux curl est dans ~/.local/bin : le lanceur le met lui-même en tête de PATH
        (local / "curl").write_text(f'''#!/bin/sh
echo "$@" >> {d}/curl.log
out=""
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
if [ -n "$out" ]; then cat {d}/installateur.sh > "$out"; else cat {d}/installateur.sh; fi
exit {code_curl}
''')
        (local / "curl").chmod(0o755)
        (b / "konsole").write_text(FAUX_KONSOLE); (b / "konsole").chmod(0o755)
        env = dict(PATH=f"{b}:/usr/bin:/bin", HOME=str(d), TMPDIR=str(tmp))
        r = subprocess.run(["bash", SCRIPT, str(d)], env=env, capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        return r, d

    def test_installateur_coupe_jamais_execute(self):
        # connexion coupée : curl rend 18 (transfert partiel) après avoir reçu le début du script
        r, d = self.lancer('echo DEBUT_EXECUTE\n', code_curl=18)
        self.assertNotIn("DEBUT_EXECUTE", r.stdout)
        self.assertIn("Échec de l’installation", r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(list((d / "tmp").iterdir()), [])          # fichier temporaire retiré

    def test_installation_complete_puis_lancement(self):
        installateur = ('mkdir -p "$HOME/.local/bin"\n'
                        'printf "#!/bin/sh\\necho CLAUDE_LANCE\\n" > "$HOME/.local/bin/claude"\n'
                        'chmod 755 "$HOME/.local/bin/claude"\n')
        r, d = self.lancer(installateur)
        self.assertIn("CLAUDE_LANCE", r.stdout, r.stderr)
        appel = (d / "curl.log").read_text()
        self.assertIn("https://claude.ai/install.sh", appel)
        for option in ("--proto =https", "--proto-redir =https", "--tlsv1.2", "-o "):
            self.assertIn(option, appel)
        self.assertNotIn("--insecure", appel)
        self.assertEqual(list((d / "tmp").iterdir()), [])

    def test_jamais_curl_dans_bash(self):
        code = "\n".join(l for l in Path(SCRIPT).read_text().splitlines() if not l.strip().startswith("#"))
        self.assertNotRegex(code, r"curl[^\n]*\|\s*(ba)?sh\b")


if __name__ == "__main__":
    unittest.main()
