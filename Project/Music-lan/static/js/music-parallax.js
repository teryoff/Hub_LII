(() => {
    "use strict";
    const desktop = matchMedia("(min-width:769px) and (hover:hover) and (pointer:fine)");
    const library = document.getElementById("musicLibraryContent");
    const selector = ".music-library-card-cover-shell,.music-library-album-cover-shell";
    const properties = ["transform","transition","will-change"];
    const margin = 10;
    let card = null, rect = null, saved = null, boxes = null;

    function reset(){
        if(!card) return;
        for(const key of properties){
            const [value,priority] = saved[key];
            if(value) card.style.setProperty(key,value,priority);
            else card.style.removeProperty(key);
        }
        card = rect = saved = null;
    }
    const inside = (r,x,y) => x >= r.left-margin && x <= r.right+margin && y >= r.top-margin && y <= r.bottom+margin;
    function find(event){
        const region = library;
        if(!region.contains(event.target)) return null;
        const direct = event.target.closest?.(selector);
        if(direct) return {node:direct,box:direct===card ? rect : direct.getBoundingClientRect()};
        if(card?.isConnected && inside(rect,event.clientX,event.clientY)) return {node:card,box:rect};
        boxes ??= [...region.querySelectorAll(selector)].map(node => ({node,box:node===card ? rect : node.getBoundingClientRect()}));
        let best = null, distance = Infinity;
        for(const item of boxes){
            const r = item.box;
            if(!inside(r,event.clientX,event.clientY)) continue;
            const dx = Math.max(r.left-event.clientX,0,event.clientX-r.right);
            const dy = Math.max(r.top-event.clientY,0,event.clientY-r.bottom);
            const d = dx*dx+dy*dy;
            if(d < distance){best = item;distance = d;}
        }
        return best;
    }
    document.addEventListener("pointermove",event => {
        if(!desktop.matches || event.pointerType!=="mouse"){reset();return;}
        const hit = find(event), target = hit?.node;
        if(target !== card){
            reset();
            if(!target) return;
            card = target;rect = hit.box;
            saved = Object.fromEntries(properties.map(key => [key,[card.style.getPropertyValue(key),card.style.getPropertyPriority(key)]]));
            card.style.setProperty("transition","none","important");
            card.style.setProperty("will-change","transform");
        }
        if(!card) return;
        const x = Math.max(-1,Math.min(1,(event.clientX-rect.left)/rect.width*2-1));
        const y = Math.max(-1,Math.min(1,(event.clientY-rect.top)/rect.height*2-1));
        card.style.setProperty("transform",`perspective(750px) rotateX(${-y*13}deg) rotateY(${x*13}deg)`,"important");
    });
    const invalidate = () => {boxes=null;reset();};
    new MutationObserver(() => {boxes=null;if(card&&!card.isConnected) reset();}).observe(library,{childList:true,subtree:true});
    document.addEventListener("scroll",invalidate,true);
    document.documentElement.addEventListener("pointerleave",reset);
    window.addEventListener("blur",reset);
    window.addEventListener("resize",invalidate);
    window.addEventListener("musiclan:player-view-change",invalidate);
    desktop.addEventListener("change",invalidate);
})();
