'use strict';
window.PhotoClipboard=(()=>{
    function init({state,albumMap,element,upload,notice,failure}){
        let busy=false;
        document.addEventListener('paste',event=>{
            if(event.defaultPrevented||!state.album||state.view==='trash'||element('actionDialog').open||element('viewer').open)return;
            if(event.target.isContentEditable||event.target.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])'))return;
            const clipboard=event.clipboardData;if(!clipboard)return;
            const files=Array.from(clipboard.items||[])
                .filter(item=>item.kind==='file'&&item.type.startsWith('image/'))
                .map(item=>item.getAsFile()).filter(Boolean);
            if(!files.length)files.push(...Array.from(clipboard.files||[]).filter(file=>file.type.startsWith('image/')));
            if(!files.length)return;
            event.preventDefault();
            if(busy){notice('Дождитесь завершения загрузки');return;}
            if(!albumMap().get(state.album)?.permissions.upload){notice('В этот альбом нельзя добавлять файлы. Для закрытого альбома сначала введите секретную фразу.');return;}
            const target=state.album;
            busy=true;
            Promise.resolve().then(()=>upload(files,target)).catch(failure).finally(()=>{busy=false;});
        });
    }
    return {init};
})();
