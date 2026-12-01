from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import math

try:
    from mutagen import File as MutagenFile
except Exception:
    MutagenFile = None


@lru_cache(maxsize=4096)
def _read_duration_cached(
    path_value: str,
    modified_ns: int,
    file_size: int,
) -> float:
    del modified_ns, file_size
    if MutagenFile is None:
        return 0.0

    try:
        media = MutagenFile(Path(path_value))
        duration = float(media.info.length)
    except Exception:
        return 0.0

    return duration if duration > 0 else 0.0


def read_track_duration(path: str | Path) -> float:
    resolved = Path(path).resolve()
    try:
        stat = resolved.stat()
    except OSError:
        return 0.0

    return _read_duration_cached(
        str(resolved),
        stat.st_mtime_ns,
        stat.st_size,
    )


METADATA_VERSION = 1


def _tag_text(tags, *keys):
    for key in keys:
        try: value = tags.get(key) if tags else None
        except (ValueError,TypeError,KeyError): continue
        value = getattr(value, 'text', value)
        values = value if isinstance(value, (list, tuple)) else [value]
        text = '; '.join(str(item).strip() for item in values
                         if item is not None and not isinstance(item, (bytes, bytearray)) and str(item).strip())
        if text: return text[:4096]
    return ''


def read_track_metadata(path: str | Path) -> dict:
    """Read tags and technical properties only; never save the original file."""
    if MutagenFile is None: return {}
    try:
        audio = MutagenFile(Path(path))
        if audio is None: return {}
        info, tags = audio.info, audio.tags
        def positive(name):
            value = getattr(info, name, None)
            return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
        result = {
            'title':_tag_text(tags,'title','TIT2','\xa9nam'),
            'artist':_tag_text(tags,'artist','TPE1','\xa9ART'),
            'album':_tag_text(tags,'album','TALB','\xa9alb'),
            'album_artist':_tag_text(tags,'albumartist','album artist','TPE2','aART'),
            'genre':_tag_text(tags,'genre','TCON','\xa9gen'),
            'year':_tag_text(tags,'date','year','TDRC','TYER','\xa9day'),
            'track_number':_tag_text(tags,'tracknumber','TRCK'),
            'duration':positive('length') or 0.0,
            'bitrate':positive('bitrate'), 'sample_rate':positive('sample_rate'),
            'channels':positive('channels'), 'bits_per_sample':positive('bits_per_sample'),
            'format':type(audio).__name__,
            'codec':str(getattr(info,'codec','') or type(audio).__name__).lower()[:256],
        }
        if tags and tags.get('trkn'):
            number,total=tags['trkn'][0]
            result['track_number']=f'{number}/{total}' if total else str(number)
        return result
    except Exception:
        return {}
