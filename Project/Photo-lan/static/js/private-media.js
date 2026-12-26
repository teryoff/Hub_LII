'use strict';
window.PhotoPrivateMedia=(()=>{
    let musicPromise=null;
    const audioExt=new Set('mp3 mp2 mpa flac wav wave ogg oga opus spx aac adts m4a m4b alac wma aif aiff aifc ape wv tta mka ac3 eac3 dts amr au snd caf mpc dsf dff'.split(' '));
    const videoExt=new Set('mp4 m4v f4v mov qt mkv webm avi divx mpeg mpg mpe m1v m2v mpv vob ts mts m2ts m2t wmv asf flv ogv 3gp 3g2 mxf rm rmvb dv nut gxf y4m h264 264 h265 265 hevc av1 obu ivf mjpeg mjpg'.split(' '));
    const aliases={mp3:'audio/mpeg',mp2:'audio/mpeg',flac:'audio/flac',wav:'audio/wav',ogg:'audio/ogg',oga:'audio/ogg',opus:'audio/ogg',aac:'audio/aac',m4a:'audio/mp4',m4b:'audio/mp4',alac:'audio/mp4',mp4:'video/mp4',m4v:'video/mp4',mov:'video/quicktime',webm:'video/webm',mkv:'video/x-matroska',jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',gif:'image/gif',webp:'image/webp',avif:'image/avif',svg:'image/svg+xml'};
    function script(url,global){if(window[global])return Promise.resolve(window[global]);return new Promise((resolve,reject)=>{const s=document.createElement('script');s.src=url;s.onload=()=>resolve(window[global]);s.onerror=()=>reject(Error('Не удалось загрузить локальный модуль'));document.head.append(s);});}
    function event(element,name,timeout=20000){return new Promise((resolve,reject)=>{const done=()=>{clearTimeout(timer);element.removeEventListener(name,ok);element.removeEventListener('error',fail);};const ok=()=>{done();resolve();};const fail=()=>{done();reject(Error('Браузер не поддерживает этот формат'));};const timer=setTimeout(fail,timeout);element.addEventListener(name,ok,{once:true});element.addEventListener('error',fail,{once:true});});}
    function canvas(size=768){const c=document.createElement('canvas');c.width=c.height=size;return c;}
    const blob=canvas=>new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('Не удалось создать превью')),'image/jpeg',.88));
    async function picture(source,size=768){
        if(source.type==='image/svg+xml'||/\.svg$/i.test(source.name||'')){
            if(source.size>4*1024**2)throw Error('Слишком большой SVG');
            const text=await source.text(),doc=new DOMParser().parseFromString(text,'image/svg+xml');
            if(/<!DOCTYPE|<!ENTITY|@import|url\s*\(/i.test(text)||doc.querySelector('parsererror,script,foreignObject,style'))throw Error('Небезопасный SVG');
            for(const node of doc.querySelectorAll('*'))for(const attribute of node.attributes)if(/^on/i.test(attribute.name)||/(?:^|:)href$/i.test(attribute.name)&&attribute.value&&!attribute.value.startsWith('#'))throw Error('Внешняя ссылка SVG запрещена');
        }
        const url=URL.createObjectURL(source),image=new Image();
        try{
            const loaded=event(image,'load');image.src=url;await loaded;
            const width=image.naturalWidth,height=image.naturalHeight;if(!width||!height||width*height>100000000)throw Error('Слишком большое изображение');
            const scale=Math.min(1,size/width,size/height),c=canvas(size);c.width=Math.max(1,Math.round(width*scale));c.height=Math.max(1,Math.round(height*scale));const ctx=c.getContext('2d');ctx.fillStyle='#222';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(image,0,0,c.width,c.height);
            return {preview:await blob(c),width,height};
        }finally{image.removeAttribute('src');URL.revokeObjectURL(url);}
    }
    async function placeholder(kind,size=768){
        if(kind==='audio'){const response=await fetch('/static/icons/icon/audio-placeholder.png?v=20261104');if(!response.ok)throw Error('Не удалось загрузить заглушку аудио');return picture(await response.blob(),size);}
        const c=canvas(size),ctx=c.getContext('2d');ctx.scale(size/960,size/960);ctx.fillStyle='#282828';ctx.fillRect(0,0,960,960);ctx.strokeStyle='#888';ctx.fillStyle='#888';ctx.lineWidth=20;
        if(kind==='video'){ctx.beginPath();ctx.moveTo(380,300);ctx.lineTo(670,480);ctx.lineTo(380,660);ctx.closePath();ctx.fill();}
        else{ctx.strokeRect(280,300,400,360);ctx.beginPath();ctx.moveTo(280,600);ctx.lineTo(430,450);ctx.lineTo(580,600);ctx.stroke();}
        return {preview:await blob(c),width:size,height:size};}
    // В закрытом альбоме читаем дату из заголовка файла до шифрования.
    async function captureDate(file){
        const bytes=new Uint8Array(await file.slice(0,256*1024).arrayBuffer());
        const header=new TextDecoder('latin1').decode(bytes);
        const start=header.search(/II\x2a\x00|MM\x00\x2a/);
        if(start<0)return null;
        const data=new DataView(bytes.buffer,start),little=bytes[start]===73;
        const short=at=>data.getUint16(at,little),long=at=>data.getUint32(at,little);
        function field(directory,tag){
            const count=short(directory);
            for(let i=0;i<count;i++){
                const entry=directory+2+12*i;
                if(short(entry)===tag)return long(entry+8);
            }
            return 0;
        }
        try{
            const root=long(4),exif=field(root,34665);
            const offset=field(exif||root,36867);
            if(!offset)return null;
            const value=header.slice(start+offset,start+offset+19);
            if(!/^\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}$/.test(value))return null;
            const date=value.slice(0,10).replaceAll(':','-')+'T'+value.slice(11);
            return Number.isFinite(Date.parse(date))?date:null;
        }catch(error){
            if(error instanceof RangeError)return null;
            throw error;
        }
    }
    async function inspect(file,previewSize=768){
        const size=Math.max(128,Math.min(2048,Math.round(Number(previewSize)||768)));
        const ext=file.name.split('.').pop().toLowerCase(),kind=file.type.startsWith('audio/')||audioExt.has(ext)?'audio':file.type.startsWith('video/')||videoExt.has(ext)?'video':'image';
        const mime=aliases[ext]||(/^((image|audio|video)\/[a-z0-9.+-]+)$/.test(file.type)?file.type:'application/octet-stream');
        let result=await placeholder(kind,size),audio=null;
        if(kind==='image'){try{result=await picture(file,size);}catch{/* Оригинал остаётся зашифрованным и доступным для скачивания. */}}
        if(kind==='audio'){
            try{
                musicPromise??=script('/static/vendor/private/music.js','PhotoPrivateMusic');const library=await musicPromise;
                const data=await library.parseBlob(file,{duration:true,skipCovers:false}),common=data.common,format=data.format;
                audio={title:common.title||'',artist:common.artist||'',album:common.album||'',album_artist:common.albumartist||'',genre:(common.genre||[]).join('; '),year:String(common.year||''),track_number:String(common.track?.no||''),track_total:String(common.track?.of||''),duration:format.duration||0,bitrate:format.bitrate||0,sample_rate:format.sampleRate||0,channels:format.numberOfChannels||0,codec:format.codec||ext,has_cover:false};
                const covers=[...(common.picture||[])].sort((a,b)=>Number(!/front/i.test(a.type||''))-Number(!/front/i.test(b.type||'')));
                for(const cover of covers){if(cover.data.length>20*1024**2)continue;try{result=await picture(new Blob([cover.data],{type:cover.format}),size);audio.has_cover=true;break;}catch{}}
            }catch{audio={title:'',artist:'',album:'',album_artist:'',genre:'',year:'',track_number:'',track_total:'',duration:0,bitrate:0,sample_rate:0,channels:0,codec:ext,has_cover:false};}
        }
        if(kind==='video'){
            const video=document.createElement('video'),url=URL.createObjectURL(file);video.preload='auto';video.muted=true;video.playsInline=true;
            try{
                const loaded=event(video,'loadeddata');video.src=url;video.load();await loaded;
                const width=video.videoWidth,height=video.videoHeight;if(!width||!height||width*height>100000000)throw Error('Размер видео');
                const scale=Math.min(1,size/width,size/height),c=canvas(size);c.width=Math.max(1,Math.round(width*scale));c.height=Math.max(1,Math.round(height*scale));c.getContext('2d').drawImage(video,0,0,c.width,c.height);result={preview:await blob(c),width,height};
            }catch{}finally{video.pause();video.removeAttribute('src');video.load();URL.revokeObjectURL(url);}
        }
        const taken=kind==='image'?await captureDate(file):null;
        return {...result,audio,mime,media_type:kind,taken};
    }
    return {inspect};
})();
