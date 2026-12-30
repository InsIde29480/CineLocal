"""
Exécute UN greffon de recherche qBittorrent dans son propre processus.

    run.py <dossier des greffons> <interface ou *> list
    run.py <dossier des greffons> <interface ou *> search <greffon> <catégorie> <mots>
    run.py <dossier des greffons> <interface ou *> fetch <greffon> <lien>

Lancé par `cinelocal.search` ; répond en lignes JSON. Le reste de ce que le
greffon affiche est ignoré.
"""

import contextlib
import importlib
import io
import ipaddress
import socket
import sys
import traceback
import types
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

import helpers  # noqa: E402
from novaprinter import emit  # noqa: E402


def lock_to_interface(interface: str):
    """
    Attache au VPN toute connexion vers Internet, au moment où elle s'ouvre. Le
    contrôle est fait par l'interpréteur (audit hook) : il vaut pour toutes les
    bibliothèques Python du greffon. Seul le réseau local reste joignable
    directement, pour un Jackett installé à la maison.
    """
    def hook(event, args):
        if event not in ("socket.connect", "socket.sendto"):
            return
        sock, address = args
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return
        host = str(address[0]).split("%")[0]
        try:
            ip = ipaddress.ip_address(host)
            local = ip.is_loopback or ip.is_private
        except ValueError:
            local = host == "localhost"
        if not local:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode() + b"\0")
    sys.addaudithook(hook)


def load(folder: Path, name: str):
    """Classe du greffon : elle porte le nom de son fichier."""
    if "engines" not in sys.modules:
        package = types.ModuleType("engines")
        package.__path__ = [str(folder)]
        sys.modules["engines"] = package
    return getattr(importlib.import_module(f"engines.{name}"), name)


def list_plugins(folder: Path):
    for file in sorted(folder.glob("*.py")):
        if file.stem.startswith("_"):
            continue
        item = {"id": file.stem, "name": file.stem, "categories": [], "fetch": False, "error": None}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                plugin = load(folder, file.stem)
            item["name"] = str(plugin.name)
            item["categories"] = [str(c) for c in getattr(plugin, "supported_categories", {"all": 0})]
            item["fetch"] = hasattr(plugin, "download_torrent")
        except Exception as e:
            item["error"] = f"{type(e).__name__} : {e}"
        emit(item)


def search(folder: Path, name: str, category: str, words: str):
    plugin = load(folder, name)()
    if hasattr(plugin, "supported_categories"):
        plugin.search(quote(words), category if category in plugin.supported_categories else "all")
    else:
        plugin.search(quote(words))


def fetch(folder: Path, name: str, link: str):
    """Le greffon répond « <magnet ou fichier> <adresse> »."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        plugin = load(folder, name)()
        if hasattr(plugin, "download_torrent"):
            plugin.download_torrent(link)
        else:
            print(helpers.download_file(link))
    lines = printed.getvalue().strip().splitlines()
    emit({"content": lines[-1].rsplit(" ", 1)[0] if lines else ""})


def main():
    folder, interface, action, *args = sys.argv[1:]
    socket.setdefaulttimeout(20)
    if interface != "*":
        lock_to_interface(interface)
    try:
        {"list": list_plugins, "search": search, "fetch": fetch}[action](Path(folder), *args)
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
