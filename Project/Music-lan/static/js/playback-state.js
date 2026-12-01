(function(){
    "use strict";

    function cleanQueue(files,records,currentFile){
        const seen = new Set();
        return (Array.isArray(files) ? files : []).filter(file => {
            if(typeof file !== "string" || seen.has(file) || !records.has(file)) return false;
            seen.add(file);
            return records.get(file).blacklisted !== true || file === currentFile;
        });
    }

    function inside(file,folder){
        return !folder || file.startsWith(`${folder}/`);
    }

    function restore(value,records,legacyFolder,orderFiles,includeReturn = true){
        const state = value && typeof value === "object" && !Array.isArray(value) ? value : {};
        const requested = typeof state.file === "string" ? state.file : "";
        const hasQueue = state.version === 2 && Array.isArray(state.queue);
        let folder = String(hasQueue ? state.activeFolder || "" : legacyFolder ?? state.folder ?? "")
            .replace(/\\/g,"/").replace(/^\/+|\/+$/g,"");
        if(folder && ![...records.keys()].some(file => inside(file,folder))) folder = "";
        const legacyQueue = () => orderFiles([...records.keys()].filter(file => inside(file,folder)));
        const queue = cleanQueue(hasQueue ? state.queue : legacyQueue(),records,requested);
        const file = queue.includes(requested) ? requested : queue[0] || "";
        const queued = new Set(queue);
        const visibleQueue = hasQueue && Array.isArray(state.visibleQueue)
            ? cleanQueue(state.visibleQueue,records,file).filter(file => queued.has(file)) : [...queue];
        const time = Number(state.time);
        return {
            queue,visibleQueue,file,activeFolder:folder,
            time:file === requested && Number.isFinite(time) ? Math.max(0,time) : 0,
            playing:Boolean(file) && state.playing === true,
            repeatEnabled:state.repeatEnabled === true,
            shuffleEnabled:state.shuffleEnabled === true,
            likesMode:hasQueue && state.likesMode === true,
            returnContext:includeReturn && hasQueue && state.returnContext && typeof state.returnContext === "object"
                ? restore({...state.returnContext,version:2},records,folder,orderFiles,false) : null
        };
    }

    function snapshot(context){
        return {
            version:2,
            queue:[...context.queue],visibleQueue:[...context.visibleQueue],
            file:context.file,activeFolder:context.activeFolder,
            time:Math.max(0,Number(context.time) || 0),playing:context.playing === true,
            repeatEnabled:context.repeatEnabled === true,likesMode:context.likesMode === true,
            shuffleEnabled:context.shuffleEnabled === true,
            returnContext:context.returnContext || null,savedAt:Date.now()
        };
    }

    window.MusicPlaybackState = {restore,snapshot};
})();
