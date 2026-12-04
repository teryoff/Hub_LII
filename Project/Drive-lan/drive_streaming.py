from pathlib import Path

from flask import send_file


VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".ogg": "video/ogg",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv",
    ".ts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".mts": "video/mp2t",
    ".3gp": "video/3gpp",
    ".3g2": "video/3gpp2",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
    ".mpe": "video/mpeg",
    ".mp2": "video/mpeg",
    ".m2v": "video/mpeg",
    ".vob": "video/dvd",
    ".divx": "video/divx",
    ".xvid": "video/x-msvideo",
    ".asf": "video/x-ms-asf",
}


def send_preview_file(path: Path, kind: str):
    mime_type = VIDEO_MIME_TYPES.get(path.suffix.lower()) if kind == "video" else None
    if kind == "pdf":
        mime_type = "application/pdf"
    response = send_file(
        path,
        conditional=True,
        mimetype=mime_type,
        download_name=path.name,
    )

    if kind in {"video", "audio"}:
        response.headers.setdefault("Accept-Ranges", "bytes")
    if kind == "pdf":
        response.headers["X-Content-Type-Options"] = "nosniff"
    if kind == "html" or path.suffix.lower() == ".svg":
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "sandbox allow-scripts; default-src 'self' data:; "
            "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'"
            if kind == "html" else "default-src 'none'; sandbox"
        )

    return response
