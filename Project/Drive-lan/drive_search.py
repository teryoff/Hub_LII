import json
import os
from collections import deque
from itertools import islice
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic


SEARCH_LIMIT = 200
SEARCH_SECONDS = 45
SEARCH_SLOTS = BoundedSemaphore(2)
SCAN_BATCH = 96


def walk_matches(storage, root, term):
    pending = deque([root["path"]])
    while pending:
        directory = pending.popleft()
        yield None
        try:
            if directory.resolve(strict=True) != directory:
                continue
            with os.scandir(directory) as children:
                for child in children:
                    result = None
                    try:
                        matched = term in child.name.casefold()
                        if matched or child.is_dir(follow_symlinks=False):
                            path = Path(child.path)
                            if not storage.is_link_like(path):
                                if child.is_dir(follow_symlinks=False):
                                    pending.append(path)
                                if matched and path.resolve(strict=True) == path:
                                    result = dict(storage.entry_data(root, path), root_id=root["id"])
                    except (OSError, ValueError):
                        pass
                    yield result
        except (OSError, RuntimeError):
            continue


def encode_batch(**data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")) + "\n"


def stream_search(storage, roots, term):
    if not SEARCH_SLOTS.acquire(blocking=False):
        yield encode_batch(error="Поиск занят. Повторите попытку.")
        return
    deadline = monotonic() + SEARCH_SECONDS
    scans = [walk_matches(storage, root, term) for root in roots]
    active = deque(scans)
    batch_limit = min(8, max(1, SEARCH_LIMIT // max(1, len(scans))))
    count = 0
    try:
        while active:
            scan = active.popleft()
            results = []
            examined = 0
            for entry in islice(scan, SCAN_BATCH):
                examined += 1
                if entry is not None:
                    results.append(entry)
                    count += 1
                if count >= SEARCH_LIMIT or monotonic() >= deadline:
                    yield encode_batch(entries=results, done=True,
                                       reason="limit" if count >= SEARCH_LIMIT else "timeout")
                    return
                if len(results) >= batch_limit:
                    break
            if examined == SCAN_BATCH or len(results) >= batch_limit:
                active.append(scan)
            yield encode_batch(entries=results)
            if monotonic() >= deadline and active:
                yield encode_batch(done=True, reason="timeout")
                return
        yield encode_batch(done=True)
    finally:
        for scan in scans:
            scan.close()
        SEARCH_SLOTS.release()
