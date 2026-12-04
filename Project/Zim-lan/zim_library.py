"""Библиотека openZIM только для чтения, без дочерних процессов, распаковки и построения индексов."""
from collections import OrderedDict
from hashlib import sha256
import re
from stat import S_ISREG
from threading import RLock


class ReaderUnavailable(RuntimeError):
    pass


def reader_modules():
    try:
        from libzim.reader import Archive
        from libzim.search import Query, Searcher
        from libzim.suggestion import SuggestionSearcher
    except (ImportError, OSError) as error:
        raise ReaderUnavailable('Не установлен читатель ZIM. Запустите проект через start.sh для подготовки зависимостей.') from error
    return Archive, Query, Searcher, SuggestionSearcher


class ZimLibrary:
    def __init__(self):
        self._lock = RLock()
        self._files = {}
        self._books = {}
        self._handles = OrderedDict()

    def _open(self, book_id):
        path = self._files[book_id][0]
        cached = self._handles.pop(book_id, None)
        if cached is None:
            cached = reader_modules()[0](path)
        self._handles[book_id] = cached
        while len(self._handles) > 8:
            self._handles.popitem(last=False)
        return cached

    @staticmethod
    def _metadata(archive, name, fallback=''):
        try:
            return archive.get_metadata(name).decode('utf-8', errors='replace').strip()
        except KeyError:
            return fallback

    @staticmethod
    def _cover(archive):
        candidates = [(key, int(match.group(1))) for key in archive.metadata_keys
                      if (match := re.fullmatch(r'Illustration_(\d+)x\d+@\d+', key))]
        return min(candidates, key=lambda item: abs(item[1] - 48))[0] if candidates else None

    def sync(self, paths):
        with self._lock:
            current = {}
            for path in paths:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                book_id = sha256(path.name.encode('utf-8')).hexdigest()[:20]
                current[book_id] = (path, (stat.st_mtime_ns, stat.st_size))
            for book_id in set(self._files) | set(current):
                if self._files.get(book_id) != current.get(book_id):
                    self._handles.pop(book_id, None)
                    self._books.pop(book_id, None)
            self._files = current
            return [dict(self._books[key]) if key in self._books else self._listed_book(key)
                    for key in current]

    def _listed_book(self, book_id):
        path, fingerprint = self._files[book_id]
        return dict(id=book_id, name=path.name, title=path.stem, description='', language='',
                    size=fingerprint[1], ready=False, checked=False, error='')

    def contains(self, book_id, folder):
        with self._lock:
            entry = self._files.get(book_id)
            return entry is not None and entry[0].parent == folder

    def book(self, book_id):
        with self._lock:
            path, fingerprint = self._files[book_id]
            try:
                stat = path.stat()
            except OSError as error:
                raise KeyError(book_id) from error
            if not S_ISREG(stat.st_mode):
                raise KeyError(book_id)
            current = (stat.st_mtime_ns, stat.st_size)
            if current != fingerprint:
                self._files[book_id] = (path, current)
                self._handles.pop(book_id, None)
                self._books.pop(book_id, None)
            return dict(self._book_metadata(book_id))

    def _book_metadata(self, book_id):
        book = self._books.get(book_id)
        if book is None:
            book = self._listed_book(book_id)
            book['checked'] = True
            try:
                archive = self._open(book_id)
                book.update(title=self._metadata(archive, 'Title', book['title']),
                            description=self._metadata(archive, 'Description'),
                            language=self._metadata(archive, 'Language'),
                            articles=archive.article_count, fulltext=archive.has_fulltext_index,
                            title_index=archive.has_title_index, cover=self._cover(archive) is not None, ready=True)
            except ReaderUnavailable:
                raise
            except (OSError, RuntimeError, ValueError):
                book['error'] = 'Повреждённый или неподдерживаемый ZIM-файл'
            self._books[book_id] = book
        if not book['ready']:
            raise ValueError(book['error'])
        return book

    def main(self, book_id):
        with self._lock:
            archive = self._open(book_id)
            if not archive.has_main_entry:
                raise KeyError('No main entry')
            entry = archive.main_entry
            for _ in range(16):
                if not entry.is_redirect:
                    return entry.path
                entry = entry.get_redirect_entry()
            raise ValueError('Cyclic archive redirect')

    def asset(self, book_id, path='', *, head=False, cover=False):
        with self._lock:
            self._book_metadata(book_id)
            archive = self._open(book_id)
            if cover:
                key = self._cover(archive)
                if key is None:
                    raise KeyError('No cover')
                item = archive.get_metadata_item(key)
            else:
                entry = archive.get_entry_by_path(path)
                if entry.is_redirect:
                    target = entry
                    for _ in range(16):
                        target = target.get_redirect_entry()
                        if not target.is_redirect:
                            return {'redirect': target.path}
                    raise ValueError('Cyclic archive redirect')
                item = entry.get_item()
            if item.size > 64 * 1024**2:
                raise ValueError('Запись ZIM превышает 64 МиБ')
            stat = self._files[book_id][1]
            return dict(content=None if head else bytes(item.content), mimetype=item.mimetype,
                        size=item.size, path=item.path, modified=stat[0] / 1e9,
                        etag=sha256(f'{book_id}:{stat}:{item.path}'.encode()).hexdigest())

    def search(self, book_id, query, offset=0, limit=20):
        with self._lock:
            self._book_metadata(book_id)
            archive = self._open(book_id)
            _, Query, Searcher, Suggestions = reader_modules()
            if archive.has_fulltext_index:
                search = Searcher(archive).search(Query().set_query(query))
                count = search.getEstimatedMatches()
                paths = list(search.getResults(offset, limit))
                mode = 'fulltext'
            elif archive.has_title_index:
                search = Suggestions(archive).suggest(query)
                paths = list(search.getResults(offset, limit + 1))
                count = offset + len(paths)
                paths = paths[:limit]
                mode = 'title'
            else:
                return dict(results=[], total=0, mode='none')
            results = []
            for path in paths:
                entry = archive.get_entry_by_path(path)
                results.append(dict(path=entry.path, title=entry.title))
            return dict(results=results, total=count, mode=mode)
