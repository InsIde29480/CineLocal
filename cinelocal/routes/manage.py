"""API de la fenêtre « Gérer » : suppression de vidéos, ajout/retrait de sous-titres."""

import re
from pathlib import Path

from flask import Blueprint, jsonify, request

from .. import config, library, manage
from ..media import subtitles as subs
from .downloads import require_json

bp = Blueprint("manage", __name__)
bp.before_request(require_json)


@bp.route("/api/files/<movie_id>")
def api_details(movie_id):
    versions = manage.details(movie_id)
    if versions is None:
        return jsonify({"error": "Fichier introuvable"}), 404
    return jsonify({"versions": versions})


@bp.route("/api/files/delete", methods=["POST"])
def api_delete():
    body = request.get_json(silent=True)
    ids = body.get("ids") if isinstance(body, dict) else None
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        return jsonify({"error": "Requête invalide"}), 400
    return jsonify(manage.delete(list(dict.fromkeys(ids))))


@bp.route("/api/files/<movie_id>/subtitles", methods=["PUT"])
def api_add_subtitle(movie_id):
    """Ajoute le sous-titre envoyé en corps brut. ?name=Film.fr.srt&lang=fr"""
    movie = library.get_movie_by_id(movie_id)
    if not movie:
        return jsonify({"error": "Film introuvable"}), 404
    if not 0 < (request.content_length or 0) <= config.SUBTITLE_MAX:
        return jsonify({"error": "Fichier vide ou trop gros pour un sous-titre"}), 400
    lang = request.args.get("lang", "")
    if not re.fullmatch(r"[a-z]{0,3}", lang):
        return jsonify({"error": "Langue invalide"}), 400
    try:
        dest = subs.add_external(movie, request.get_data(),
                                 Path(request.args.get("name", "")).suffix.lower(), lang)
    except subs.SubtitleError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"name": dest.name}), 201


@bp.route("/api/files/<movie_id>/subtitles", methods=["DELETE"])
def api_remove_subtitle(movie_id):
    movie = library.get_movie_by_id(movie_id)
    if not movie:
        return jsonify({"error": "Film introuvable"}), 404
    try:
        subs.remove_external(movie, request.args.get("name", ""))
    except subs.SubtitleError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})
