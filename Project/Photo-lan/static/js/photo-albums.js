'use strict';
window.PhotoAlbums=(()=>{
    let working=false;
    const root=()=>!state.album&&!state.query&&['albums','trash'].includes(state.view);
    const current=()=>albumMap.get(state.album)?.deleted?albumMap.get(state.album):null;
    const selected=()=>root()?[...state.selected].map(id=>albumMap.get(id)).filter(Boolean):[];
    const canManage=a=>Boolean(a&&!a.raw&&(a.can_delete_album||a.permissions.manage));
    function card(a,covers){
        const tile=document.createElement('a');tile.className='album-card'+(state.selected.has(a.id)?' selected':'');tile.href=PhotoNavigation.url(a.deleted?'trash':'albums',a.id);tile.dataset.album=a.id;
        const cover=document.createElement('div');cover.className='album-cover';cover.append(PhotoArt.create(a.cover_url,a.name,'library',covers));
        const caption=document.createElement('div');caption.className='album-caption';const h=document.createElement('h2');h.textContent=a.name;const p=document.createElement('p');p.textContent=(Number.isFinite(a.photo_count)?`${a.photo_count} файлов · `:'')+albumType(a);caption.append(h,p);tile.append(cover,caption);
        if(!a.raw&&root()){const controls=document.createElement('div');controls.className='tile-controls';const check=document.createElement('button');check.type='button';check.className='ui-button tile-check';check.innerHTML=svg('check');check.setAttribute('aria-label','Выбрать альбом '+a.name);check.title='Выбрать или снять выбор альбома: '+a.name;check.setAttribute('aria-pressed',String(state.selected.has(a.id)));check.onclick=e=>{e.preventDefault();e.stopPropagation();toggleSelection(a.id);};controls.append(check);tile.append(controls);}
        PhotoNavigation.bind(tile,()=>state.selecting?toggleSelection(a.id):navigate(a.deleted?'trash':'albums',a.id));return tile;
    }
    function trashFolders(covers){
        if(state.view!=='trash'||state.album||state.query)return false;
        const albums=(state.trashedAlbums||[]).map(id=>albumMap.get(id)).filter(Boolean);if(!albums.length)return false;
        const grid=document.createElement('div');grid.className='albums-grid media-grid trash-albums';albums.forEach(a=>grid.append(card(a,covers)));$('library').append(grid);return true;
    }
    function toolbar(){
        const album=current(),items=selected(),folderMode=root()&&state.view==='albums';
        const inTrash=state.view==='trash';
        $('trashClear').hidden=!inTrash||!canPurge;
        $('trashClear').disabled=working||loading||(album?!canManage(album):
            !counts.trash||PhotoPrivate.known(state.album)&&!PhotoPrivate.unlocked(state.album));
        $('uploadButton').hidden=!canUpload||inTrash;
        if(album){
            $('selectionBar').hidden=!canRestore&&!canPurge;
            $('selectionCount').hidden=true;
            $('selectionDelete').hidden=!canRestore;
            $('selectionPurge').hidden=!canPurge;
            $('selectionDelete').disabled=$('selectionPurge').disabled=working||!canManage(album);
            $('selectionAlbum').hidden=$('selectionCover').hidden=$('albumSettings').hidden=$('uploadButton').hidden=true;
            return;
        }
        $('selectionCount').hidden=false;
        if(folderMode||items.length){
            const files=photos.filter(p=>state.selected.has(p.id));
            const blocked=items.some(a=>!canManage(a))||files.some(p=>!p.permissions.delete)||!state.selected.size;
            $('selectionDelete').disabled=$('selectionPurge').disabled=working||blocked;
            $('selectionDelete').hidden=inTrash?!canRestore:(!canDeleteAlbum&&(folderMode||items.length>0))||(!canDeleteFile&&files.length>0);
            $('selectionAlbum').hidden=$('selectionCover').hidden=true;
        }
    }
    async function perform(items,action,extra={}){
        for(const a of items){await json('/api/albums/'+a.id+'/action',{action,encrypted:Boolean(a.encrypted),...extra});if(a.encrypted)PhotoPrivateUI.scrub(a.id);}
    }
    async function change(purge=false){
        if(working)return true;
        const opened=current(),albums=opened?[opened]:selected();if(!albums.length)return false;
        if(albums.some(a=>!canManage(a)))throw Error('Удалять и восстанавливать альбом может только владелец или администратор');
        const restoring=state.view==='trash'&&!purge;
        if(!(purge?canPurge:restoring?canRestore:canDeleteAlbum))return true;
        const ids=[...state.selected].filter(id=>!albums.some(a=>a.id===id));
        if(!purge&&!restoring&&ids.length&&!canDeleteFile)return true;
        const submit=async extra=>{
            working=true;$('selectionDelete').disabled=$('selectionPurge').disabled=true;
            try{
                await perform(albums,restoring?'restore':purge?'purge':'trash',extra);
                if(opened){state.album='';state.view='trash';state.query='';PhotoNavigation.write();}
                if(ids.length)await performDelete(ids,restoring?'restore':purge?'purge':'trash',extra);
            }finally{
                state.selected.clear();state.selecting=false;
                try{await refresh();}finally{working=false;render();}
            }
        };
        if(restoring){await submit({});return true;}
        let policy={};if(purge)policy=await api('/api/delete-policy');
        modal(purge?'УДАЛИТЬ АЛЬБОМ НАВСЕГДА':albums.length===1?'УДАЛИТЬ АЛЬБОМ':'УДАЛИТЬ АЛЬБОМЫ',container=>{
            const p=document.createElement('p');p.textContent=purge?(policy.skip_trash?'Окончательно удалить выбранные альбомы со всем содержимым?':'Перенести выбранные альбомы во внешнюю корзину и удалить их из PhotoLAN?'):'Отправить выбранные альбомы в корзину целиком? Файлы, обложки и настройки сохранятся для восстановления.';container.append(p);
        },purge?'УДАЛИТЬ':'ОТПРАВИТЬ В ТОПКУ',async()=>{await submit(purge?{skip_trash:policy.skip_trash}:{});return true;},true);return true;
    }
    async function clearTrash(){
        if(!canPurge||working||state.view!=='trash')return;
        const scope=state.album,opened=current(),encrypted=PhotoPrivate.known(scope),policy=await api('/api/delete-policy');
        if(typeof policy.skip_trash!=='boolean')throw Error('Не удалось проверить режим очистки корзины');
        modal('ОЧИСТИТЬ КОРЗИНУ',container=>{
            const p=document.createElement('p');p.textContent=policy.skip_trash?'Окончательно удалить всё содержимое этой корзины?':'Перенести всё содержимое этой корзины во внешнюю корзину?';container.append(p);
        },'ОЧИСТИТЬ',async()=>{
            if(working)return false;working=true;render();const extra={skip_trash:policy.skip_trash};
            try{
                if(opened){await perform([opened],'purge',extra);state.album='';state.view='trash';PhotoNavigation.write();}
                else{
                    const files=[],folders=new Map();let offset=0;
                    while(true){
                        const data=encrypted?await json('/api/private/'+scope+'/search',{view:'trash',q:'',offset}):await api('/api/catalog?'+new URLSearchParams({view:'trash',album:scope,offset,limit:400}));
                        files.push(...data.photos.filter(p=>p.state==='trash'&&p.permissions.delete));
                        if(!scope)for(const a of [...(data.trashed_albums||[]),...(data.private_albums||[]).filter(a=>a.deleted)])if(canManage(a))folders.set(a.id,a);
                        if(!data.has_more)break;
                        const next=data.offset+data.photos.length;if(next<=offset)throw Error('Не удалось прочитать корзину полностью');offset=next;
                    }
                    const privateFiles=new Map();
                    for(const p of files){
                        if(p.encrypted){if(!privateFiles.has(p.album_id))privateFiles.set(p.album_id,[]);privateFiles.get(p.album_id).push(p.id);}
                        else await json(`/api/albums/${p.album_id}/photos/${p.id}/action`,{action:'purge',...extra});
                    }
                    for(const [album,ids] of privateFiles)await PhotoPrivate.change(album,'purge',ids,extra);
                    await perform([...folders.values()],'purge',extra);
                }
            }finally{
                state.selected.clear();state.selecting=false;
                try{await refresh();}finally{working=false;render();}
            }
            return true;
        },true);
    }
    function context(event){
        if(!root())return false;const tile=event.target.closest('.album-card');
        if(tile){event.preventDefault();const album=albumMap.get(tile.dataset.album);if(!album?.raw)toggleSelection(tile.dataset.album);return true;}
        if(state.view==='albums'){if(state.selected.size){event.preventDefault();state.selected.clear();render();}return true;}
        return false;
    }
    return {card,trashFolders,toolbar,change,clearTrash,context};
})();
