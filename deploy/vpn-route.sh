#!/bin/sh
# Tout paquet qui porte l'adresse du VPN repart PAR le VPN.
#
# Nécessaire quand seuls les torrents passent par le VPN (redirect-gateway
# ignoré). CineLocal attache bien ses connexions au VPN, mais Linux répond
# lui-même aux paquets arrivant sur un port fermé (« port unreachable », RST) :
# sans cette règle, ces réponses sortent par la box et révèlent l'adresse IP
# réelle aux pairs.
#
# Appelé par OpenVPN à chaque connexion (directive « up », voir le README), qui
# fournit $dev et $ifconfig_local. Peut aussi être lancé à la main :
#   sudo sh deploy/vpn-route.sh
set -e
PATH=/usr/sbin:/usr/bin:/sbin:/bin
dev=${dev:-tun0}
address=${ifconfig_local:-$(ip -4 -o addr show dev "$dev" | awk '{sub("/.*", "", $4); print $4; exit}')}
[ -n "$address" ] || { echo "Pas d'adresse sur $dev : VPN déconnecté ?" >&2; exit 1; }

while ip rule del pref 1000 2>/dev/null; do :; done
ip link set "$dev" up
ip route replace default dev "$dev" table 1000
ip route replace unreachable default metric 4096 table 1000    # VPN coupé : refus, pas de repli
ip rule add pref 1000 from "$address" lookup 1000
