'use strict';
window.PhotoPrivate=(()=>{
    const known=new Map();let limits={};
    const rights=open=>({read:true,download:open,upload:open,modify:open,delete:open,manage:open});
    async function wire(url,options={}){
        try{return await api(url,options,'Не удалось открыть закрытый альбом');}
        catch(error){
            if(error.status===423){
                const id=url.split('/')[3],row=known.get(id);
                if(row){row.unlocked=false;PhotoPrivateUI.scrub(id);}
            }
            throw error;
        }
    }
    const json=(url,data)=>wire(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    async function phrase(url,value,headers={}){
        const buffer=new TextEncoder().encode(value);value='';
        try{return await wire(url,{method:'POST',headers:{'Content-Type':'application/octet-stream',...headers},body:buffer});}finally{buffer.fill(0);}
    }
    async function create(name,password,isActive=()=>true){
        if(Array.from(password).length<8)throw Error('Секретная фраза должна содержать от 8 символов');
        const result=await phrase('/api/private/create',password,{'X-Album-Name':encodeURIComponent(name)});password='';
        known.set(result.id,{id:result.id,encrypted:true,unlocked:true,name,permissions:rights(true)});
        if(!isActive()){lock(result.id,false);throw Error('Создание отменено');}return result.id;
    }
    async function unlock(id,password,isActive=()=>true){
        await phrase('/api/private/'+id+'/unlock',password);password='';
        const row=known.get(id);if(row)row.unlocked=true;if(!isActive()){lock(id,false);throw Error('Открытие отменено');}
    }
    async function lock(id,redraw=true){
        if(state.query){++requestRevision;clearTimeout(searchTimer);loading=false;}
        const row=known.get(id);if(row)row.unlocked=false;PhotoPrivateUI.scrub(id);
        try{await wire('/api/private/'+id+'/lock',{method:'POST',keepalive:true});}catch(error){if(redraw)failure(error);}
        if(redraw)await refresh();
    }
    function lockAll(){for(const [id,row] of known)if(row.unlocked)lock(id);}
    async function enrich(data,{append=false,focus='',globalSearch=false,order={}}={}){
        if(globalSearch&&((data.private_albums||[]).some(album=>album.unlocked||album.id===state.searchOrigin?.album)))state.searchPrivate=true;
        limits=data.limits||limits;const previous=new Map(known);known.clear();for(const album of data.private_albums||[])known.set(album.id,album);
        for(const [id,row] of previous)if(row.unlocked&&!known.get(id)?.unlocked){PhotoPrivateUI.scrub(id);if(globalSearch&&append)data.reset_page=true;}
        data.trashed_albums||=[];
        for(const album of known.values())(album.deleted?data.trashed_albums:data.albums).push(album);
        data.counts.albums=data.albums.length;data.counts.trash+=[...known.values()].filter(a=>a.deleted).length;
        if(!globalSearch&&known.has(state.album)){
            if(!known.get(state.album).unlocked){data.photos=[];data.favorites=[];data.total=0;data.offset=0;data.has_more=false;data.counts={...data.counts,photos:0,favorites:0,recent:0,trash:0};}
            else{
                const result=await json('/api/private/'+state.album+'/search',{view:state.view,q:state.query,offset:append?offset:0,focus,...order});
                data={...data,...result,counts:{...data.counts,...result.counts}};
            }
        }
        return data;
    }
    async function upload(id,file){
        if(!known.get(id)?.unlocked)throw Error('Сначала откройте закрытый альбом');
        const max=Math.max(limits.max_upload_mb,limits.max_audio_upload_mb,limits.max_video_upload_mb);
        if(file.size>max*1024**2)throw Object.assign(Error('Превышен размер файла'),{status:413});
        let info;
        try{info=await PhotoPrivateMedia.inspect(file,limits.preview_size);}
        catch(error){throw Object.assign(Error(error.message),{status:415});}
        const preview=info.preview;
        const modified=new Date(file.lastModified).toISOString();
        const data={name:file.name,bytes:file.size,mime:info.mime,media_type:info.media_type,width:info.width,height:info.height,audio:info.audio,taken:info.taken||modified,modified,preview_bytes:preview.size};
        const upload=(await json('/api/private/'+id+'/uploads',data)).id,base=`/api/private/${id}/uploads/${upload}`;let finished=false;
        try{
            for(const [kind,blob] of [['source',file],['preview',preview]])for(let i=0;i<Math.max(1,Math.ceil(blob.size/(8*1024**2)));i++){
                if(!known.get(id)?.unlocked)throw Error('Альбом заблокирован');
                await wire(base+'/'+kind+'/'+i,{method:'PUT',headers:{'Content-Type':'application/octet-stream'},body:blob.slice(i*8*1024**2,Math.min(blob.size,(i+1)*8*1024**2))});
            }
            await json(base+'/finish',{});finished=true;
        }finally{
            if(!finished)await wire(base,{method:'DELETE'}).catch(()=>{});
        }
    }
    const change=(id,type,ids,extra={})=>json('/api/private/'+id+'/action',{action:type,ids,...extra});
    const rename=(id,name)=>json('/api/private/'+id+'/action',{action:'rename',name});
    async function cover(id,file){
        if(!known.get(id)?.unlocked)throw Error('Сначала откройте закрытый альбом');
        if(file.size>limits.max_cover_upload_mb*1024**2)throw Error('Превышен размер обложки');
        const data=new FormData();data.append('file',file);
        return wire('/api/private/'+id+'/cover',{method:'POST',body:data});
    }
    addEventListener('pagehide',()=>{for(const [id,row] of known)if(row.unlocked)lock(id,false);});
    addEventListener('pageshow',event=>{if(event.persisted)refresh();});
    document.addEventListener('project:session-notice',lockAll);
    // Фонового опроса каталога нет. Чтение медиа и действия пользователя продлевают разрешение на сервере.
    addEventListener('focus',()=>{if([...known.values()].some(a=>a.unlocked))refresh();});
    setInterval(async()=>{
        if(![...known.values()].some(a=>a.unlocked))return;
        try{
            const photo=currentPhoto(),audio=PhotoMedia.get('viewerAudio'),video=PhotoMedia.get('viewerVideo');
            if(document.getElementById('viewer').open&&photo?.encrypted&&(!audio.paused&&audio.readyState>=2||!video.paused&&video.readyState>=2))await json('/api/private/'+photo.album_id+'/active',{});
            const reply=await wire('/api/private/status');let changed=false;for(const [id,row] of known)if(row.unlocked&&!reply.open.includes(id)){if(state.query){++requestRevision;loading=false;}row.unlocked=false;PhotoPrivateUI.scrub(id);changed=true;}if(changed&&state.query)await refresh();
        }catch{}
    },15000);
    return {create,unlock,lock,lockAll,enrich,upload,change,rename,cover,known:id=>known.has(id),unlocked:id=>known.get(id)?.unlocked===true,hasUnlocked:()=>[...known.values()].some(a=>a.unlocked)};
})();
