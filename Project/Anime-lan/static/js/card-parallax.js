'use strict';
(()=>{
    const desktop=matchMedia('(min-width:701px) and (hover:hover) and (pointer:fine)');
    const properties=['transform','transition','will-change'];
    const library=document.getElementById('episodes'),view=document.getElementById('libraryView'),margin=10;
    if(!library||!view)return;
    let card=null,rect=null,saved=null,boxes=null;
    function reset(){
        if(!card)return;
        for(const key of properties){
            const [value,priority]=saved[key];
            if(value)card.style.setProperty(key,value,priority);else card.style.removeProperty(key);
        }
        card=rect=saved=null;
    }
    const inside=(r,x,y)=>x>=r.left-margin&&x<=r.right+margin&&y>=r.top-margin&&y<=r.bottom+margin;
    function find(event){
        const direct=event.target.closest?.('#episodes .episode-card');
        if(direct)return {node:direct,box:direct===card?rect:direct.getBoundingClientRect()};
        if(!library.contains(event.target))return null;
        if(card?.isConnected&&inside(rect,event.clientX,event.clientY))return {node:card,box:rect};
        boxes??=[...library.querySelectorAll('.episode-card')].map(node=>({node,box:node===card?rect:node.getBoundingClientRect()}));
        let best=null,distance=Infinity;
        for(const item of boxes){
            const r=item.box;if(!inside(r,event.clientX,event.clientY))continue;
            const dx=Math.max(r.left-event.clientX,0,event.clientX-r.right),dy=Math.max(r.top-event.clientY,0,event.clientY-r.bottom),d=dx*dx+dy*dy;
            if(d<distance){best=item;distance=d;}
        }
        return best;
    }
    document.addEventListener('pointermove',event=>{
        if(!desktop.matches||event.pointerType!=='mouse'||view.classList.contains('is-covered')){reset();return;}
        const hit=find(event),target=hit?.node;
        if(target!==card){
            reset();if(!target)return;
            card=target;rect=hit.box;
            saved=Object.fromEntries(properties.map(key=>[key,[card.style.getPropertyValue(key),card.style.getPropertyPriority(key)]]));
            card.style.setProperty('transition','none','important');
            card.style.setProperty('will-change','transform');
        }
        if(!card)return;
        const x=Math.max(-1,Math.min(1,(event.clientX-rect.left)/rect.width*2-1));
        const y=Math.max(-1,Math.min(1,(event.clientY-rect.top)/rect.height*2-1));
        card.style.setProperty('transform',`perspective(750px) rotateX(${-y*13}deg) rotateY(${x*13}deg)`,'important');
    });
    const invalidate=()=>{boxes=null;reset();};
    new MutationObserver(()=>{boxes=null;if(card&&!card.isConnected)reset();}).observe(library,{childList:true,subtree:true});
    new MutationObserver(invalidate).observe(view,{attributes:true,attributeFilter:['class']});
    document.addEventListener('scroll',invalidate,true);
    document.documentElement.addEventListener('pointerleave',reset);
    window.addEventListener('blur',reset);window.addEventListener('resize',invalidate);
    desktop.addEventListener('change',invalidate);
})();
