from __future__ import annotations

from pathlib import Path
import base64

try:
    from mutagen import File as MutagenFile
    from mutagen.id3 import ID3
except Exception:
    MutagenFile = None
    ID3 = None


MAX_EMBEDDED_ARTWORK_BYTES = 20 * 1024 * 1024


class _ArtworkNotFound(Exception):
    """Не удалось прочитать встроенную обложку в поддерживаемом формате."""


def artwork_signature_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _image_mime(data: bytes, declared: str = "") -> str:
    mime = str(declared or "").strip().lower()
    if mime.startswith("image/"):
        return mime
    return artwork_signature_mime(data) or "application/octet-stream"


def _frame_artwork(frame) -> tuple[bytes, str] | None:
    data = bytes(getattr(frame, "data", b"") or b"")
    if not data or len(data) > MAX_EMBEDDED_ARTWORK_BYTES:
        return None
    return data, _image_mime(data, getattr(frame, "mime", ""))


def _preferred_frame(frames):
    return next(
        (frame for frame in frames if getattr(frame, "type", None) == 3),
        frames[0] if frames else None,
    )


def _read_embedded_artwork_file(path: Path) -> tuple[bytes, str] | None:

    if ID3 is not None and path.suffix.lower() == ".mp3":
        try:
            tags = ID3(path, translate=False)
            frame = _preferred_frame(tags.getall("APIC"))
            artwork = _frame_artwork(frame) if frame is not None else None
            if artwork is not None:
                return artwork
        except Exception:
            pass

    if MutagenFile is None:
        raise _ArtworkNotFound

    try:
        audio = MutagenFile(path)
        tags = getattr(audio, "tags", None)

        if tags is not None and hasattr(tags, "getall"):
            frames = list(tags.getall("APIC")) or list(tags.getall("PIC"))
            frame = _preferred_frame(frames)
            artwork = _frame_artwork(frame) if frame is not None else None
            if artwork is not None:
                return artwork

        pictures = list(getattr(audio, "pictures", None) or [])
        frame = _preferred_frame(pictures)
        artwork = _frame_artwork(frame) if frame is not None else None
        if artwork is not None:
            return artwork
        if tags is not None:
            covers=tags.get('covr', [])
            if covers:
                data=bytes(covers[0])
                if 0<len(data)<=MAX_EMBEDDED_ARTWORK_BYTES:
                    return data,_image_mime(data)
            encoded=tags.get('metadata_block_picture', [])
            if encoded:
                from mutagen.flac import Picture
                first=None
                for value in encoded[:16]:
                    if len(value)<=MAX_EMBEDDED_ARTWORK_BYTES*2:
                        try: picture=Picture(base64.b64decode(value,validate=True))
                        except (ValueError,TypeError): continue
                        artwork=_frame_artwork(picture)
                        if artwork and picture.type==3: return artwork
                        if artwork and first is None: first=artwork
                if first: return first
    except Exception:
        pass

    raise _ArtworkNotFound


def read_embedded_artwork(path: str | Path) -> tuple[bytes, str] | None:
    resolved = Path(path).resolve()
    try:
        resolved.stat()
    except OSError:
        return None
    try:
        return _read_embedded_artwork_file(resolved)
    except _ArtworkNotFound:
        return None


