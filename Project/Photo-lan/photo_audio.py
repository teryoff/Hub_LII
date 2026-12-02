"""При индексировании читаем параметры аудио и извлекаем встроенные обложки без изменения файла."""
from datetime import datetime
from io import BytesIO
from pathlib import Path
import base64
import math
import re
import struct
from PIL import Image, ImageOps
import mutagen
from mutagen.flac import Picture
from photo_paths import PhotoError

MAX_ART = 20 * 1024**2


def input_args(source):
    return ['-protocol_whitelist','file,pipe','-format_whitelist',
                  'mp3,flac,wav,ogg,aac,mov,asf,aiff,ape,wv,tta,matroska,ac3,eac3,dts,amr,au,caf,mpc,mpc8,dsf,iff',
                  '-threads','2','-i',str(source)]


def probe(source):
    from photo_video import run
    try:result = run([*input_args(source),'-map','0:a:0','-frames:a','1','-vn','-f','null','-'])
    except PhotoError as error:
        if error.status==503:raise
        raise PhotoError('Не удалось обработать аудио: повреждённый файл или неподдерживаемый кодек',415) from error
    text = result.stderr.decode('utf-8','replace')
    streams = [line for line in text.splitlines() if re.match(r'\s*Stream #\d+:\d+',line)]
    line = next((line for line in streams if 'Audio:' in line),'')
    codec = re.search(r'Audio: ([^, (]+)',line)
    rate = re.search(r'(\d+) Hz',line)
    if not codec or not rate:raise PhotoError('В файле нет поддерживаемой аудиодорожки',415)
    duration = re.search(r'Duration: (\d+):(\d+):([\d.]+)',text)
    seconds = int(duration[1])*3600+int(duration[2])*60+float(duration[3]) if duration else 0
    bitrate = re.search(r'(\d+) kb/s',line)
    bitrate = bitrate or re.search(r'bitrate:\s*(\d+) kb/s',text)
    channels = re.search(r'(\d+) channels',line)
    count = int(channels[1]) if channels else next((n for layout,n in [('7.1',8),('6.1',7),('5.1',6),('4.1',5),('quad',4),('2.1',3),('stereo',2),('mono',1)] if layout in line),0)
    tags = {}
    for key,value in re.findall(r'^\s{4,}([^:\r\n]{1,80})\s*:\s*([^\r\n]*)',text,re.M):tags.setdefault(key.strip().casefold(),value.strip())
    return dict(duration=seconds,bitrate=int(bitrate[1])*1000 if bitrate else 0,sample_rate=int(rate[1]),
                channels=count,codec=codec[1],tags=tags,
                has_video=any('Video:' in s and '(attached pic)' not in s for s in streams))


def number(value):
    try:
        value=float(value)
        return value if math.isfinite(value) and value>=0 else 0
    except (TypeError,ValueError):return 0


def text(value):
    if hasattr(value,'text'):value=value.text
    if isinstance(value,(list,tuple)):return '; '.join(text(v) for v in value)[:2048]
    return str(value or '').replace('\0','; ').strip()[:2048]


def tag_value(tags,*names):
    for key in names:
        try:value=tags.get(key)
        except (ValueError,KeyError,TypeError):continue
        if value is not None and text(value):return text(value)
    return ''


def candidates(audio):
    tags=getattr(audio,'tags',None) or {}
    frames=list(getattr(audio,'pictures',[]) or [])
    if hasattr(tags,'getall'):frames+=list(tags.getall('APIC'))+list(tags.getall('PIC'))
    for value in tags.get('metadata_block_picture',[])[:32]:
        try:
            if len(value)>MAX_ART*2:continue
            frames.append(Picture(base64.b64decode(value,validate=True)))
        except (ValueError,TypeError,mutagen.MutagenError):continue
    for frame in frames[:32]:
        data=getattr(frame,'data',b'')
        if data and len(data)<=MAX_ART:yield int(getattr(frame,'type',0)),bytes(data)
    # В MP4 covr обложки упорядочены, но отдельного поля с типом изображения нет.
    for data in tags.get('covr',[])[:16]:
        if 0<len(data)<=MAX_ART:yield 3,bytes(data)
    for key in ('Cover Art (Front)','Cover Art (Back)'):
        value=tags.get(key)
        if value is not None:
            data=bytes(getattr(value,'value',value))
            if b'\0' in data:data=data.split(b'\0',1)[1]
            if 0<len(data)<=MAX_ART:yield 3 if 'Front' in key else 4,data
    for value in tags.get('coverart',[])[:16]:
        try:
            if len(value)<=MAX_ART*2:
                data=base64.b64decode(value,validate=True)
                if 0<len(data)<=MAX_ART:yield 0,data
        except (ValueError,TypeError):pass
    for value in tags.get('WM/Picture',[])[:16]:
        try:
            data=bytes(getattr(value,'value',value));kind,length=struct.unpack_from('<BI',data)
            pos=5
            for _ in range(2):
                while data[pos:pos+2]!=b'\0\0' and pos<len(data):pos+=2
                pos+=2
            if 0<length<=MAX_ART and len(data)>=pos+length:yield kind,data[pos:pos+length]
        except (ValueError,TypeError,struct.error):pass


def render_cover(data,size):
    with Image.open(BytesIO(data)) as check:check.verify()
    with Image.open(BytesIO(data)) as image:
        if image.width*image.height>25000000:raise ValueError('Cover too large')
        image=ImageOps.exif_transpose(image);image.thumbnail((size,size))
        rgba=image.convert('RGBA');canvas=Image.new('RGB',rgba.size,(34,34,34))
        canvas.paste(rgba,mask=rgba.getchannel('A'))
        output=BytesIO();canvas.save(output,'JPEG',quality=88);return output.getvalue()


def placeholder(size):
    with Image.open(Path(__file__).parent/'static/icons/icon/audio-placeholder.png') as source:
        image=source.convert('RGB').resize((size,size),Image.Resampling.LANCZOS)
    output=BytesIO();image.save(output,'JPEG',quality=88);return output.getvalue()


def inspect(source,extension,preview_size=768):
    from photo_formats import AUDIO_MIMES
    basic=probe(source)
    if basic['has_video']:
        if extension=='.ogg':
            from photo_video import metadata
            return metadata(source,extension)
        raise PhotoError('Для аудиофайла ожидалась звуковая дорожка без видео',415)
    try:audio=mutagen.File(source)
    except (mutagen.MutagenError,ValueError,EOFError):audio=None
    tags=getattr(audio,'tags',None) or {};stream=getattr(audio,'info',None)
    aliases={
        'title':('TIT2','©nam','title','Title'), 'artist':('TPE1','©ART','artist','Author'),
        'album':('TALB','©alb','album','WM/AlbumTitle'),
        'album_artist':('TPE2','aART','albumartist','album_artist','Album Artist','WM/AlbumArtist'),
        'genre':('TCON','©gen','genre','WM/Genre'), 'year':('TDRC','TYER','©day','date','year','WM/Year'),
        'track_number':('TRCK','tracknumber','track','WM/TrackNumber'), 'track_total':('tracktotal','totaltracks'),
    }
    info={key:tag_value(tags,*keys) for key,keys in aliases.items()}
    for key,keys in aliases.items():
        if not info[key]:info[key]=next((basic['tags'][alias.casefold()] for alias in (*keys,key) if alias.casefold() in basic['tags']),'')[:2048]
    track=tags.get('trkn')
    if track:
        try:info['track_number']=str(track[0][0]);info['track_total']=str(track[0][1] or '')
        except (IndexError,TypeError):pass
    if '/' in info['track_number']:
        info['track_number'],total=info['track_number'].split('/',1)
        info['track_total']=info['track_total'] or total
    year=re.search(r'\b\d{4}\b',info['year']);info['year']=year[0] if year else info['year']
    info.update({key:number(getattr(stream,{'duration':'length'}.get(key,key),0)) or basic[key]
                 for key in ('duration','bitrate','sample_rate','channels')})
    for key in ('bitrate','sample_rate','channels'):info[key]=int(info[key])
    info['codec']=basic['codec'];info['has_cover']=False
    cover=None
    if audio:
        try:
            artwork=sorted(candidates(audio),key=lambda item:item[0]!=3)
            for _,data in artwork:
                try:cover=render_cover(data,preview_size);info['has_cover']=True;break
                except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):continue
        except (TypeError,ValueError,OverflowError):pass
    return dict(width=preview_size,height=preview_size,mime=AUDIO_MIMES[extension],extension=extension,
                taken=datetime.fromtimestamp(Path(source).stat().st_mtime).isoformat(),
                audio=info,cover_bytes=cover or placeholder(preview_size))
