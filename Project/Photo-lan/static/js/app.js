'use strict';
const $=id=>PhotoMedia.get(id);
const accountId=document.body.dataset.accountId||'';
const canUpload=document.body.dataset.photoUpload!=='false';
const canCreateAlbum=document.body.dataset.photoCreateAlbum!=='false';
const canViewShared=document.body.dataset.photoViewShared!=='false';
const photoRights=JSON.parse(document.body.dataset.photoRights||'{}');
const canDeleteFile=photoRights.photo_delete_file!==false;
const canDeleteAlbum=photoRights.photo_delete_album!==false;
const canRestore=photoRights.photo_restore!==false;
const canPurge=photoRights.photo_purge!==false;
const canRenameAlbum=photoRights.photo_rename_album!==false;
const canChangeCover=photoRights.photo_change_cover!==false;
const state={view:'',album:'',total:null,query:'',searchOrigin:null,searchPrivate:false,selecting:false,selected:new Set(),likes:new Set(),albums:[],trashedAlbums:[],viewerList:[],viewerIndex:0};
const pendingLikes=new Set();
let photos=[],albumMap=new Map(),counts={},usage={},isAdmin=false,hasMore=false,offset=0,loading=false,requestRevision=0,searchTimer=0,lastFocus=null,modalSubmit=null,uploadTarget='',applyingCover=false;
const views={photos:['Медиатека','grid'],albums:['Альбомы','album'],shared:['Общие альбомы','album'],favorites:['Избранное','heart'],recent:['Недавние','clock'],trash:['Корзина','trash']};
async function api(url,options={},errorText='Не удалось выполнить запрос'){
    const response=await fetch(url,{cache:'no-store',...options});
    if(!response.ok){
        const data=await response.json().catch(()=>null);
        throw Object.assign(new Error(data?.error||errorText),{status:response.status});
    }
    return response.json();
}
function json(url,data,method='POST'){return api(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});}
function failure(error){ProjectNotice.error(error.message||'Не удалось выполнить действие',{key:'photo-action'});}
function notice(text){ProjectNotice.show(text,{key:'photo-action'});}
function label(id){return albumMap.get(id)?.name||'';}
function albumType(album){return album.raw?'для сортировки':album.encrypted?'закрытый':album.scope==='all'?'общий':'личный';}
function albumLabel(album){return album.name+' · '+albumType(album);}
function foreignAlbum(album){return Boolean(album&&isAdmin&&accountId&&album.owner!==accountId&&!album.encrypted&&album.scope!=='all');}
function canLike(photo){return Boolean(photo)&&photo.can_favorite!==false;}
function filtered(){return photos.filter(p=>(p.album_deleted&&state.album|| (state.view==='trash'?p.state==='trash':p.state==='active'))&&(state.view!=='favorites'||state.likes.has(p.id))&&(!state.album||p.album_id===state.album));}
function heading(date){return date.replace(/\s+г\.$/,'');}
function formatBytes(bytes){return bytes<1024**3?(bytes/1024**2).toFixed(1)+' МБ':(bytes/1024**3).toFixed(1)+' ГБ';}
function normalize(p){
    if(p.media_type==='audio'&&p.audio?.has_cover===false)p={...p,preview_url:'/static/icons/icon/audio-placeholder.png?v=20261104'};
    const date=new Date(p.taken),uploaded=new Date(Number(p.added)*1000);
    return {...p,title:p.audio?.title||p.name.replace(/\.[^.]+$/,''),src:p.preview_url,
        date:date.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'}),
        time:date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'}),
        uploadDate:uploaded.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'}),
        uploadTime:uploaded.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})};
}
const desktopAlbum=matchMedia('(min-width:701px)');
const sortBar=$('albumSort');
let currentOrder=null;
function sortableAlbum(){
    return desktopAlbum.matches&&state.view==='albums'&&state.album&&!state.query;
}
function orderKey(){return `photolan:order:${accountId}:${state.album}`;}
function albumOrder(){
    if(!sortableAlbum())return null;
    try{
        const saved=JSON.parse(localStorage.getItem(orderKey()));
        if(saved&&['asc','desc'].includes(saved.direction)&&
            [...sortBar.querySelectorAll('[data-sort]')].some(button=>button.dataset.sort===saved.sort)){
            return {sort:saved.sort,direction:saved.direction};
        }
    }catch{}
    return {sort:'added',direction:'desc'};
}
function renderOrder(locked){
    sortBar.hidden=!sortableAlbum()||locked||state.selecting||!currentOrder;
    if(sortBar.hidden)return;
    for(const button of sortBar.querySelectorAll('button')){
        const active=button.dataset.sort===currentOrder.sort||button.dataset.direction===currentOrder.direction;
        button.setAttribute('aria-pressed',String(active));
        button.disabled=loading;
    }
}
sortBar.onclick=event=>{
    const button=event.target.closest('button');
    if(!button||loading||state.selecting||!sortableAlbum()||button.getAttribute('aria-pressed')==='true')return;
    refresh(false,'',{...currentOrder,...button.dataset});
};
desktopAlbum.addEventListener('change',()=>{
    if(state.view!=='albums'||!state.album||state.query)return;
    if($('viewer').open||state.selecting){
        renderOrder(PhotoPrivate.known(state.album)&&!PhotoPrivate.unlocked(state.album));
        return;
    }
    refresh();
});
async function refresh(append=false,focus='',requestedOrder=null){
    if(append&&(!state.view||loading||!hasMore))return;
    if(!append&&!requestedOrder){state.total=null;$('viewTotal').hidden=true;}
    PhotoDuplicateBadges.cancel();
    const revision=++requestRevision;loading=true;
    const order=append?currentOrder:requestedOrder||albumOrder();
    const globalSearch=Boolean(state.query),context={append,focus,globalSearch,order},rawView=state.album==='sort'&&!globalSearch;
    if(requestedOrder)renderOrder(false);
    else if(!append)sortBar.hidden=true;
    if(!globalSearch&&!$('library').childElementCount)$('library').append(empty('Загрузка файлов'));
    const url=new URL('/api/catalog',location.origin);
    url.search=new URLSearchParams({view:state.view||'albums',album:PhotoPrivate.known(state.album)?'':state.album,q:PhotoPrivate.known(state.album)?'':state.query,offset:append?offset:0,limit:120});
    if(focus)url.searchParams.set('focus',focus);
    if(order&&!PhotoPrivate.known(state.album)){
        url.searchParams.set('sort',order.sort);
        url.searchParams.set('direction',order.direction);
    }
    try{
        let data;
        if(rawView){
            let base;
            if(isAdmin&&albumMap.has('sort'))base={albums:[...albumMap.values()].filter(a=>!a.deleted&&!foreignAlbum(a)),foreign_albums:[...albumMap.values()].filter(a=>!a.deleted&&foreignAlbum(a)),trashed_albums:[...albumMap.values()].filter(a=>a.deleted),favorites:[...state.likes],counts,usage,is_admin:isAdmin};
            else{const reply=await api('/api/catalog?view=albums&limit=1');if(revision!==requestRevision)return;base=await PhotoPrivate.enrich(reply,context);}
            const raw=await api('/api/sort/catalog?'+new URLSearchParams({offset:append?offset:0,limit:120,focus,refresh:append||requestedOrder?'0':'1',...order}));
            data={...base,...raw,albums:[...base.albums.filter(a=>a.id!=='sort'),raw.sort_album]};
        }else{
            const reply=globalSearch?await json('/api/search',{q:state.query,offset:append?offset:0,limit:120,focus}):await api(url.pathname+url.search);
            if(revision!==requestRevision)return;
            data=await PhotoPrivate.enrich(reply,context);
        }
        if(revision!==requestRevision)return;
        if(append&&data.reset_page){loading=false;return refresh(false,focus);}
        const nextPhotos=data.photos.map(normalize);
        const first=globalSearch&&!append&&nextPhotos.find(photo=>photo.state==='active'&&photo.src);
        let preparedCover;
        if(first){
            let image=PhotoCoverQueue.rendered($('library')).get(first.src);
            if(!image){
                PhotoCoverQueue.reset();
                image=await PhotoCoverQueue.prepare(first.src);
                if(revision!==requestRevision)return;
            }
            if(image)preparedCover=[first.src,image];
        }
        const scroll=$('library').scrollTop;
        const allAlbums=[...data.albums,...(data.foreign_albums||[]),...(data.trashed_albums||[])];
        PhotoAlbumOrder.sync(data.album_order);
        albumMap=new Map(allAlbums.map(a=>[a.id,a]));state.albums=allAlbums.filter(a=>!a.deleted).map(a=>a.id);state.trashedAlbums=allAlbums.filter(a=>a.deleted).map(a=>a.id);
        if(state.album&&albumMap.get(state.album)?.deleted&&state.view!=='trash'){state.view='trash';PhotoNavigation.write('',true);}
        state.likes=new Set(data.favorites);counts=data.counts;usage=data.usage;isAdmin=data.is_admin;
        photos=append?[...photos,...nextPhotos]:nextPhotos;
        photos=[...new Map(photos.map(p=>[p.id,p])).values()];
        offset=data.offset+data.photos.length;hasMore=data.has_more;state.total=data.total;
        currentOrder=order;
        if(requestedOrder){
            try{localStorage.setItem(orderKey(),JSON.stringify(order));}catch{}
            $('library').scrollTop=0;
        }
        loading=false;render(append||Boolean(requestedOrder),preparedCover);
        if(state.album||(state.view&&!['albums','shared'].includes(state.view)))PhotoDuplicateBadges.follow(filtered(),albumMap,api);
        if(globalSearch&&state.searchPrivate&&new URLSearchParams(location.search).has('q'))PhotoNavigation.write('',true);
        if(append)$('library').scrollTop=scroll;
        ProjectNotice.clear('photo-load');
    }catch(error){if(revision===requestRevision){loading=false;if(globalSearch||rawView){photos=[];hasMore=false;state.selected.clear();if($('viewer').open)closeViewer();}if(!globalSearch&&(rawView||!$('library').childElementCount||$('library').querySelector('.empty')))render();ProjectNotice.error(error.message,{key:'photo-load'});}}
    finally{
        if(revision===requestRevision){
            loading=false;
            renderOrder(PhotoPrivate.known(state.album)&&!PhotoPrivate.unlocked(state.album));
        }
    }
}
async function navigate(view,album=''){
    clearTimeout(searchTimer);state.searchOrigin=null;state.searchPrivate=false;
    state.view=view;state.album=album;state.query='';state.selecting=false;state.selected.clear();
    PhotoNavigation.write();$('searchInput').value='';closeSidebar();$('library').scrollTop=0;
    if(!view)render();
    await refresh();
    if(PhotoPrivate.known(album)&&!PhotoPrivate.unlocked(album))await PhotoPrivateUI.unlock(album);
}
function searchFiles(value){
    const query=value.trim();clearTimeout(searchTimer);++requestRevision;
    if(query){
        if(!state.query)state.searchOrigin={view:state.view,album:state.album};
        state.searchPrivate||=PhotoPrivate.hasUnlocked()||PhotoPrivate.known(state.searchOrigin?.album);
        state.view='photos';state.album='';
    }else if(state.searchOrigin){
        Object.assign(state,state.searchOrigin);state.searchOrigin=null;
    }
    state.query=query;if(!query)state.searchPrivate=false;state.selecting=false;state.selected.clear();photos=[];offset=0;hasMore=false;loading=true;state.total=null;
    PhotoNavigation.write('',true);
    if(query||!state.view)render();
    $('library').scrollTop=0;
    if(query)searchTimer=setTimeout(()=>refresh(),200);else refresh();
}
function renderNav(){
    PhotoAlbumOrder.cancel();
    $('mainNav').replaceChildren();
    Object.entries(views).forEach(([key,[text,icon]])=>{
        if(key==='shared'&&!canViewShared)return;
        const scoped=PhotoPrivate.known(state.album)&&!albumMap.get(state.album)?.deleted&&['photos','favorites','recent','trash'].includes(key)?state.album:'';
        const b=document.createElement('a');b.href=PhotoNavigation.url(key,scoped);b.className='nav-item'+(state.view===key&&(!state.album||scoped)?' active':'');
        b.innerHTML=svg(icon)+'<span></span><span class="count"></span>';b.querySelector('span').textContent=text;
        b.querySelector('.count').textContent=counts[key]??0;PhotoNavigation.bind(b,()=>navigate(key,scoped));
        b.setAttribute('aria-current',state.view===key&&!state.album?'page':'false');$('mainNav').append(b);
    });
    $('albumNav').replaceChildren();$('foreignAlbumNav').replaceChildren();PhotoAlbumOrder.sort(state.albums).forEach(id=>{
        const a=albumMap.get(id),b=document.createElement('a');b.href=PhotoNavigation.url('albums',id);b.className='nav-item'+(state.album===id?' active':'');
        b.dataset.albumId=id;b.draggable=false;
        b.innerHTML='<i class="album-dot"></i><span></span>';b.querySelector('span').textContent=albumLabel(a);
        const foreign=foreignAlbum(a);
        PhotoNavigation.bind(b,()=>navigate('albums',id));$(foreign?'foreignAlbumNav':'albumNav').append(b);
    });
    const foreignEmpty=!$('foreignAlbumNav').childElementCount;
    $('foreignAlbumsHeading').hidden=foreignEmpty;$('foreignAlbumNav').hidden=foreignEmpty;
    $('librarySummary').textContent=`${counts.photos||0} файлов · ${counts.albums||0} альбомов`;
    $('usageText').textContent=isAdmin?`Занято ${formatBytes(usage.used_bytes||0)} · Свободно ${Number.isFinite(usage.disk_free_bytes)?formatBytes(usage.disk_free_bytes):'недоступно'}`:usage.limit_bytes?`${formatBytes(usage.used_bytes)} из ${formatBytes(usage.limit_bytes)}`:`Занято ${formatBytes(usage.used_bytes||0)} · без лимита`;
    const diskValid=Number.isFinite(usage.disk_total_bytes)&&usage.disk_total_bytes>0&&Number.isFinite(usage.disk_free_bytes)&&usage.disk_free_bytes>=0;
    const fill=isAdmin?(diskValid?(usage.disk_total_bytes-usage.disk_free_bytes)/usage.disk_total_bytes:0):(usage.limit_bytes?usage.used_bytes/usage.limit_bytes:0);
    $('usageFill').style.width=Math.max(0,Math.min(100,fill*100))+'%';
}
function render(reuseCovers=true,preparedCover){
    state.selecting=state.selected.size>0;
    renderNav();$('viewTitle').textContent=state.query?'ПОИСК':state.album?(albumMap.get(state.album)?.deleted?'УДАЛЕННЫЙ ':'')+label(state.album):(views[state.view]?.[0]||'МЕДИАТЕКА');
    const total=$('viewTotal');
    const fileView=state.album||['photos','favorites','recent','trash'].includes(state.view);
    const locked=PhotoPrivate.known(state.album)&&!PhotoPrivate.unlocked(state.album);
    total.hidden=!fileView||locked||!Number.isInteger(state.total);
    total.textContent=total.hidden?'':String(state.total);
    PhotoNavigation.crumbs();
    $('searchClear').hidden=!state.query;
    $('albumSettings').hidden=!canEditAlbumSettings(albumMap.get(state.album));
    renderOrder(locked);
    document.body.classList.toggle('selection-mode',state.selecting);
    document.body.classList.toggle('favorites-view',state.view==='favorites');
    $('selectionBar').hidden=!state.selecting;$('selectionCount').textContent=`Выбрано: ${state.selected.size}`;
    const restoring=state.view==='trash',deleteButton=$('selectionDelete');
    deleteButton.innerHTML=restoring?'ВОССТАНОВИТЬ':svg('trash');
    deleteButton.classList.toggle('icon-button',!restoring);
    deleteButton.title=restoring?'Восстановить выбранное':'Отправить выбранное в корзину';
    deleteButton.setAttribute('aria-label',deleteButton.title);
    const selected=photos.filter(p=>state.selected.has(p.id));
    $('selectionDelete').disabled=!selected.length||selected.some(p=>!p.permissions.delete);
    $('selectionDelete').hidden=!(state.view==='trash'?canRestore:canDeleteFile)||selected.length>0&&selected.every(p=>p.raw);
    $('selectionPurge').hidden=state.view!=='trash'||!canPurge;$('selectionPurge').disabled=$('selectionDelete').disabled;
    $('selectionAlbum').hidden=state.view==='trash'||PhotoPrivate.known(state.album)||selected.some(p=>p.encrypted);$('selectionAlbum').disabled=!selected.length||selected.some(p=>!(p.permissions.move??p.permissions.delete)||!p.permissions.download);
    $('selectionCover').hidden=!selectedCoverPhoto();$('selectionCover').disabled=applyingCover||loading;
    $('uploadButton').disabled=uploadIndicator.active()||Boolean(state.album&&!albumMap.get(state.album)?.permissions.upload);
    renderContent(reuseCovers,preparedCover);renderTimeline();PhotoPrivateUI.toolbar();PhotoAlbums.toolbar();
}
function empty(title,icon='photo'){
    const e=document.createElement('div');e.className='empty';e.innerHTML=svg(icon)+'<strong></strong>';
    e.querySelector('strong').textContent=title;return e;
}
function searchEmpty(title){
    const status=empty(title,'search');
    status.classList.add('search-empty');
    return status;
}
function renderTimeline(){
    const timeline=$('timeline');
    timeline.replaceChildren();timeline.hidden=!state.view||['albums','shared','favorites','trash'].includes(state.view)||Boolean(state.query);
    if(timeline.hidden)return;
    const dates=[...new Set(filtered().map(p=>p.uploadDate))];
    dates.slice(0,12).forEach(date=>{const b=document.createElement('button');b.textContent=date.split(' ').slice(0,2).join(' ');b.title='Перейти к дате: '+date;
        b.onclick=()=>[...document.querySelectorAll('.day')].find(e=>e.dataset.date===date)?.scrollIntoView({behavior:'smooth',block:'start'});timeline.append(b);});
}
function renderAlbums(covers){
    const albums=state.albums.map(id=>albumMap.get(id)).filter(a=>!foreignAlbum(a)&&(state.view!=='shared'||a.scope==='all')&&(!state.query||a.name.toLocaleLowerCase().includes(state.query.toLocaleLowerCase())));
    if(!albums.length){$('library').append(empty('Альбомов пока нет','album'));return;}
    const grid=document.createElement('div');grid.className='albums-grid media-grid';
    albums.forEach(a=>grid.append(PhotoAlbums.card(a,covers)));$('library').append(grid);
}
function toggleSelection(id,range=false){
    if(range){
        const items=filtered();
        const anchor=[...state.selected].at(-1);
        const start=items.findIndex(p=>p.id===anchor);
        const end=items.findIndex(p=>p.id===id);
        if(start>=0&&end>=0){
            for(let i=Math.min(start,end);i<=Math.max(start,end);i++)state.selected.add(items[i].id);
        }
        // Следующий Ctrl + клик начинается с последнего нажатого файла.
        state.selected.delete(id);
        state.selected.add(id);
    }else if(state.selected.has(id))state.selected.delete(id);
    else state.selected.add(id);
    const scroll=$('library').scrollTop;
    render(true);
    $('library').scrollTop=scroll;
}
async function toggleLike(id){
    const p=photos.find(p=>p.id===id);if(!canLike(p)||pendingLikes.has(id))return;
    pendingLikes.add(id);
    const liked=!state.likes.has(id);
    if(p.encrypted){try{await PhotoPrivate.change(p.album_id,'like',[id],{liked});await refresh();}catch(error){failure(error);}finally{pendingLikes.delete(id);if($('viewer').open)updateViewer();}return;}
    try{
        const data=await json(`/api/albums/${p.album_id}/photos/${id}/favorite`,{liked});
        state.likes=new Set(data.favorites);
        const change=liked?1:-1;
        if(p.state==='active')counts.favorites=Math.max(0,(counts.favorites||0)+change);
        if(state.view==='favorites'){
            offset=Math.max(0,offset+change);
            if(state.total!==null)state.total=Math.max(0,state.total+change);
        }
    }catch(error){failure(error);}finally{pendingLikes.delete(id);render();if($('viewer').open)updateViewer();}
}
function openViewer(id){if(loading||!filtered().some(p=>p.id===id))return;const file=photos.find(p=>p.id===id);$('viewer').dataset.vault=file?.encrypted?file.album_id:'';state.viewerList=filtered().map(p=>p.id);state.viewerIndex=Math.max(0,state.viewerList.indexOf(id));lastFocus=document.activeElement;PhotoNavigation.write(id);if(!$('viewer').open)$('viewer').showModal();updateViewer();$('filmstrip').querySelector('.active')?.scrollIntoView({block:'nearest',inline:'center'});$('viewerStage').focus({preventScroll:true});}
function refreshViewerRights(){const p=currentPhoto();$('viewerDownload').disabled=downloadIndicator.active()||!p?.permissions.download;if(!p)return;$('viewerDelete').hidden=Boolean(p.raw||p.album_deleted)||!(state.view==='trash'?canRestore:canDeleteFile);$('viewerDelete').disabled=!p.permissions.delete;$('viewerLike').hidden=!canLike(p);$('viewerLike').disabled=!canLike(p);}
async function downloadPhoto(){
    const photo=currentPhoto();
    if(!photo?.permissions.download||downloadIndicator.active())return;
    const stopIndicator=downloadIndicator.start();
    const visibleUntil=performance.now()+300;
    refreshViewerRights();
    try{
        const response=await fetch(photo.download_url);
        if(!response.ok||!/^attachment\b/i.test(response.headers.get('Content-Disposition')||'')){
            const data=await response.json().catch(()=>({}));
            throw new Error(data.error||'Не удалось скачать файл');
        }
        const url=URL.createObjectURL(await response.blob());
        const link=document.createElement('a');
        link.href=url;link.download=photo.name;document.body.append(link);
        try{link.click();}finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
    }catch(error){failure(error);}
    finally{
        const remaining=visibleUntil-performance.now();
        if(remaining>0)await new Promise(resolve=>setTimeout(resolve,remaining));
        stopIndicator();refreshViewerRights();
    }
}
function createAlbum(){
    if(canCreateAlbum)return PhotoPrivateUI.create();
}
function chooseAlbum(title,callback,{favorites=false,ordinaryOnly=false}={}){
    const albums=state.albums.map(id=>albumMap.get(id)).filter(a=>a.permissions.upload&&!foreignAlbum(a)&&(!ordinaryOnly||!a.raw&&!a.encrypted));
    const options=albums.map(a=>({id:a.id,label:albumLabel(a),icon:'album'}));
    if(favorites)options.unshift({id:'$favorites',label:'Избранное',icon:'heart'});
    if(!options.length){notice('Сначала создайте альбом или получите право добавления');return;}
    let choice=albums[0]?.id||options[0].id;
    modal(title,container=>{const list=document.createElement('div');list.className='album-choices';
        options.forEach(a=>{const b=document.createElement('button');b.type='button';b.className='ui-button album-choice'+(a.id===choice?' is-on':'');b.dataset.albumChoice=a.id;b.title='Выбрать: '+a.label;b.innerHTML=svg(a.icon)+'<span></span><span class="check">✓</span>';b.querySelector('span').textContent=a.label;b.setAttribute('aria-pressed',String(a.id===choice));b.onclick=()=>{if($('modalAccept').disabled)return;choice=a.id;list.querySelectorAll('button').forEach(el=>{el.classList.toggle('is-on',el===b);el.setAttribute('aria-pressed',String(el===b));});};list.append(b);});container.append(list);
    },'ВЫБРАТЬ',()=>callback(choice));
}
function selectedCoverPhoto(){
    if(!canChangeCover||!state.album||state.view==='trash'||state.selected.size!==1||!albumMap.get(state.album)?.permissions.modify)return null;
    const photo=photos.find(p=>state.selected.has(p.id));
    if(!photo||photo.album_id!==state.album||photo.state!=='active'||photo.media_type!=='image')return null;
    const extension=/\.[^.]+$/.exec(photo.name)?.[0].toLowerCase();
    const allowed=$('coverInput').accept.toLowerCase().split(',').map(value=>value.trim());
    return extension&&allowed.includes(extension)&&photo.bytes<=Number(document.body.dataset.coverLimit)*1024**2?photo:null;
}
async function setSelectionCover(){
    const photo=selectedCoverPhoto();if(!photo||applyingCover)return;
    applyingCover=true;render();
    try{
        await json(`/api/${photo.encrypted?'private':'albums'}/${photo.album_id}/cover`,{photo_id:photo.id});
        await refresh();notice('Обложка альбома обновлена');
    }catch(error){failure(error);}
    finally{applyingCover=false;render();}
}
function addToAlbum(){
    const ids=[...state.selected],selected=ids.map(id=>photos.find(p=>p.id===id)).filter(Boolean);
    if(selected.some(p=>p.encrypted)){notice('Перемещение из закрытого альбома отключено');return;}
    if(!selected.length)return;
    chooseAlbum('ПЕРЕМЕСТИТЬ В АЛЬБОМ',async target=>{
        if(target==='$favorites'){
            if(!selected.every(canLike)){notice('Нельзя добавлять в избранное файлы из чужого личного альбома');return false;}
            for(const p of selected)await json(`/api/albums/${p.album_id}/photos/${p.id}/favorite`,{liked:true});
        }else{
            if(PhotoPrivate.known(target)){notice('Загрузите файл в закрытый альбом отдельно');return false;}
            for(const p of selected)await json(`/api/albums/${p.album_id}/photos/${p.id}/action`,{action:'move',target});
        }
        state.selected.clear();state.selecting=false;await refresh();return true;
    },{favorites:selected.every(canLike),ordinaryOnly:true});
}
async function performDelete(ids,action,extra={}){
    const encrypted=new Map();
    for(const id of ids){const p=photos.find(p=>p.id===id);if(!p)continue;
        if(p.encrypted){if(!encrypted.has(p.album_id))encrypted.set(p.album_id,[]);encrypted.get(p.album_id).push(id);}
        else await json(`/api/albums/${p.album_id}/photos/${id}/action`,{action,...extra});}
    for(const [album,items] of encrypted)await PhotoPrivate.change(album,action,items,extra);
    state.selected.clear();state.selecting=false;if($('viewer').open)closeViewer();await refresh();
}
async function deletePhotos(ids,purge=false){
    if(!(purge?canPurge:state.view==='trash'?canRestore:canDeleteFile))return;
    if(state.view==='trash'&&!purge){performDelete(ids,'restore').catch(failure);return;}
    let policy;
    if(purge){try{policy=await api('/api/delete-policy');if(typeof policy.skip_trash!=='boolean')throw new Error('Не удалось проверить режим очистки корзины');}catch(error){failure(error);return;}}
    modal(purge?'ОЧИСТИТЬ КОРЗИНУ':ids.length===1?'УДАЛИТЬ ФАЙЛ':'УДАЛИТЬ ФАЙЛЫ',container=>{const p=document.createElement('p');p.textContent=purge?(policy.skip_trash?'Окончательно удалить выбранные файлы без внешней корзины?':'Убрать выбранные файлы из корзины PhotoLAN и перенести во внешнюю корзину?'):'Переместить выбранные файлы в корзину PhotoLAN?';container.append(p);},purge?'УДАЛИТЬ':'ОТПРАВИТЬ В ТОПКУ',async()=>{await performDelete(ids,purge?'purge':'trash',purge?{skip_trash:policy.skip_trash}:{});return true;},true);
}
function sharingEditor(container, settings) {
    const group = document.createElement('fieldset');
    group.className = 'album-sharing';
    const title = document.createElement('legend');
    title.textContent = 'ДОСТУП ДЛЯ ВСЕХ';
    const checks = document.createElement('div');
    checks.className = 'album-sharing-checks';
    for (const [key, text] of [['upload', 'Можно добавлять файлы'], ['delete', 'Можно удалять файлы']]) {
        const label = document.createElement('label');
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = settings[key] === true;
        input.addEventListener('change', () => { settings[key] = input.checked; });
        label.append(input, text);
        checks.append(label);
    }
    group.append(title, checks);
    container.append(group);
    return group;
}
function canEditAlbumSettings(album){
    if(!album||album.deleted)return false;
    const {manage,modify}=album.permissions;
    return manage&&(canRenameAlbum||album.scope==='all')||modify&&canUpload&&canChangeCover;
}
function albumCoverAction(allowed){
    const button=document.createElement('button');button.type='button';button.className='ui-button album-cover-action';button.textContent='ЗАГРУЗИТЬ ОБЛОЖКУ';button.title='Загрузить обложку альбома';
    button.hidden=!allowed;
    button.onclick=()=>{if(!$('modalAccept').disabled)$('coverInput').click();};
    $('modalAccept').before(button);return button;
}
async function albumSettings(){
    const album=albumMap.get(state.album);if(!canEditAlbumSettings(album))return;let cover=null;
    if(album.encrypted)return PhotoPrivateUI.settings(album);
    const rename=canRenameAlbum&&album.permissions.manage;
    const access=album.scope==='all'&&album.permissions.manage?await api(`/api/albums/${album.id}/access`):null;
    if(state.album!==album.id)return;
    modal(album.scope==='all'?'НАСТРОЙКИ ОБЩЕГО АЛЬБОМА':'НАСТРОЙКИ ЛИЧНОГО АЛЬБОМА',container=>{
        const label=document.createElement('label');label.textContent='НАЗВАНИЕ';const input=document.createElement('input');input.id='editAlbumName';input.value=album.name;input.disabled=!rename;input.maxLength=180;label.append(input);container.append(label);
        const button=albumCoverAction(canUpload&&canChangeCover&&album.permissions.modify);
        $('coverInput').value='';$('coverInput').onchange=()=>{const file=$('coverInput').files[0];if(file&&file.size>Number(document.body.dataset.coverLimit)*1024**2){failure(new Error(`Обложка превышает ограничение: ${document.body.dataset.coverLimit} МБ`));$('coverInput').value='';return;}cover=file;button.textContent=cover?cover.name:'ЗАГРУЗИТЬ ОБЛОЖКУ';};
        if(access)sharingEditor(container,access);
    },'СОХРАНИТЬ',async()=>{const name=$('editAlbumName').value.trim();if(rename&&name!==album.name)await json('/api/albums/'+album.id,{name},'PATCH');if(cover){const data=new FormData();data.append('file',cover);await api(`/api/albums/${album.id}/cover`,{method:'POST',body:data});}if(access)await json(`/api/albums/${album.id}/access`,access,'PUT');await refresh();return true;});
}
async function importFiles(files,target=uploadTarget){
    if(!canUpload){notice('Загрузка запрещена');return;}
    const accepted=[...files];
    if(loading&&!albumMap.has(target)){notice('Дождитесь загрузки альбомов');return;}
    if(!target){chooseAlbum('ВЫБЕРИТЕ АЛЬБОМ',id=>{importFiles(accepted,id);return true;});return;}
    if(!albumMap.has(target)){notice('Сначала откройте альбом');return;}
    if(!accepted.length){notice('Выберите фото, видео или аудио');return;}
    const encrypted=PhotoPrivate.known(target);
    $('uploadButton').disabled=true;
    const stopIndicator=uploadIndicator.start();
    let count=0,skipped=0,interrupted=null;
    try{
        for(const file of accepted){
            try{
                if(encrypted)await PhotoPrivate.upload(target,file);
                else{
                    const data=new FormData();
                    data.append('file',file);
                    data.append('modified_at',String(file.lastModified));
                    await api(`/api/albums/${target}/upload`,{method:'POST',body:data});
                }
                count++;
            }catch(error){
                if(![400,409,413,415,422,500].includes(error.status)
                        && !['NotReadableError','NotFoundError'].includes(error.name)){
                    interrupted=error;
                    break;
                }
                skipped++;
            }
        }
    }finally{
        $('uploadInput').value='';uploadTarget='';
        try{await refresh();}finally{stopIndicator();$('uploadButton').disabled=uploadIndicator.active()||loading||Boolean(state.album&&!albumMap.get(state.album)?.permissions.upload);}
    }
    ProjectNotice.clear('photo-upload-skipped');
    ProjectNotice.clear('photo-upload-interrupted');
    if(interrupted){
        const remaining=accepted.length-count-skipped-1;
        const reason=ProjectNotice.normalize(interrupted);
        ProjectNotice.error(`Загрузка прервана. ${reason}. Не обработано файлов: ${remaining}`,{key:'photo-upload-interrupted'});
    }
    if(skipped)ProjectNotice.error(`Пропущено файлов: ${skipped}`,{key:'photo-upload-skipped'});
    notice(`Добавлено файлов: ${count}`);
}

const icons={grid:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',album:'<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 3v18M12 7h4"/>',heart:'<path d="M20.5 4.8a5.2 5.2 0 0 0-7.3 0L12 6l-1.2-1.2a5.2 5.2 0 0 0-7.3 7.4L12 21l8.5-8.8a5.2 5.2 0 0 0 0-7.4Z"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',check:'<path d="m5 12 4 4L19 6"/>',upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',download:'<path d="M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4"/>',left:'<path d="m15 5-7 7 7 7"/>',close:'<path d="m6 6 12 12M18 6 6 18"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v.01"/>',menu:'<path d="M4 6h16M4 12h16M4 18h16"/>',photo:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 6-6 5 5 3-3 4 4"/>',restore:'<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>'};
const svg=(name)=>`<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name]||icons.photo}</svg>`;
function renderContent(reuseCovers,preparedCover){
    if(state.query&&loading)return;
    const library=$('library'),covers=reuseCovers?PhotoCoverQueue.rendered(library):new Map();
    if(preparedCover)covers.set(...preparedCover);
    PhotoCoverQueue.reset();
    library.replaceChildren();
    if(!state.view){
        const status=empty('ВЫБЕРИТЕ РАЗДЕЛ ИЛИ АЛЬБОМ','album');
        status.classList.add('is-overview');
        library.append(status);
        return;
    }
    if(PhotoPrivateUI.locked())return;if(['albums','shared'].includes(state.view)&&!state.album){renderAlbums(covers);return;}const items=filtered();
    const folders=PhotoAlbums.trashFolders(covers);
    if(!items.length){
        if(!folders)library.append(state.query?searchEmpty('НЕЧЕГО НЕ НАЙДЕНО'):
            empty(state.view==='favorites'?'Нет избранных файлов':state.view==='trash'?'Корзина пуста':'Файлов пока нет',state.view==='favorites'?'heart':'photo'));
        return;
    }
    if(state.view==='trash'||state.view==='favorites'||(currentOrder&&currentOrder.sort!=='added')){
        const grid=document.createElement('div');grid.className='media-grid';
        items.forEach(p=>grid.append(createTile(p,covers)));library.append(grid);return;
    }
    const groups=new Map();items.forEach(p=>{if(!groups.has(p.uploadDate))groups.set(p.uploadDate,[]);groups.get(p.uploadDate).push(p);});
    groups.forEach((items,date)=>{const section=document.createElement('section');section.className='day';section.dataset.date=date;const headingRow=document.createElement('div');headingRow.className='day-heading';const h=document.createElement('h2');h.textContent=heading(date);const count=document.createElement('span');count.className='day-count';count.textContent=`${items.length} файлов`;headingRow.append(h,count);section.append(headingRow);const grid=document.createElement('div');grid.className='media-grid';items.forEach(p=>grid.append(createTile(p,covers)));section.append(grid);library.append(section);});
}
function createTile(p,covers){
    const tile=document.createElement('a');tile.href=state.query?PhotoNavigation.url('albums',p.album_id,p.id):PhotoNavigation.url(state.view,state.album,p.id);tile.className='photo'+(state.selected.has(p.id)?' selected':'');tile.tabIndex=0;tile.setAttribute('role','button');tile.setAttribute('aria-label',p.title+(state.view==='trash'?'':', '+p.uploadDate));tile.dataset.id=p.id;
    const img=PhotoArt.create(p.src,p.title,'library',covers),controls=document.createElement('div');controls.className='tile-controls';
    const check=document.createElement('button');check.type='button';check.className='ui-button tile-check';check.hidden=Boolean(p.album_deleted);check.innerHTML=svg('check');check.setAttribute('aria-label','Выбрать '+p.title);check.title='Выбрать или снять выбор файла: '+p.title;check.setAttribute('aria-pressed',String(state.selected.has(p.id)));
    const rangeClick=e=>e.ctrlKey&&sortableAlbum()&&!p.album_deleted;
    check.onclick=e=>{e.preventDefault();e.stopPropagation();toggleSelection(p.id,rangeClick(e));};
    const heart=document.createElement('button');heart.type='button';heart.className='ui-button heart'+(state.likes.has(p.id)?' is-liked':'');heart.hidden=!canLike(p);heart.title='Добавить или убрать из избранного';heart.innerHTML=svg('heart');heart.setAttribute('aria-label',state.likes.has(p.id)?'Убрать из избранного':'В избранное');heart.onclick=e=>{e.preventDefault();e.stopPropagation();toggleLike(p.id);};controls.append(check,heart);
    const caption=document.createElement('div');caption.className='tile-caption';const title=document.createElement('strong');title.textContent=p.title;
    const time=document.createElement('span');time.textContent=state.view==='trash'?'':p.uploadTime;caption.append(title,time);
    const badge=document.createElement('span');badge.className='file-badge';
    const extension=/\.([a-z0-9]{1,12})$/i.exec(p.name||'')?.[1]?.toUpperCase();
    const kind=p.media_type==='video'?'▶ ВИДЕО':p.media_type==='audio'?'♫ АУДИО':'ФОТО';
    badge.textContent=kind+(extension?' · '+extension:'')+(p.media_type==='audio'?' · '+PhotoAudio.duration(p.audio?.duration):'');
    tile.append(img,controls,caption,badge);PhotoDuplicateBadges.paint(tile,p);
    PhotoNavigation.bind(tile,()=>state.selecting?toggleSelection(p.id):openViewer(p.id));
    tile.addEventListener('click',event=>{
        if(!rangeClick(event))return;
        event.preventDefault();
        toggleSelection(p.id,true);
    });
    tile.onkeydown=e=>{if(e.target===tile&&['Enter',' '].includes(e.key)){e.preventDefault();tile.click();}};return tile;
}
function currentPhoto(){return photos.find(p=>p.id===state.viewerList[state.viewerIndex]);}
function updateViewer(){
    const p=currentPhoto();if(!p){closeViewer();return;}
    if(p.media_type!=='video')PhotoVideo.reset();if(p.media_type!=='audio')PhotoAudio.reset();$('viewerImage').hidden=p.media_type==='video'||p.media_type==='audio';
    if(p.media_type==='audio')PhotoAudio.open(p,api,failure);
    else if(p.media_type==='video')PhotoVideo.open(p,api,failure);
    else{$('viewerImage').src=p.file_url;$('viewerImage').alt=p.title;PhotoArt.set($('photoArt'),p.file_url);}
    $('photoArt').hidden=p.media_type!=='image';if(p.media_type==='image')PhotoControls.detach();else PhotoControls.attach(p.media_type==='audio'?$('viewerAudio'):$('viewerVideo'),p.media_type==='video');
    $('viewerName').textContent=p.title;$('viewerDate').textContent=`${p.date} · ${p.time}`;$('viewerCounter').textContent=`${state.viewerIndex+1} / ${state.viewerList.length}`;
    $('viewerLike').classList.toggle('is-liked',state.likes.has(p.id));$('viewerLike').setAttribute('aria-pressed',String(state.likes.has(p.id)));$('viewerLike').setAttribute('aria-label',state.likes.has(p.id)?'Убрать из избранного':'В избранное');$('viewerLike').title=$('viewerLike').getAttribute('aria-label');
    PhotoZoom.reset();refreshViewerRights();$('viewerDelete').innerHTML=svg(state.view==='trash'?'restore':'trash');$('viewerDelete').setAttribute('aria-label',state.view==='trash'?'Восстановить':'В корзину');$('viewerDelete').title=$('viewerDelete').getAttribute('aria-label');
    PhotoCoverQueue.reset('viewer');$('filmstrip').replaceChildren();state.viewerList.forEach((id,i)=>{const item=photos.find(p=>p.id===id),b=document.createElement('button');b.className=i===state.viewerIndex?'active':'';b.setAttribute('aria-label',item.title);b.title='Открыть файл: '+item.title;b.setAttribute('aria-current',i===state.viewerIndex?'true':'false');b.append(PhotoArt.create(item.src,item.title,'viewer'));b.onclick=()=>{state.viewerIndex=i;PhotoNavigation.write(id,true);updateViewer();};$('filmstrip').append(b);});
    $('filmstrip').querySelector('.active')?.scrollIntoView({block:'nearest',inline:'center'});renderInfo(p);PhotoNavigation.crumbs();
}
function step(amount){if(state.viewerList.length<2)return;state.viewerIndex=(state.viewerIndex+amount+state.viewerList.length)%state.viewerList.length;PhotoNavigation.write(state.viewerList[state.viewerIndex],true);updateViewer();}
function closeViewer(){PhotoZoom.reset();PhotoNavigation.write();PhotoControls.detach();PhotoVideo.reset();PhotoAudio.reset();if($('viewer').open)$('viewer').close();PhotoCoverQueue.reset('viewer');$('filmstrip').replaceChildren();PhotoNavigation.crumbs();$('infoPanel').hidden=true;$('viewerInfo').classList.remove('is-on');lastFocus?.focus?.();}
function renderInfo(p){$('infoContent').replaceChildren();const details=[['ФАЙЛ',p.name,`${p.media_type==='audio'?'':p.width+' × '+p.height+' · '}${p.mime.split('/')[1].toUpperCase()} · ${((p.bytes)/1024/1024).toFixed(1)} МБ`],[p.media_type==='audio'?'ДАТА ФАЙЛА':'ДАТА СЪЁМКИ',p.date,p.time],...PhotoAudio.details(p.audio)];details.forEach(([label,value,detail])=>{const d=document.createElement('div');d.className='info-row';d.innerHTML='<small></small><strong></strong><p></p>';d.querySelector('small').textContent=label;d.querySelector('strong').textContent=value;d.querySelector('p').textContent=detail;$('infoContent').append(d);});const d=document.createElement('div');d.className='info-row';d.innerHTML='<small>АЛЬБОМ</small>';const b=document.createElement('button');b.className='ui-button info-album';b.title='Открыть альбом: '+(p.album||'Без альбома');b.textContent=p.album||'Без альбома';b.onclick=()=>{closeViewer();navigate('albums',p.album_id);};d.append(b);$('infoContent').append(d);}
function resetModalActions(){ $('actionDialog').classList.remove('album-creation');$('modalForm').querySelectorAll('.album-mode,.album-cover-action').forEach(button=>button.remove()); }
function modal(title,build,accept,submit,danger=false){resetModalActions();$('modalTitle').textContent=title;$('modalContent').replaceChildren();$('modalContent').className='';build($('modalContent'));$('modalAccept').textContent=accept;$('modalAccept').classList.toggle('danger',danger);modalSubmit=submit;$('actionDialog').showModal();setTimeout(()=>$('modalContent').querySelector('input,button')?.focus(),0);}
function closeSidebar(){$('sidebar').classList.remove('open');$('sidebarScrim').classList.remove('open');$('menuToggle').setAttribute('aria-expanded','false');}

$('menuToggle').innerHTML=svg('menu');$('menuToggle').onclick=()=>{const open=$('sidebar').classList.toggle('open');$('sidebarScrim').classList.toggle('open',open);$('menuToggle').setAttribute('aria-expanded',String(open));};$('sidebarScrim').onclick=closeSidebar;
const uploadIndicator=PhotoTransferIndicator($('uploadButton'),svg('upload'));
const downloadIndicator=PhotoTransferIndicator($('viewerDownload'),svg('download'));
$('searchIcon').innerHTML=svg('search');$('dropZone').innerHTML=svg('upload')+'<strong>Добавить фото, видео и аудио</strong>';
$('searchInput').maxLength=200;$('searchInput').oninput=e=>searchFiles(e.target.value);$('searchClear').onclick=()=>{$('searchInput').value='';searchFiles('');$('searchInput').focus();};
$('selectionAlbum').onclick=addToAlbum;
$('selectionCover').onclick=setSelectionCover;
$('library').addEventListener('contextmenu',event=>{
    if(!loading&&PhotoAlbums.context(event))return;
    if(loading||!photos.length||state.album&&PhotoPrivate.known(state.album)&&!PhotoPrivate.unlocked(state.album))return;
    const tile=event.target.closest('.photo');
    if(!tile&&['albums','shared'].includes(state.view)&&!state.album)return;
    event.preventDefault();
    if(tile){state.selecting=true;toggleSelection(tile.dataset.id);}
    else{state.selecting=false;state.selected.clear();render();}
});
$('selectionDelete').onclick=async()=>{try{if(!await PhotoAlbums.change())await deletePhotos([...state.selected]);}catch(error){failure(error);}};$('selectionPurge').onclick=async()=>{try{if(!await PhotoAlbums.change(true))await deletePhotos([...state.selected],true);}catch(error){failure(error);}};
$('sidebarCreate').onclick=createAlbum;$('albumSettings').onclick=()=>albumSettings().catch(failure);
$('trashClear').onclick=()=>PhotoAlbums.clearTrash().catch(failure);
$('uploadButton').onclick=()=>{if(!canUpload)return;if(state.album){uploadTarget=state.album;$('uploadInput').click();}else chooseAlbum('ВЫБЕРИТЕ АЛЬБОМ',id=>{uploadTarget=id;$('uploadInput').click();return true;});};$('uploadInput').onchange=e=>importFiles(e.target.files);$('uploadInput').oncancel=()=>uploadTarget='';
for(const [id,icon] of [['viewerBack','left'],['viewerLike','heart'],['viewerDelete','trash'],['viewerInfo','info'],['viewerClose','close']])$(id).innerHTML=svg(icon);
$('viewerClose').onclick=closeViewer;$('viewerBack').onclick=closeViewer;$('viewerLike').onclick=()=>toggleLike(currentPhoto().id);$('viewerDelete').onclick=()=>deletePhotos([currentPhoto().id]);$('viewerInfo').onclick=()=>{$('infoPanel').hidden=!$('infoPanel').hidden;$('viewerInfo').classList.toggle('is-on',!$('infoPanel').hidden);};$('viewerImage').onerror=()=>{if(!$('viewer').open||['video','audio'].includes(currentPhoto()?.media_type))return;$('viewerImage').hidden=true;ProjectNotice.error('Не удалось открыть изображение',{key:'photo-view'});};$('viewerDownload').onclick=downloadPhoto;$('viewer').addEventListener('cancel',e=>{e.preventDefault();closeViewer();});
document.addEventListener('keydown',e=>{
    if($('actionDialog').open)return;
    if($('viewer').open){
        if(e.ctrlKey||e.metaKey||e.altKey||e.target.isContentEditable||e.target.closest?.('input,textarea,select,audio,video'))return;
        if((e.code==='Space'||e.key===' ')&&['video','audio'].includes(currentPhoto()?.media_type)&&!e.target.closest?.('button,a')){e.preventDefault();if(!e.repeat){PhotoGestures.reset();PhotoControls.toggle();}return;}
        const direction=e.key==='ArrowRight'||e.code==='KeyD'?1:e.key==='ArrowLeft'||e.code==='KeyA'?-1:0;
        if(direction){e.preventDefault();step(direction);}
    }else if(e.key==='Escape'){closeSidebar();if(state.selecting){state.selecting=false;state.selected.clear();render();}}
});
$('modalClose').onclick=()=>$('actionDialog').close();$('modalForm').onsubmit=async e=>{e.preventDefault();if($('modalAccept').disabled)return;$('modalAccept').disabled=true;try{if(await modalSubmit?.()!==false)$('actionDialog').close();}catch(error){failure(error);}finally{$('modalAccept').disabled=false;}};
$('actionDialog').addEventListener('close',()=>{if(!$('actionDialog').open){resetModalActions();modalSubmit=null;$('coverInput').onchange=null;$('coverInput').value='';$('modalContent').replaceChildren();}});
let dragDepth=0;document.addEventListener('dragenter',e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();if(!canUpload)return;dragDepth++;document.body.classList.add('dragging');}});document.addEventListener('dragover',e=>{if(e.dataTransfer?.types.includes('Files'))e.preventDefault();});document.addEventListener('dragleave',()=>{if(--dragDepth<=0){dragDepth=0;document.body.classList.remove('dragging');}});document.addEventListener('drop',e=>{e.preventDefault();dragDepth=0;document.body.classList.remove('dragging');if(e.dataTransfer?.files.length)importFiles(e.dataTransfer.files,state.album);});
$('library').addEventListener('scroll',()=>{const e=$('library');if(e.scrollHeight-e.scrollTop-e.clientHeight<400&&(state.album||!['albums','shared'].includes(state.view)))refresh(true);},{passive:true});
if(canUpload)PhotoClipboard.init({state,albumMap:()=>albumMap,element:$,upload:importFiles,notice,failure});
PhotoControls.init();
PhotoZoom.init();
PhotoGestures.init();
PhotoNavigation.restore().catch(failure);
