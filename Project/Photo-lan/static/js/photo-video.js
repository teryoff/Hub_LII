'use strict';
window.PhotoVideo=(()=>{
    let revision=0,timer=0,fallback=false,key='';
    const element=()=>PhotoMedia.get('viewerVideo');
    const status=()=>document.getElementById('videoStatus');
    function reset(){
        revision++;clearTimeout(timer);fallback=false;key='';
        const video=element();video.onerror=null;video.onloadedmetadata=null;video.pause();
        video.removeAttribute('src');video.removeAttribute('poster');video.load();video.hidden=true;
        status().hidden=true;
    }
    function open(photo,api,failure){
        const next=`${photo.album_id}:${photo.id}:${photo.permissions.download}`;
        if(key===next)return;
        reset();key=next;
        const token=revision,video=element();video.hidden=false;video.poster=photo.preview_url;
        const valid=()=>token===revision&&document.getElementById('viewer').open;
        function play(url){
            if(!valid())return;
            video.src=url;video.load();video.play().catch(()=>{});
        }
        async function prepare(){
            if(!valid())return;
            status().textContent='Подготовка видео…';status().hidden=false;
            try{
                const data=await api(`/api/albums/${photo.album_id}/photos/${photo.id}/playback-status`);
                if(!valid())return;
                if(data.preparing){timer=setTimeout(prepare,1000);return;}
                if(!data.url)throw new Error('Не удалось подготовить видео');
                play(data.url);
            }catch(error){if(valid()){status().hidden=true;failure(error);}}
        }
        video.onloadedmetadata=()=>{if(valid())status().hidden=true;};
        video.onerror=()=>{
            if(!valid()||!video.getAttribute('src'))return;
            if(photo.encrypted){failure(new Error('Браузер не поддерживает этот видеокодек. Оригинал можно скачать'));return;}
            if(!fallback){fallback=true;prepare();}
            else{status().hidden=true;failure(new Error('Браузер не смог воспроизвести видео. Оригинал можно скачать при наличии доступа'));}
        };
        if(photo.permissions.download)play(photo.file_url);
        else{fallback=true;prepare();}
    }
    return {reset,open};
})();
