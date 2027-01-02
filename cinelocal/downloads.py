"""
Ajouts lancés depuis l'interface : torrent ou fichier envoyé → conversion → rangement.

Un ajout (« job ») passe par ces états :

    metadata → downloading → processing → converting → done
           uploading       ↗              (ou error, avec « Réessayer »)

Deux threads de fond :
  - la boucle torrent (`_torrent_loop`), seule à toucher à libtorrent ;
  - la boucle de traitement (`_process_loop`), qui convertit et range un fichier
    à la fois.

Chaque job travaille dans <dossier de films>/.cinelocal_downloads/<id>/, sur le
même disque que la destination : le fichier n'apparaît dans la bibliothèque
qu'une fois complet, par un renommage. Les jobs sont enregistrés dans
DOWNLOADS_FILE et reprennent après un redémarrage du service.
"""

import errno
import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import config, library, search, state
from .media import convert
from .parsing import guess_episode, safe_name, strip_quality
from .providers import torrent
from .providers.torrent import TorrentError
from .scanner import start_subtitle_scan
from .settings import SETTINGS

log = logging.getLogger(__name__)

_TORRENT_STATES = ("metadata", "downloading")
_PROCESS_STATES = ("processing", "converting")
_KEEP_FINISHED = 30             # téléchargements terminés gardés dans la liste

_lock  = threading.RLock()
_jobs  = {}                     # id -> dict persisté
_live  = {}                     # id -> avancement instantané (non persisté)
_trash = []                     # dossiers de travail à supprimer (persisté)
_procs = {}                     # id -> processus ffmpeg en cours
_todo  = queue.Queue()          # ids à convertir / ranger
_wake  = threading.Event()
_upload_lock = threading.Lock()  # un seul morceau écrit à la fois
_last_chunk  = {}               # id -> heure du dernier morceau reçu
_engine_problem = None          # moteur démarré mais incapable d'utiliser l'interface


class DownloadError(Exception):
    """Demande refusée, avec un message affichable dans l'interface."""


# ─── Persistance ─────────────────────────────────────────────────────────────

def _save():
    with _lock:
        data = json.dumps({"jobs": list(_jobs.values()), "trash": _trash},
                          ensure_ascii=False, indent=2)
        try:
            tmp = config.DOWNLOADS_FILE.with_suffix(".tmp")
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, config.DOWNLOADS_FILE)
        except OSError as e:
            log.error("Enregistrement des téléchargements impossible : %s", e)


def _load():
    try:
        data = json.loads(config.DOWNLOADS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        log.error("Lecture des téléchargements impossible : %s", e)
        return
    with _lock:
        _trash.extend(data.get("trash", []))
        for job in data.get("jobs", []):
            _jobs[job["id"]] = job
            if "outputs" not in job:                # enregistré avant les versions multiples
                job["outputs"] = [{"version": job.pop("mode"), "root": job["root"],
                                   "folder": job.pop("folder")}]
            if job["status"] in _PROCESS_STATES:    # interrompu par un redémarrage
                job["status"] = "processing"
                _todo.put(job["id"])


def _work_dir(job: dict) -> Path:
    return Path(job["root"]) / config.DOWNLOADS_DIRNAME / job["id"]


def _update(job_id: str, **fields) -> bool:
    """Modifie et enregistre un job. False s'il a été supprimé entre-temps."""
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return False
        job.update(fields)
        _save()
        return True


def _fail(job_id: str, message: str):
    with _lock:
        _live.pop(job_id, None)
        if _update(job_id, status="error", error=message):
            log.warning("Téléchargement en erreur (%s) : %s", _jobs[job_id]["name"], message)


# ─── Réseau / VPN ────────────────────────────────────────────────────────────

def network_problem() -> str | None:
    """Raison pour laquelle aucun torrent ne doit tourner, ou None."""
    if torrent.lt is None:
        return ("Le moteur torrent n'est pas installé sur le serveur "
                "(paquet python3-libtorrent, voir le README).")
    name = SETTINGS["torrent_interface"]
    if not name:
        return "Choisis l'interface réseau du VPN dans ⚙ Paramètres → Téléchargements."
    if not torrent.interface_up(name):
        return f"VPN déconnecté (interface « {name} » absente) : téléchargements en pause."
    return None


# ─── API utilisée par les routes ─────────────────────────────────────────────

def list_jobs() -> dict:
    with _lock:
        jobs = [{k: j.get(k) for k in ("id", "kind", "name", "status", "error", "note")}
                | {"folders": list(dict.fromkeys(o["folder"] for o in j["outputs"])),
                   "placed": sum(len(f.get("made", ())) for f in j["files"]),
                   "files_total": len(j["files"]),
                   "files_done": sum(f["done"] for f in j["files"])}
                | _live.get(j["id"], {}) | _upload_state(j)
                for j in sorted(_jobs.values(), key=lambda j: j["added_at"], reverse=True)]
    return {"problem": network_problem() or _engine_problem, "jobs": jobs}


def _received(job: dict, f: dict) -> int:
    """Octets déjà reçus d'un fichier envoyé : la taille du fichier sur le disque."""
    try:
        return (_work_dir(job) / "data" / f["path"]).stat().st_size
    except OSError:
        return 0


def _upload_state(job: dict) -> dict:
    if job["status"] != "uploading":
        return {}
    files = [{"index": f["index"], "name": f["name"], "size": f["size"],
              "received": _received(job, f)} for f in job["files"]]
    total = sum(f["size"] for f in files)
    return {"files": files, "size": total,
            "progress": sum(f["received"] for f in files) / total,
            "active": time.monotonic() - _last_chunk.get(job["id"], -1e9) < 30}


def destinations() -> list:
    """Dossiers de films configurés, avec place libre et sous-dossiers (2 niveaux)."""
    out = []
    for root in state.MOVIES_DIRS:
        if not root.is_dir():
            continue
        folders = []
        for path, dirs, _ in os.walk(root):
            rel = Path(path).relative_to(root)
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if rel.parts:
                folders.append(rel.as_posix())
            if len(rel.parts) >= 2:
                dirs.clear()
        out.append({"path": str(root), "free": shutil.disk_usage(root).free, "folders": folders})
    return out


def _resolve_folder(root: Path, folder: str) -> Path:
    """Sous-dossier de `root`, existant ou à créer ; ne peut pas en sortir."""
    current = root
    for part in re.split(r"[/\\]+", folder):
        # Un dossier existant garde son nom exact ; un nouveau est assaini.
        if part.startswith(".") or not (current / part).is_dir():
            part = safe_name(part)
        if part:
            current = current / part
    return current


def _existing(folder: Path, stem: str) -> bool:
    return any((folder / f"{stem}{ext}").exists() for ext in config.SUPPORTED_EXTS)


def _destination(version: str, root: str, folder: str) -> dict:
    base = next((d for d in state.MOVIES_DIRS if str(d) == root), None)
    if base is None or not base.is_dir():
        raise DownloadError("Disque de destination introuvable")
    return {"version": version, "root": str(base), "folder": str(_resolve_folder(base, folder))}


def _stem(base: str, version: str) -> str:
    """Le marqueur « 4K » permet à la bibliothèque de reconnaître la version."""
    return f"{base} 4K" if version == "4k" else base


def _missing(outputs: list, base: str) -> list:
    """Versions qui ne sont pas encore dans leur dossier."""
    return [o for o in outputs if not _existing(Path(o["folder"]), _stem(base, o["version"]))]


def _new_job(kind: str, name: str, mode: str, root: str, folder: str, root_4k: str,
             folder_4k: str, season: int | None, episode: int | None) -> dict:
    """
    Vérifie le formulaire et prépare un job, sans l'enregistrer.
    `mode` : une version de `convert.VERSIONS`, ou « both » pour garder la 4K
    (dans root_4k/folder_4k) ET une version 1080p (dans root/folder).
    """
    if kind not in ("movie", "series"):
        raise DownloadError("Choisis film ou série")
    if mode != "both" and mode not in convert.VERSIONS:
        raise DownloadError("Version inconnue")
    name = safe_name(name)
    if mode in ("4k", "both"):
        name = strip_quality(name)
    if not name:
        raise DownloadError("Indique le nom du film ou de la série")
    # Le travail se fait sur le disque de la première version : en 4K, le fichier
    # téléchargé y reste, sans copie.
    outputs = ([_destination("4k", root_4k, folder_4k), _destination("1080p", root, folder)]
               if mode == "both" else [_destination(mode, root, folder)])
    if kind == "movie" and not _missing(outputs, name):
        raise DownloadError(f"« {name} » existe déjà dans ce dossier")
    return {
        "id": uuid.uuid4().hex[:12], "kind": kind, "name": name, "source": "torrent",
        "magnet": None, "hash": None, "root": outputs[0]["root"], "outputs": outputs,
        "season": season, "episode": episode, "files": [], "downloaded": False,
        "status": "metadata", "error": None, "note": None, "added_at": time.time(),
    }


def add(link: str, engine: str, **form) -> str:
    """Ajoute un torrent. `engine` : greffon de recherche d'où vient le lien, sinon vide."""
    problem = network_problem()
    if problem:
        raise DownloadError(problem)
    job = _new_job(**form)
    try:
        content = search.fetch(engine, link) if engine else None
        job["magnet"], content, job["hash"] = torrent.resolve_link(content or link, SETTINGS["torrent_interface"])
    except (TorrentError, search.SearchError) as e:
        raise DownloadError(str(e))
    _register(job, content)
    _wake.set()
    return job["id"]


def add_upload(files: list, **form) -> dict:
    """
    Prépare l'envoi de vidéos par le navigateur. `files` : [(nom, taille)].
    Renvoie l'id et les fichiers attendus : certains peuvent être ignorés
    (épisode déjà présent…).
    """
    job = _new_job(**form)
    if not files:
        raise DownloadError("Choisis un fichier vidéo")
    if job["kind"] == "movie" and len(files) > 1:
        raise DownloadError("Un seul fichier à la fois pour un film")
    for name, size in files:
        if Path(name).suffix.lower() not in config.VIDEO_INPUT_EXTS:
            raise DownloadError(f"Ce n'est pas une vidéo reconnue : {name}")
        if size <= 0:
            raise DownloadError(f"Fichier vide : {name}")
    planned, note = _plan(job, [(i, name, size) for i, (name, size) in enumerate(files)])
    for f in planned:
        # Le nom d'origine n'est jamais utilisé comme chemin sur le serveur.
        f["name"], f["path"] = f["path"], f"{f['index']}{Path(f['path']).suffix.lower()}"
    job.update(source="upload", status="uploading", files=planned, note=note)
    _register(job, None)
    return {"id": job["id"], "files": [{"index": f["index"], "size": f["size"], "received": 0}
                                       for f in planned]}


def receive(job_id: str, index: int, offset: int, data: bytes) -> int:
    """
    Ajoute un morceau à un fichier envoyé et renvoie le nombre d'octets reçus.
    Un morceau qui ne suit pas le précédent est ignoré : le navigateur repart de
    la position renvoyée, ce qui suffit pour reprendre après une coupure.
    """
    with _upload_lock:
        with _lock:
            job = _jobs.get(job_id)
            f = next((f for f in job["files"] if f["index"] == index), None) if job else None
            if f is None or job.get("source") != "upload":
                raise DownloadError("Cet envoi a été annulé")
            if job["status"] != "uploading":
                return f["size"]                    # déjà complet
        have = _received(job, f)
        if offset != have:
            return have
        if offset + len(data) > f["size"]:
            raise DownloadError("Ce n'est pas le même fichier qu'au départ")
        path = _work_dir(job) / "data" / f["path"]
        try:
            with open(path, "ab") as out:
                out.write(data)
        except FileNotFoundError:
            raise DownloadError("Disque de destination absent ou envoi annulé")
        except OSError as e:
            try:
                os.truncate(path, have)             # pas de morceau incomplet
            except OSError:
                pass
            raise DownloadError("Le disque est plein" if e.errno == errno.ENOSPC
                                else f"Écriture impossible : {e}")
        _last_chunk[job_id] = time.monotonic()
        if all(_received(job, g) == g["size"] for g in job["files"]):
            _last_chunk.pop(job_id, None)
            if _update(job_id, status="processing", downloaded=True):
                _todo.put(job_id)
        return have + len(data)


def _register(job: dict, content: bytes | None):
    """Enregistre un job et crée son dossier de travail. `content` : fichier .torrent."""
    kind, name, outputs = job["kind"], job["name"], job["outputs"]
    with _lock:
        for other in _jobs.values():
            if other["status"] == "done":
                continue
            if job["hash"] and other["hash"] == job["hash"]:
                raise DownloadError(f"Ce torrent est déjà dans la liste (« {other['name']} »)")
            if kind == other["kind"] == "movie" and other["name"] == name and any(
                    (o["folder"], o["version"]) == (p["folder"], p["version"])
                    for o in outputs for p in other["outputs"]):
                raise DownloadError(f"« {name} » est déjà en cours d'ajout")
        try:
            for o in outputs:                       # sert aussi de témoin, voir _check_disk
                (Path(o["root"]) / config.DOWNLOADS_DIRNAME).mkdir(exist_ok=True)
            _work_dir(job).mkdir()
            (_work_dir(job) / "data").mkdir()
            if content:
                (_work_dir(job) / "source.torrent").write_bytes(content)
        except OSError as e:
            raise DownloadError(f"Écriture impossible sur ce disque : {e}")
        _jobs[job["id"]] = job
        finished = sorted((j for j in _jobs.values() if j["status"] == "done"),
                          key=lambda j: j["added_at"], reverse=True)
        for old in finished[_KEEP_FINISHED:]:
            del _jobs[old["id"]]
        _save()
    log.info("Ajout (%s) : %s → %s", job["source"], name, " + ".join(o["folder"] for o in outputs))


def remove(job_id: str) -> bool:
    """Retire un job. S'il n'est pas terminé, l'annule et supprime ses fichiers partiels."""
    with _lock:
        job = _jobs.pop(job_id, None)
        if job is None:
            return False
        _live.pop(job_id, None)
        proc = _procs.get(job_id)
        if proc:
            proc.kill()
        if job["status"] != "done":
            _trash.append(str(_work_dir(job)))
        _save()
    _wake.set()
    return True


def retry(job_id: str) -> bool:
    with _lock:
        job = _jobs.get(job_id)
        if job is None or job["status"] != "error":
            return False
        if job["downloaded"]:
            _update(job_id, status="processing", error=None)
            _todo.put(job_id)
        elif job.get("source") == "upload":
            _update(job_id, status="uploading", error=None)
        else:
            _update(job_id, status="downloading" if job["files"] else "metadata", error=None)
    _wake.set()
    return True


# ─── Choix des fichiers du torrent ───────────────────────────────────────────

def _still_to_write(job: dict) -> int:
    """Octets que les AUTRES ajouts vont encore écrire sur le même disque."""
    disk = os.stat(job["root"]).st_dev
    total = 0
    with _lock:
        for other in _jobs.values():
            if other["id"] == job["id"] or other["status"] not in ("downloading", "uploading"):
                continue
            try:
                if os.stat(other["root"]).st_dev != disk:
                    continue
            except OSError:
                continue                            # disque absent
            if other["status"] == "uploading":
                total += sum(f["size"] - _received(other, f) for f in other["files"])
                continue
            size = sum(f["size"] for f in other["files"] if not f["done"])
            total += round(size * (1 - _live.get(other["id"], {}).get("progress", 0)))
    return total


def _plan(job: dict, files: list) -> tuple[list, str | None]:
    """
    Choisit les fichiers à télécharger et leur nom final.
    Renvoie (fichiers, remarque) ; lève DownloadError si rien n'est exploitable.
    """
    videos = [f for f in files if Path(f[1]).suffix.lower() in config.VIDEO_INPUT_EXTS]
    videos = [f for f in videos if not re.search(r"\bsample\b", f[1], re.IGNORECASE)] or videos
    if not videos:
        raise DownloadError("Aucune vidéo dans ce torrent (archive ou autre contenu)")
    videos.sort(key=lambda f: f[2], reverse=True)       # à cible égale, le plus gros gagne
    notes, chosen = [], {}

    if job["kind"] == "movie":
        chosen[job["name"]] = videos[0]
        if len(videos) > 1:
            notes.append(f"{len(videos) - 1} autre(s) vidéo(s) du torrent ignorée(s), "
                         f"gardée : {Path(videos[0][1]).name}")
    else:
        unknown, present, doubles = [], 0, 0
        for f in videos:
            if len(videos) == 1 and job["episode"]:
                found = guess_episode(f[1], job["season"])
                ep = (job["season"] or (found[0] if found else 1), job["episode"])
            else:
                ep = guess_episode(f[1], job["season"])
            if ep is None:
                unknown.append(Path(f[1]).name)
                continue
            stem = f"{job['name']} S{ep[0]:02d}E{ep[1]:02d}"
            if stem in chosen:
                doubles += 1
            elif not _missing(job["outputs"], stem):
                present += 1
            else:
                chosen[stem] = f
        if present:
            notes.append(f"{present} épisode(s) déjà présent(s), ignoré(s)")
        if doubles:
            notes.append(f"{doubles} doublon(s) d'épisode ignoré(s)")
        if unknown:
            notes.append(f"numéro d'épisode non reconnu : {', '.join(unknown[:5])}")
        if not chosen:
            hint = " Recommence en indiquant la saison et l'épisode." if unknown and not present else ""
            raise DownloadError(f"Rien à ajouter ({' ; '.join(notes)}).{hint}")

    planned = [{"index": i, "path": path, "size": size, "stem": stem, "done": False, "made": []}
               for stem, (i, path, size) in sorted(chosen.items())]
    need = sum(f["size"] for f in planned)
    free = max(0, shutil.disk_usage(job["root"]).free - _still_to_write(job))
    if need > free:
        raise DownloadError(f"Place insuffisante : {need / 1e9:.1f} Go nécessaires, "
                            f"{free / 1e9:.1f} Go disponibles (ajouts en cours déduits)")
    return planned, " ; ".join(notes) or None


# ─── Boucle torrent ──────────────────────────────────────────────────────────

class _TorrentLoop:
    def __init__(self):
        self.engine = None
        self.flushing = {}          # id -> heure de la demande d'écriture disque
        self.last_resume = 0.0
        self.last_listening = 0.0

    def run(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("Boucle torrent : erreur inattendue")
            _wake.wait(1)
            _wake.clear()

    def tick(self):
        self._empty_trash()
        with _lock:
            active = {j["id"]: dict(j) for j in _jobs.values() if j["status"] in _TORRENT_STATES}

        # La session n'existe que si elle est utile ET autorisée : VPN coupé ou
        # plus rien à télécharger = aucun trafic.
        usable = active and network_problem() is None
        if self.engine and not (usable and self.engine.interface == SETTINGS["torrent_interface"]):
            for event in self.engine.close():
                self._store_resume(*event[1:])
            self.engine = None
            self.flushing.clear()
        if usable and self.engine is None:
            self.engine = torrent.Engine(SETTINGS["torrent_interface"])
            self.last_listening = time.time()
        self._check_listening()

        with _lock:
            if self.engine is None:
                for job_id in active:
                    _live.pop(job_id, None)

        if self.engine:
            for job_id in self.engine.ids():
                if job_id not in active:
                    self._drop(job_id)
            for kind, job_id, data in self.engine.events():
                if kind == "resume":
                    self._store_resume(job_id, data)
                elif job_id in self.flushing:
                    self.flushing[job_id] = 0       # écriture confirmée
            if time.time() - self.last_resume > 20:
                self.last_resume = time.time()
                self.engine.save_resume()
            for job_id, job in active.items():
                try:
                    self._follow(job)
                except (DownloadError, RuntimeError, OSError) as e:
                    self._drop(job_id)
                    _fail(job_id, str(e))

    def _check_listening(self):
        """
        libtorrent < 2.1.2 peut ne pas voir l'interface alors qu'elle
        existe (liste tronquée sur les noyaux à pages de 16 Kio, ex. Raspberry
        Pi 5) : sans ce contrôle, la recherche tournerait sans fin.
        """
        global _engine_problem
        if self.engine is None or self.engine.listening():
            self.last_listening = time.time()
            _engine_problem = None
        elif time.time() - self.last_listening > 10 and not _engine_problem:
            _engine_problem = (
                f"Le moteur torrent (libtorrent {torrent.lt.__version__}) n'arrive pas à utiliser "
                f"l'interface « {self.engine.interface} ». Installe libtorrent 2.1.2 ou plus récent "
                "(voir le README, « Dépannage »).")
            log.error(_engine_problem)

    def _drop(self, job_id: str):
        self.flushing.pop(job_id, None)
        self.engine.remove(job_id)

    def _follow(self, job: dict):
        job_id, work = job["id"], _work_dir(job)
        # Un disque démonté laisse un dossier vide : ne jamais écrire à sa place.
        if not work.is_dir():
            raise DownloadError("Disque de destination absent ou dossier de travail supprimé")
        wanted = {f["index"]: f["size"] for f in job["files"] if not f["done"]}

        if job_id not in self.engine.ids():
            resume, source = work / "resume", work / "source.torrent"
            self.engine.add(job_id, str(work / "data"),
                            source.read_bytes() if source.exists() else job["magnet"],
                            resume.read_bytes() if resume.exists() else None,
                            wanted if job["files"] else None)

        if not job["files"]:
            files = self.engine.files(job_id)
            if files is not None:
                planned, note = _plan(job, files)
                wanted = {f["index"]: f["size"] for f in planned}
                self.engine.select(job_id, wanted)
                if not _update(job_id, files=planned, note=note, status="downloading"):
                    return
                self.engine.save_resume()

        st = self.engine.status(job_id, wanted)
        if st["error"]:
            raise DownloadError(f"Erreur torrent : {st['error']}")
        with _lock:
            if job_id in _jobs:
                _live[job_id] = {
                    "progress": st["done"] / st["total"] if st["total"] else 0,
                    "size": st["total"], "rate": st["rate"], "peers": st["peers"],
                    "eta": (st["total"] - st["done"]) / st["rate"] if st["rate"] > 1024 else None,
                    "queued": st["queued"], "checking": st["checking"],
                }

        if st["complete"]:
            if job_id not in self.flushing:
                self.flushing[job_id] = time.time()
                self.engine.flush(job_id)
            elif time.time() - self.flushing[job_id] > 60:      # confirmé (0) ou délai dépassé
                self._drop(job_id)                  # pas de partage après la fin
                with _lock:
                    _live.pop(job_id, None)
                    if _update(job_id, status="processing", downloaded=True):
                        _todo.put(job_id)

    @staticmethod
    def _store_resume(job_id: str, data: bytes):
        with _lock:
            job = _jobs.get(job_id)
        if job and _work_dir(job).is_dir():
            tmp = _work_dir(job) / "resume.tmp"
            tmp.write_bytes(data)
            os.replace(tmp, _work_dir(job) / "resume")

    def _empty_trash(self):
        with _lock:
            pending = list(_trash)
        for path in pending:
            if self.engine and Path(path).name in self.engine.ids():
                continue                            # d'abord retiré de la session
            shutil.rmtree(path, ignore_errors=True)
            # Absent d'un disque monté = supprimé ; disque démonté = on réessaiera.
            if not os.path.exists(path) and Path(path).parent.is_dir():
                with _lock:
                    _trash.remove(path)
                    _save()


# ─── Conversion et rangement ─────────────────────────────────────────────────

def _move_into_place(src: Path, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dest)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        # Sous-dossier monté sur un autre disque : copie sous un nom caché
        # (ignoré par le scan) puis renommage.
        _copy_into_place(src, dest)
        src.unlink()


def _copy_into_place(src: Path, dest: Path):
    part = dest.with_name(f".{dest.name}.part")
    try:
        shutil.copyfile(src, part)
        os.rename(part, dest)
    except OSError:
        part.unlink(missing_ok=True)                # disque plein : ne rien laisser
        raise


def _check_disk(output: dict):
    """Un disque démonté laisse un dossier vide : ne jamais écrire à sa place."""
    if not (Path(output["root"]) / config.DOWNLOADS_DIRNAME).is_dir():
        raise DownloadError(f"Disque absent : {output['root']}")


def _place(job_id: str, f: dict, output: dict, result: Path, keep: bool):
    """
    Range une version. `keep` : `result` sert encore (la 1080p reste à faire à
    partir du fichier 4K), il est donc rangé sans être déplacé.
    """
    _check_disk(output)
    dest = Path(output["folder"]) / f"{_stem(f['stem'], output['version'])}{result.suffix.lower()}"
    if keep:
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(result, dest)                   # immédiat, sans place supplémentaire
        except OSError:
            _copy_into_place(result, dest)
    else:
        _move_into_place(result, dest)              # hors verrou : peut être une longue copie
    with _lock:
        if job_id not in _jobs:                     # annulé pendant le déplacement
            dest.unlink(missing_ok=True)
            return
        f["made"].append(output["version"])
        _save()


def _refresh_library():
    library.invalidate_cache()
    library.get_movies()


def _process(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        if job is None or job["status"] != "processing":
            return
        files = job["files"]
    work = _work_dir(job)
    if not work.is_dir():
        raise DownloadError("Disque de destination absent ou dossier de travail supprimé")

    for f in files:
        if f["done"]:
            continue
        src, out = work / "data" / f["path"], work / "out" / f"{f['index']}.mkv"
        if not src.is_file() or src.stat().st_size != f["size"]:
            _update(job_id, downloaded=False)       # « Réessayer » reprendra le torrent
            raise DownloadError(f"Fichier téléchargé incomplet : {src.name}")
        made = f.setdefault("made", [])
        outputs = job["outputs"]
        if any(o["version"] == "4k" for o in outputs) and not convert.is_4k(src):
            # Pas de fausse 4K : la 1080p suffit, ou le fichier est gardé sans marqueur.
            outputs = ([o for o in outputs if o["version"] != "4k"]
                       or [{**o, "version": "none"} for o in outputs])
            note = "le fichier n'est pas en 4K : pas de version 4K"
            if note not in (job["note"] or ""):
                _update(job_id, note=" ; ".join(filter(None, [job["note"], note])))
        todo = [o for o in _missing(outputs, f["stem"]) if o["version"] not in made]
        if not todo and not made and job["kind"] == "movie":
            raise DownloadError(f"« {f['stem']} » existe déjà dans {outputs[0]['folder']}")

        for n, output in enumerate(todo):
            last = n == len(todo) - 1
            _check_disk(output)                     # avant des heures de conversion
            cmd, duration = convert.build_command(src, out, output["version"], SETTINGS["convert_encoder"])
            if not cmd:
                _place(job_id, f, output, src, keep=not last)
            else:
                if not _update(job_id, status="converting"):
                    return
                _convert(job_id, f["stem"], cmd, out, duration)
                _place(job_id, f, output, out, keep=False)
            with _lock:
                if job_id not in _jobs:
                    return
            if not last:
                _refresh_library()                  # la 4K est lisible sans attendre la 1080p

        with _lock:
            f["done"] = True
            _save()
        src.unlink(missing_ok=True)                 # libère la place au fur et à mesure

    with _lock:
        _live.pop(job_id, None)
        _update(job_id, status="done")
    shutil.rmtree(work, ignore_errors=True)
    log.info("Téléchargement rangé : %s → %s", job["name"],
             " + ".join(o["folder"] for o in job["outputs"]))

    _refresh_library()
    start_subtitle_scan()


def _convert(job_id: str, label: str, cmd: list, out: Path, duration: float):
    log.info("Conversion : %s", label)
    # Repart d'un dossier neuf : si un ffmpeg a survécu à un arrêt brutal du
    # serveur, il n'écrit plus que dans un fichier déjà supprimé.
    shutil.rmtree(out.parent, ignore_errors=True)

    def on_start(proc):
        with _lock:
            _procs[job_id] = proc
            if job_id not in _jobs:                 # supprimé juste avant le départ
                proc.kill()

    def on_progress(fraction, eta):
        with _lock:
            if job_id in _jobs:
                _live[job_id] = {"progress": fraction, "eta": eta, "current": label}

    try:
        convert.run(cmd, out, duration, on_start, on_progress)
    finally:
        with _lock:
            _procs.pop(job_id, None)


def _process_loop():
    while True:
        job_id = _todo.get()
        with _lock:
            job = _jobs.get(job_id)
        if job is None:
            continue
        try:
            _process(job_id)
        except (DownloadError, convert.ConvertError, OSError) as e:
            _fail(job_id, str(e))
        except Exception as e:
            log.exception("Traitement du téléchargement %s", job_id)
            _fail(job_id, f"Erreur inattendue : {e}")
        with _lock:
            if job_id not in _jobs:                 # annulé : ffmpeg a pu recréer le dossier
                _trash.append(str(_work_dir(job)))
                _save()


def start():
    """Recharge les téléchargements et démarre les threads (appelé par server.py)."""
    _load()
    threading.Thread(target=_TorrentLoop().run, daemon=True).start()
    threading.Thread(target=_process_loop, daemon=True).start()
