'use strict';
window.PhotoAudio=(()=>{
    let revision=0,timer=0,key='',fallback=false;
    const $=id=>PhotoMedia.get(id);
    const element=()=>$('viewerAudio');
    function reset(){
        revision++;clearTimeout(timer);key='';fallback=false;
        const audio=element();audio.onerror=null;audio.onloadedmetadata=null;audio.pause();
        audio.removeAttribute('src');audio.load();$('audioPlayer').hidden=true;$('audioStatus').hidden=true;
    }
    function duration(value){
        const total=Math.max(0,Math.floor(Number(value)||0)),seconds=String(total%60).padStart(2,'0'),minutes=Math.floor(total/60);
        return minutes>=60?`${Math.floor(minutes/60)}:${String(minutes%60).padStart(2,'0')}:${seconds}`:`${minutes}:${seconds}`;
    }
    function open(photo,api,failure){
        const nextKey=`${photo.album_id}:${photo.id}:${photo.permissions.download}`;
        PhotoArt.set($('audioArt'),photo.preview_url);
        $('audioTitle').textContent=photo.audio?.title||photo.title;
        $('audioArtist').textContent=[photo.audio?.artist,photo.audio?.album].filter(Boolean).join(' · ');
        if(key===nextKey&&!$('audioPlayer').hidden)return;
        reset();key=nextKey;const token=revision,audio=element();$('audioPlayer').hidden=false;
        const valid=()=>token===revision&&$('viewer').open;
        const play=url=>{if(!valid())return;audio.src=url;audio.load();audio.play().catch(()=>{});};
        async function prepare(){
            if(!valid())return;
            $('audioStatus').textContent='Подготовка аудио…';$('audioStatus').hidden=false;
            try{
                const data=await api(`/api/albums/${photo.album_id}/photos/${photo.id}/playback-status`);
                if(!valid())return;
                if(data.preparing){timer=setTimeout(prepare,1000);return;}
                if(!data.url)throw new Error('Не удалось подготовить аудио');
                play(data.url);
            }catch(error){if(valid()){$('audioStatus').hidden=true;failure(error);}}
        }
        audio.onloadedmetadata=()=>{if(valid())$('audioStatus').hidden=true;};
        audio.onerror=()=>{
            if(!valid()||!audio.getAttribute('src'))return;
            if(photo.encrypted){failure(new Error('Браузер не поддерживает этот аудиокодек. Оригинал можно скачать'));return;}
            if(!fallback){fallback=true;prepare();}
            else{$('audioStatus').hidden=true;failure(new Error('Не удалось воспроизвести аудиофайл'));}
        };
        if(photo.permissions.download)play(photo.file_url);else{fallback=true;prepare();}
    }
    function details(info){
        if(!info)return [];
        return [
            ['НАЗВАНИЕ',info.title],['ИСПОЛНИТЕЛЬ',info.artist],['МУЗЫКАЛЬНЫЙ АЛЬБОМ',info.album],
            ['АЛЬБОМНЫЙ ИСПОЛНИТЕЛЬ',info.album_artist],['ЖАНР',info.genre],['ГОД',info.year],
            ['НОМЕР ТРЕКА',info.track_number+(info.track_total?' / '+info.track_total:'')],
            ['ДЛИТЕЛЬНОСТЬ',duration(info.duration)],['БИТРЕЙТ',info.bitrate?Math.round(info.bitrate/1000)+' кбит/с':''],
            ['ЧАСТОТА ДИСКРЕТИЗАЦИИ',info.sample_rate?info.sample_rate+' Гц':''],
            ['КАНАЛЫ',info.channels],['КОДЕК',info.codec],['ВСТРОЕННАЯ ОБЛОЖКА',info.has_cover?'Есть':'Нет'],
        ].filter(([,value])=>value!==undefined&&value!==null&&value!=='').map(([label,value])=>[label,String(value),'']);
    }
    return {reset,open,details,duration};
})();
