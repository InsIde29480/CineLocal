"""
Conversion des vidéos téléchargées au format de lecture de CineLocal.

Reprend les règles de `tools/convert_gui.ps1`, côté serveur : H.264 8-bit +
AAC stéréo dans un .mkv, en ne ré-encodant QUE les pistes qui ne conviennent
pas. Un fichier déjà conforme n'est pas touché.
"""

import json
import logging
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from .. import config

log = logging.getLogger(__name__)

# Versions qu'un téléchargement peut produire :
#   1080p     H.264 1080p max + AAC, en ne convertissant que si nécessaire
#   original  idem, sans réduire l'image
#   4k, none  fichier gardé tel quel (remis en .mkv si besoin)
VERSIONS = ("1080p", "original", "4k", "none")
ENCODERS = ("cpu", "vaapi", "nvidia", "v4l2m2m")

_SUBS_TO_SRT = {"mov_text", "text", "webvtt"}                  # non copiables en MKV
_SUBS_DROP   = {"dvb_teletext", "eia_608", "arib_caption"}     # inexploitables
_HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}


class ConvertError(Exception):
    """Échec de conversion, avec un message affichable dans l'interface."""


def _probe(path: Path) -> dict:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
             "-print_format", "json", "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True, timeout=120,
        )
        return json.loads(r.stdout or "{}")
    except FileNotFoundError:
        raise ConvertError("ffprobe introuvable : installe le paquet ffmpeg")
    except (subprocess.TimeoutExpired, ValueError) as e:
        raise ConvertError(f"Analyse du fichier impossible : {e}")


def _duration(info: dict) -> float:
    try:
        return float(info.get("format", {}).get("duration") or 0)
    except ValueError:
        return 0.0


@lru_cache(maxsize=1)
def _has_zscale() -> bool:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    return " zscale " in r.stdout


def _video_args(video: dict, downscale: bool, encoder: str) -> tuple[list, list]:
    """(options globales, options de sortie) pour ré-encoder la vidéo en H.264."""
    filters, pre = [], []
    if downscale:
        filters.append("scale=w=1920:h=1080:force_original_aspect_ratio=decrease"
                       ":force_divisible_by=2")
    transfer = video.get("color_transfer")
    if transfer in _HDR_TRANSFERS and _has_zscale():
        # HDR → SDR : sans cette étape, l'image H.264 8-bit serait délavée.
        filters.append(
            f"zscale=tin={transfer}:min=bt2020nc:pin=bt2020:rin=limited:t=linear:npl=100,"
            "format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=limited")

    q = str(config.CONVERT_QUALITY)
    if encoder == "vaapi":
        pre = ["-vaapi_device", config.CONVERT_VAAPI_DEVICE]
        filters.append("format=nv12,hwupload")
        out = ["-c:v", "h264_vaapi", "-qp", q]
    else:
        filters.append("format=yuv420p")
        out = {
            "nvidia":  ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", q, "-b:v", "0"],
            "v4l2m2m": ["-c:v", "h264_v4l2m2m", "-b:v", config.CONVERT_V4L2_BITRATE],
        }.get(encoder, ["-c:v", "libx264", "-preset", config.CONVERT_CPU_PRESET, "-crf", q])
        if encoder != "v4l2m2m":
            out += ["-profile:v", "high"]
    return pre, ["-vf", ",".join(filters), *out]


def _audio_ok(stream: dict) -> bool:
    """AAC-LC, 2 canaux max : lisible partout, Chromecast compris."""
    return (stream.get("codec_name") == "aac"
            and int(stream.get("channels") or 0) <= 2
            and "HE" not in str(stream.get("profile", "")).upper())


def is_4k(path: Path) -> bool:
    """Vrai pour une image 4K, même recadrée (3840×1600)."""
    return any(int(s.get("width") or 0) >= 3200 or int(s.get("height") or 0) >= 1700
               for s in _probe(path).get("streams", [])
               if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"))


def build_command(src: Path, dst: Path, version: str, encoder: str) -> tuple[list | None, float]:
    """
    (commande ffmpeg, durée en secondes). La commande est None quand le fichier
    est déjà conforme : il suffit alors de le renommer.
    """
    info = _probe(src)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise ConvertError("Aucune piste vidéo lisible dans le fichier")
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    subs   = [s for s in streams if s.get("codec_type") == "subtitle"]

    keep = version in ("4k", "none")
    high_bit  = bool(re.search(r"(10|12|16)(le|be)", video.get("pix_fmt") or ""))
    downscale = version == "1080p" and (int(video.get("height") or 0) > 1080
                                     or int(video.get("width") or 0) > 1920)
    encode_video = not keep and (
        video.get("codec_name") not in config.VIDEO_OK or high_bit or downscale)
    encode_audio = [not keep and not _audio_ok(a) for a in audios]

    if (not encode_video and not any(encode_audio)
            and src.suffix.lower() in config.SUPPORTED_EXTS):
        return None, _duration(info)

    pre, v_args = _video_args(video, downscale, encoder) if encode_video else ([], ["-c:v", "copy"])
    if src.suffix.lower() == ".avi":
        pre = [*pre, "-fflags", "+genpts"]      # l'AVI n'a pas d'horodatage par image

    cmd = ["nice", "-n", "15", "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           *pre, "-protocol_whitelist", "file", "-i", str(src), "-map", f"0:{video['index']}"]
    for a in audios:
        cmd += ["-map", f"0:{a['index']}"]
    kept_subs = [s for s in subs if s.get("codec_name") not in _SUBS_DROP]
    for s in kept_subs:
        cmd += ["-map", f"0:{s['index']}"]
    cmd += ["-map", "0:t?", "-c:t", "copy", *v_args]       # polices des sous-titres ASS
    for i, encode in enumerate(encode_audio):
        cmd += ([f"-c:a:{i}", "aac", f"-b:a:{i}", "192k", f"-ac:a:{i}", "2"]
                if encode else [f"-c:a:{i}", "copy"])
    for i, s in enumerate(kept_subs):
        cmd += [f"-c:s:{i}", "srt" if s.get("codec_name") in _SUBS_TO_SRT else "copy"]
    cmd += ["-max_muxing_queue_size", "4096",
            "-progress", "pipe:1", "-nostats", "-f", "matroska", str(dst)]
    return cmd, _duration(info)


def run(cmd: list, dst: Path, duration: float, on_start, on_progress):
    """
    Exécute la conversion. `on_start(proc)` donne le processus (pour l'annuler),
    `on_progress(fraction, secondes_restantes)` suit l'avancement.
    Lève ConvertError si ffmpeg échoue ou produit un fichier tronqué.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    err_file = dst.with_suffix(".log")
    with open(err_file, "wb") as err:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True)
        except FileNotFoundError:
            raise ConvertError("ffmpeg introuvable : installe le paquet ffmpeg")
        on_start(proc)
        done = 0.0
        with proc.stdout:
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                try:
                    if key == "out_time_us":
                        done = int(value) / 1e6
                    elif key == "speed" and duration:
                        speed = float(value.rstrip("x"))
                        on_progress(min(1.0, done / duration),
                                    (duration - done) / speed if speed > 0 else None)
                except ValueError:
                    pass                         # « N/A » au tout début
        code = proc.wait()

    if code != 0:
        tail = err_file.read_text("utf-8", "replace").strip().splitlines()[-2:]
        raise ConvertError(f"ffmpeg a échoué (code {code}) : {' | '.join(tail) or 'sans détail'}")
    if duration and _duration(_probe(dst)) < duration * 0.95:
        raise ConvertError("Fichier converti plus court que l'original : conversion rejetée")
