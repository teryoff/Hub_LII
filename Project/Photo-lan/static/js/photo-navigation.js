'use strict';
window.PhotoNavigation=(()=>{
    let restoring=false,hub='';
    function url(view='',album='',file='',query=''){
        const path=album?'/albums/'+encodeURIComponent(album):'/';
        const params=new URLSearchParams();
        if(!album&&view)params.set('view',view);
        if(file)params.set('file',file);
        if(query&&!window.PhotoPrivate?.known(album)&&!state.searchPrivate)params.set('q',query);
        if(album&&view!=='albums')params.set('section',view);
        return path+(params.size?'?'+params:'');
    }
    function write(file='',replace=false){
        if(restoring)return;
        const photo=state.query&&file?photos.find(p=>p.id===file):null;
        const target=photo?url('albums',photo.album_id,file):url(state.view,state.album,file,state.query);
        if(target!==location.pathname+location.search)history[replace?'replaceState':'pushState']({},'',target);
    }
    function bind(link,action){
        link.onclick=event=>{if(event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;event.preventDefault();action();};
    }
    function crumbs(){
        const file=document.getElementById('viewer').open?currentPhoto():null;
        const nav=document.getElementById('breadcrumbNav');if(!hub)hub=document.getElementById('hubLink')?.href||'/';nav.replaceChildren();
        const add=(label,href,current=false)=>{if(nav.childNodes.length){const s=document.createElement('span');s.className='breadcrumb-separator';s.textContent='›';s.setAttribute('aria-hidden','true');nav.append(s);}const e=document.createElement(href?'a':'span');e.textContent=label;if(current){e.className='breadcrumb-current';e.setAttribute('aria-current','page');}if(href){e.href=current?location.pathname+location.search:href;e.classList.add('breadcrumb-link');}nav.append(e);return e;};
        add('Hub_LII');const hubLink=add('Hub',hub);hubLink.id='hubLink';
        const root=add('PHOTOLAN',url(),!file&&!state.album&&!state.view&&!state.query);root.id='homeLink';
        bind(root,()=>{if(state.view||state.album||state.query)navigate('');});
        if(state.query){add('ПОИСК',url('photos','','',state.query),!file);if(file)add(file.album,url('albums',file.album_id));}
        else{if(state.view)add(views[state.view][0],url(state.view),!file&&!state.album);if(state.album)add(label(state.album),url(state.view,state.album),!file);}
        if(file)add(file.title,state.query?url('albums',file.album_id,file.id):url(state.view,state.album,file.id),true);
        requestAnimationFrame(()=>{nav.scrollLeft=nav.scrollWidth-nav.clientWidth;});
    }
    async function restore(){
        restoring=true;
        try{
            if(document.getElementById('viewer').open)closeViewer();
            const parts=location.pathname.split('/').filter(Boolean),params=new URLSearchParams(location.search);
            const focus=params.get('file')||'';
            state.album=parts[0]==='albums'&&parts[1]?decodeURIComponent(parts[1]):'';
            const section=state.album?'albums':params.get('view');
            state.view=Object.hasOwn(views,section)?section:(focus?'photos':'');
            if(state.album&&['photos','favorites','recent','trash'].includes(params.get('section')))state.view=params.get('section');
            state.query=(params.get('q')||'').trim();state.searchOrigin=null;state.searchPrivate=false;
            if(state.query){if(state.album||state.view!=='photos')state.searchOrigin={view:state.view,album:state.album};state.view='photos';state.album='';}
            state.selecting=false;state.selected.clear();document.getElementById('searchInput').value=state.query;
            if(state.query||!state.view){loading=true;render();}
            await refresh(false,focus);
            if(PhotoPrivate.known(state.album)){state.query='';document.getElementById('searchInput').value='';if(!PhotoPrivate.unlocked(state.album)&&!await PhotoPrivateUI.unlock(state.album))return;if(focus)await refresh(false,focus);}
            if(focus){if(photos.some(p=>p.id===focus))openViewer(focus);else failure(new Error('Файл недоступен или удалён'));}
        }finally{restoring=false;}
    }
    addEventListener('popstate',()=>restore().catch(failure));
    return {url,write,bind,crumbs,restore};
})();
