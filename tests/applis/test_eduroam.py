"""Wi-Fi eduroam (smoky-eduroam, v1.20) : le fichier officiel de l'université est lu, jamais exécuté ; pas de réseau sans
certificat ni nom de serveur ; mot de passe jamais demandé ni écrit. nmcli et kdialog sont remplacés.
    python3 -m unittest discover -s tests/applis
Vérifié une fois à la main avec un vrai NetworkManager 1.46 isolé : réseau accepté, « password-flags: 1 (agent-owned) ».
"""
import configparser, os, re, subprocess, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_REPO = ROOT / "system/usr/bin/smoky-eduroam"
SCRIPT = Path(os.environ.get("SMOKY_EDUROAM_SCRIPT") or (_REPO if _REPO.exists() else "/usr/bin/smoky-eduroam"))
SYSTEME = ROOT / "system" if _REPO.exists() else Path("/")
# Deux autorités d'essai (créées pour ce test, clés jetées)
CA = [("MIIBdTCCARugAwIBAgIUajEcbbUYjeqO27FsVNoig5VnQigwCgYIKoZIzj0EAwIwDzENMAsGA1UEAwwEQ0EgMTAgFw0yNjEyMjMxMDIzMzZa"
        "GA8yMTI2MTEyOTEwMjMzNlowDzENMAsGA1UEAwwEQ0EgMTBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABDDovXlGz98ERk2Q9b1G/ljo0DAp"
        "p2v0cBSgFE36x/vVUNq3FnSk4lni+72rKcI5hsXpkZk6q8MMd5lUgXNRvjOjUzBRMB0GA1UdDgQWBBSr1YGiPH4FdEQdhTc3yctF8wc9izAf"
        "BgNVHSMEGDAWgBSr1YGiPH4FdEQdhTc3yctF8wc9izAPBgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0gAMEUCIQDT9jPCTWgVUSf9YuVa"
        "KuP2Z5DCR8Tj1iJwfHPRnURFnwIgKuhlHm60RxCtNUy1Ah2EIawfBgXOPEicZhJFkmgcIuQ="),
      ("MIIBdDCCARugAwIBAgIULlROxcTsbn2zzcNA6osfbOZfQVYwCgYIKoZIzj0EAwIwDzENMAsGA1UEAwwEQ0EgMjAgFw0yNjEyMjMxMDIzMzZa"
        "GA8yMTI2MTEyOTEwMjMzNlowDzENMAsGA1UEAwwEQ0EgMjBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABKShBck21igNUtorcbClS/LBm/M7"
        "0/GFL3eXploq9+fbndsoNx5ehRfLZ0K0fL+3gXCr3amft3ELL4aoFXS0uLKjUzBRMB0GA1UdDgQWBBSC9Y4/W54Uc9ozugYv27MYiEKlbjAf"
        "BgNVHSMEGDAWgBSC9Y4/W54Uc9ozugYv27MYiEKlbjAPBgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0cAMEQCIDVtD0q2ZKw5lLSKm2PS"
        "aV8g+VGE04zvy706TnFE+7FFAiAREvvFmyzVhMbnENbzFTv4lwLYZXDMkSN23+pDn9gbgQ==")]

NMCLI = r'''#!/bin/bash
printf '%s\n' "$*" >> "$JOURNAL"
case "$*" in
  *"VERSION general") echo "${VERSION:-1.56.1}" ;;
  *"UUID,TYPE connection show") [ -s "$HOME/ancien" ] && echo "aaaa:802-11-wireless"; echo "bbbb:802-3-ethernet" ;;
  *"key-mgmt connection show aaaa") echo "${CLE:-wpa-eap}" ;;
  *"connection show aaaa") cat "$HOME/ancien" ;;
  "connection add"*) [ -n "$NON" ] && { echo "Error: refus" >&2; exit 1; }; exit 0 ;;
  "connection delete"*) rm -f "$HOME/ancien" ;;
esac
exit 0
'''
KDIALOG = r'''#!/bin/bash
echo "kdialog $*" | tr '\n' ' ' >> "$JOURNAL"; echo >> "$JOURNAL"
case " $* " in
  *" --yesnocancel "*) exit ${CHOIX:-2} ;;
  *" --getopenfilename "*) echo "$FICHIER" ;;
  *" --inputbox "*) echo "${QUI-a.b}" ;;
esac
exit 0
'''


def conf(eap=25, dedans="<EAPMethod><Type>26</Type></EAPMethod>", cas=CA[:1], serveurs=("radius.univ.fr",), ssid="eduroam",
         client="<OuterIdentity>anonymous@univ.fr</OuterIdentity><InnerIdentitySuffix>univ.fr</InnerIdentitySuffix>",
         nom="Université d'essai", tete=""):
    """Mise en page de GEANT/CAT, devices/eap_config/DeviceXML.php."""
    ca = "".join(f'<CA format="X.509" encoding="base64">{c}</CA>' for c in cas)
    ids = "".join(f"<ServerID>{s}</ServerID>" for s in serveurs)
    return f'''<?xml version="1.0" encoding="utf-8"?>{tete}
<EAPIdentityProviderList><EAPIdentityProvider version="1" ID="univ.fr" namespace="urn:RFC4282:realm">
<AuthenticationMethods><AuthenticationMethod><EAPMethod><Type>{eap}</Type></EAPMethod>
<ServerSideCredential>{ca}{ids}</ServerSideCredential><ClientSideCredential>{client}</ClientSideCredential>
<InnerAuthenticationMethod>{dedans}</InnerAuthenticationMethod></AuthenticationMethod></AuthenticationMethods>
<CredentialApplicability><IEEE80211><SSID>{ssid}</SSID><MinRSNProto>CCMP</MinRSNProto></IEEE80211>
<IEEE80211><ConsortiumOID>001bc50460</ConsortiumOID></IEEE80211></CredentialApplicability>
<ProviderInfo><DisplayName>{nom}</DisplayName></ProviderInfo></EAPIdentityProvider></EAPIdentityProviderList>'''


class Eduroam(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "bin").mkdir()
        for nom, corps in (("nmcli", NMCLI), ("kdialog", KDIALOG), ("restorecon", "#!/bin/sh\n"),
                           ("xdg-open", '#!/bin/sh\necho "ouvre $*" >> "$JOURNAL"\n')):
            (self.d / "bin" / nom).write_text(corps)
            (self.d / "bin" / nom).chmod(0o755)
        self.journal, self.fichier = self.d / "journal", self.d / "univ.eap-config"

    def lancer(self, *args, xml=None, **env):
        self.journal.unlink(missing_ok=True)
        if xml is not None:
            self.fichier.write_text(xml)
            args = args or (str(self.fichier),)
        r = subprocess.run(["python3", "-B", str(SCRIPT), *args], capture_output=True, text=True, timeout=30, env={
            "PATH": f"{self.d / 'bin'}:/usr/bin:/bin", "HOME": str(self.d), "JOURNAL": str(self.journal), "USER": "smoky",
            "LOGNAME": "smoky", "FICHIER": str(self.fichier), "LC_ALL": "C.UTF-8", **env})
        return r, self.journal.read_text().splitlines() if self.journal.exists() else []

    def ajouts(self, j):
        return [l for l in j if l.startswith("connection add")]

    def test_reseau_verifie_et_mot_de_passe_garde_par_la_session(self):
        r, j = self.lancer(xml=conf())
        self.assertEqual(r.returncode, 0, r.stderr)
        a, = self.ajouts(j)
        ca = re.search(r"802-1x\.ca-cert (\S+)", a)[1]
        self.assertTrue(ca.startswith(f"{self.d}/.cert/"))                    # lisible par NetworkManager sous SELinux
        self.assertEqual(Path(ca).read_text().count("BEGIN CERTIFICATE"), 1)
        for bout in ("ssid eduroam", "key-mgmt wpa-eap", "802-1x.eap peap", "802-1x.phase2-auth mschapv2", "802-1x.identity a.b@univ.fr",
                     "802-1x.domain-match radius.univ.fr", "802-1x.password-flags 1", "802-1x.anonymous-identity anonymous@univ.fr",
                     "connection.permissions user:smoky"):
            self.assertIn(bout, a)
        self.assertNotRegex("\n".join(j), r"802-1x\.password |--password|--newpassword")

    def test_ttls_pap(self):
        _, j = self.lancer(xml=conf(21, "<NonEAPAuthMethod><Type>1</Type></NonEAPAuthMethod>", serveurs=("a.univ.fr", "b.univ.fr")))
        self.assertIn("802-1x.eap ttls 802-1x.phase2-auth pap", self.ajouts(j)[0])
        self.assertIn("domain-match a.univ.fr;b.univ.fr", self.ajouts(j)[0])

    def test_sans_certificat_ou_serveur_rien_n_est_regle(self):
        for mauvais in (dict(cas=[]), dict(serveurs=()), dict(cas=["MAAA"]), dict(serveurs=("*.fr",)), dict(serveurs=("",))):
            r, j = self.lancer(xml=conf(**mauvais))
            self.assertEqual(r.returncode, 1, mauvais)
            self.assertFalse([l for l in j if not l.startswith("kdialog")], j)
            self.assertIn("faux « eduroam »", j[-1])

    def test_autres_fichiers_refuses(self):
        for xml in ("bonjour", "<a/>", conf(tete='<!DOCTYPE a [<!ENTITY b "c">]>'), conf(cas=["pas du base64 !"]),
                    conf(client="<OuterIdentity>a b</OuterIdentity>"), conf(13, ""), conf(eap="x"), "#!/bin/sh\ntouch /tmp/x\n"):
            r, j = self.lancer(xml=xml)
            self.assertEqual(r.returncode, 1, xml[:80])
            self.assertFalse([l for l in j if not l.startswith("kdialog")], j)
        r, _ = self.lancer("--lire", str(self.d / "absent"))
        self.assertEqual(r.returncode, 1)

    def test_identifiant(self):
        for saisie, attendu in (("p.n", "p.n@univ.fr"), (" p.n@univ.fr ", "p.n@univ.fr"), ("p@etu.univ.fr", "p@etu.univ.fr")):
            _, j = self.lancer(xml=conf(), QUI=saisie)
            self.assertIn(f"802-1x.identity {attendu} ", self.ajouts(j)[0])
        for saisie in ("", "p.n@gmail.com", "p n", "@univ.fr", "p@fauxuniv.fr"):
            r, j = self.lancer(xml=conf(), QUI=saisie)
            self.assertEqual((r.returncode, self.ajouts(j)), (1, []), saisie)
        r, _ = self.lancer(xml=conf(client=""), QUI="p.n")                     # rien pour compléter : identifiant entier demandé
        self.assertEqual(r.returncode, 1)

    def test_plusieurs_autorites(self):
        """NetworkManager 1.54.3 à 1.58.0 ne lit que la première dans un réseau réservé à un compte (comme GEANT/CAT)."""
        for version, reserve in (("1.56.1", False), ("1.58.0", False), ("1.58.1", True), ("1.52.0", True)):
            _, j = self.lancer(xml=conf(cas=CA), VERSION=version)
            self.assertEqual("connection.permissions" in self.ajouts(j)[0], reserve, version)

    def test_ancien_reglage_remplace_seulement_si_le_nouveau_est_accepte(self):
        (self.d / "ancien").write_text("eduroam\n/ailleurs/ca.pem\n")
        r, j = self.lancer(xml=conf(), NON="1")
        self.assertEqual(r.returncode, 1)
        self.assertTrue((self.d / "ancien").exists())
        _, j = self.lancer(xml=conf())
        self.assertLess(j.index(self.ajouts(j)[0]), j.index("connection delete uuid aaaa"))

    def test_fichier_piege_n_efface_pas_le_wifi_de_la_maison(self):
        """Un fichier peut nommer n'importe quel réseau : celui de la maison (mot de passe partagé) disparaissait avec sa clé."""
        for cle in ("wpa-psk", "sae", "none", ""):
            (self.d / "ancien").write_text("Livebox-7F3A\n")
            r, j = self.lancer(xml=conf(ssid="Livebox-7F3A"), CLE=cle or " ")
            self.assertEqual((r.returncode, len(self.ajouts(j))), (0, 1))
            self.assertFalse([l for l in j if l.startswith("connection delete")], cle)

    def test_retirer_seulement_ce_que_la_commande_a_regle(self):
        (self.d / "ancien").write_text("eduroam\n/ailleurs/ca.pem\n")
        _, j = self.lancer("--retirer")
        self.assertIn("Aucun réseau", j[-1])
        self.assertTrue((self.d / "ancien").exists())
        (self.d / ".cert/smoky-eduroam").mkdir(parents=True)
        (self.d / "ancien").write_text(f"eduroam\n{self.d}/.cert/smoky-eduroam/ca-1.pem\n")
        _, j = self.lancer("--retirer")
        self.assertIn("Réseaux retirés : 1", j[-1])
        self.assertFalse((self.d / ".cert/smoky-eduroam").exists())

    def test_assistant(self):
        r, j = self.lancer(CHOIX="2")
        self.assertEqual((r.returncode, len(j)), (0, 1))
        self.lancer(CHOIX="0")
        fin = time.monotonic() + 5
        while "ouvre" not in self.journal.read_text() and time.monotonic() < fin:
            time.sleep(.05)
        self.assertIn("ouvre https://cat.eduroam.org/", self.journal.read_text())
        self.fichier.write_text(conf())
        _, j = self.lancer(CHOIX="1")
        self.assertEqual(len(self.ajouts(j)), 1)

    def test_lire_ne_change_rien_et_texte_du_fichier_nettoye(self):
        r, j = self.lancer("--lire", str(self.fichier), xml=conf(nom="&lt;img src=x&gt;Fac&#10;de tout"))
        self.assertEqual((r.returncode, j), (0, []))
        self.assertIn("Université : img src=x Fac de tout\n", r.stdout)
        self.assertFalse((self.d / ".cert").exists())

    def test_aucun_programme_du_reseau(self):
        code = SCRIPT.read_text()
        self.assertNotRegex(code, r"urllib|requests|curl|wget|shell=True|exec\(|eval\(")

    def test_fiche_et_type_de_fichier(self):
        f = configparser.RawConfigParser()
        f.optionxform = str
        f.read(SYSTEME / "usr/share/applications/smoky-eduroam.desktop", encoding="utf-8")
        e = f["Desktop Entry"]
        self.assertEqual(e["Exec"], "smoky-eduroam %f")
        self.assertEqual(f["Desktop Action retirer"]["Exec"], "smoky-eduroam --retirer")
        types = (SYSTEME / "usr/share/mime/packages/smoky-eduroam.xml").read_text()
        self.assertIn(f'type="{e["MimeType"].rstrip(";")}"', types)
        self.assertIn('pattern="*.eap-config"', types)


if __name__ == "__main__":
    unittest.main()
