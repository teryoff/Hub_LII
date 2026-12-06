'use strict';
window.PhotoPrivateUI=(()=>{
    let generation=0;
    const el=id=>PhotoMedia.get(id);
    const field=(container,text,id,type='text')=>{const label=document.createElement('label');label.textContent=text;const input=document.createElement('input');input.id=id;input.type=type;input.autocomplete='off';input.spellcheck=false;if(type==='password')input.setAttribute('data-lpignore','true');label.append(input);container.append(label);return input;};
    function create(){
        const types=[['personal','ЛИЧНЫЙ'],['shared','ОБЩИЙ'],['encrypted','ШИФРОВАНИЕ']]
            .filter(([type])=>photoRights.create?.[type]!==false&&(type!=='shared'||canViewShared));
        if(!types.length)return;
        let mode=types[0][0],secretFields,sharedFields;const buttons=[],sharing={upload:false,delete:false};
        modal('СОЗДАТЬ АЛЬБОМ',container=>{
            el('actionDialog').classList.add('album-creation');
            field(container,'НАЗВАНИЕ','albumName').maxLength=180;
            sharedFields=document.createElement('div');sharedFields.className='shared-fields';sharedFields.hidden=mode!=='shared';
            sharingEditor(sharedFields,sharing);container.append(sharedFields);
            secretFields=document.createElement('div');secretFields.className='private-fields';secretFields.hidden=mode!=='encrypted';
            field(secretFields,'ВАША СЕКРЕТНАЯ ФРАЗА · ОТ 8 СИМВОЛОВ','vaultPassword','password');field(secretFields,'ПОВТОРИТЕ ФРАЗУ','vaultConfirm','password');
            const description=document.createElement('p');description.textContent='Задайте собственную фразу. Без неё восстановить альбом невозможно. Ключ хранится только в памяти сервера, пока альбом открыт.';secretFields.append(description);
            container.append(secretFields);
            for(const [value,text] of types){
                const button=document.createElement('button');button.type='button';button.className='ui-button album-mode';button.textContent=text;button.dataset.albumMode=value;button.title={personal:'Создать личный альбом',shared:'Создать общий альбом',encrypted:'Создать закрытый альбом'}[value];
                if(value==='encrypted')button.id='encryptAlbum';
                button.setAttribute('aria-pressed',String(value===mode));
                button.onclick=()=>{
                    if(el('modalAccept').disabled)return;
                    if(mode==='encrypted'&&value!==mode)el('vaultPassword').value=el('vaultConfirm').value='';
                    mode=value;secretFields.hidden=mode!=='encrypted';sharedFields.hidden=mode!=='shared';buttons.forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
                };
                buttons.push(button);el('modalAccept').before(button);
            }
        },'СОЗДАТЬ',async()=>{
            const name=el('albumName').value.trim();if(!name){notice('Введите название альбома');return false;}
            let id;if(mode==='encrypted'){let password=el('vaultPassword').value;const same=password===el('vaultConfirm').value;if(!same){notice('Фразы не совпадают');return false;}if(Array.from(password).length<8){notice('Секретная фраза должна содержать от 8 символов');return false;}
                el('vaultPassword').value=el('vaultConfirm').value='';const token=++generation;id=await PhotoPrivate.create(name,password,()=>el('actionDialog').open&&token===generation);password='';
            }else id=(await json('/api/albums',{name,shared:mode==='shared',...(mode==='shared'?{sharing}:{})})).id;
            await navigate('albums',id);return true;
        });
    }
    function unlock(id){
        if(PhotoPrivate.unlocked(id))return Promise.resolve(true);
        return new Promise(resolve=>{
            let opened=false;const dialog=el('actionDialog');
            modal('ОТКРЫТЬ ЗАШИФРОВАННЫЙ АЛЬБОМ',container=>{
                    field(container,'ВАША СЕКРЕТНАЯ ФРАЗА','vaultUnlock','password');
            },'ОТКРЫТЬ',async()=>{
                let password=el('vaultUnlock').value;el('vaultUnlock').value='';const token=++generation;
                await PhotoPrivate.unlock(id,password,()=>dialog.open&&token===generation);password='';opened=true;await refresh();return true;
            });
            dialog.addEventListener('close',()=>resolve(opened),{once:true});
        });
    }
    function toolbar(){
        let button=el('vaultLock');if(!button){button=document.createElement('button');button.id='vaultLock';button.className='ui-button';el('albumSettings').parentElement.before(button);}
        const encrypted=PhotoPrivate.known(state.album),open=PhotoPrivate.unlocked(state.album);button.hidden=!encrypted;button.textContent=open?'ЗАКРЫТЬ':'ОТКРЫТЬ';button.title=open?'Закрыть доступ к альбому':'Открыть альбом по секретной фразе';button.onclick=()=>open?PhotoPrivate.lock(state.album):unlock(state.album);
        document.body.classList.toggle('private-mode',encrypted);
        el('selectionAlbum').disabled||=encrypted;
        el('searchInput').disabled=false;
    }
    function locked(){
        if(!PhotoPrivate.known(state.album)||PhotoPrivate.unlocked(state.album))return false;
        el('library').append(empty('Альбом зашифрован','album'));return true;
    }
    function scrub(id){
        const visible=currentPhoto()?.id,removed=new Set(photos.filter(p=>p.album_id===id).map(p=>p.id));
        if(state.album===id||el('viewer').dataset.vault===id)lastFocus=null;
        if(el('viewer').dataset.vault===id){
            closeViewer();el('viewer').dataset.vault='';
            for(const key of ['filmstrip','infoContent'])el(key).replaceChildren();
            for(const key of ['viewerName','viewerDate','audioTitle','audioArtist'])el(key).textContent='';
            el('viewerImage').removeAttribute('src');el('viewerImage').alt='';
            for(const key of ['photoArt','audioArt'])el(key).style.backgroundImage='';
        }
        if(state.album===id){
            if(el('actionDialog').open)el('actionDialog').close();el('modalContent').replaceChildren();
            if(el('viewer').open)closeViewer();photos=[];state.viewerList=[];state.query='';state.selected.clear();el('searchInput').value='';
            for(const key of ['library','timeline','filmstrip','infoContent'])el(key).replaceChildren();
            for(const key of ['viewerName','viewerDate','audioTitle','audioArtist'])el(key).textContent='';
            el('viewerImage').removeAttribute('src');el('viewerImage').alt='';
            for(const key of ['photoArt','audioArt'])el(key).style.backgroundImage='';
            PhotoNavigation.write('',true);
        }
        if(state.album!==id&&removed.size){
            photos=photos.filter(p=>p.album_id!==id);state.viewerList=state.viewerList.filter(item=>!removed.has(item));
            state.viewerIndex=Math.max(0,state.viewerList.indexOf(visible));
            for(const item of removed){state.selected.delete(item);state.likes.delete(item);}
            if(el('viewer').open)updateViewer();
        }
        const album=albumMap.get(id);if(album){album.cover_url=album.cover_url||'/api/private/'+id+'/cover';album.unlocked=false;album.photo_count=0;album.permissions={read:true};}
        render(false);
    }
    function settings(album){
        let cover=null;modal('НАСТРОЙКИ ЗАШИФРОВАННОГО АЛЬБОМА',container=>{
            const name=field(container,'НАЗВАНИЕ','editAlbumName');name.value=album.name;name.disabled=!canRenameAlbum;
            const button=albumCoverAction(canUpload&&canChangeCover);
            el('coverInput').value='';el('coverInput').onchange=()=>{const file=el('coverInput').files[0];if(file?.size>Number(document.body.dataset.coverLimit)*1024**2){failure(Error('Превышен размер обложки'));return;}cover=file;button.textContent=file?.name||'ЗАГРУЗИТЬ ОБЛОЖКУ';};
        },'СОХРАНИТЬ',async()=>{const name=el('editAlbumName').value.trim();if(canRenameAlbum&&name!==album.name)await PhotoPrivate.rename(album.id,name);if(cover)await PhotoPrivate.cover(album.id,cover);await refresh();return true;});
    }
    addEventListener('DOMContentLoaded',()=>el('actionDialog').addEventListener('close',()=>{generation++;el('modalContent').querySelectorAll('input[type=password]').forEach(e=>e.value='');}));
    return {create,unlock,toolbar,locked,scrub,settings};
})();
