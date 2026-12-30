"""API des téléchargements : ajout, suivi, annulation, nouvel essai."""

from flask import Blueprint, jsonify, request

from .. import downloads

bp = Blueprint("downloads", __name__)


@bp.before_request
def require_json():
    """
    Les réponses portent « Access-Control-Allow-Origin: * » (nécessaire au
    Chromecast). Exiger du JSON force le navigateur à demander l'autorisation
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
    text = {k: str(body.get(k) or "").strip()
            for k in ("kind", "name", "link", "engine", "mode",
                      "root", "folder", "root_4k", "folder_4k")}
    try:
        job_id = downloads.add(**text, season=_number(body.get("season"), 99),
                               episode=_number(body.get("episode"), 999))
    except downloads.DownloadError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"id": job_id}), 201


@bp.route("/api/downloads/<job_id>/retry", methods=["POST"])
def api_retry(job_id):
    return jsonify({"ok": downloads.retry(job_id)})


@bp.route("/api/downloads/<job_id>", methods=["DELETE"])
def api_remove(job_id):
    return jsonify({"ok": downloads.remove(job_id)})
