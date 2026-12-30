"""
Module attendu par les greffons de recherche qBittorrent (`import helpers`) :
mêmes noms et mêmes paramètres que celui de qBittorrent.
"""

import datetime
import gzip
import html
import os
import sys
import tempfile
import urllib.error
import urllib.request

htmlentitydecode = html.unescape


def getBrowserUserAgent() -> str:
    version = 125 + (datetime.date.today() - datetime.date(2024, 4, 16)).days // 30
    return f"Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:{version}.0) Gecko/20100101 Firefox/{version}.0"


headers = {"User-Agent": getBrowserUserAgent()}


def enable_socks_proxy(enable: bool):
    """Sans objet : tout passe déjà par l'interface choisie (voir run.py)."""


def _open(request, ssl_context):
    with urllib.request.urlopen(request, context=ssl_context) as response:
        data = response.read()
        charset = response.headers.get_content_charset() or "utf-8"
    return (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data), charset


def retrieve_url(url, custom_headers={}, request_data=None, ssl_context=None,
                 unescape_html_entities=True) -> str:
    request = urllib.request.Request(url, request_data, {**headers, **custom_headers})
    try:
        data, charset = _open(request, ssl_context)
    except urllib.error.URLError as e:
        print(f"Connection error: {e.reason}", file=sys.stderr)
        return ""
    try:
        text = data.decode(charset, "replace")
    except LookupError:                          # encodage annoncé inconnu
        text = data.decode("utf-8", "replace")
    return html.unescape(text) if unescape_html_entities else text


def download_file(url, referer=None, ssl_context=None) -> str:
    request = urllib.request.Request(url, headers=headers)
    if referer is not None:
        request.add_header("referer", referer)
    data, _ = _open(request, ssl_context)
    handle, path = tempfile.mkstemp()            # dans le dossier fourni par CineLocal
    with os.fdopen(handle, "wb") as f:
        f.write(data)
    return f"{path} {url}"
