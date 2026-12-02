/* Значки точных дубликатов действуют в пределах альбома. Проверки отделены от загрузки каталога. */
(() => {
    'use strict';
    let revision=0,timer=0,controller=null,resume=null;
    function cancel(){revision++;clearTimeout(timer);timer=0;controller?.abort();controller=null;resume=null;}
    function paint(tile,photo){
        let badge=tile.querySelector('.duplicate-badge');
        if(!photo.duplicate){badge?.remove();return;}
        if(!badge){
            badge=document.createElement('span');badge.className='duplicate-badge';badge.textContent='!';
            badge.setAttribute('role','img');badge.setAttribute('aria-label','Точная копия фотографии в этом альбоме');
            badge.title='Точная копия фотографии в этом альбоме';tile.append(badge);
        }
    }
    function follow(photos,albums,api){
        cancel();
        resume=()=>follow(photos,albums,api);
        if(document.hidden)return;
        const current=revision;controller=new AbortController();const signal=controller.signal;
        const ids=[...new Set(photos.filter(p=>p.state==='active'&&p.media_type==='image'&&!p.album_deleted&&p.album_id!=='sort').map(p=>p.album_id))];
        const jobs=ids.filter(id=>albums.has(id)&&(!albums.get(id).encrypted||albums.get(id).unlocked));
        async function check(ids){
            const pending=[];let next=0;
            const workers=Array.from({length:Math.min(3,ids.length)},async()=>{
                while(next<ids.length&&current===revision){
                    const id=ids[next++],album=albums.get(id),url=album.encrypted?`/api/private/${id}/duplicates`:`/api/albums/${id}/duplicates`;
                    try{
                        const data=await api(url,{signal});if(current!==revision)return;
                        const matches=new Set(data.duplicates);
                        for(const photo of photos){
                            if(photo.album_id!==id)continue;
                            photo.duplicate=matches.has(photo.id);
                            const tile=document.querySelector(`#library .photo[data-id="${CSS.escape(photo.id)}"]`);
                            if(tile)paint(tile,photo);
                        }
                        if(data.pending)pending.push(id);
                    }catch(error){
                        if(current===revision&&!signal.aborted)ProjectNotice.error(error.message||'Не удалось проверить дубликаты',{key:'photo-duplicates',passive:true});
                    }
                }
            });
            await Promise.all(workers);
            if(current===revision&&pending.length)timer=setTimeout(()=>check(pending),1000);
        }
        check(jobs);
    }
    document.addEventListener('visibilitychange',()=>{if(document.hidden){const again=resume;cancel();resume=again;}else resume?.();});
    window.addEventListener('pagehide',cancel);
    window.PhotoDuplicateBadges={paint,follow,cancel};
})();
