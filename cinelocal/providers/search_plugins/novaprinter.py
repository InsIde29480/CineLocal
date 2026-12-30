"""
Module attendu par les greffons de recherche qBittorrent
(`from novaprinter import prettyPrinter`) : chaque résultat sort en une ligne
JSON, relue par `cinelocal.search`.
"""

import json
import re
import sys
import threading

OUT = sys.stdout                # le vrai stdout, même si le greffon le redirige
_lock = threading.Lock()        # certains greffons cherchent en parallèle


def emit(data: dict):
    with _lock:
        print(json.dumps(data), file=OUT, flush=True)


def anySizeToBytes(size) -> int:
    """« 1.5 GB », « 700 MiB », 1234 → octets ; -1 si illisible."""
    if isinstance(size, (int, float)):
        return round(size)
    m = re.match(r"(\d+(?:\.\d+)?)\s*([a-z]*)", str(size).replace(",", "").strip(), re.IGNORECASE)
    if not m:
        return -1
    return round(float(m[1]) * 2 ** {"K": 10, "M": 20, "G": 30, "T": 40}.get(m[2][:1].upper(), 0))


def _count(value) -> int:
    try:
        return max(-1, int(str(value).replace(",", "").strip()))
    except ValueError:
        return -1


def prettyPrinter(result: dict):
    emit({
        "link":  str(result["link"]).strip(),
        "name":  " ".join(str(result["name"]).split()),
        "size":  anySizeToBytes(result.get("size", -1)),
        "seeds": _count(result.get("seeds", -1)),
        "leech": _count(result.get("leech", -1)),
        "site":  str(result.get("engine_url") or ""),
        "page":  str(result.get("desc_link") or ""),
        "date":  _count(result.get("pub_date", -1)),
    })
