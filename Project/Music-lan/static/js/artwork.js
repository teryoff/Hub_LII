(function(){
    "use strict";

    const trackFallback = "/static/icons/icon/music-placeholder.png";
    const artworkVersion = Date.now().toString(36);
    const decodedTracks = new Map();
    let upcoming = null;

    function apiUrl(path,key,value){
        const url = new URL(path,window.location.origin);
        url.searchParams.set(key,String(value || ""));
        url.searchParams.set("v",artworkVersion);
        return url.href;
    }

    function trackArtworkUrl(file){
        return file
            ? apiUrl("/api/track-artwork","track",file)
            : trackFallback;
    }

    function preloadTrack(file,priority = "low"){
        const source = new URL(trackArtworkUrl(file),window.location.origin).href;
        const cached = decodedTracks.get(source);
        if(cached && (!cached.retryAt || cached.retryAt > Date.now())){
            if(priority === "high") cached.image.fetchPriority = priority;
            decodedTracks.delete(source);
            decodedTracks.set(source,cached);
            return cached.ready;
        }

        const image = new Image();
        image.fetchPriority = priority;
        image.decoding = "async";
        image.src = source;
        const entry = {image,ready:null};
        entry.ready = image.decode().then(() => ({source,image}),() => {
            entry.retryAt = Date.now() + 5000;
            return file ? preloadTrack("",priority) : {source,image:null};
        });
        decodedTracks.delete(source);
        decodedTracks.set(source,entry);
        if(decodedTracks.size > 6) decodedTracks.delete(decodedTracks.keys().next().value);
        return entry.ready;
    }

    function preloadNext(current,file){
        if(upcoming?.current === current && upcoming.file === file && (!upcoming.retryAt || Date.now() < upcoming.retryAt)) return;
        const plan = upcoming = {current,file};
        if(!file) {
            window.dispatchEvent(new CustomEvent('musiclan:next-artwork',{detail:plan}));
            return;
        }
        preloadTrack(file).then(({source,image}) => {
            if(upcoming === plan) {
                if(source !== trackArtworkUrl(file)) plan.retryAt = Date.now() + 5000;
                window.dispatchEvent(new CustomEvent('musiclan:next-artwork',{detail:{...plan,image}}));
            }
        });
    }

    window.MusicArtwork = {
        trackFallback:trackFallback,
        trackUrl:trackArtworkUrl,
        preloadTrack,
        preloadNext
    };
})();
