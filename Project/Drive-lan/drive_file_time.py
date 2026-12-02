"""Читаем дату создания, если файловая система её предоставляет."""
import ctypes
import os
import sys


AT_FDCWD = -100
AT_SYMLINK_NOFOLLOW = 0x100
AT_STATX_DONT_SYNC = 0x4000
STATX_BTIME = 0x800


class Statx(ctypes.Structure):
    # Структура statx Linux UAPI занимает 256 байт. Поле stx_mask находится по смещению 0x00,
    # а знаковое число секунд stx_btime — по смещению 0x50.
    _fields_ = [
        ("mask", ctypes.c_uint32),
        ("before_birth", ctypes.c_byte * 76),
        ("birth_seconds", ctypes.c_int64),
        ("after_birth", ctypes.c_byte * 168),
    ]


def _linux_statx():
    if sys.platform != "linux":
        return None
    function = getattr(ctypes.CDLL(None), "statx", None)
    if function is not None:
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                             ctypes.c_uint, ctypes.POINTER(Statx))
        function.restype = ctypes.c_int
    return function


_statx = _linux_statx()


def creation_timestamp(path, metadata):
    timestamp = getattr(metadata, "st_birthtime", None)
    if timestamp is not None or _statx is None:
        return timestamp
    data = Statx()
    result = _statx(AT_FDCWD, os.fsencode(path), AT_SYMLINK_NOFOLLOW | AT_STATX_DONT_SYNC,
                    STATX_BTIME, ctypes.byref(data))
    if result == 0 and data.mask & STATX_BTIME:
        return data.birth_seconds
    return None
