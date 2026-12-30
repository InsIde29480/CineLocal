"""
Recherche de torrents avec les greffons de qBittorrent.

CineLocal ne contient aucun greffon : il exécute ceux que l'utilisateur dépose
dans SEARCH_PLUGINS_DIR (mêmes fichiers .py que qBittorrent). Un greffon est du
code Python : son ajout ne se fait donc que sur le serveur, jamais par le site.

Chaque greffon tourne dans son propre processus, en parallèle des autres : s'il
plante ou reste bloqué, il n'affecte ni les autres ni le serveur. Son trafic
passe par la même interface réseau (VPN) que les téléchargements.
"""

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import config
from .parsing import detect_quality, guess_name
from .settings import SETTINGS

log = logging.getLogger(__name__)

_RUNNER = Path(__file__).parent / "providers" / "search_plugins" / "run.py"
_KEEP_SEARCHES = 5
_MAX_RESULTS = 500              # par greffon

_lock = threading.Lock()
_searches = {}                  # id -> recherche (les dernières seulement)
_plugins = (None, [])           # (signature du dossier, liste)


class SearchError(Exception):
    """Erreur affichable dans l'interface."""


def _command(*args) -> list:
    return [sys.executable, "-I", str(_RUNNER), str(config.SEARCH_PLUGINS_DIR),
            SETTINGS["torrent_interface"] or "-", *args]


def _env(**extra) -> dict:
    # Un proxy hérité du système contournerait le VPN.
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    return env | extra


# ─── Greffons ────────────────────────────────────────────────────────────────

def plugins() -> list:
    """Greffons présents, avec l'erreur de ceux qui ne se chargent pas."""
    global _plugins
    try:
        signature = sorted((f.name, f.stat().st_mtime_ns)
                           for f in config.SEARCH_PLUGINS_DIR.glob("*.py"))
    except OSError:
        signature = []
    if not signature:
        return []
    with _lock:
        if _plugins[0] != signature:
            try:
                out = subprocess.run(_command("list"), capture_output=True, text=True,
                                     timeout=30, env=_env()).stdout
            except subprocess.TimeoutExpired:
                raise SearchError("Un greffon de recherche bloque au chargement")
            _plugins = (signature, [json.loads(line) for line in out.splitlines()])
        return _plugins[1]


def _plugin(name: str) -> dict:
    found = next((p for p in plugins() if p["id"] == name and not p["error"]), None)
    if found is None:
        raise SearchError("Greffon de recherche introuvable")
    return found


# ─── Recherche ───────────────────────────────────────────────────────────────

def start(words: str, kind: str) -> str:
    words = " ".join(words.split())[:200]
    if not words:
        raise SearchError("Indique ce que tu cherches")
    category = "tv" if kind == "series" else "movies"
    # Sans la bonne catégorie, un greffon cherche partout ; seuls ceux réservés
    # aux séries sont écartés quand on cherche un film.
    usable = [p for p in plugins() if not p["error"] and not (
              category == "movies" and "tv" in p["categories"] and "movies" not in p["categories"])]
    if not usable:
        raise SearchError("Aucun greffon de recherche utilisable : voir le README")

    search = {"id": uuid.uuid4().hex, "kind": kind, "results": [], "procs": [],
              "engines": {p["id"]: {"id": p["id"], "name": p["name"], "status": "running",
                                    "count": 0, "error": None} for p in usable}}
    with _lock:
        for old in _searches.values():
            _kill(old)                           # une seule recherche à la fois
        while len(_searches) >= _KEEP_SEARCHES:
            del _searches[next(iter(_searches))]
        _searches[search["id"]] = search
    for p in usable:
        threading.Thread(target=_run, args=(search, p["id"], category, words), daemon=True).start()
    return search["id"]


def _kill(search: dict):
    search["stopped"] = True
    for proc in search["procs"]:
        proc.kill()


def _run(search: dict, name: str, category: str, words: str):
    engine = search["engines"][name]
    try:
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err:
            with _lock:
                if search.get("stopped"):
                    engine["status"] = "done"
                    return
                proc = subprocess.Popen(_command("search", name, category, words), text=True,
                                        stdout=subprocess.PIPE, stderr=err, env=_env())
                search["procs"].append(proc)
            late = threading.Event()
            timer = threading.Timer(config.SEARCH_TIMEOUT, lambda: (late.set(), proc.kill()))
            timer.start()
            with proc.stdout:
                for line in proc.stdout:
                    _add_result(search, engine, line)
            code = proc.wait()
            timer.cancel()
            err.seek(0)
            detail = err.read().strip().splitlines()[-1:]
        if late.is_set():
            engine["error"] = "trop lent, arrêté"
        elif not search.get("stopped") and not engine["error"] and (code or (detail and not engine["count"])):
            engine["error"] = (detail or ["a échoué"])[0][:200]
        if engine["error"]:
            log.info("Recherche, greffon %s : %s", name, engine["error"])
    except Exception as e:
        log.exception("Recherche avec le greffon %s", name)
        engine["error"] = str(e)
    engine["status"] = "done"


def _add_result(search: dict, engine: dict, line: str):
    try:
        r = json.loads(line)
        link = r["link"]
    except (ValueError, TypeError, KeyError):
        return                                   # affichage parasite du greffon
    if link.rstrip("/") == r["site"].rstrip("/"):
        engine["error"] = r["name"][:200]        # Jackett signale ses erreurs ainsi
        return
    if not r["name"] or not link.startswith(("magnet:", "http://", "https://")):
        return
    if engine["count"] >= _MAX_RESULTS:
        return
    label, height = detect_quality(r["name"] + ".mkv")    # attend un nom de fichier
    with _lock:
        engine["count"] += 1
        search["results"].append({
            "name": r["name"], "link": link, "size": r["size"], "seeds": r["seeds"],
            "leech": r["leech"], "date": r["date"], "engine": engine["id"],
            "page": r["page"] if r["page"].startswith(("http://", "https://")) else "",
            "height": height if label != "HD" else 0,
            "guess": guess_name(r["name"], search["kind"] == "series"),
        })


def status(search_id: str) -> dict | None:
    with _lock:
        search = _searches.get(search_id)
        if search is None:
            return None
        engines = [dict(e) for e in search["engines"].values()]
        return {"running": any(e["status"] == "running" for e in engines),
                "engines": engines, "results": list(search["results"])}


def stop(search_id: str) -> bool:
    with _lock:
        search = _searches.get(search_id)
        if search:
            _kill(search)
        return search is not None


# ─── Lien d'un résultat ──────────────────────────────────────────────────────

def fetch(engine: str, link: str) -> str | bytes | None:
    """
    Magnet ou contenu .torrent d'un résultat dont le lien passe par son greffon
    (page web du site, adresse Jackett…). None si le lien s'utilise tel quel.
    """
    if link.startswith("magnet:") or not _plugin(engine)["fetch"]:
        return None
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run(_command("fetch", engine, link), capture_output=True, text=True,
                               timeout=60, env=_env(TMPDIR=tmp))
        except subprocess.TimeoutExpired:
            raise SearchError("Le site ne répond pas")
        lines = r.stdout.splitlines()
        content = json.loads(lines[-1])["content"] if lines else ""
        if content.startswith("magnet:"):
            return content
        path = Path(content).resolve() if content else None
        if path and path.is_file() and Path(tmp).resolve() in path.parents:
            return path.read_bytes()
    log.warning("Lien %s non résolu en %.0f s : %s", engine, time.time() - started,
                (r.stderr.strip().splitlines() or ["aucune réponse"])[-1])
    raise SearchError("Ce résultat ne donne pas de torrent. Essaies-en un autre.")
