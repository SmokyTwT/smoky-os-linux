"""Pare-feu : zones « Smoky » et « Smoky-public », script qui choisit entre les deux, nom du PC pas donné au DHCP.
    python3 -m unittest discover -s tests/securite -p test_parefeu.py
Le banc (vrais firewalld et NetworkManager, espace réseau isolé) demande root et ces paquets, installés ou seulement
extraits : SMOKY_BANC_RACINE=<dossier> (apt-get download … ; dpkg -x), avec firewalld, python3-firewall, python3-nftables,
python3-dbus, python3-gi, gir1.2-glib-2.0, python3-cap-ng, network-manager, libnm0, libndp0, libnetplan1 et iproute2.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
USR = DEPOT / "system/usr"
ZONES = USR / "lib/firewalld/zones"
SCRIPT = USR / "lib/NetworkManager/dispatcher.d/50-smoky-parefeu"
RACINE = os.environ.get("SMOKY_BANC_RACINE", "")


class Zones(unittest.TestCase):
    def test_minimales(self):
        for nom, attendu in {"Smoky": {"dhcpv6-client", "mdns", "kdeconnect"}, "Smoky-public": {"dhcpv6-client"}}.items():
            z = ET.parse(ZONES / f"{nom}.xml").getroot()
            self.assertLessEqual(len(nom), 17)                                 # limite de firewalld
            self.assertEqual({s.get("name") for s in z.findall("service")}, attendu)
            self.assertNotIn("target", z.attrib)                               # le reste est refusé
            self.assertEqual({e.tag for e in z}, {"short", "description", "service"})

    def test_zone_par_defaut_sans_ecraser_un_choix(self):
        # dans le /etc de l'image, pas sur le PC : ostree garde un firewalld.conf déjà changé
        build = (DEPOT / "build/build.sh").read_text()
        self.assertIn("\nsed -i 's/^DefaultZone=.*/DefaultZone=Smoky/' /etc/firewalld/firewalld.conf\n", build)
        self.assertFalse((DEPOT / "system/etc/firewalld").exists())
        for f in (DEPOT / "system/usr/libexec").rglob("*"):                   # aucun script du PC ne la repose
            if f.is_file():
                self.assertNotIn(b"--set-default-zone", f.read_bytes(), f)


class NomDuPC(unittest.TestCase):
    def test_seulement_le_nom(self):
        lignes = [l for l in (USR / "lib/NetworkManager/conf.d/23-smoky-nom.conf").read_text().splitlines() if l and l[0] != "#"]
        self.assertEqual(lignes, ["[connection-23-smoky-nom]", "ipv4.dhcp-send-hostname=0", "ipv6.dhcp-send-hostname=0"])


class Script(unittest.TestCase):
    """Faux firewall-cmd et nmcli (sorties relues sur les vrais, voir Banc)."""

    def lance(self, *args, zone="", type="802-11-wireless", cle="wpa-psk", eap="", connexion="", portail="4 (full)",
              cartes="wlo1", uuid="u1", nmcli_code=0):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            profil = [f"connection.zone:{zone}", f"connection.type:{type}"]
            profil += [f"802-1x.eap:{eap}"] if eap else []
            profil += [f"802-11-wireless-security.key-mgmt:{cle}"] if cle else []
            (t / "profil").write_text("\n".join(profil) + "\n")
            (t / "nmcli").write_text(f"""#!/bin/bash
[ {nmcli_code} = 0 ] || exit {nmcli_code}
case "$*" in
  *GENERAL.CON-UUID*) echo {uuid} ;;
  *IP4-CONNECTIVITY*) echo '{portail}'; echo '1 (none)' ;;
  *"show uuid {uuid}") cat {t}/profil ;;
  *) exit 10 ;;
esac
""")
            (t / "firewall-cmd").write_text(f"""#!/bin/bash
case "$*" in
  "--zone=Smoky --list-interfaces") [ '{cartes}' != arret ] || exit 252; echo '{cartes}' ;;
  *) echo "$*" >> {t}/fait ;;
esac
""")
            for f in ("nmcli", "firewall-cmd"):
                (t / f).chmod(0o755)
            env = {"PATH": f"{t}:/usr/bin:/bin"} | ({"CONNECTIVITY_STATE": connexion} if connexion else {})
            r = subprocess.run([SCRIPT, *args], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            return (t / "fait").read_text().splitlines() if (t / "fait").exists() else []

    PUBLIC = ["--quiet --zone=Smoky-public --change-interface=wlo1"]

    def test_reseaux_partages(self):
        self.assertEqual(self.lance("wlo1", "up", cle="wpa-eap", eap="peap"), self.PUBLIC)
        self.assertEqual(self.lance("wlo1", "reapply", cle="wpa-eap", eap="ttls"), self.PUBLIC)
        self.assertEqual(self.lance("wlo1", "up", type="802-3-ethernet", cle="", eap="tls"), self.PUBLIC)
        for cle in ("", "none", "owe"):
            self.assertEqual(self.lance("wlo1", "up", cle=cle), self.PUBLIC, cle)
        self.assertEqual(self.lance("", "connectivity-change", connexion="PORTAL", portail="2 (portal)"), self.PUBLIC)

    def test_maison_inchangee(self):
        for cle in ("wpa-psk", "sae"):
            self.assertEqual(self.lance("wlo1", "up", cle=cle), [])
        self.assertEqual(self.lance("wlo1", "up", type="802-3-ethernet", cle=""), [])
        self.assertEqual(self.lance("wlo1", "up", type="wireguard", cle=""), [])
        self.assertEqual(self.lance("", "connectivity-change", connexion="PORTAL"), [])     # portail d'une autre carte
        for etat in ("FULL", "NONE", "LIMITED", ""):
            self.assertEqual(self.lance("", "connectivity-change", connexion=etat, portail="2 (portal)"), [])

    def test_choix_de_smoky_respecte(self):
        ouvert = dict(cle="")
        self.assertEqual(self.lance("wlo1", "up", zone="Smoky", **ouvert), [])              # zone choisie pour ce réseau
        self.assertEqual(self.lance("wlo1", "up", cartes="", **ouvert), [])                 # autre zone par défaut
        self.assertEqual(self.lance("wlo1", "up", cartes="wlo12 enp0s1", **ouvert), [])     # partage de connexion…
        self.assertEqual(self.lance("wlo1", "up", cartes="enp0s1 wlo1", **ouvert), self.PUBLIC)

    def test_pannes(self):
        self.assertEqual(self.lance("wlo1", "up", cartes="arret", cle=""), [])              # firewalld arrêté
        self.assertEqual(self.lance("wlo1", "up", nmcli_code=8, cle=""), [])                # NetworkManager muet
        self.assertEqual(self.lance("wlo1", "up", uuid="", cle=""), [])
        for args in ((), ("wlo1",), ("wlo1", "down"), ("wlo1", "vpn-up"), ("", "hostname")):
            self.assertEqual(self.lance(*args, cle=""), [])

    def test_droits_exiges_par_networkmanager(self):
        # nm-dispatcher ignore un script non exécutable ou modifiable par d'autres
        self.assertEqual(SCRIPT.stat().st_mode & 0o7122, 0o100)


@unittest.skipIf(os.geteuid() or not (RACINE or (shutil.which("firewalld") and shutil.which("NetworkManager"))),
                 "il faut root, firewalld et NetworkManager (voir SMOKY_BANC_RACINE)")
class Banc(unittest.TestCase):
    def test_vrai_pare_feu(self):
        with tempfile.TemporaryDirectory() as t:
            r = subprocess.run([DEPOT / "tests/securite/banc_parefeu.sh", t, DEPOT, *([RACINE] if RACINE else [])],
                               capture_output=True, text=True, timeout=180)
        if "Operation not permitted" in r.stderr and "defaut" not in r.stdout:
            self.skipTest("espaces de noms indisponibles : " + r.stderr[-200:])
        vu = {k: " ".join(v.split()) for k, v in re.findall(r"(?m)^(\S+) = (.*)$", r.stdout)}
        maison, public = "Smoky | tcp1716 udp1716 udp5353", "Smoky-public |"
        self.assertEqual(vu.get("defaut"), "Smoky | success", r.stderr)
        self.assertEqual([vu["maison"], vu["campus-avant"], vu["retour-maison"], vu["choisi"]], [maison] * 4)
        self.assertEqual([vu["campus"], vu["portail"]], [public] * 2)
        self.assertEqual([vu["sortie"], vu["partage"]], ["x |"] * 2)            # le PC et ses invités sortent toujours
        self.assertEqual(vu["sans-effet"], "|")
        self.assertIn("(802.1X)", vu["message"])
        self.assertIn("(portail de connexion)", vu["journal"])                  # lancé par NetworkManager lui-même
        self.assertNotIn("secret@", r.stdout + r.stderr)
        # la zone de Fedora, elle, laissait entrer les ports au-dessus de 1024 (et le banc sait le voir)
        self.assertEqual(vu["zone-fedora"], "FedoraWorkstation | tcp1716 tcp22 tcp27036 tcp8080 udp1716 udp4000 udp5353 udp5355")


if __name__ == "__main__":
    unittest.main()
