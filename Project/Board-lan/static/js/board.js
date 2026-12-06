(() => {
    'use strict';
    const surface=document.getElementById('drawingSurface'),canvas=document.getElementById('drawingCanvas');
    const context=canvas.getContext('2d');
    const widthInput=document.getElementById('brushWidth'),widthValue=document.getElementById('brushValue');
    const minWidth=Number(widthInput.min),maxWidth=Number(widthInput.max);
    let tool='pen',color='#F4F4F4',penWidth=4,eraserWidth=24,scale=1,offset={x:0,y:0};
    const toolsKey='boardlan.tools.v1';
    try{
        const saved=JSON.parse(localStorage.getItem(toolsKey));
        if(saved&&typeof saved==='object'){
            if(typeof saved.color==='string'&&/^#[0-9a-f]{6}$/i.test(saved.color))color=saved.color.toUpperCase();
            if(Number.isInteger(saved.penWidth)&&saved.penWidth>=minWidth&&saved.penWidth<=maxWidth)penWidth=saved.penWidth;
            if(Number.isInteger(saved.eraserWidth)&&saved.eraserWidth>=minWidth&&saved.eraserWidth<=maxWidth)eraserWidth=saved.eraserWidth;
        }
    }catch{}
    function saveTools(){try{localStorage.setItem(toolsKey,JSON.stringify({color,penWidth,eraserWidth}));}catch{}}
    let strokes=[],revision=0,generation=0,ready=false,active=null,pan=null,gesture=null,scheduled=false,sending=false,source=null;
    let snapshotLoading=null;const pending=new Map(),queue=[],pointers=new Map(),known=new Set();
    const bounds=new WeakMap();let size={width:0,height:0,dpr:1},drawingBounds=null;
    const point=event=>{const r=canvas.getBoundingClientRect();return {x:event.clientX-r.left,y:event.clientY-r.top};};
    const world=p=>[(p.x-offset.x)/scale,(p.y-offset.y)/scale];
    const clamp=value=>Math.min(6,Math.max(Math.min(scale,drawingBounds?overview().scale/3:.08),value));
    const id=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),value=>value.toString(16).padStart(2,'0')).join('');

    function strokeBounds(stroke){
        let box=bounds.get(stroke);
        if(!box){const xs=stroke.points.map(p=>p[0]),ys=stroke.points.map(p=>p[1]),pad=stroke.width/2;
            box=[Math.min(...xs)-pad,Math.min(...ys)-pad,Math.max(...xs)+pad,Math.max(...ys)+pad];bounds.set(stroke,box);}
        return box;
    }
    function includeBounds(stroke){
        if(stroke.tool!=='pen')return;
        const box=strokeBounds(stroke);
        if(!drawingBounds){drawingBounds=[...box];return;}
        drawingBounds=[Math.min(drawingBounds[0],box[0]),Math.min(drawingBounds[1],box[1]),
            Math.max(drawingBounds[2],box[2]),Math.max(drawingBounds[3],box[3])];
    }
    function overview(){
        const header=document.querySelector('.project-header').getBoundingClientRect();
        const toolbar=document.querySelector('.board-toolbar');
        const lowerEdge=toolbar.getClientRects().length?toolbar.getBoundingClientRect().top:size.height;
        const top=Math.min(size.height/3,header.bottom+12),bottom=Math.max(top+1,lowerEdge-14);
        const width=Math.max(1,size.width-24),height=Math.max(1,bottom-top);
        if(!drawingBounds)return {scale:.08,center:[0,0],screen:{x:size.width/2,y:(top+bottom)/2}};
        const [left,y,right,end]=drawingBounds;
        return {scale:.85*Math.min(1,width/Math.max(1,right-left),height/Math.max(1,end-y)),
            center:[(left+right)/2,(y+end)/2],screen:{x:size.width/2,y:(top+bottom)/2}};
    }
    function centerDrawing(){
        if(!drawingBounds){scale=1;offset={x:size.width/2,y:size.height/2};return;}
        const view=overview();scale=view.scale;
        offset={x:view.screen.x-view.center[0]*scale,y:view.screen.y-view.center[1]*scale};
    }
    function visible(stroke){
        const box=strokeBounds(stroke);
        const left=-offset.x/scale,top=-offset.y/scale;
        return box[2]>=left&&box[3]>=top&&box[0]<=left+size.width/scale&&box[1]<=top+size.height/scale;
    }
    function paint(stroke){
        if(!visible(stroke))return;
        context.globalCompositeOperation=stroke.tool==='eraser'?'destination-out':'source-over';
        context.strokeStyle=stroke.color;context.fillStyle=stroke.color;context.lineWidth=stroke.width;
        context.lineCap='round';context.lineJoin='round';context.beginPath();
        const points=stroke.points;
        if(points.length===1){context.arc(points[0][0],points[0][1],stroke.width/2,0,2*Math.PI);context.fill();return;}
        context.moveTo(points[0][0],points[0][1]);for(let i=1;i<points.length;i++)context.lineTo(points[i][0],points[i][1]);context.stroke();
    }
    function draw(){
        scheduled=false;context.setTransform(1,0,0,1,0,0);context.clearRect(0,0,canvas.width,canvas.height);
        context.setTransform(size.dpr*scale,0,0,size.dpr*scale,size.dpr*offset.x,size.dpr*offset.y);
        strokes.forEach(paint);pending.forEach(paint);if(active)paint(active);
        context.globalCompositeOperation='source-over';
        const grid=24*scale*10**Math.max(0,Math.ceil(Math.log10(.5/scale)));
        surface.style.backgroundSize=`${grid}px ${grid}px`;surface.style.backgroundPosition=`${offset.x}px ${offset.y}px`;
    }
    function render(){if(!scheduled){scheduled=true;requestAnimationFrame(draw);}}
    function resize(){
        const r=surface.getBoundingClientRect(),dpr=Math.min(3,devicePixelRatio||1);
        if(!size.width){offset={x:r.width/2,y:r.height/2};}
        else{offset.x+=(r.width-size.width)/2;offset.y+=(r.height-size.height)/2;}
        size={width:r.width,height:r.height,dpr};canvas.width=Math.round(r.width*dpr);canvas.height=Math.round(r.height*dpr);render();
    }
    function selectTool(value){
        tool=value;surface.dataset.tool=tool;
        for(const button of document.querySelectorAll('.tool-button[data-tool]'))button.setAttribute('aria-pressed',String(button.dataset.tool===tool));
        widthInput.value=tool==='eraser'?eraserWidth:penWidth;widthValue.value=widthInput.value;
    }
    function selectColor(value){
        color=value.toUpperCase();const button=document.getElementById('boardColorButton');
        button.dataset.color=color;button.style.setProperty('--selected-color',color);saveTools();
    }
    function zoom(value,anchor={x:size.width/2,y:size.height/2}){
        const target=world(anchor);scale=clamp(value);offset={x:anchor.x-target[0]*scale,y:anchor.y-target[1]*scale};render();
    }
    async function snapshot(force=false){
        if(snapshotLoading){await snapshotLoading;if(force)return snapshot(true);return;}
        snapshotLoading=(async()=>{
            const response=await fetch('/api/board',{cache:'no-store',signal:AbortSignal.timeout(10000)});
            if(!response.ok)throw new Error('Не удалось загрузить доску');const data=await response.json();
            const nextGeneration=data.generation??0,wasReset=ready&&nextGeneration!==generation;
            if(!force&&ready&&!wasReset&&data.revision<revision)return;
            const firstLoad=!ready;
            if(wasReset){
                active=null;pan=null;gesture=null;pointers.clear();pending.clear();queue.length=0;
                surface.classList.remove('is-panning');
            }
            strokes=data.strokes;revision=data.revision;generation=nextGeneration;ready=true;known.clear();drawingBounds=null;
            for(const stroke of strokes){known.add(stroke.id);pending.delete(stroke.id);}
            strokes.forEach(includeBounds);pending.forEach(includeBounds);
            if(firstLoad||wasReset)centerDrawing();
            render();
        })();
        try{await snapshotLoading;}finally{snapshotLoading=null;}
    }
    function receive(stroke,strokeGeneration=generation){
        if(strokeGeneration!==generation){snapshot(true).catch(()=>{});return;}
        if(stroke.revision>revision+1){snapshot().catch(()=>{});return;}
        if(stroke.revision===revision+1){revision=stroke.revision;if(!known.has(stroke.id)){known.add(stroke.id);strokes.push(stroke);includeBounds(stroke);}}
        pending.delete(stroke.id);render();
    }
    function live(){
        source?.close();source=new EventSource('/api/events?after='+revision+'&generation='+generation);
        source.addEventListener('stroke',event=>receive(JSON.parse(event.data),event.lastEventId?.includes(':')?Number(event.lastEventId.split(':')[0]):generation));
        source.addEventListener('reset',()=>snapshot(true).catch(()=>{}));
    }
    async function pump(){
        if(sending||!queue.length)return;sending=true;
        try{
            while(queue.length){
                const stroke=queue[0],sentGeneration=generation;
                const response=await fetch('/api/strokes',{method:'POST',headers:{'Content-Type':'application/json','X-Board-Generation':String(sentGeneration)},body:JSON.stringify(stroke),signal:AbortSignal.timeout(10000),keepalive:true});
                if(response.status===409){await snapshot(true);continue;}
                const data=await response.json();
                if(data.code==='csrf_failed')return;
                if(!response.ok)throw new Error(data.error||'Ошибка сохранения');
                if(sentGeneration!==generation)continue;
                ProjectNotice.clear('board-save');
                receive(data.stroke,data.generation??sentGeneration);if(queue[0]===stroke)queue.shift();
            }
        }catch(error){ProjectNotice.error('Не удалось сохранить рисунок. Повторяем отправку',{key:'board-save',passive:true});setTimeout(pump,2000);}
        finally{sending=false;}
    }
    function save(stroke){includeBounds(stroke);pending.set(stroke.id,stroke);queue.push(stroke);pump();}
    function begin(p){active={id:id(),tool,color,width:tool==='eraser'?eraserWidth:penWidth,points:[world(p)]};active._started=performance.now();}
    function finish(continueAt=null){
        if(!active)return;const stroke={id:active.id,tool:active.tool,color:active.color,width:active.width,points:active.points};
        active=null;save(stroke);if(continueAt)begin(continueAt);render();
    }
    function append(event){
        if(!active)return;const p=point(event),next=world(p),last=active.points.at(-1);
        if(Math.hypot(next[0]-last[0],next[1]-last[1])*scale<.6)return;
        active.points.push(next);bounds.delete(active);
        if(active.points.length>=1024||performance.now()-active._started>350)finish(p);
    }
    function pinch(){const values=[...pointers.values()];return {mid:{x:(values[0].x+values[1].x)/2,y:(values[0].y+values[1].y)/2},distance:Math.max(1,Math.hypot(values[1].x-values[0].x,values[1].y-values[0].y))};}
    canvas.addEventListener('pointerdown',event=>{
        if(event.button!==0&&event.button!==2)return;
        const p=point(event);pointers.set(event.pointerId,p);canvas.setPointerCapture(event.pointerId);
        if(pointers.size>=2){if(active?.points.length===1)active=null;else finish();const pair=pinch();gesture={...pair,scale,anchor:world(pair.mid)};pan=null;return;}
        if(event.button===2||document.body.dataset.canDraw==='false'){
            finish();pan={id:event.pointerId,p,offset:{...offset}};surface.classList.add('is-panning');
        }
        else if(ready)begin(p);
        event.preventDefault();render();
    });
    canvas.addEventListener('pointermove',event=>{
        if(!pointers.has(event.pointerId))return;pointers.set(event.pointerId,point(event));
        if(gesture&&pointers.size>=2){const pair=pinch();scale=clamp(gesture.scale*pair.distance/gesture.distance);offset={x:pair.mid.x-gesture.anchor[0]*scale,y:pair.mid.y-gesture.anchor[1]*scale};render();return;}
        if(pan?.id===event.pointerId){const p=point(event);offset={x:pan.offset.x+p.x-pan.p.x,y:pan.offset.y+p.y-pan.p.y};render();return;}
        if(active){const samples=event.getCoalescedEvents?.();for(const item of samples?.length?samples:[event])append(item);render();}
    });
    function release(event){
        if(!pointers.has(event.pointerId))return;
        if(active&&!gesture){append(event);finish();}pointers.delete(event.pointerId);pan=null;surface.classList.remove('is-panning');
        if(pointers.size<2)gesture=null;
        if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);
    }
    canvas.addEventListener('pointerup',release);canvas.addEventListener('pointercancel',release);
    canvas.addEventListener('lostpointercapture',event=>{if(pointers.has(event.pointerId)){finish();pointers.delete(event.pointerId);pan=null;gesture=null;surface.classList.remove('is-panning');}});
    canvas.addEventListener('wheel',event=>{event.preventDefault();zoom(scale*Math.exp(-Math.max(-150,Math.min(150,event.deltaY))*.002),point(event));},{passive:false});
    canvas.addEventListener('contextmenu',event=>event.preventDefault());
    window.addEventListener('keydown',event=>{
        if(event.target.closest('input,textarea,select,[contenteditable]'))return;
        if(event.code==='KeyB')selectTool('pen');if(event.code==='KeyE')selectTool('eraser');
    });
    window.addEventListener('blur',()=>{finish();pan=null;gesture=null;pointers.clear();surface.classList.remove('is-panning');});
    for(const button of document.querySelectorAll('.tool-button[data-tool]'))button.onclick=()=>{finish();selectTool(button.dataset.tool);};
    document.addEventListener('board:color',event=>{finish();selectColor(event.detail.color);selectTool('pen');});
    widthInput.oninput=()=>{
        const width=Math.max(minWidth,Math.min(maxWidth,widthInput.valueAsNumber));
        widthInput.value=width;
        if(tool==='eraser')eraserWidth=width;else penWidth=width;
        widthValue.value=widthInput.value;saveTools();
    };
    document.querySelector('.width-control').addEventListener('wheel',event=>{
        event.preventDefault();event.stopPropagation();if(!event.deltaY)return;
        widthInput.value=widthInput.valueAsNumber-Math.sign(event.deltaY);
        widthInput.dispatchEvent(new Event('input'));
    },{passive:false});
    document.addEventListener('visibilitychange',()=>{if(!document.hidden){snapshot().then(()=>{if(!source)live();}).catch(()=>{});pump();}});
    window.addEventListener('pagehide',()=>{finish();source?.close();source=null;});
    window.addEventListener('pageshow',()=>{if(ready&&!source)live();});
    new ResizeObserver(resize).observe(surface);selectTool('pen');selectColor(color);resize();
    async function start(){try{await snapshot();ProjectNotice.clear('board-load');live();}catch(error){ProjectNotice.error('Не удалось загрузить доску. Повторяем подключение',{key:'board-load',passive:true});setTimeout(start,2000);}}
    start();
})();
