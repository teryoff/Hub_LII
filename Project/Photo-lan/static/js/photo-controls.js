'use strict';
window.PhotoControls=(()=>{
    let media=null,canvas=null,observer=null,frame=0,videoFrame=false,sourceKey='',generation=0,seeking=false,seekPointer=null;
    const $=id=>PhotoMedia.get(id);
    const duration=seconds=>PhotoAudio.duration(Number.isFinite(seconds)?seconds:0);
    function draw(){
        if(!media||!canvas||!media.videoWidth||media.readyState<2)return;
        const rect=canvas.getBoundingClientRect(),ratio=devicePixelRatio||1;
        const width=Math.max(1,Math.round(rect.width*ratio)),height=Math.max(1,Math.round(rect.height*ratio));
        if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
        const ctx=canvas.getContext('2d'),scale=Math.min(width/media.videoWidth,height/media.videoHeight);
        ctx.clearRect(0,0,width,height);ctx.drawImage(media,(width-media.videoWidth*scale)/2,(height-media.videoHeight*scale)/2,media.videoWidth*scale,media.videoHeight*scale);
    }
    function sync(){
        if(!media)return;
        const length=Number.isFinite(media.duration)?media.duration:0;
        const position=Math.max(0,Math.min(length,seeking?Number($('mediaSeek').value):media.ended?length:media.currentTime||0));
        $('mediaSeek').disabled=!length;$('mediaSeek').max=length||1;
        if(!seeking)$('mediaSeek').value=position;
        $('mediaSeek').style.setProperty('--seek-fill',`${length?position/length*100:0}%`);
        $('mediaTime').textContent=duration(position)+' / '+duration(length);
        draw();
    }
    const events=['play','pause','timeupdate','loadedmetadata','loadeddata','durationchange','seeked','ended'];
    function detach(){
        generation++;
        PhotoGestures.reset();
        if(media)for(const event of events)media.removeEventListener(event,sync);
        if(frame){if(videoFrame&&media)media.cancelVideoFrameCallback?.(frame);else cancelAnimationFrame(frame);}frame=0;observer?.disconnect();observer=null;
        if(canvas){canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height);canvas.style.backgroundImage='';}
        media=null;canvas=null;sourceKey='';seeking=false;seekPointer=null;
        $('mediaControls').hidden=true;$('videoCanvas').hidden=true;
    }
    function attach(element,isVideo){
        const photo=currentPhoto(),next=`${photo?.album_id||''}:${photo?.id||''}:${isVideo}`;
        PhotoGestures.reset();if(media===element&&sourceKey===next){sync();return;}detach();media=element;sourceKey=next;media.controls=false;media.disablePictureInPicture=true;media.disableRemotePlayback=true;
        media.volume=.85;media.muted=false;
        media.setAttribute('disablepictureinpicture','');media.setAttribute('disableremoteplayback','');media.setAttribute('controlslist','nodownload noremoteplayback noplaybackrate');
        $('mediaControls').hidden=false;
        if(isVideo){canvas=$('videoCanvas');PhotoArt.set(canvas,photo.preview_url);canvas.hidden=false;observer=new ResizeObserver(draw);observer.observe(canvas);videoFrame=typeof media.requestVideoFrameCallback==='function';const active=media,token=generation;let last=-1;const animate=()=>{if(media!==active||token!==generation)return;if(active.currentTime!==last){draw();last=active.currentTime;}frame=videoFrame?active.requestVideoFrameCallback(animate):requestAnimationFrame(animate);};animate();}
        for(const event of events)media.addEventListener(event,sync);sync();
    }
    function toggle(){if(media)media.paused?media.play().catch(failure):media.pause();}
    function seek(seconds){if(!media||!Number.isFinite(media.duration)||media.duration<=0)return false;media.currentTime=Math.max(0,Math.min(media.duration,media.currentTime+seconds));return true;}
    function finishSeek(){
        const target=Number($('mediaSeek').value);seeking=false;seekPointer=null;
        if(media&&Number.isFinite(media.duration)&&media.duration>0&&Math.abs(media.currentTime-target)>.001)media.currentTime=Math.max(0,Math.min(media.duration,target));
        sync();
    }
    function init(){
        $('mediaSeek').addEventListener('pointerdown',event=>{if(event.button===0&&media&&!$('mediaSeek').disabled){seeking=true;seekPointer=event.pointerId;}});
        $('mediaSeek').oninput=event=>{if(!media)return;if(!seeking)media.currentTime=Number(event.target.value);sync();};
        $('mediaSeek').addEventListener('change',finishSeek);
        window.addEventListener('pointerup',event=>{if(seeking&&event.pointerId===seekPointer)finishSeek();});
        const cancelSeek=()=>{seeking=false;seekPointer=null;sync();};
        window.addEventListener('pointercancel',event=>{if(event.pointerId===seekPointer)cancelSeek();});
        window.addEventListener('blur',cancelSeek);
    }
    return {init,attach,detach,toggle,seek};
})();
