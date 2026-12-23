#!/bin/bash
# Banc du pare-feu : vrais firewalld, NetworkManager et nftables dans un espace réseau isolé, avec les fichiers du dépôt.
# Un « voisin » (autre espace réseau, relié par un câble virtuel) essaie d'entrer. Rien n'est changé sur la machine :
# /etc, /var et /run sont des copies jetables, et le réseau de la machine n'est jamais touché.
#   banc_parefeu.sh <dossier de travail> <dossier du dépôt> [<racine de paquets extraits>]      (root ; voir test_parefeu.py)
set -eu
T=$1; DEPOT=$2; X=${3:-$1/vide}
if [ "${SMOKY_BANC:-}" != 1 ]; then
  SMOKY_BANC=1 exec unshare -m -n -p -f -u --kill-child --mount-proc --propagation private "$0" "$@"
fi
mkdir -p "$T"/{vide/usr,vide/etc,prep/share/polkit-1/actions,prep/bin,eu,ew,vu,vw}
if [ "$X" != "$T/vide" ]; then       # paquets Ubuntu 24.04 extraits sans être installés (Python 3.12)
  ln -s python3.12 "$T/prep/bin/python3"
  cp "$X"/usr/share/polkit-1/actions/org.fedoraproject.FirewallD1.desktop.policy.choice \
     "$T/prep/share/polkit-1/actions/org.fedoraproject.FirewallD1.policy"
fi
[ ! -x "$X/bin/ip" ] || cp "$X/bin/ip" "$T/prep/bin/"
mount -t overlay banc-usr -o "lowerdir=$T/prep:$DEPOT/system/usr:$X/usr:/usr" /usr
mount -t overlay banc-etc -o "lowerdir=$X/etc:/etc,upperdir=$T/eu,workdir=$T/ew" /etc
mount -t overlay banc-var -o "lowerdir=/var,upperdir=$T/vu,workdir=$T/vw" /var
mount -t tmpfs tmpfs /run; mkdir -p /run/dbus /run/lock /run/NetworkManager
mount -t sysfs -o ro sysfs /sys                    # sans udev : NetworkManager prend les cartes tout de suite
export PATH=/usr/bin:/usr/sbin LC_ALL=C

# comme dans l'image : la ligne de build.sh, appliquée au réglage de Fedora
sed -i 's/^DefaultZone=.*/DefaultZone=FedoraWorkstation/' /etc/firewalld/firewalld.conf
eval "$(grep -E '^sed -i .*firewalld\.conf' "$DEPOT/build/build.sh" || true)"
mkdir -p /etc/firewalld/zones
cat > /etc/firewalld/zones/FedoraWorkstation.xml <<'Z'
<?xml version="1.0" encoding="utf-8"?>
<zone><short>Fedora Workstation (relue dans l'image par la CI)</short><service name="dhcpv6-client"/><service name="ssh"/>
<service name="samba-client"/><port protocol="udp" port="1025-65535"/><port protocol="tcp" port="1025-65535"/><forward/></zone>
Z

# réseaux de NetworkManager (fichiers, pas « nmcli add » : celui d'Ubuntu passe par netplan)
D=/etc/NetworkManager/system-connections; mkdir -p "$D" /etc/NetworkManager/conf.d; rm -f "$D"/* /etc/NetworkManager/conf.d/*
U=11111111-1111-4111-8111-11111111110
cable() {          # nom, numéro, lignes [connection], sections en plus
  printf '[connection]\nid=%s\nuuid=%s\ntype=ethernet\nautoconnect=false\n%b\n[ethernet]\n%b\n[ipv4]\nmethod=manual\naddress1=10.9.0.1/24,10.9.0.2\n[ipv6]\nmethod=disabled\n' \
    "$1" "$U$2" "${3:-}" "${4:-}" > "$D/$1.nmconnection"; chmod 600 "$D/$1.nmconnection"
}
cable maison 1; cable choisi 2 'zone=Smoky'; cable campus 3
printf '[main]\nplugins=keyfile\nauth-polkit=false\n' > /etc/NetworkManager/NetworkManager.conf
: > /etc/NetworkManager/conf.d/10-globally-managed-devices.conf                 # Ubuntu : câble non géré par défaut
printf '[device-banc]\nmatch-device=interface-name:wan\nmanaged=1\n[connectivity]\nuri=http://10.9.0.2/hotspot.txt\nresponse=OK\ninterval=5\nenabled=true\n' \
  > /etc/NetworkManager/conf.d/99-banc.conf

# le voisin
ip link set lo up
unshare -n sleep 600 & voisin=$!; sleep .3
v() { nsenter -t $voisin -n "$@"; }
ip link add wan type veth peer name pv; ip link set pv netns $voisin
v ip addr add 10.9.0.2/24 dev pv; v ip link set pv up; v ip link set lo up
cat > /run/ecoute.py <<'P'
import socket, sys, threading, time
def tcp(p):
    s = socket.socket(); s.setsockopt(1, 2, 1); s.bind(("", p)); s.listen(9)
    while 1:
        c, _ = s.accept(); c.sendall(b"x"); c.close()
def udp(p):
    s = socket.socket(2, 2); s.bind(("", p))
    while p == 5353:
        try: s.setsockopt(0, 35, socket.inet_aton("224.0.0.251") + socket.inet_aton("10.9.0.1")); break
        except OSError: time.sleep(.2)
    while 1:
        s.recvfrom(99); open("/run/recu", "a").write("udp%d\n" % p)
for x in sys.argv[1:]: threading.Thread(target=tcp if x[0] == "t" else udp, args=(int(x[1:]),)).start()
P
cat > /run/essai.py <<'P'
import socket
for p in (22, 1716, 8080, 27036):
    s = socket.socket(); s.settimeout(1)
    try: s.connect(("10.9.0.1", p)); open("/run/recu", "a").write("tcp%d\n" % p)
    except OSError: pass
u = socket.socket(2, 2); u.setsockopt(0, 32, socket.inet_aton("10.9.0.2"))
for a in (("10.9.0.1", 1716), ("10.9.0.1", 4000), ("10.9.0.1", 5355), ("224.0.0.251", 5353)): u.sendto(b"x", a)
P
cat > /run/portail.py <<'P'
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s): s.send_response(302); s.send_header("Location", "http://portail/"); s.end_headers()
    def log_message(s, *a): pass
http.server.HTTPServer(("", 80), H).serve_forever()
P
python3 /run/ecoute.py t22 t1716 t8080 t27036 u1716 u4000 u5353 u5355 2>/run/ecoute.log &
v python3 /run/ecoute.py t9999 &
# nom de l'essai : zone de la carte | ce que le voisin a pu atteindre
bilan() {
  : > /run/recu; v python3 /run/essai.py; sleep .3
  echo "$1 = $(firewall-cmd --get-zone-of-interface=wan 2>/dev/null || true) | $(sort -u /run/recu | xargs)"
}

dbus-daemon --system --fork
firewalld --nofork --nopid >/run/firewalld.log 2>&1 &
for _ in $(seq 50); do firewall-cmd --state >/dev/null 2>&1 && break; sleep .2; done
$(find /usr/libexec/nm-dispatcher /usr/lib/NetworkManager/nm-dispatcher -maxdepth 0 2>/dev/null | head -1) --persist >/run/dispatcher.log 2>&1 &
NetworkManager -n >/run/nm.log 2>&1 &
for _ in $(seq 50); do nmcli -t general >/dev/null 2>&1 && break; sleep .2; done
set +e
accroche=/usr/lib/NetworkManager/dispatcher.d/50-smoky-parefeu

echo "defaut = $(firewall-cmd --get-default-zone) | $(firewall-cmd --check-config 2>&1)"
nmcli connection up maison ifname wan >/dev/null; sleep 1; bilan maison
echo "sortie = $(python3 -c 'import socket; print(socket.create_connection(("10.9.0.2", 9999), 2).recv(1).decode())') | "
# partage de connexion : la carte partagée est en « nm-shared », ses appareils sortent par la carte « Smoky »
echo 1 > /proc/sys/net/ipv4/ip_forward 2>/dev/null
unshare -n sleep 600 & invite=$!; sleep .3
ip link add lan type veth peer name pi; ip link set pi netns $invite; ip addr add 10.8.0.1/24 dev lan; ip link set lan up
nsenter -t $invite -n sh -c 'ip addr add 10.8.0.2/24 dev pi; ip link set pi up; ip route add default via 10.8.0.1'
v ip route add 10.8.0.0/24 via 10.9.0.1
firewall-cmd --quiet --zone=nm-shared --change-interface=lan
echo "partage = $(nsenter -t $invite -n python3 -c 'import socket; print(socket.create_connection(("10.9.0.2", 9999), 2).recv(1).decode())' 2>&1 | tail -n 1) | "
# 802.1X : l'authentification demanderait un commutateur ; le profil actif reçoit la section, puis le vrai script est lancé
nmcli connection up campus ifname wan >/dev/null; sleep 1; bilan campus-avant
cable campus 3 '' '[802-1x]\neap=peap;\nidentity=secret@univ.fr\npassword=MOTDEPASSE\nphase2-auth=mschapv2\n'
nmcli connection reload; sleep .5
echo "sans-effet = $("$accroche" wan down; "$accroche" lan up; "$accroche" "" connectivity-change; CONNECTIVITY_STATE=FULL "$accroche" "" connectivity-change; "$accroche") | "
echo "message = $("$accroche" wan up 2>&1) | "; bilan campus
firewall-cmd --quiet --reload; bilan campus-reload
nmcli connection up maison ifname wan >/dev/null; sleep 1; bilan retour-maison
# Smoky a remis la zone de Fedora par défaut : le script ne touche plus à rien
nmcli connection up campus ifname wan >/dev/null 2>&1 || true
nmcli connection up maison ifname wan >/dev/null; sleep .5
firewall-cmd --quiet --set-default-zone=FedoraWorkstation; "$accroche" wan up; bilan zone-fedora
firewall-cmd --quiet --set-default-zone=Smoky
# portail : NetworkManager le voit seul (redirection HTTP) et prévient le script
v python3 /run/portail.py &
for _ in $(seq 60); do nmcli -g GENERAL.IP4-CONNECTIVITY device show wan | grep -q portal && break; sleep .5; done; sleep 2
bilan portail
nmcli connection up choisi ifname wan >/dev/null; sleep 7; bilan choisi
echo "journal = $(cat /run/dispatcher.log | xargs) | "
