from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator


_MPEG1_LAYER3_BITRATES = (
    0, 32, 40, 48, 56, 64, 80, 96,
    112, 128, 160, 192, 224, 256, 320, 0,
)
_MPEG2_LAYER3_BITRATES = (
    0, 8, 16, 24, 32, 40, 48, 56,
    64, 80, 96, 112, 128, 144, 160, 0,
)
_MPEG1_SAMPLE_RATES = (44100, 48000, 32000)


@dataclass(frozen=True)
class Mp3FrameHeader:
    size: int
    duration_seconds: float
    sample_rate: int
    bitrate_kbps: int


@dataclass(frozen=True)
class Mp3TrackProbe:
    path: Path
    first_frame_offset: int
    file_size: int


@dataclass(frozen=True)
class Mp3Chunk:
    data: bytes
    duration_seconds: float


def parse_mp3_frame_header(data: bytes) -> Mp3FrameHeader | None:
    if len(data) < 4:
        return None
    value = int.from_bytes(data[:4], "big")
    if value & 0xFFE00000 != 0xFFE00000:
        return None

    version_bits = (value >> 19) & 0b11
    layer_bits = (value >> 17) & 0b11
    bitrate_index = (value >> 12) & 0b1111
    sample_rate_index = (value >> 10) & 0b11
    padding = (value >> 9) & 0b1
    if version_bits == 0b01 or layer_bits != 0b01:
        return None
    if bitrate_index in {0, 15} or sample_rate_index == 3:
        return None

    if version_bits == 0b11:
        sample_rate = _MPEG1_SAMPLE_RATES[sample_rate_index]
        bitrate = _MPEG1_LAYER3_BITRATES[bitrate_index]
        frame_size = (144000 * bitrate) // sample_rate + padding
        samples_per_frame = 1152
    elif version_bits == 0b10:
        sample_rate = _MPEG1_SAMPLE_RATES[sample_rate_index] // 2
        bitrate = _MPEG2_LAYER3_BITRATES[bitrate_index]
        frame_size = (72000 * bitrate) // sample_rate + padding
        samples_per_frame = 576
    else:
        sample_rate = _MPEG1_SAMPLE_RATES[sample_rate_index] // 4
        bitrate = _MPEG2_LAYER3_BITRATES[bitrate_index]
        frame_size = (72000 * bitrate) // sample_rate + padding
        samples_per_frame = 576

    if frame_size <= 4:
        return None
    return Mp3FrameHeader(
        size=frame_size,
        duration_seconds=samples_per_frame / sample_rate,
        sample_rate=sample_rate,
        bitrate_kbps=bitrate,
    )


def id3v2_end(handle: BinaryIO) -> int:
    handle.seek(0)
    header = handle.read(10)
    if len(header) != 10 or header[:3] != b"ID3":
        return 0
    size_bytes = header[6:10]
    if any(value & 0x80 for value in size_bytes):
        return 0
    payload_size = (
        (size_bytes[0] << 21)
        | (size_bytes[1] << 14)
        | (size_bytes[2] << 7)
        | size_bytes[3]
    )
    footer_size = 10 if header[5] & 0x10 else 0
    return 10 + payload_size + footer_size


def find_frame_offset(
    handle: BinaryIO,
    start_offset: int,
    *,
    scan_limit: int = 1024 * 1024,
) -> int | None:
    file_size = handle.seek(0, 2)
    start = max(0, min(int(start_offset), file_size))
    remaining = min(max(0, int(scan_limit)), file_size - start)
    handle.seek(start)
    block = handle.read(remaining)
    for index in range(max(0, len(block) - 3)):
        header = parse_mp3_frame_header(block[index:index + 4])
        if header is None:
            continue
        absolute = start + index
        next_offset = index + header.size
        if next_offset + 4 <= len(block):
            if parse_mp3_frame_header(block[next_offset:next_offset + 4]) is None:
                continue
        return absolute
    return None


def probe_mp3(path: str | Path) -> Mp3TrackProbe | None:
    resolved = Path(path)
    try:
        with resolved.open("rb") as handle:
            metadata_end = id3v2_end(handle)
            first_frame = find_frame_offset(handle, metadata_end)
            if first_frame is None:
                return None
            return Mp3TrackProbe(
                path=resolved,
                first_frame_offset=first_frame,
                file_size=handle.seek(0, 2),
            )
    except OSError:
        return None


def seek_frame_offset(
    probe: Mp3TrackProbe,
    position_seconds: float,
    duration_seconds: float,
) -> int | None:
    position = max(0.0, float(position_seconds))
    duration = max(0.0, float(duration_seconds))
    if position <= 0 or duration <= 0:
        return probe.first_frame_offset

    audio_size = max(0, probe.file_size - probe.first_frame_offset)
    fraction = min(position / duration, 0.999999)
    approximate = probe.first_frame_offset + int(audio_size * fraction)
    try:
        with probe.path.open("rb") as handle:
            located = find_frame_offset(
                handle,
                max(probe.first_frame_offset, approximate - 4096),
                scan_limit=512 * 1024,
            )
            return located if located is not None else probe.first_frame_offset
    except OSError:
        return None


def iter_mp3_chunks(
    probe: Mp3TrackProbe,
    *,
    start_offset: int | None = None,
    target_duration_seconds: float = 0.20,
    target_bytes: int = 32 * 1024,
) -> Iterator[Mp3Chunk]:
    offset = probe.first_frame_offset if start_offset is None else int(start_offset)
    with probe.path.open("rb") as handle:
        handle.seek(max(probe.first_frame_offset, offset))
        payload = bytearray()
        duration = 0.0
        while True:
            header_bytes = handle.read(4)
            header = parse_mp3_frame_header(header_bytes)
            if header is None:
                break
            frame_tail = handle.read(header.size - 4)
            if len(frame_tail) != header.size - 4:
                break
            payload.extend(header_bytes)
            payload.extend(frame_tail)
            duration += header.duration_seconds
            if (
                duration >= target_duration_seconds
                or len(payload) >= target_bytes
            ):
                yield Mp3Chunk(bytes(payload), duration)
                payload.clear()
                duration = 0.0
        if payload:
            yield Mp3Chunk(bytes(payload), duration)
