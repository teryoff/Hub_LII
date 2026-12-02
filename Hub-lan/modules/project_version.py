"""Читаем числовую версию и необязательное название выпуска из корневой метки."""
from pathlib import Path
import re


def get_project_version(root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    versions = []
    for path in root.glob('V_*'):
        match = re.fullmatch(r'V_(\d+)_(\d+)(?:_[^\r\n]+)?', path.name)
        if match and path.is_file():
            versions.append((int(match[1]), int(match[2]), path.name))
    return max(versions)[2] if versions else ''
