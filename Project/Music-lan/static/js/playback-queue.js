(function(){
    "use strict";

    function uniqueFiles(items){
        return [
            ...new Set(
                (Array.isArray(items) ? items : [])
                    .map(item => String(item || ""))
                    .filter(Boolean)
            )
        ];
    }

    function shuffleFiles(files){
        const result = [...files];
        for(let i=result.length-1;i>0;i--){
            const j = Math.floor(Math.random()*(i+1));
            [result[i],result[j]] = [result[j],result[i]];
        }
        return result;
    }

    function automaticQueue(files,selectedFile,recordsByFile){
        const selected = String(selectedFile || "");
        const records = recordsByFile && typeof recordsByFile.get === "function"
            ? recordsByFile
            : new Map();

        return uniqueFiles(files).filter(file => {
            const record = records.get(file) || {};
            return record.blacklisted !== true || file === selected;
        });
    }

    function likedRecords(payload){
        const records = Array.isArray(payload && payload.tracks)
            ? payload.tracks
            : [];
        const result = [];
        const seen = new Set();

        for(const record of records){
            const trackId = String(record && record.track_id || "");
            const file = String(record && record.file || "");
            if(!trackId || !file || seen.has(trackId)){
                continue;
            }
            seen.add(trackId);
            result.push({...record,track_id:trackId,file});
        }

        return result;
    }

    function likedPlaybackSelection(files,currentFile){
        const queue = uniqueFiles(files);
        const currentIndex = queue.indexOf(String(currentFile || ""));

        return {
            queue,
            index:currentIndex >= 0 ? currentIndex : 0,
            keepCurrent:currentIndex >= 0
        };
    }

    function normalizePlaybackContext(context = {}){
        const queue = uniqueFiles(context.queue);
        const requestedFile = String(context.currentFile || "");
        const requestedIndex = Number(context.currentIndex);
        let currentIndex = Number.isInteger(requestedIndex)
            ? Math.max(0,Math.min(requestedIndex,Math.max(0,queue.length - 1)))
            : 0;

        if(requestedFile && queue.includes(requestedFile)){
            currentIndex = queue.indexOf(requestedFile);
        }

        return {
            queue,
            currentFile:queue[currentIndex] || requestedFile,
            currentTrackId:String(context.currentTrackId || ""),
            currentIndex,
            activeFolder:String(context.activeFolder || ""),
            shuffleEnabled:context.shuffleEnabled === true,
            repeatEnabled:context.repeatEnabled === true,
            position:Math.max(0,Number(context.position) || 0),
            isPlaying:context.isPlaying === true
        };
    }

    function copyPlaybackContext(context){
        return context
            ? {...context,queue:[...context.queue]}
            : null;
    }

    function createTemporaryPlaybackMode(){
        let savedContext = null;

        return {
            capture(context){
                if(!savedContext){
                    savedContext = normalizePlaybackContext(context);
                }
                return copyPlaybackContext(savedContext);
            },
            peek(){
                return copyPlaybackContext(savedContext);
            },
            release(){
                const context = copyPlaybackContext(savedContext);
                savedContext = null;
                return context;
            }
        };
    }

    async function commitAfterSuccess(action,commit){
        const result = await action();
        commit(result);
        return result;
    }

    window.MusicPlaybackQueuePolicy = {
        automaticQueue,
        shuffleFiles,
        likedRecords,
        likedPlaybackSelection,
        createTemporaryPlaybackMode,
        commitAfterSuccess
    };
})();
