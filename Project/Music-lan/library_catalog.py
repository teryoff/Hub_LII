import re
from pathlib import Path, PurePosixPath


_NATURAL_PART_RE = re.compile(r"(\d+)")


def _natural_key(value):
    return [
        int(part) if part.isdigit() else part.casefold()
        for part in _NATURAL_PART_RE.split(str(value))
    ]


def _normalized_relative(value):
    normalized = str(value or "").replace("\\", "/").strip("/")
    if not normalized:
        return ""

    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts:
        return ""

    return path.as_posix()


def _track_in_folder(track_file, folder):
    normalized_file = _normalized_relative(track_file)
    normalized_folder = _normalized_relative(folder)
    if not normalized_file or not normalized_folder:
        return False
    return normalized_file.casefold().startswith(
        f"{normalized_folder.casefold()}/"
    )


class MusicLibraryCatalog:
    SECTION_NAMES = {
        "tracks": "Любимое",
        "albums": "Альбомы",
        "artists": "Исполнители",
        "playlists": "Плейлисты",
        "podcasts_books": "Подкасты и книги",
    }

    def __init__(self, music_root, allowed_folders=None, library_config=None, extra_libraries=None):
        self._music_root = music_root
        self.allowed_folders = tuple(
            folder
            for folder in (
                _normalized_relative(item)
                for item in (
                    allowed_folders
                    if isinstance(allowed_folders, list)
                    else []
                )
            )
            if folder
        )
        self.config = library_config if isinstance(library_config, dict) else {}
        self.extra_libraries = extra_libraries or {}
        self._folder_cache_state = (None, {})

    @property
    def music_root(self):
        return Path(self._music_root).expanduser()

    @music_root.setter
    def music_root(self, value):
        self._music_root = value

    def section(self, section_name, tracks, offset=0, limit=None, *, liked_ids=(), query=""):
        section_name = str(section_name or "").strip().lower()
        if section_name not in self.SECTION_NAMES:
            raise KeyError(section_name)

        normalized_tracks = tracks if section_name in ('albums', 'artists', 'playlists') else [
            track
            for track in tracks
            if isinstance(track, dict) and _normalized_relative(track.get("file"))
        ]

        if section_name == "tracks":
            ids = set(liked_ids)
            selected = {}
            for track in normalized_tracks:
                if track.get("track_id") in ids:
                    file = _normalized_relative(track.get("file"))
                    selected.setdefault(file.casefold(), track)
            items = self._track_items(list(selected.values()))
            scope = {"mode": "favorites", "files": [item["file"] for item in items]}
            terms = query.casefold().split()
            if terms:
                items = [item for item in items if self._matches_search(item, terms)]
        elif section_name == "podcasts_books":
            folder = self._configured_folder("podcasts_books_folder")
            items = self._track_items(normalized_tracks, included_folder=folder)
            scope = {"mode": "include", "folder": folder}
        elif section_name == "artists":
            items = self._child_folder_items(
                self._configured_folder("artists_folder"),
                normalized_tracks,
            )
            scope = {"mode": "folder"}
        elif section_name == "playlists":
            items = self._child_folder_items(
                self._configured_folder("playlists_folder"),
                normalized_tracks,
            )
            scope = {"mode": "folder"}
        else:
            items = self._child_folder_items(
                self._configured_folder("albums_folder"),
                normalized_tracks,
            )
            if self.extra_libraries:
                items = self._extra_library_items(normalized_tracks, items)
            scope = {"mode": "folder"}

        safe_offset = max(0, int(offset or 0))
        safe_limit = min(120, max(1, int(limit or (50 if section_name == 'tracks' else 40))))
        page = items[safe_offset:safe_offset + safe_limit]

        return {
            "section": section_name,
            "title": self.SECTION_NAMES[section_name],
            "items": page,
            "total": len(items),
            "offset": safe_offset,
            "limit": safe_limit,
            "has_more": safe_offset + len(page) < len(items),
            "scope": scope,
        }

    @staticmethod
    def _matches_search(track, terms):
        metadata = track.get('metadata') or {}
        context = track.get('context') or {}
        profile = context.get('profile') or {}
        artist = (metadata.get('artist') or profile.get('name') or metadata.get('album_artist')
                  or context.get('folder_name') or PurePosixPath(track['folder']).name or 'MUSICLAN')
        words = ' '.join(str(value or '') for value in (
            track['name'], artist, metadata.get('title'), metadata.get('album_artist'),
        )).casefold()
        return all(term in words for term in terms)

    def folder(self, relative_folder, tracks, *, offset=0, limit=None, query=""):
        folder = _normalized_relative(relative_folder)
        if not folder or not self._is_allowed_folder(folder):
            raise KeyError(folder)

        normalized_tracks = [
            track
            for track in tracks
            if isinstance(track, dict) and _normalized_relative(track.get("file"))
        ]
        items = self._track_items(
            normalized_tracks,
            included_folder=folder,
        )

        terms = query.casefold().split()
        if terms:
            items = [item for item in items if self._matches_search(item, terms)]
        total = len(items)
        paging = {}
        if limit is not None:
            offset = max(0, offset)
            limit = min(120, max(1, limit))
            items = items[offset:offset + limit]
            paging = {"offset": offset, "has_more": offset + len(items) < total}
        return {
            "folder": folder,
            "title": self.extra_libraries.get(folder, PurePosixPath(folder).name),
            "items": items,
            "total": total,
            "scope": {
                "mode": "include",
                "folder": folder,
            },
            **paging,
        }

    def _configured_folder(self, key):
        return _normalized_relative(self.config.get(key, ""))

    def _extra_library_items(self, tracks, albums):
        existing = {item["folder"].casefold() for item in albums}
        extra = []
        for folder, label in self.extra_libraries.items():
            if folder.casefold() in existing:
                continue
            files = [track["file"] for track in tracks if _track_in_folder(track.get("file"), folder)]
            extra.append({"kind": "folder", "name": label, "folder": folder,
                          "track_count": len(files), "first_track": min(files, key=_natural_key, default="")})
        return extra + albums

    def _child_folder_items(self, parent_folder, tracks):
        if not parent_folder or not self._is_allowed_folder(parent_folder):
            return []

        state = self._folder_cache_state
        if state[0] is not tracks:
            state = (tracks, {})
            self._folder_cache_state = state
        cache = state[1]
        if parent_folder in cache:
            return cache[parent_folder]

        children = set()
        summaries = {}
        prefix = f"{parent_folder}/"
        folded_prefix = prefix.casefold()
        for track in tracks:
            if not isinstance(track, dict):
                continue
            track_file = _normalized_relative(track.get("file"))
            if not track_file.casefold().startswith(folded_prefix):
                continue
            remainder = track_file[len(prefix):]
            if "/" not in remainder:
                continue
            child = remainder.split("/", 1)[0]
            children.add(child)
            summary = summaries.setdefault(child.casefold(), {"count": 0, "first": track_file})
            summary["count"] += 1
            if _natural_key(track_file) < _natural_key(summary["first"]):
                summary["first"] = track_file

        result = []
        for child in sorted(children, key=_natural_key):
            relative = _normalized_relative(f"{parent_folder}/{child}")
            summary = summaries[child.casefold()]
            result.append({"kind": "folder", "name": child, "folder": relative,
                           "track_count": summary["count"], "first_track": summary["first"]})

        cache[parent_folder] = result
        return result

    def _track_items(self, tracks, included_folder="", excluded_folder=""):
        result = []
        for track in tracks:
            track_file = _normalized_relative(track.get("file"))
            parent = PurePosixPath(track_file).parent
            if included_folder and not _track_in_folder(track_file, included_folder):
                continue
            if excluded_folder and _track_in_folder(track_file, excluded_folder):
                continue

            result.append({
                **track,
                "kind": "track",
                "name": str(track.get("name") or PurePosixPath(track_file).stem),
                "file": track_file,
                "folder": "" if str(parent) == "." else parent.as_posix(),
                "duration": max(0.0, float(track.get("duration") or 0)),
                "blacklisted": track.get("blacklisted") is True,
            })

        return sorted(
            result,
            key=lambda item: (
                _natural_key(item["folder"]),
                _natural_key(item["name"]),
            ),
        )

    def _is_allowed_folder(self, relative_folder):
        folder = _normalized_relative(relative_folder)
        if not folder:
            return False

        folded = folder.casefold()
        return any(
            folded == allowed.casefold() or
            folded.startswith(f"{allowed.casefold()}/")
            for allowed in self.allowed_folders
        )
