"""Universal contextual sorting for media filenames and folder names."""

from collections import Counter
from dataclasses import dataclass
import re
import unicodedata


_MEDIA_EXTENSION_RE = re.compile(
    r"\.(?:3g2|3gp|asf|avi|divx|flv|m2ts|m2v|m4v|mkv|mov|mp2|mpe|mpeg|mpg|"
    r"mts|ogv|ogg|ts|vob|webm|wmv|xvid|mp4)$",
    re.IGNORECASE,
)
_NATURAL_PART_RE = re.compile(r"(\d+)")
_SEASON_EPISODE_RE = re.compile(
    r"(?<![a-z0-9])s\s*(\d+)\s*e\s*(\d+)(?!\d)",
    re.IGNORECASE,
)
_SEASON_CHAPTER_RE = re.compile(
    r"(?<![a-z0-9])(\d+)\s*s\s*(\d+)\s*c(?![a-z])",
    re.IGNORECASE,
)
_COMPOUND_EPISODE_RE = re.compile(
    r"\b(?:episode|ep|серия|сер)\s*(\d+)[^#\r\n]*?#\s*(\d+)",
    re.IGNORECASE,
)
_BRACKET_NUMBER_RE = re.compile(r"\[(\d+)\]")
_HASH_NUMBER_RE = re.compile(r"#\s*(\d+)")
_EXPLICIT_NUMBER_RE = re.compile(
    r"\b(?:episode|ep|part|серия|сер|часть)\s*[-_. ]*(\d+)",
    re.IGNORECASE,
)
_NUMBER_ONLY_RE = re.compile(r"^\s*(\d+)\s*$")
_SUFFIX_NUMBER_RE = re.compile(r"[\s._-]+(\d+)\s*$")
_IGNORED_SUFFIX_NUMBERS = {264, 265, 480, 576, 720, 1080, 1440, 2160, 4320}
_PATTERN_ORDER = {
    "season-episode": 0,
    "season-chapter": 1,
    "compound-episode": 2,
    "bracket": 3,
    "hash": 4,
    "explicit": 5,
    "number-only": 6,
    "suffix": 7,
}


@dataclass(frozen=True)
class ParsedMediaSortKey:
    pattern: str
    group: str
    numbers: tuple[int, ...]
    natural: tuple
    requires_repeated_group: bool = False


def _clean_value(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def _stem(value):
    return _MEDIA_EXTENSION_RE.sub("", _clean_value(value))


def _normalize_group(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", text)
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def natural_sort_key(value):
    normalized = _clean_value(value).casefold()
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part)
        for part in _NATURAL_PART_RE.split(normalized)
        if part
    )


def _parsed(value, pattern="", group_source="", numbers=(), requires_group=False):
    return ParsedMediaSortKey(
        pattern=pattern,
        group=_normalize_group(group_source),
        numbers=tuple(int(number) for number in numbers),
        natural=natural_sort_key(value),
        requires_repeated_group=requires_group,
    )


def parse_media_sort_key(value):
    """Parse only explicit episode contexts; unrelated numbers remain natural text."""
    stem = _stem(value)

    match = _SEASON_EPISODE_RE.search(stem)
    if match:
        return _parsed(value, "season-episode", stem[:match.start()], match.groups())

    match = _SEASON_CHAPTER_RE.search(stem)
    if match:
        return _parsed(value, "season-chapter", stem[:match.start()], match.groups())

    match = _COMPOUND_EPISODE_RE.search(stem)
    if match:
        return _parsed(value, "compound-episode", stem[:match.start()], match.groups())

    bracket_matches = list(_BRACKET_NUMBER_RE.finditer(stem))
    if bracket_matches:
        return _parsed(
            value,
            "bracket",
            stem[:bracket_matches[0].start()],
            tuple(match.group(1) for match in bracket_matches),
        )

    hash_matches = list(_HASH_NUMBER_RE.finditer(stem))
    if hash_matches:
        return _parsed(
            value,
            "hash",
            stem[:hash_matches[0].start()],
            tuple(match.group(1) for match in hash_matches),
        )

    match = _EXPLICIT_NUMBER_RE.search(stem)
    if match:
        return _parsed(value, "explicit", stem[:match.start()], (match.group(1),))

    match = _NUMBER_ONLY_RE.fullmatch(stem)
    if match:
        return _parsed(value, "number-only", "", (match.group(1),))

    match = _SUFFIX_NUMBER_RE.search(stem)
    if match:
        number = int(match.group(1))
        if number not in _IGNORED_SUFFIX_NUMBERS and not 1900 <= number <= 2099:
            group_source = stem[:match.start()]
            if _normalize_group(group_source):
                return _parsed(
                    value,
                    "suffix",
                    group_source,
                    (number,),
                    requires_group=True,
                )

    return _parsed(value)


def sort_media_items(items, name_getter=lambda item: item):
    """Return one deterministically sorted list using parsed groups and numbers."""
    records = [
        (item, parse_media_sort_key(name_getter(item)))
        for item in items
    ]
    group_counts = Counter(
        (parsed.pattern, parsed.group)
        for _, parsed in records
        if parsed.numbers and parsed.group
    )

    def record_key(record):
        _, parsed = record
        group_id = (parsed.pattern, parsed.group)
        repeated_group = bool(
            parsed.group and group_counts[group_id] > 1
        )
        recognized = bool(parsed.numbers) and (
            not parsed.requires_repeated_group or repeated_group
        )

        if not recognized:
            return (1, parsed.natural)

        pattern_order = _PATTERN_ORDER.get(parsed.pattern, 99)
        if repeated_group:
            return (
                0,
                0,
                natural_sort_key(parsed.group),
                pattern_order,
                parsed.numbers,
                parsed.natural,
            )

        return (
            0,
            1,
            parsed.numbers,
            pattern_order,
            natural_sort_key(parsed.group),
            parsed.natural,
        )

    records.sort(key=record_key)
    return [item for item, _ in records]


def sort_media_names(values):
    return sort_media_items(values)

