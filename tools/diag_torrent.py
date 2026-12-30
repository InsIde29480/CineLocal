#!/usr/bin/env python3
"""
Diagnostic des téléchargements CineLocal : pourquoi un torrent n'avance pas ?

    python3 tools/diag_torrent.py [lien magnet]

Sans argument, teste le premier téléchargement en attente. À lancer sur le
serveur, avec l'utilisateur du service. Ne télécharge rien, ne modifie rien, et
n'affiche ni adresse IP publique ni adresse complète des trackers (elle peut
contenir une clé personnelle). Dure moins d'une minute.
"""

import json
import re
import socket
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path.home() / "storage/6TO"
DURATION = 35
DHT_NODES = ("dht.libtorrent.org:25401", "router.bittorrent.com:6881",
             "dht.transmissionbt.com:6881", "router.utorrent.com:6881")


def load(name):
    try:
        return json.loads((BASE / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def line(ok, text):
    print(f"  {'OK   ' if ok else 'ÉCHEC'} {text}", flush=True)
    return ok


def bound(kind, interface):
    s = socket.socket(socket.AF_INET, kind)
    s.settimeout(5)
    if interface:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
    return s


def tcp_works(interface):
    for host in ("1.1.1.1", "9.9.9.9"):
        try:
            with bound(socket.SOCK_STREAM, interface) as s:
                s.connect((host, 443))
                return True
        except OSError as e:
            error = e
    print(f"        ({error})")
    return False


def udp_works(interface):
    # Une question DNS minimale : « example.com, type A ».
    query = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    for host in ("1.1.1.1", "9.9.9.9"):
        try:
            with bound(socket.SOCK_DGRAM, interface) as s:
                s.sendto(query, (host, 53))
                return bool(s.recv(512))
        except OSError as e:
            error = e
    print(f"        ({error})")
    return False


def sysctl(name):
    try:
        return Path("/proc/sys/net/ipv4/conf", name, "rp_filter").read_text().strip()
    except OSError:
        return "?"


def reply_device(interface):
    """Interface par laquelle Linux renvoie un paquet portant l'adresse du VPN."""
    def ip(*args):
        return subprocess.run(["ip", "-4", *args], capture_output=True, text=True).stdout
    try:
        address = re.search(r"inet ([\d.]+)", ip("-o", "addr", "show", "dev", interface))
        route = re.search(r" dev (\S+)", ip("route", "get", "1.1.1.1", "from", address.group(1)))
        return route.group(1)
    except (OSError, AttributeError):
        return "?"


def main():
    warnings.simplefilter("ignore", DeprecationWarning)
    interface = load(".cinelocal_settings.json").get("torrent_interface") or "tun0"
    device = "" if interface == "*" else interface
    jobs = [j for j in load(".cinelocal_downloads.json").get("jobs", [])
            if j.get("magnet") and j["status"] in ("metadata", "downloading", "error")]
    magnet = sys.argv[1] if len(sys.argv) > 1 else (jobs[0]["magnet"] if jobs else "")

    print(f"1. Réseau par l'interface « {interface} »")
    tcp = line(tcp_works(device), "connexion TCP vers Internet")
    udp = line(udp_works(device), "échange UDP vers Internet")
    if device:
        back = reply_device(device)
        line(back == device, f"réponses automatiques de Linux renvoyées par {back}"
             + ("" if back == device else " : fuite possible, installe deploy/vpn-route.sh (README)"))
    strict = "1" == max(sysctl("all"), sysctl(interface))    # Linux applique le plus grand des deux
    print(f"        rp_filter : all={sysctl('all')} {interface}={sysctl(interface)}")
    if not tcp and not udp:
        print("3. Conclusion\n  Rien ne revient par cette interface : le torrent n'est pas en cause.")
        if strict:
            print(f"  rp_filter=1 jette les réponses du VPN. À corriger avec :\n"
                  f"  sudo sysctl -w net.ipv4.conf.all.rp_filter=2 net.ipv4.conf.{interface}.rp_filter=2")
        else:
            print("  Vérifie la connexion VPN : sudo journalctl -u 'openvpn*' -n 40")
        return

    try:
        import libtorrent as lt
    except ImportError:
        line(False, "libtorrent n'est pas installé pour ce Python")
        return
    print(f"2. Torrent (libtorrent {lt.__version__}, {DURATION} s)")
    if not magnet.startswith("magnet:"):
        line(False, "aucun lien magnet à tester : relance avec le lien entre apostrophes")
        return
    try:
        params = lt.parse_magnet_uri(magnet)
    except RuntimeError as e:
        line(False, f"lien magnet invalide : {e}")
        return
    print(f"        trackers dans le lien : {len(params.trackers)}")
    resolved = 0
    for node in DHT_NODES:
        try:
            socket.getaddrinfo(node.split(":")[0], None, socket.AF_INET)
            resolved += 1
        except OSError:
            print(f"        nom introuvable (DNS) : {node.split(':')[0]}")

    cat = lt.alert.category_t
    session = lt.session({
        "listen_interfaces": f"{device or '0.0.0.0'}:6891", "outgoing_interfaces": device,
        "enable_lsd": False, "enable_upnp": False, "enable_natpmp": False,
        "dht_bootstrap_nodes": ",".join(DHT_NODES), "stop_tracker_timeout": 1,
        "alert_mask": cat.error_notification | cat.status_notification
                      | cat.tracker_notification | cat.dht_notification,
    })
    trackers, listening, dht_peers, best, found = {}, False, 0, 0, False
    with tempfile.TemporaryDirectory() as tmp:
        params.save_path = tmp
        params.flags |= lt.torrent_flags.default_dont_download
        handle = session.add_torrent(params)
        end = time.time() + DURATION
        while time.time() < end and not found:
            time.sleep(0.5)
            for a in session.pop_alerts():
                if isinstance(a, lt.listen_succeeded_alert):
                    listening = True
                elif isinstance(a, lt.listen_failed_alert):
                    print(f"        écoute impossible : {a.message()}")
                elif isinstance(a, lt.tracker_reply_alert):
                    trackers[a.url] = f"répond, {a.num_peers} pair(s)"
                elif isinstance(a, lt.tracker_error_alert):
                    if a.local_endpoint[0].startswith("fe80"):
                        continue        # adresse IPv6 locale : jamais utilisable vers Internet
                    trackers.setdefault(a.url, f"ne répond pas : {a.error.message()}")
                elif isinstance(a, lt.dht_get_peers_reply_alert):
                    dht_peers += a.num_peers()
            status = handle.status()
            best, found = max(best, status.num_peers), status.has_metadata
        nodes = session.status().dht_nodes
        session.remove_torrent(handle)

    line(listening, "écoute sur l'interface")
    line(nodes > 0, f"annuaire décentralisé (DHT) : {nodes} nœud(s), {dht_peers} pair(s) annoncé(s)")
    for url, result in trackers.items():
        host = re.sub(r":\d+$", "", urlsplit(url).netloc)
        line(result.startswith("répond"), f"tracker {host} {result}")
    silent = len(params.trackers) - len(trackers)
    if silent > 0 and found:
        print(f"        {silent} tracker(s) pas encore interrogé(s) ou sans réponse (sans importance ici)")
    elif silent > 0:
        line(False, f"{silent} tracker(s) sans aucune réponse")
    line(best > 0 or found, f"pairs connectés : {max(best, int(found))} au maximum")
    line(found, "métadonnées du torrent reçues")

    print("3. Conclusion")
    replies = any(r.startswith("répond") for r in trackers.values())
    announced = dht_peers or any(re.search(r"[1-9]\d* pair", r) for r in trackers.values())
    if not listening:
        print(f"  libtorrent {lt.__version__} ne voit pas l'interface « {interface} », alors qu'elle marche.\n"
              "  Bug connu, corrigé dans la version 2.1.2 : voir « Dépannage » dans le README.\n"
              "  Ni le VPN ni le torrent ne sont en cause.")
    elif found:
        print("  Ce torrent fonctionne par le VPN : relance-le depuis CineLocal.")
    elif not resolved:
        print("  Le serveur n'arrive pas à traduire les noms de domaine : problème de DNS, pas de torrent.")
    elif not nodes and not replies:
        print("  Le VPN fonctionne mais le trafic torrent est bloqué : ce serveur VPN n'accepte\n"
              "  probablement pas le P2P. Essaie un serveur d'un autre pays.")
    elif announced:
        print("  Des pairs sont annoncés mais aucun ne livre le torrent (hors ligne ou injoignables).")
    else:
        print("  Le réseau torrent répond, mais personne ne partage ce torrent : essaie un autre lien.")


if __name__ == "__main__":
    main()
