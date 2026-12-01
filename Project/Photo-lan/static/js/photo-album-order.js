'use strict';
window.PhotoAlbumOrder=(()=>{
    let order=[],press=null,drag=null,timer=0,frame=0,saving=false,blockUntil=0;
    const list=()=>document.getElementById('albumNav');
    const sync=value=>{if(!saving&&Array.isArray(value))order=value.slice();};
    function sort(ids){const rank=new Map(order.map((id,index)=>[id,index]));return ids.slice().sort((a,b)=>(rank.get(a)??Infinity)-(rank.get(b)??Infinity));}
    function cancel(){clearTimeout(timer);timer=0;cancelAnimationFrame(frame);frame=0;drag?.row.classList.remove('album-dragging');press=drag=null;}
    function move(y){
        if(!drag?.row.isConnected){cancel();return;}
        drag.y=y;const before=[...list().children].find(row=>row!==drag.row&&y<row.getBoundingClientRect().top+row.getBoundingClientRect().height/2);
        list().insertBefore(drag.row,before||null);
    }
    function scroll(){
        if(!drag)return;const sidebar=document.getElementById('sidebar'),rect=sidebar.getBoundingClientRect();
        const step=drag.y<rect.top+36?-10:drag.y>rect.bottom-36?10:0;
        if(step){sidebar.scrollTop+=step;move(drag.y);}if(drag)frame=requestAnimationFrame(scroll);
    }
    function activate(){
        if(!press?.row.isConnected)return cancel();
        drag=press;press=null;drag.row.classList.add('album-dragging');
        if(drag.pointer!==undefined)list().setPointerCapture(drag.pointer);
        frame=requestAnimationFrame(scroll);
    }
    function start(row,x,y,pointer){
        if(saving||!row||row.parentElement!==list())return;
        cancel();press={row,x,y,pointer,before:[...list().children].map(e=>e.dataset.albumId)};
        timer=setTimeout(activate,pointer===undefined?350:180);
    }
    async function finish(){
        if(!drag){cancel();return;}
        const before=drag.before,ids=[...list().children].map(e=>e.dataset.albumId);blockUntil=performance.now()+500;cancel();
        if(ids.every((id,i)=>id===before[i]))return;
        const previous=order;order=ids;saving=true;
        try{order=(await json('/api/album-order',{ids})).album_order;}
        catch(error){order=previous;failure(error);}
        finally{saving=false;renderNav();}
    }
    const nav=list();
    nav.addEventListener('dragstart',event=>event.preventDefault());
    nav.addEventListener('click',event=>{if(performance.now()<blockUntil){event.preventDefault();event.stopImmediatePropagation();}},true);
    nav.addEventListener('contextmenu',event=>{if(drag)event.preventDefault();});
    nav.addEventListener('pointerdown',event=>{if(event.pointerType==='mouse'&&event.button===0&&!event.ctrlKey&&!event.metaKey)start(event.target.closest('[data-album-id]'),event.clientX,event.clientY,event.pointerId);});
    window.addEventListener('pointermove',event=>{
        if(event.pointerType!=='mouse')return;
        if(press&&Math.hypot(event.clientX-press.x,event.clientY-press.y)>6)activate();
        if(drag){event.preventDefault();move(event.clientY);}
    },{passive:false});
    window.addEventListener('pointerup',event=>{if(event.pointerType==='mouse')finish();});
    window.addEventListener('pointercancel',cancel);
    nav.addEventListener('touchstart',event=>{if(event.touches.length===1){const t=event.touches[0];start(event.target.closest('[data-album-id]'),t.clientX,t.clientY);}else cancel();},{passive:true});
    nav.addEventListener('touchmove',event=>{
        if(event.touches.length!==1)return cancel();const t=event.touches[0];
        if(drag){event.preventDefault();move(t.clientY);}
        else if(press&&Math.hypot(t.clientX-press.x,t.clientY-press.y)>8)cancel();
    },{passive:false});
    nav.addEventListener('touchend',event=>{if(drag)event.preventDefault();finish();},{passive:false});
    nav.addEventListener('touchcancel',cancel);window.addEventListener('blur',cancel);
    window.addEventListener('keydown',event=>{if(event.key==='Escape')cancel();});
    return {sync,sort,cancel};
})();
