"""Снимки обложек в SQLite наполняет явное сканирование каталога. GET только читает их."""
from contextlib import closing
import hashlib
from pathlib import Path, PurePosixPath, PureWindowsPath

from embedded_audio_artwork import MAX_EMBEDDED_ARTWORK_BYTES, read_embedded_artwork
from track_files import MusicLibraries, resolve_track_path, track_identifier_for_path, track_library

ARTWORK_VERSION = 1


def initialize_artwork(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS artwork (
        kind TEXT NOT NULL, item_key TEXT NOT NULL, source_root TEXT NOT NULL,
        file_size INTEGER NOT NULL, modified_ns INTEGER NOT NULL, version INTEGER NOT NULL,
        mime TEXT NOT NULL, image BLOB, etag TEXT NOT NULL,
        PRIMARY KEY(kind,item_key))''')


def folder_key(value):
    value=str(value or '').replace('\\','/')
    path=PurePosixPath(value)
    if path.is_absolute() or PureWindowsPath(value).drive or '..' in path.parts or '\0' in value:
        return None
    return '' if str(path)=='.' else path.as_posix()


class MusicArtworkStore:
    def __init__(self, database, root):
        self.database,self.root=database,root

    def _root(self, key):
        library, _, _ = track_library(self.root, key)
        return Path(library).expanduser().resolve()

    def get(self, kind, key):
        with closing(self.database._connect()) as db:
            row=db.execute('SELECT image,mime,etag FROM artwork WHERE kind=? AND item_key=? AND source_root=?',
                (kind,key,str(self._root(key)))).fetchone()
        if row is None or row['image'] is None: return None
        return bytes(row['image']),str(row['mime']),str(row['etag'])

    def read_track(self, path):
        extra = self.root.extra if isinstance(self.root, MusicLibraries) else {}
        for key, library in (('', self.root), *extra.items()):
            try:
                relative = track_identifier_for_path(library, path)
            except (OSError, RuntimeError, ValueError):
                continue
            row = self.get('track', f'{key}/{relative}' if key else relative)
            if row:
                return row[:2]
        return None

    def read_folder(self, value):
        key=folder_key(value)
        return None if key is None else self.get('folder',key)

    def _scan_one(self, kind, key, path, root, reader):
        try:
            before=path.stat() if path else None
            stamp=(before.st_size,before.st_mtime_ns) if before else (0,0)
            with closing(self.database._connect()) as db:
                old=db.execute('SELECT file_size,modified_ns,version,source_root FROM artwork WHERE kind=? AND item_key=?',
                    (kind,key)).fetchone()
            if old and (old['file_size'],old['modified_ns'])==stamp and old['version']==ARTWORK_VERSION and old['source_root']==str(root):
                return
            artwork=reader(path) if path else None
            if path:
                after=path.stat()
                if (after.st_size,after.st_mtime_ns)!=stamp: return
            data,mime=artwork if artwork else (None,'')
            etag=hashlib.sha256(data).hexdigest() if data else ''
            with closing(self.database._connect()) as db,db:
                db.execute('''INSERT INTO artwork VALUES (?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(kind,item_key) DO UPDATE SET source_root=excluded.source_root,
                    file_size=excluded.file_size,modified_ns=excluded.modified_ns,version=excluded.version,
                    mime=excluded.mime,image=excluded.image,etag=excluded.etag''',
                    (kind,key,str(root),*stamp,ARTWORK_VERSION,mime,data,etag))
        except (OSError,ValueError):
            # Временный сбой чтения не должен заменять сохранённый удачный снимок в SQL.
            return

    def scan(self, tracks):
        folders={''};keys=set()
        for track in tracks:
            key=track['file'];keys.add(key)
            path=resolve_track_path(self.root,key)
            if path: self._scan_one('track',key,path,self._root(key),read_embedded_artwork)
            parent=PurePosixPath(key).parent
            while str(parent)!='.':
                folders.add(parent.as_posix());parent=parent.parent
        def icon_reader(path):
            if path.stat().st_size>MAX_EMBEDDED_ARTWORK_BYTES: return None
            return path.read_bytes(),'image/png'
        for folder in sorted(folders):
            path=resolve_track_path(self.root,(folder+'/' if folder else '')+'icon.png')
            self._scan_one('folder',folder,path,self._root(folder),icon_reader)
        with closing(self.database._connect()) as db,db:
            # Удаляем снимки, которых уже нет в зафиксированной версии каталога.
            for row in db.execute('SELECT kind,item_key,source_root FROM artwork').fetchall():
                key = row['item_key']
                if key not in (keys if row['kind']=='track' else folders) or row['source_root']!=str(self._root(key)):
                    db.execute('DELETE FROM artwork WHERE kind=? AND item_key=?',(row['kind'],row['item_key']))
