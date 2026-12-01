(() => {
    'use strict';
    const mobile=matchMedia('(max-width:768px)');
    const reduced=matchMedia('(prefers-reduced-motion:reduce)');
    const sheet=document.getElementById('musicFullscreenLayer');
    const handle=document.getElementById('musicPlayerHandle');
    const close=document.getElementById('musicPlayerClose');
    const view=window.MusicPlayerView;
    const coverSelector='.music-library-track-cover-shell,.music-art-front';
    const coverHoldMs=500;
    let gesture=null,animation=null,revision=0;
    let coverPress=null,ownsFullscreen=false;
    const draggedPointers=new Map();
    function ignoreReleaseClick(id){
        draggedPointers.set(id,performance.now()+1000);
        if(draggedPointers.size>8)draggedPointers.delete(draggedPointers.keys().next().value);
    }

    function cancelAnimation(){revision++;animation?.cancel();animation=null;}
    function settle(open){
        const from=getComputedStyle(sheet).transform;
        cancelAnimation();
        const token=revision;
        if(open&&!view.isOpen())view.setOpen(true,{focus:false});
        const finish=()=>{
            if(token!==revision)return;
            animation?.cancel();animation=null;sheet.style.transform='';
            view.setOpen(open);
        };
        if(reduced.matches){finish();return;}
        animation=sheet.animate([{transform:from==='none'?'translateY(0)':from},{transform:open?'translateY(0)':`translateY(${innerHeight}px)`}],{duration:240,easing:'cubic-bezier(.2,.7,.2,1)',fill:'both'});
        animation.finished.then(finish,()=>{});
    }
    function openSheet(){
        if(!mobile.matches)return;
        if(!view.isOpen()){view.setOpen(true,{focus:false});sheet.style.transform=`translateY(${innerHeight}px)`;}
        settle(true);
    }
    function enterFullscreen(){
        const root=document.documentElement;
        if(document.fullscreenElement||!root.requestFullscreen)return;
        ownsFullscreen=true;
        root.requestFullscreen().catch(()=>{ownsFullscreen=false;});
    }
    function leaveFullscreen(){
        if(!ownsFullscreen||document.fullscreenElement!==document.documentElement)return;
        ownsFullscreen=false;
        document.exitFullscreen().catch(()=>{});
    }
    document.addEventListener('fullscreenchange',()=>{
        if(!document.fullscreenElement)ownsFullscreen=false;
        else if(!view.isOpen())leaveFullscreen();
    });
    handle.addEventListener('click',openSheet);
    function closeSheet(event){
        if(!mobile.matches)return;
        event.preventDefault();event.stopImmediatePropagation();settle(false);
    }
    close.addEventListener('click',closeSheet,true);
    close.addEventListener('pointerup',event=>{
        if(mobile.matches&&event.isPrimary&&event.pointerType!=='mouse'){ignoreReleaseClick(event.pointerId);closeSheet(event);}
    });

    document.addEventListener('pointerdown',event=>{
        draggedPointers.delete(event.pointerId);
        coverPress=null;
        if(!mobile.matches||!event.isPrimary||event.button!==0)return;
        const cover=event.target.closest(coverSelector);
        if(cover&&event.pointerType==='touch'){
            coverPress={id:event.pointerId,x:event.clientX,y:event.clientY,started:performance.now(),cover};
        }
        if(!view.isOpen()||!event.target.closest('.music-mobile-player-heading,.music-art-front'))return;
        if(event.target.closest('button,a,input,.music-art-back'))return;
        gesture={id:event.pointerId,x:event.clientX,y:event.clientY,fromClosed:false,dragging:false,started:performance.now()};
    },true);
    handle.addEventListener('pointerdown',event=>{
        if(!mobile.matches||!event.isPrimary||event.button!==0)return;
        gesture={id:event.pointerId,x:event.clientX,y:event.clientY,fromClosed:true,dragging:false,started:performance.now()};
    });
    window.addEventListener('pointermove',event=>{
        if(coverPress?.id===event.pointerId&&Math.hypot(event.clientX-coverPress.x,event.clientY-coverPress.y)>10)coverPress=null;
        const g=gesture;if(!g||g.id!==event.pointerId)return;
        const dx=event.clientX-g.x,dy=event.clientY-g.y;
        if(!g.dragging){
            if(Math.abs(dx)>8&&Math.abs(dx)>Math.abs(dy)*1.2){gesture=null;return;}
            if(Math.abs(dy)<8||Math.abs(dy)<Math.abs(dx)*1.2||g.fromClosed&&dy>0||!g.fromClosed&&dy<0)return;
            g.dragging=true;cancelAnimation();
            if(g.fromClosed)view.setOpen(true,{focus:false});
            sheet.setPointerCapture(event.pointerId);
        }
        event.preventDefault();
        g.dy=dy;
        sheet.style.transform=`translateY(${Math.max(0,Math.min(innerHeight,(g.fromClosed?innerHeight:0)+dy))}px)`;
    },{passive:false});
    window.addEventListener('pointerup',event=>{
        if(coverPress?.id===event.pointerId){
            const press=coverPress;
            coverPress=null;
            if(press.cover.isConnected&&performance.now()-press.started>=coverHoldMs&&
                Math.hypot(event.clientX-press.x,event.clientY-press.y)<=10){
                gesture=null;
                ignoreReleaseClick(event.pointerId);
                press.cover.closest('.music-library-track-play')?.click();
                if(!view.isOpen())view.setOpen(true);
                enterFullscreen();
                return;
            }
        }
        const g=gesture;if(!g||g.id!==event.pointerId)return;gesture=null;
        if(!g.dragging){if(g.fromClosed){ignoreReleaseClick(g.id);openSheet();}return;}
        ignoreReleaseClick(g.id);
        const distance=Math.abs(g.dy||0),speed=distance/Math.max(1,performance.now()-g.started);
        const complete=distance>Math.min(140,innerHeight*.22)||distance>35&&speed>.45;
        settle(g.fromClosed?complete:!complete);
    });
    window.addEventListener('pointercancel',event=>{
        if(coverPress?.id===event.pointerId)coverPress=null;
        if(!gesture||gesture.id!==event.pointerId)return;
        const g=gesture;gesture=null;if(g.dragging)settle(!g.fromClosed);
    });
    document.addEventListener('click',event=>{
        if(mobile.matches&&performance.now()<(draggedPointers.get(event.pointerId)||0)){event.preventDefault();event.stopImmediatePropagation();}
    },true);
    document.addEventListener('contextmenu',event=>{
        if(mobile.matches&&event.target.closest(coverSelector))event.preventDefault();
    });
    window.addEventListener('musiclan:player-view-change',()=>{if(!view.isOpen()){gesture=null;coverPress=null;cancelAnimation();sheet.style.transform='';leaveFullscreen();}});
    mobile.addEventListener('change',()=>{gesture=null;coverPress=null;cancelAnimation();sheet.style.transform='';});
})();
