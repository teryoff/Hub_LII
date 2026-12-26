"""Изолированный декодер с ограниченным выходным размером. Внешние ресурсы SVG не загружаются."""
from io import BytesIO
from pathlib import Path
from contextlib import redirect_stdout
import json
import re
import sys
import zipfile
from PIL import Image, ImageOps
from photo_formats import IMAGE_FORMATS, RAW_EXTENSIONS


def dimensions(width, height):
    if width <= 0 or height <= 0 or width * height > 100000000:
        raise ValueError('Image dimensions exceed limit')


def capture_date(source):
    try:
        exif = source.getexif()
        return exif.get(36867) or exif.get_ifd(34665).get(36867)
    except (ValueError, KeyError, TypeError, OSError, SyntaxError):
        return None


def decode(path, extension, size):
    taken = None
    if extension in RAW_EXTENSIONS:
        import rawpy
        raw_source = str(path)
        if extension == '.eip':
            with zipfile.ZipFile(path) as archive:
                raws = [entry for entry in archive.infolist() if Path(entry.filename).suffix.lower() == '.iiq']
                if len(raws) != 1 or raws[0].file_size > 512 * 1024**2: raise ValueError('Invalid EIP package')
                raw_source = BytesIO(archive.read(raws[0]))
        with rawpy.imread(raw_source) as raw:
            width, height = raw.sizes.width, raw.sizes.height
            dimensions(width, height)
            if raw.sizes.flip in (5, 6): width, height = height, width
            image = Image.fromarray(raw.postprocess(half_size=True, use_camera_wb=True, output_bps=8))
        fmt = 'RAW'
    elif extension == '.svg':
        from defusedxml.ElementTree import fromstring
        import resvg_py
        data = Path(path).read_bytes()
        if len(data) > 16 * 1024**2: raise ValueError('SVG exceeds limit')
        root = fromstring(data)
        if root.tag.split('}')[-1] != 'svg': raise ValueError('Not SVG')
        for element in root.iter():
            if element.tag.split('}')[-1] in {'script', 'foreignObject'}: raise ValueError('Active SVG')
            for key, value in element.attrib.items():
                if key.split('}')[-1] == 'href' and value and not value.startswith('#'): raise ValueError('External SVG reference')
            css = ' '.join(element.attrib.values()) + (element.text or '')
            if '@import' in css.lower(): raise ValueError('External SVG style')
            for url in re.findall(r'url\((.*?)\)', css, re.I):
                if not url.strip(' \t\r\n\"\'').startswith('#'): raise ValueError('External SVG style')
        viewbox = re.split(r'[\s,]+', root.get('viewBox', '').strip())
        try:
            width = int(float(re.fullmatch(r'([\d.]+)(?:px)?', root.get('width', '')).group(1)))
            height = int(float(re.fullmatch(r'([\d.]+)(?:px)?', root.get('height', '')).group(1)))
        except (ValueError, AttributeError):
            width, height = (int(float(v)) for v in viewbox[2:4]) if len(viewbox) == 4 else (300,150)
        dimensions(width, height)
        ratio = min(size / width, size / height, 1)
        png = resvg_py.svg_to_bytes(svg_string=data.decode('utf-8-sig'), width=max(1,int(width*ratio)), height=max(1,int(height*ratio)), skip_system_fonts=True)
        image = Image.open(BytesIO(png)); image.load(); fmt = 'SVG'
    elif extension == '.xcf':
        from gimpformats.gimpXcfDocument import GimpDocument
        with Path(path).open('rb') as stream: header = stream.read(26)
        if not header.startswith(b'gimp xcf '): raise ValueError('Not XCF')
        width = int.from_bytes(header[14:18], 'big'); height = int.from_bytes(header[18:22], 'big')
        dimensions(width, height)
        document = GimpDocument(str(path)); image = document.image
        if image is None: raise ValueError('No rendered XCF image')
        fmt = 'XCF'
    else:
        import pillow_jxl
        from pillow_heif import register_heif_opener
        register_heif_opener()
        with Image.open(path) as check: check.verify()
        with Image.open(path) as source:
            if source.format not in IMAGE_FORMATS: raise ValueError('Unsupported image')
            dimensions(source.width, source.height)
            fmt = source.format
            taken = capture_date(source)
            image = ImageOps.exif_transpose(source); image.load()
            width, height = image.size
    dimensions(width, height)
    image.thumbnail((size, size))
    if image.mode not in ('RGB', 'L'):
        rgba = image.convert('RGBA'); image = Image.new('RGB', rgba.size, (34, 34, 34))
        image.paste(rgba, mask=rgba.getchannel('A'))
    mime, canonical = IMAGE_FORMATS[fmt]
    return image, dict(width=width, height=height, mime=mime, extension=canonical, taken=str(taken or ''))


if __name__ == '__main__':
    try:
        with redirect_stdout(sys.stderr):
            image, info = decode(sys.argv[1], sys.argv[2], int(sys.argv[3]))
        if sys.argv[4] == 'info': sys.stdout.write(json.dumps(info))
        else: image.save(sys.stdout.buffer, 'JPEG', quality=88)
    except Exception as error:
        print(type(error).__name__, file=sys.stderr)
        sys.exit(1)
