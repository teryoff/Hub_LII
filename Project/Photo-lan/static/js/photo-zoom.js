'use strict';
window.PhotoZoom=(()=>{
    let scale=1,x=0,y=0,pinch=null,pan=null,multiple=false,ignoreClickUntil=0;
    const pointers=new Map();
    const art=()=>document.getElementById('photoArt');
    const stage=()=>document.getElementById('viewerStage');
    const available=()=>currentPhoto()?.media_type==='image'&&!art().hidden;
    const interactive=target=>target.closest('button,input,a,.media-controls,.viewer-counter');
    const local=event=>{const rect=stage().getBoundingClientRect();return{x:event.clientX-rect.left,y:event.clientY-rect.top};};
    function geometry(){
        const image=art(),photo=currentPhoto(),native=PhotoMedia.get('viewerImage'),width=Number(photo?.width)||native.naturalWidth||image.clientWidth,height=Number(photo?.height)||native.naturalHeight||image.clientHeight;
        const fit=Math.min(image.clientWidth/width,image.clientHeight/height);
        return{cx:image.offsetLeft+image.clientWidth/2,cy:image.offsetTop+image.clientHeight/2,width:width*fit,height:height*fit};
    }
    function clamp(){
        const g=geometry(),width=g.width*scale,height=g.height*scale;
        x=width<=stage().clientWidth?0:Math.max(stage().clientWidth-g.cx-width/2,Math.min(width/2-g.cx,x));
        y=height<=stage().clientHeight?0:Math.max(stage().clientHeight-g.cy-height/2,Math.min(height/2-g.cy,y));
    }
    function render(){
        if(scale<=1.001){scale=1;x=y=0;}
        else clamp();
        stage().classList.toggle('zoom',scale>1);
        for(const [key,value] of [['--photo-zoom',String(scale)],['--photo-pan-x',x+'px'],['--photo-pan-y',y+'px']]){
            if(scale>1)art().style.setProperty(key,value);else art().style.removeProperty(key);
        }
    }
    function reset(){
        if(pointers.size)ignoreClickUntil=performance.now()+700;
        pointers.clear();pinch=pan=null;multiple=false;scale=1;x=y=0;
        stage().classList.remove('zoom-interacting');render();
    }
    function zoomAt(value,point){
        const g=geometry(),next=Math.max(1,Math.min(8,value)),ratio=next/scale;
        x=point.x-g.cx-(point.x-g.cx-x)*ratio;y=point.y-g.cy-(point.y-g.cy-y)*ratio;
        scale=next;render();
    }
    function pair(){
        const [a,b]=[...pointers.values()];
        return{x:(a.x+b.x)/2,y:(a.y+b.y)/2,distance:Math.hypot(b.x-a.x,b.y-a.y)};
    }
    function startPinch(){
        const point=pair();pinch={...point,scale,xOffset:x,yOffset:y};pan=null;multiple=true;
        stage().classList.add('zoom-interacting');window.PhotoGestures?.reset();
    }
    function init(){
        art().onclick=event=>{
            if(art().hidden)return;
            scale>1?reset():zoomAt(1.8,local(event));
        };
        stage().addEventListener('wheel',event=>{
            if(!available()||scale===1||!event.deltaY||interactive(event.target))return;
            event.preventDefault();
            const unit=event.deltaMode===1?16:event.deltaMode===2?Math.max(1,art().clientHeight):1;
            const delta=Math.max(-160,Math.min(160,event.deltaY*unit));
            zoomAt(Math.max(1.1,Math.min(8,scale*Math.exp(-delta*.002))),local(event));
        },{passive:false});
        stage().addEventListener('pointerdown',event=>{
            if(!available()||event.button!==0||interactive(event.target))return;
            if(!pointers.size){ignoreClickUntil=0;multiple=false;}
            pointers.set(event.pointerId,local(event));
            if(pointers.size>=2)startPinch();
            else pan={...local(event),startX:x,startY:y,moved:false};
        },true);
        window.addEventListener('pointermove',event=>{
            if(!pointers.has(event.pointerId)||!available())return;
            const point=local(event);pointers.set(event.pointerId,point);
            if(pointers.size>=2&&pinch){
                const current=pair(),g=geometry(),next=Math.max(1,Math.min(8,pinch.scale*current.distance/Math.max(1,pinch.distance))),ratio=next/pinch.scale;
                x=current.x-g.cx-(pinch.x-g.cx-pinch.xOffset)*ratio;
                y=current.y-g.cy-(pinch.y-g.cy-pinch.yOffset)*ratio;
                scale=next;render();ignoreClickUntil=performance.now()+700;
            }else if(pan){
                const dx=point.x-pan.x,dy=point.y-pan.y;
                if(Math.hypot(dx,dy)>6)pan.moved=true;
                if(scale>1&&pan.moved){x=pan.startX+dx;y=pan.startY+dy;stage().classList.add('zoom-interacting');render();}
            }
        },{capture:true,passive:true});
        const end=event=>{
            if(!pointers.has(event.pointerId))return;
            if(multiple||pan?.moved)ignoreClickUntil=performance.now()+700;
            pointers.delete(event.pointerId);pinch=null;
            if(pointers.size>=2)startPinch();
            else if(pointers.size){const point=[...pointers.values()][0];pan={...point,startX:x,startY:y,moved:multiple};}
            else{pan=null;multiple=false;stage().classList.remove('zoom-interacting');}
        };
        window.addEventListener('pointerup',end,true);window.addEventListener('pointercancel',end,true);
        stage().addEventListener('click',event=>{
            if(!interactive(event.target)&&performance.now()<ignoreClickUntil){event.preventDefault();event.stopImmediatePropagation();}
        },true);
        window.addEventListener('blur',()=>{pointers.clear();pan=pinch=null;multiple=false;stage().classList.remove('zoom-interacting');});
        new ResizeObserver(()=>{if(available()&&scale>1)render();}).observe(stage());
        PhotoMedia.get('viewerImage').addEventListener('load',()=>{if(available()&&scale>1)render();});
    }
    return {init,reset,active:()=>available()&&(pointers.size>=2||pointers.size>0&&(scale>1||multiple))};
})();
