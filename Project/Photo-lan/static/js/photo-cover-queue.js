'use strict';
// У обложек и превью одна очередь сетевых запросов. Карточки за экраном ждут прокрутки.
window.PhotoCoverQueue=(()=>{
    let active=null,queue=[];
    const jobs=new Map(),images=new WeakMap();
    function forget(job){observer?.unobserve(job.element);jobs.delete(job.element);}
    function paint(element,url,image){
        images.set(element,{url,image});
        PhotoArt.set(element,url);
    }
    function rendered(container){
        const covers=new Map();
        for(const element of container.querySelectorAll('.media-art')){
            const entry=images.get(element);
            if(entry)covers.set(entry.url,entry.image);
        }
        return covers;
    }
    function pump(){
        if(active)return;
        queue=queue.filter(job=>{
            if(job.element&&!job.element.isConnected){forget(job);return false;}
            return true;
        });
        const viewing=document.getElementById('viewer')?.open;
        const index=queue.findIndex(job=>job.visible&&(!viewing||job.scope==='viewer'));
        if(index!==-1){
            const [job]=queue.splice(index,1);
            job.started=true;const image=new Image();active={job,image};
            const finish=failed=>{
                if(active?.image!==image)return;
                image.onload=image.onerror=null;
                if(job.resolve)job.resolve(failed?null:image);
                else forget(job);
                if(job.element?.isConnected){
                    if(!failed)paint(job.element,job.url,image);
                    if(job.scope==='library')job.element.classList.remove('is-loading');
                    if(failed)ProjectNotice.error('Не удалось загрузить превью',{key:'photo-thumbnail',passive:true});
                }
                active=null;
                pump();
            };
            image.onload=()=>{
                if(typeof image.decode==='function')image.decode().then(()=>finish(false),()=>finish(true));
                else finish(false);
            };
            image.onerror=()=>finish(true);
            image.src=job.url;
        }
    }
    function enqueue(job){if(job.queued||job.started)return;job.queued=true;queue.push(job);pump();}
    const observer=typeof IntersectionObserver==='function'?new IntersectionObserver(entries=>{
        for(const entry of entries){const job=jobs.get(entry.target);if(!job)continue;job.visible=entry.isIntersecting;if(job.visible)enqueue(job);}
        pump();
    },{rootMargin:'160px'}):null;
    function observe(element,url,scope='library',cached){
        if(!url)return;
        if(cached){paint(element,url,cached);return;}
        if(scope==='library')element.classList.add('is-loading');
        const job={element,url,scope,visible:false,queued:false,started:false};jobs.set(element,job);
        if(observer)observer.observe(element);
        else queueMicrotask(()=>{job.visible=true;enqueue(job);});
    }
    function reset(scope='library'){
        const matches=job=>scope===null||job.scope===scope;
        for(const job of jobs.values())if(matches(job))forget(job);
        for(const job of queue)if(matches(job))job.resolve?.(null);
        queue=queue.filter(job=>!matches(job));
        if(active&&matches(active.job)){
            active.image.onload=active.image.onerror=null;active.image.removeAttribute('src');
            active.job.resolve?.(null);active=null;
        }
        pump();
    }
    function prepare(url){
        return new Promise(resolve=>{
            queue.unshift({url,scope:'library',visible:true,resolve});
            pump();
        });
    }
    addEventListener('pagehide',()=>reset(null));
    return {observe,rendered,reset,prepare};
})();
