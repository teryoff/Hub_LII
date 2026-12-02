"""Берём изображения для слайд-шоу входа из соответствующей папки статики."""
from pathlib import Path
import re

IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.avif', '.svg'}


def promo_images(static_folder):
    folder = Path(static_folder) / 'img' / 'promo'
    try:
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
    except OSError:
        return []

    def order(path):
        return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                     for part in re.split(r'(\d+)', path.name))

    return ['img/promo/' + path.name for path in sorted(files, key=order)]
