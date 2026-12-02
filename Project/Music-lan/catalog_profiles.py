"""Описания папок индексируются во время сканирования медиатеки."""
import json
from pathlib import PurePosixPath
from track_files import resolve_catalog_track_candidate, resolve_track_path

FIELDS = ('name', 'aliases', 'search_terms', 'type', 'country', 'languages',
          'genres', 'tags', 'similar_artists')
LIST_FIELDS = {'aliases', 'search_terms', 'languages', 'genres', 'tags', 'similar_artists'}
MAX_PROFILE_BYTES = 256 * 1024


def scan_profiles(root, tracks, excluded_folders):
    excluded = {str(folder).strip('/').casefold() for folder in excluded_folders}
    folders = set()
    for track in tracks:
        parent = PurePosixPath(track['file']).parent
        while str(parent) != '.':
            if parent.as_posix().casefold() not in excluded:
                folders.add(parent.as_posix())
            parent = parent.parent
    profiles = {}
    for folder in sorted(folders):
        identifier = folder + '/artist.json'
        candidate = resolve_catalog_track_candidate(root, identifier)
        try:
            if candidate is None or candidate.is_symlink():
                continue
            path = resolve_track_path(root, identifier)
            if path is None:
                continue
            with path.open('rb') as stream:
                data = stream.read(MAX_PROFILE_BYTES + 1)
            if len(data) > MAX_PROFILE_BYTES:
                continue
            source = json.loads(data.decode('utf-8-sig'))
            if not isinstance(source, dict):
                continue
            profile = {}
            for key in FIELDS:
                value = source.get(key)
                if key in LIST_FIELDS:
                    values = value if isinstance(value, list) else [value]
                    profile[key] = list(dict.fromkeys(item.strip()[:512] for item in values
                        if isinstance(item, str) and item.strip()))[:128]
                else:
                    profile[key] = value.strip()[:512] if isinstance(value, str) else ''
            profiles[folder] = profile
        except (OSError, ValueError, UnicodeError):
            continue
    return profiles


def track_context(file, profiles):
    parent = PurePosixPath(file).parent
    context = {'folder_path': '' if str(parent) == '.' else parent.as_posix(),
               'folder_name': '' if str(parent) == '.' else parent.name, 'profile': {}}
    while str(parent) != '.':
        if parent.as_posix() in profiles:
            context['profile'] = profiles[parent.as_posix()]
            break
        parent = parent.parent
    return context


def search_words(track):
    values = [track.get('file', ''), track.get('name', ''), track.get('track_id', '')]
    metadata = track.get('metadata') or {}
    values.extend(str(value) for value in metadata.values() if value is not None)
    profile = (track.get('context') or {}).get('profile') or {}
    for value in profile.values():
        values.extend(value if isinstance(value, list) else [value])
    return ' '.join(str(value) for value in values).casefold()
