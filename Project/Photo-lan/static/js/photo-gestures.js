'use strict';
window.PhotoGestures=(()=>{
    let pointer=null,tap=null,timer=0,feedbackTimer=0,blockClick=false;
    const stage=()=>document.getElementById('viewerStage');
    const interactive=target=>target.closest('button,input,a,.media-controls,.viewer-counter');
    function reset(){
        clearTimeout(timer);clearTimeout(feedbackTimer);timer=feedbackTimer=0;tap=null;pointer=null;
        document.getElementById('seekFeedback').hidden=true;
    }
    function showSeek(seconds){
        const label=document.getElementById('seekFeedback');
        label.textContent=(seconds>0?'+':'−')+'10 с';label.dataset.side=seconds>0?'right':'left';label.hidden=false;
        clearTimeout(feedbackTimer);feedbackTimer=setTimeout(()=>{label.hidden=true;},650);
    }
    function mediaTap(event){
        const photo=currentPhoto();if(!['video','audio'].includes(photo?.media_type))return;
        const rect=stage().getBoundingClientRect(),fraction=(event.clientX-rect.left)/rect.width;
        const side=fraction<.3?-1:fraction>.7?1:0,now=performance.now();
        if(photo.media_type==='video'&&side&&tap?.id===photo.id&&tap.side===side&&now-tap.time<=320&&Math.hypot(event.clientX-tap.x,event.clientY-tap.y)<48){
            clearTimeout(timer);timer=0;tap=null;if(PhotoControls.seek(side*10))showSeek(side*10);return;
        }
        if(tap){clearTimeout(timer);PhotoControls.toggle();}
        tap={id:photo.id,side,time:now,x:event.clientX,y:event.clientY};
        timer=setTimeout(()=>{if(currentPhoto()?.id===photo.id)PhotoControls.toggle();tap=null;timer=0;},320);
    }
    function init(){
        const surface=stage();
        surface.addEventListener('pointerdown',event=>{
            if(event.button!==0||interactive(event.target))return;
            if(PhotoZoom.active()){reset();blockClick=false;return;}
            if(!event.isPrimary){pointer=null;return;}
            blockClick=false;pointer={id:event.pointerId,x:event.clientX,y:event.clientY,time:performance.now(),type:event.pointerType};
        });
        surface.addEventListener('pointercancel',()=>{pointer=null;});
        window.addEventListener('pointerup',event=>{
            const start=pointer;pointer=null;
            if(!start||start.id!==event.pointerId)return;
            const dx=event.clientX-start.x,dy=event.clientY-start.y;
            if(start.type!=='mouse'&&performance.now()-start.time<1200){
                if(Math.abs(dx)>65&&Math.abs(dx)>Math.abs(dy)*1.3&&!surface.classList.contains('zoom')){
                    blockClick=true;clearTimeout(timer);tap=null;step(dx<0?1:-1);return;
                }
                if(dy>85&&dy>Math.abs(dx)*1.3){blockClick=true;closeViewer();return;}
            }
            if(Math.hypot(dx,dy)>15){blockClick=true;return;}
            if(['video','audio'].includes(currentPhoto()?.media_type)){blockClick=true;mediaTap(event);}
        });
        surface.addEventListener('click',event=>{if(blockClick&&!interactive(event.target)){event.preventDefault();event.stopImmediatePropagation();}},true);
        surface.addEventListener('dblclick',event=>{if(currentPhoto()?.media_type==='video'&&!interactive(event.target))event.preventDefault();});
    }
    return {init,reset};
})();
