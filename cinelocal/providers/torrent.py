"""
Moteur torrent (libtorrent, le moteur de qBittorrent), verrouillé sur une
interface réseau.

Tout le trafic torrent est lié à l'interface choisie dans les Paramètres
(celle du VPN) avec SO_BINDTODEVICE : si le VPN tombe, le noyau refuse les
paquets au lieu de les faire sortir par la connexion normale. En complément,
`cinelocal.downloads` ferme la session dès que l'interface disparaît.

libtorrent est OPTIONNEL : sans lui, le reste de CineLocal fonctionne et
l'interface explique quoi installer.
"""

import logging
import re
import socket
import struct
import time
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection

from .. import config

try:
    import fcntl
except ImportError:             # hors Linux/macOS
    fcntl = None

try:
    import libtorrent as lt
except ImportError:
    lt = None

log = logging.getLogger(__name__)

ANY_INTERFACE = "*"             # choix explicite « sans VPN »
_MAX_TORRENT_SIZE = 20 * 1024 * 1024


class TorrentError(Exception):
    """Erreur affichable dans l'interface."""


# ─── Interfaces réseau ───────────────────────────────────────────────────────

def interface_up(name: str) -> bool:
    """Vrai si l'interface existe et possède une adresse IPv4."""
    if name == ANY_INTERFACE:
        return True
    if fcntl is None:
        return name in (n for _, n in socket.if_nameindex())
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            fcntl.ioctl(s.fileno(), 0x8915,      # SIOCGIFADDR
                        struct.pack("256s", name.encode()[:15]))
            return True
        except OSError:
            return False


def list_interfaces() -> list:
    """Interfaces actives, celles qui ressemblent à un VPN en premier."""
    vpn = re.compile(r"^(tun|tap|wg|ppp|utun)|vpn|cyberghost|proton|nord|mullvad", re.IGNORECASE)
    names = [n for _, n in socket.if_nameindex() if n != "lo" and interface_up(n)]
    items = [{"name": n, "vpn": bool(vpn.search(n))} for n in names]
    return sorted(items, key=lambda i: (not i["vpn"], i["name"]))


# ─── Lecture d'un lien ───────────────────────────────────────────────────────

class _BoundAdapter(HTTPAdapter):
    """Adaptateur requests dont les connexions passent par UNE interface."""

    def __init__(self, interface: str):
        self._options = [*HTTPConnection.default_socket_options,
                         (socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")]
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, socket_options=self._options, **kwargs)


def _fetch(url: str, interface: str) -> str | bytes:
    """Contenu d'un .torrent, ou lien magnet si l'URL y redirige."""
    session = requests.Session()
    if interface != ANY_INTERFACE:
        session.trust_env = False                # un proxy contournerait le VPN
        for scheme in ("http://", "https://"):
            session.mount(scheme, _BoundAdapter(interface))
    try:
        for _ in range(6):
            with session.get(url, timeout=20, stream=True, allow_redirects=False) as r:
                target = r.headers.get("Location")
                if r.is_redirect and target:
                    if target.startswith("magnet:"):
                        return target
                    url = urljoin(url, target)
                    continue
                r.raise_for_status()
                data = b""
                for chunk in r.iter_content(65536):
                    data += chunk
                    if len(data) > _MAX_TORRENT_SIZE:
                        raise TorrentError("Ce lien renvoie un fichier trop gros pour un .torrent")
                return data
        raise TorrentError("Trop de redirections sur ce lien")
    except requests.RequestException as e:
        raise TorrentError(f"Lien inaccessible : {e}")


def resolve_link(link: str | bytes, interface: str) -> tuple[str, bytes | None, str]:
    """
    Valide un lien magnet, une URL de .torrent ou le contenu d'un .torrent.
    Renvoie (magnet ou "", contenu du .torrent ou None, empreinte).
    """
    content = link
    if isinstance(link, bytes):
        pass
    elif re.match(r"https?://", link, re.IGNORECASE):
        content = _fetch(link, interface)
    elif not link.startswith("magnet:"):
        raise TorrentError("Lien invalide : colle un lien magnet: ou l'adresse d'un fichier .torrent")
    try:
        params = _parse(content)
    except RuntimeError:
        raise TorrentError(
            "Lien magnet invalide" if isinstance(content, str) else
            "Cette adresse ne renvoie pas un fichier .torrent (page de connexion ?). "
            "Essaie avec le lien magnet.")
    digest = str(params.info_hashes.get_best())
    return (content, None, digest) if isinstance(content, str) else ("", content, digest)


def _parse(content: str | bytes):
    if isinstance(content, str):
        return lt.parse_magnet_uri(content)
    return lt.load_torrent_buffer(content)


# ─── Session ─────────────────────────────────────────────────────────────────

class Engine:
    """
    Session libtorrent liée à une interface. Utilisée par UN SEUL thread (la
    boucle de `cinelocal.downloads`) ; les torrents sont désignés par l'id de
    leur téléchargement.
    """

    def __init__(self, interface: str):
        self.interface = interface
        bound = interface != ANY_INTERFACE
        port = config.TORRENT_PORT
        cat = lt.alert.category_t
        self._session = lt.session({
            "listen_interfaces": f"{interface}:{port}" if bound else f"0.0.0.0:{port},[::]:{port}",
            "outgoing_interfaces": interface if bound else "",
            "dht_bootstrap_nodes": config.TORRENT_DHT_NODES,
            "enable_lsd": False,                 # pas d'annonces sur le réseau local
            "enable_upnp": False,
            "enable_natpmp": False,
            # Aucune file d'attente : un torrent sans source ne doit pas bloquer les autres.
            "active_downloads": -1,
            "active_limit": -1,
            "connections_limit": 400,            # au total, partagé entre les torrents
            "stop_tracker_timeout": 2,
            "alert_mask": cat.error_notification | cat.storage_notification | cat.status_notification,
        })
        self._handles = {}

    def listening(self) -> bool:
        """Faux si libtorrent n'a pu ouvrir aucun port sur l'interface."""
        return self._session.is_listening()

    def ids(self) -> list:
        return list(self._handles)

    def add(self, job_id: str, save_path: str, content: str | bytes, resume: bytes | None,
            wanted: dict | None):
        """Ajoute un torrent. `wanted` : {index: taille} des fichiers à télécharger."""
        params = None
        if resume:
            try:
                params = lt.read_resume_data(resume)
            except RuntimeError as e:
                log.warning("Reprise illisible, revérification complète : %s", e)
        params = params or _parse(content)
        params.save_path = save_path
        if wanted is not None and params.ti:
            params.file_priorities = _priorities(params.ti, wanted)
        self._handles[job_id] = self._session.add_torrent(params)

    def files(self, job_id: str) -> list | None:
        """[(index, chemin, taille)], ou None tant que les métadonnées manquent."""
        info = self._handles[job_id].torrent_file()
        if info is None:
            return None
        fs = info.files()
        return [(i, fs.file_path(i), fs.file_size(i)) for i in range(fs.num_files())]

    def select(self, job_id: str, wanted: dict):
        handle = self._handles[job_id]
        handle.prioritize_files(_priorities(handle.torrent_file(), wanted))

    def status(self, job_id: str, wanted: dict) -> dict:
        handle = self._handles[job_id]
        st = handle.status()
        total = sum(wanted.values())
        done = 0
        if wanted:
            # Seules les pièces vérifiées comptent.
            progress = handle.file_progress(flags=lt.torrent_handle.piece_granularity)
            if progress:                         # vide tant que le torrent s'initialise
                done = sum(min(progress[i], size) for i, size in wanted.items())
        return {
            "error":    st.errc.message() if st.errc.value() else None,
            "checking": st.state in (st.states.checking_files, st.states.checking_resume_data),
            "queued":   bool(st.flags & lt.torrent_flags.paused),
            "peers":    st.num_peers,
            "rate":     st.download_payload_rate,
            "done":     done,
            "total":    total,
            "complete": bool(wanted) and done >= total,
        }

    def flush(self, job_id: str):
        """Demande l'écriture sur disque ; confirmée par ("flushed", id)."""
        self._handles[job_id].flush_cache()

    def save_resume(self):
        for handle in self._handles.values():
            if handle.need_save_resume_data():
                handle.save_resume_data(lt.torrent_handle.save_info_dict)

    def events(self) -> list:
        """[("resume", id, données) | ("flushed", id, None)] depuis le dernier appel."""
        out = []
        for a in self._session.pop_alerts():
            if isinstance(a, lt.save_resume_data_alert):
                kind, data = "resume", lt.write_resume_data_buf(a.params)
            elif isinstance(a, lt.cache_flushed_alert):
                kind, data = "flushed", None
            else:
                if isinstance(a, lt.listen_failed_alert):
                    log.warning("Torrent : %s", a.message())
                continue
            job_id = next((j for j, h in self._handles.items() if h == a.handle), None)
            if job_id:
                out.append((kind, job_id, data))
        return out

    def remove(self, job_id: str):
        """Retire le torrent de la session (les fichiers restent sur le disque)."""
        handle = self._handles.pop(job_id, None)
        if handle is not None:
            self._session.remove_torrent(handle)

    def close(self) -> list:
        """Arrête tout trafic. Renvoie les dernières données de reprise."""
        self._session.pause()
        pending = 0
        for handle in self._handles.values():
            handle.save_resume_data(lt.torrent_handle.save_info_dict)
            pending += 1
        events, deadline = [], time.time() + 5
        while pending > len(events) and time.time() < deadline:
            self._session.wait_for_alert(500)
            events += [e for e in self.events() if e[0] == "resume"]
        self._handles.clear()
        self._session = None
        return events


def _priorities(info, wanted: dict) -> list:
    return [4 if i in wanted else 0 for i in range(info.files().num_files())]
