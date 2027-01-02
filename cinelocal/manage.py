"""
Gestion des fichiers de la bibliothèque depuis l'interface : détail des versions
d'un film ou d'un épisode, et suppression de vidéos.

L'ajout et le retrait de sous-titres sont dans `media/subtitles.py`. Un fichier
est toujours désigné par son id dans la bibliothèque, jamais par un chemin.
"""

import logging
import shutil
from pathlib import Path

from . import config, library, state
from .media import streaming
from .media import subtitles as subs

log = logging.getLogger(__name__)


def details(movie_id: str) -> list | None:
    """Versions (4K, HD…) d'un film ou d'un épisode, avec leurs sous-titres."""
    movie = library.get_movie_by_id(movie_id)
    if not movie:
        return None
    out = []
    for sid in movie.get("sibling_ids") or [movie_id]:
        m = library.get_movie_by_id(sid)
        if not m:
            continue
        meta = subs.read_cached_meta(sid) or {}
        out.append({
            "id": sid, "filename": m["filename"], "folder": str(Path(m["path"]).parent),
            "label": m["quality"], "size_mb": m["size_mb"],
            "embedded": [t["label"] for t in meta.get("subtitle_tracks", []) if not t.get("source")],
            "external": [{"name": f.name, "label": subs.external_lang(f, m["path"])[1]}
                         for f in subs.external_files(m["path"])],
        })
    return out


def _own_subs(video: Path) -> list:
    """Sous-titres externes de cette vidéo, sans ceux d'une autre vidéo du dossier."""
    stems = [f.stem for f in video.parent.iterdir()
             if f.suffix.lower() in config.SUPPORTED_EXTS and f != video]
    return [s for s in subs.external_files(video)
            if not any(len(stem) >= len(video.stem) and (s.stem == stem or s.stem.startswith(stem + "."))
                       for stem in stems)]


def _hand_over(sub_file: Path, movie: dict, heir: dict):
    """Donne un sous-titre à une version conservée, si elle n'en a pas dans cette langue."""
    lang, _ = subs.external_lang(sub_file, movie["path"])
    if lang in {subs.external_lang(f, heir["path"])[0] for f in subs.external_files(heir["path"])}:
        return
    subs.add_external(heir, sub_file.read_bytes(), sub_file.suffix.lower(), "" if lang == "und" else lang)


def delete(ids: list) -> dict:
    """
    Supprime définitivement des vidéos, leurs sous-titres externes et leur cache.
    Quand une autre version du film reste, elle hérite des sous-titres.
    """
    deleted, errors = 0, []
    for movie_id in ids:
        movie = library.get_movie_by_id(movie_id)
        if not movie:
            errors.append("Fichier inconnu : recharge la page")
            continue
        video = Path(movie["path"])
        heirs = [library.get_movie_by_id(s) for s in movie.get("sibling_ids") or [] if s not in ids]
        heir = next((h for h in heirs if h and Path(h["path"]).is_file()), None)
        try:
            own = _own_subs(video)
            video.unlink()
        except FileNotFoundError:
            errors.append(f"{video.name} : introuvable (disque absent ou déjà supprimé)")
            continue
        except OSError as e:
            errors.append(f"{video.name} : {e.strerror or e}")
            continue
        deleted += 1
        log.info("Vidéo supprimée : %s", video)
        for sub_file in own:
            try:
                if heir:
                    _hand_over(sub_file, movie, heir)
                sub_file.unlink()
            except (OSError, subs.SubtitleError) as e:
                errors.append(f"{sub_file.name} : sous-titre laissé en place ({e})")
        streaming.stop_movie(movie_id)
        shutil.rmtree(state.TRACKS_CACHE_DIR / movie_id, ignore_errors=True)
    library.invalidate_cache()
    library.get_movies()
    return {"deleted": deleted, "errors": errors}
