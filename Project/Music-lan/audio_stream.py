from __future__ import annotations

import re
from mimetypes import guess_type
from pathlib import Path
from typing import Iterator

from flask import Response
from flask import request
from werkzeug.http import http_date


STREAM_CHUNK_SIZE = 1024 * 1024
CACHE_SECONDS = 24 * 60 * 60
BYTE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)


def iter_file_range(
    path: Path,
    start: int,
    length: int,
) -> Iterator[bytes]:
    remaining = length

    with path.open("rb") as source:
        source.seek(start)

        while remaining > 0:
            chunk = source.read(
                min(STREAM_CHUNK_SIZE, remaining)
            )
            if not chunk:
                break

            remaining -= len(chunk)
            yield chunk


def parse_byte_range(
    value: str,
    file_size: int,
) -> tuple[int, int] | None:
    if "," in value:
        return None

    match = BYTE_RANGE_RE.fullmatch(
        value.strip()
    )
    if match is None or file_size <= 0:
        return None

    start_value, end_value = match.groups()
    if not start_value and not end_value:
        return None

    if not start_value:
        suffix_length = int(end_value)
        if suffix_length <= 0:
            return None

        start = max(0, file_size - suffix_length)
        return start, file_size - 1

    start = int(start_value)
    if start >= file_size:
        return None

    end = (
        int(end_value)
        if end_value
        else file_size - 1
    )
    if end < start:
        return None

    return start, min(end, file_size - 1)


def audio_content_type(path: Path) -> str:
    if path.suffix.lower() == ".mp3":
        return "audio/mpeg"

    return guess_type(path.name)[0] or "application/octet-stream"


def stream_audio_file(path: Path) -> Response:
    stat = path.stat()
    file_size = stat.st_size
    range_value = request.headers.get("Range")
    byte_range = (
        parse_byte_range(range_value, file_size)
        if range_value
        else None
    )

    if range_value and byte_range is None:
        return Response(
            status=416,
            content_type=audio_content_type(path),
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes */{file_size}",
                "Content-Length": "0",
            },
        )

    start, end = byte_range or (
        0,
        max(0, file_size - 1),
    )
    content_length = (
        end - start + 1
        if file_size
        else 0
    )
    status = 206 if byte_range else 200
    body = (
        iter_file_range(path, start, content_length)
        if request.method != "HEAD"
        else None
    )

    response = Response(
        body,
        status=status,
        content_type=audio_content_type(path),
        direct_passthrough=body is not None,
    )
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["Content-Length"] = str(content_length)
    response.headers["Cache-Control"] = (
        f"private, max-age={CACHE_SECONDS}, stale-if-error={CACHE_SECONDS}, no-transform"
    )
    response.headers["Last-Modified"] = http_date(stat.st_mtime)
    if byte_range:
        response.headers["Content-Range"] = (
            f"bytes {start}-{end}/{file_size}"
        )

    return response
