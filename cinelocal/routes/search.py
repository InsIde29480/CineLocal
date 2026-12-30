"""API de la recherche de torrents (greffons qBittorrent)."""

from flask import Blueprint, jsonify, request

from .. import config, downloads, search
from .downloads import require_json

bp = Blueprint("search", __name__)
bp.before_request(require_json)


@bp.route("/api/search/plugins")
def api_plugins():
    try:
        return jsonify({"folder": str(config.SEARCH_PLUGINS_DIR), "plugins": search.plugins()})
    except search.SearchError as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/search", methods=["POST"])
def api_start():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Requête invalide"}), 400
    problem = downloads.network_problem()        # même règle que les téléchargements
    if problem:
        return jsonify({"error": problem}), 400
    try:
        return jsonify({"id": search.start(str(body.get("words") or ""), body.get("kind"))}), 201
    except search.SearchError as e:
        return jsonify({"error": str(e)}), 400


@bp.route("/api/search/<search_id>")
def api_status(search_id):
    found = search.status(search_id)
    return jsonify(found) if found else (jsonify({"error": "Recherche expirée"}), 404)


@bp.route("/api/search/<search_id>", methods=["DELETE"])
def api_stop(search_id):
    return jsonify({"ok": search.stop(search_id)})
