"""API des ajouts : torrent ou fichier envoyé, suivi, annulation, nouvel essai."""

from pathlib import Path

from flask import Blueprint, jsonify, request

from .. import config, downloads
from ..parsing import detect_quality, guess_name

bp = Blueprint("downloads", __name__)


@bp.before_request
def require_json():
    """
    Les réponses portent « Access-Control-Allow-Origin: * » (nécessaire au
    Chromecast). Exiger du JSON (ou une méthode PUT/DELETE) force le navigateur à demander l'autorisation
    avant une requête venue d'un AUTRE site, et le serveur ne l'accorde pas :
    une page web quelconque ne peut donc pas ajouter de téléchargement.
    """
    if request.method == "POST" and not request.is_json:
        return jsonify({"error": "Requête JSON attendue"}), 415


def _number(value, maximum: int) -> int | None:
    try:
        return int(value) if 0 <= int(value) <= maximum else None
    except (TypeError, ValueError):
        return None


@bp.route("/api/downloads", methods=["GET"])
def api_list():
    return jsonify(downloads.list_jobs())


@bp.route("/api/downloads/destinations")
def api_destinations():
    return jsonify(downloads.destinations())


@bp.route("/api/downloads", methods=["POST"])
def api_add():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Requête invalide"}), 400
    form = {k: str(body.get(k) or "").strip()
            for k in ("kind", "name", "mode", "root", "folder", "root_4k", "folder_4k")}
    form |= {"season": _number(body.get("season"), 99), "episode": _number(body.get("episode"), 999)}
    try:
        if "files" in body:
            files = [(str(f["name"]), int(f["size"])) for f in body["files"][:500]]
            return jsonify(downloads.add_upload(files, **form)), 201
        job_id = downloads.add(link=str(body.get("link") or "").strip(),
                               engine=str(body.get("engine") or ""), **form)
    except downloads.DownloadError as e:
        return jsonify({"error": str(e)}), 400
    except (TypeError, KeyError, ValueError):
        return jsonify({"error": "Requête invalide"}), 400
    return jsonify({"id": job_id}), 201


@bp.route("/api/downloads/guess")
def api_guess():
    """Nom et hauteur d'image proposés pour un fichier choisi sur l'appareil."""
    name = request.args.get("name", "")
    return jsonify({"name": guess_name(Path(name).stem, request.args.get("kind") == "series"),
                    "height": detect_quality(name)[1]})


@bp.route("/api/downloads/<job_id>/files/<int:index>", methods=["PUT"])
def api_receive(job_id, index):
    """Reçoit un morceau de vidéo (corps brut) à la position ?offset=."""
    offset = request.args.get("offset", type=int)
    if offset is None or not 0 < (request.content_length or 0) <= config.UPLOAD_CHUNK_MAX:
        return jsonify({"error": "Requête invalide"}), 400
    try:
        return jsonify({"received": downloads.receive(job_id, index, offset, request.get_data())})
    except downloads.DownloadError as e:
        return jsonify({"error": str(e)}), 409


@bp.route("/api/downloads/<job_id>/retry", methods=["POST"])
def api_retry(job_id):
    return jsonify({"ok": downloads.retry(job_id)})


@bp.route("/api/downloads/<job_id>", methods=["DELETE"])
def api_remove(job_id):
    return jsonify({"ok": downloads.remove(job_id)})
