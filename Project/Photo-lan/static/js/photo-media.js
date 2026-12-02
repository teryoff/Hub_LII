'use strict';
// Штатные декодеры остаются вне документа. Видны только элементы собственного интерфейса.
window.PhotoMedia=(()=>{
    const nodes=new Map([
        ['viewerImage',new Image()],
        ['viewerVideo',document.createElement('video')],['viewerAudio',document.createElement('audio')],
    ]);
    for(const [id,node] of nodes){
        node.id=id;node.draggable=false;
        if(node instanceof HTMLMediaElement){
            node.preload='auto';node.controls=false;node.disableRemotePlayback=true;node.volume=.85;
            node.setAttribute('controlslist','nodownload noremoteplayback noplaybackrate');
            node.setAttribute('disableremoteplayback','');
        }
    }
    const video=nodes.get('viewerVideo');video.playsInline=true;video.disablePictureInPicture=true;
    video.setAttribute('playsinline','');video.setAttribute('disablepictureinpicture','');video.setAttribute('x-webkit-airplay','deny');
    return {get:id=>nodes.get(id)||document.getElementById(id)};
})();
