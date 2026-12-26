"""Разрешённые форматы загрузки и индексирования. Содержимое также проверяется декодером."""
IMAGE_FORMATS = {
    'JPEG': ('image/jpeg', '.jpg'), 'PNG': ('image/png', '.png'),
    'MPO': ('image/jpeg', '.jpg'),
    'WEBP': ('image/webp', '.webp'), 'GIF': ('image/gif', '.gif'),
    'BMP': ('image/bmp', '.bmp'), 'DIB': ('image/bmp', '.dib'), 'TIFF': ('image/tiff', '.tiff'),
    'AVIF': ('image/avif', '.avif'), 'ICO': ('image/vnd.microsoft.icon', '.ico'),
    'CUR': ('image/x-icon', '.cur'), 'HEIF': ('image/heif', '.heif'),
    'JPEGXL': ('image/jxl', '.jxl'), 'JXL': ('image/jxl', '.jxl'),
    'JPEG2000': ('image/jp2', '.jp2'), 'PSD': ('image/vnd.adobe.photoshop', '.psd'),
    'TGA': ('image/x-tga', '.tga'), 'PCX': ('image/x-pcx', '.pcx'),
    'DDS': ('image/vnd-ms.dds', '.dds'), 'SVG': ('image/svg+xml', '.svg'),
    'XCF': ('image/x-xcf', '.xcf'), 'RAW': ('image/x-camera-raw', '.dng'),
}
RAW_EXTENSIONS = set('.dng .cr2 .cr3 .crw .nef .nrw .arw .srf .sr2 .raf .orf .rw2 .raw .pef .ptx .rwl .srw .3fr .fff .iiq .kdc .dcr .mos .mrw .erf .mef .mdc .bay .cap .eip'.split())
IMAGE_EXTENSIONS = set('.jpg .jpeg .jpe .png .webp .gif .bmp .dib .tif .tiff .avif .ico .cur .heic .heif .hif .jxl .jp2 .j2k .j2c .jpc .jpf .jpx .svg .psd .xcf .tga .icb .vda .vst .pcx .dds'.split()) | RAW_EXTENSIONS
VIDEO_MIMES = {
    **dict.fromkeys(['.mp4', '.m4v', '.f4v'], 'video/mp4'),
    **dict.fromkeys(['.mov', '.qt'], 'video/quicktime'), '.mkv': 'video/x-matroska',
    '.webm': 'video/webm', '.avi': 'video/x-msvideo', '.divx': 'video/x-msvideo',
    **dict.fromkeys(['.mpeg', '.mpg', '.mpe', '.m1v', '.m2v', '.mpv', '.vob'], 'video/mpeg'),
    **dict.fromkeys(['.ts', '.mts', '.m2ts', '.m2t'], 'video/mp2t'),
    '.wmv': 'video/x-ms-wmv', '.asf': 'video/x-ms-asf', '.flv': 'video/x-flv',
    '.ogv': 'video/ogg', '.ogg': 'video/ogg', '.3gp': 'video/3gpp', '.3g2': 'video/3gpp2',
    '.mxf': 'application/mxf', '.rm': 'application/vnd.rn-realmedia',
    '.rmvb': 'application/vnd.rn-realmedia-vbr', '.dv': 'video/dv', '.nut': 'video/x-nut',
    '.gxf': 'application/gxf', '.y4m': 'video/x-yuv4mpeg',
    **dict.fromkeys(['.h264', '.264'], 'video/h264'),
    **dict.fromkeys(['.h265', '.265', '.hevc'], 'video/h265'),
    '.av1': 'video/av1', '.obu': 'video/av1', '.ivf': 'video/x-ivf',
    '.mjpeg': 'video/x-motion-jpeg', '.mjpg': 'video/x-motion-jpeg',
}
VIDEO_EXTENSIONS = set(VIDEO_MIMES)
AUDIO_MIMES = {
    '.mp3':'audio/mpeg','.mp2':'audio/mpeg','.mpa':'audio/mpeg', '.flac':'audio/flac',
    '.wav':'audio/wav','.wave':'audio/wav','.ogg':'audio/ogg','.oga':'audio/ogg',
    '.opus':'audio/ogg','.spx':'audio/ogg','.aac':'audio/aac','.adts':'audio/aac',
    '.m4a':'audio/mp4','.m4b':'audio/mp4','.alac':'audio/mp4','.wma':'audio/x-ms-wma',
    '.aif':'audio/aiff','.aiff':'audio/aiff','.aifc':'audio/aiff','.ape':'audio/ape',
    '.wv':'audio/wavpack','.tta':'audio/tta','.mka':'audio/x-matroska',
    '.ac3':'audio/ac3','.eac3':'audio/eac3','.dts':'audio/vnd.dts','.amr':'audio/amr',
    '.au':'audio/basic','.snd':'audio/basic','.caf':'audio/x-caf','.mpc':'audio/x-musepack',
    '.dsf':'audio/x-dsf','.dff':'audio/x-dff',
}
AUDIO_EXTENSIONS = set(AUDIO_MIMES)
EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | AUDIO_EXTENSIONS
BROWSER_IMAGES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif', 'image/bmp', 'image/vnd.microsoft.icon'}


def is_video(mime):
    return mime.startswith('video/') or mime in {'application/mxf', 'application/gxf', 'application/vnd.rn-realmedia', 'application/vnd.rn-realmedia-vbr'}


def media_type(mime):
    return 'audio' if mime.startswith('audio/') else 'video' if is_video(mime) else 'image'
