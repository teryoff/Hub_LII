let currentTrack = 0;
let wakeLock = null;
let playbackWanted = false;
let sourceChangeInProgress = false;
let lastMediaSessionKey = "";
let lastMediaPositionUpdate = 0;
let lastStateSaveAt = 0;
let restoringPlayerState = false;
let pendingTrackSelections = 0;
let trackSelectionRevision = 0;
let connectController = false;
const activeFolderStateKey =
    "musiclan.activeFolder";
const playerStateKey =
    "musiclan.playerState";
const shuffleStateKey =
    "musiclan.shuffleMode";
const trackMeta = new Map(
    allTracks.map(
        track => [
            track.file,
            track
        ]
    )
);
const queuePolicy = window.MusicPlaybackQueuePolicy;
const savedPlaybackState = readPlayerState();
const likedTrackRecordsByFile = new Map();
const pendingTrackTitles = new Set();
let activeFolder = "";
let queueTracks = [...tracks];

function replaceQueueTracks(files){

    queueTracks = [
        ...(
            Array.isArray(files)
                ? files
                : []
        )
    ];

    window.MusicConnect?.localChanged();
    return queueTracks;

}

function preloadNextTrackArtwork(file,queue,confirmedNext=""){
    if(!file || (!queue.length && !confirmedNext)) return;
    const current=queue.indexOf(file);
    const next=confirmedNext || queue[(current+1)%queue.length];
    window.MusicArtwork?.preloadNext(file,next && next!==file ? next : "");
}

function registerPlaybackTrackRecords(records){

    for(const record of Array.isArray(records) ? records : []){

        const file = String(record && record.file || "");
        const trackId = String(record && record.track_id || "");

        if(!file || !trackId){
            continue;
        }

        trackMeta.set(file,record);
        likedTrackRecordsByFile.set(file,record);

    }

    if(
        mobilePlaybackSession &&
        typeof mobilePlaybackSession.registerTrackRecords === "function"
    ){

        mobilePlaybackSession.registerTrackRecords(records);

    }

}

function playbackQueueEntries(files){

    if(!likesMode){
        return files;
    }

    return files.map(file => {
        const record = likedTrackRecordsByFile.get(String(file || ""));
        return String(record && record.track_id || file || "");
    });

}

function setTrackBlacklisted(file,blacklisted){

    const record = trackMeta.get(String(file || ""));
    if(record){
        record.blacklisted = blacklisted === true;
    }

}

function setMarqueeText(element,text){

    if(
        !element
    ) return;

    let content =
        element.querySelector(
            ".track-marquee-text"
        );

    if(
        !content
    ){

        content =
            document.createElement(
                "span"
            );

        content.className =
            "track-marquee-text";

        element.replaceChildren(
            content
        );

    }

    content.textContent =
        String(
            text || ""
        );

    element.dataset.marqueeText =
        "true";

    element.classList.remove(
        "is-marquee"
    );

    requestAnimationFrame(
        () => {

            const distance =
                Math.max(
                    0,
                    content.scrollWidth -
                    element.clientWidth
                );

            if(
                distance <= 2
            ) return;

            element.style.setProperty(
                "--marquee-distance",
                `${distance}px`
            );

            element.style.setProperty(
                "--marquee-duration",
                `${Math.max(7,distance / 34)}s`
            );

            element.classList.add(
                "is-marquee"
            );

        }
    );

}

function setCurrentTrackTitle(text){

    setMarqueeText(
        document.getElementById(
            "trackName"
        ),
        text
    );

}

window.MusicSetMarqueeText =
    setMarqueeText;

window.addEventListener(
    "resize",
    () => {

        document.querySelectorAll(
            "[data-marquee-text]"
        ).forEach(
            element =>
                setMarqueeText(
                    element,
                    element.textContent
                )
        );

    },
    {
        passive:true
    }
);

try{

    activeFolder = String(
        localStorage.getItem(
            activeFolderStateKey
        ) ||
        ""
    );

}catch(err){

    activeFolder = "";

}

if(
    activeFolder &&
    !allTracks.some(track => String(track.file || "").startsWith(`${activeFolder}/`))
){

    activeFolder = "";

}

function shuffledCopy(items){

    const result = [
        ...items
    ];

    for(
        let index = result.length - 1;
        index > 0;
        index--
    ){

        const target = Math.floor(
            Math.random() * (
                index + 1
            )
        );

        [
            result[index],
            result[target]
        ] = [
            result[target],
            result[index]
        ];

    }

    return result;

}

const trackOrderCollator = new Intl.Collator(
    undefined,
    {
        numeric:true,
        sensitivity:"base"
    }
);
const baseTrackOrder = [
    ...new Set(
        allTracks
            .map(track => String(track.file || ""))
            .filter(Boolean)
    )
].sort(
    (left,right) => trackOrderCollator.compare(
        left.replace(/\\/g,"/"),
        right.replace(/\\/g,"/")
    )
);
const availableTrackFiles = new Set(
    baseTrackOrder
);
let shuffleMode = false;
let shuffledTrackRank = new Map();

try{
    shuffleMode = localStorage.getItem(
        shuffleStateKey
    ) === "true";
    if(savedPlaybackState?.version === 2){
        shuffleMode = savedPlaybackState.shuffleEnabled === true;
    }
}catch(err){
    shuffleMode = false;
}

window.MusicPlayerShuffleEnabled = () => shuffleMode;

function rebuildShuffledTrackRank(){
    shuffledTrackRank = new Map(
        shuffledCopy(baseTrackOrder).map(
            (file,index) => [file,index]
        )
    );
}

function orderTrackFiles(items){
    const uniqueFiles = [
        ...new Set(
            (Array.isArray(items) ? items : [])
                .map(file => String(file || ""))
                .filter(Boolean)
        )
    ];

    if(shuffleMode){
        return uniqueFiles.sort(
            (left,right) => {
                const leftRank = shuffledTrackRank.has(left)
                    ? shuffledTrackRank.get(left)
                    : Number.MAX_SAFE_INTEGER;
                const rightRank = shuffledTrackRank.has(right)
                    ? shuffledTrackRank.get(right)
                    : Number.MAX_SAFE_INTEGER;

                if(leftRank !== rightRank){
                    return leftRank - rightRank;
                }

                return trackOrderCollator.compare(left,right);
            }
        );
    }

    return uniqueFiles;
}

function canonicalTrackFiles(items){
    return [
        ...new Set(
            (Array.isArray(items) ? items : [])
                .map(file => String(file || ""))
                .filter(Boolean)
        )
    ].sort(
        (left,right) => trackOrderCollator.compare(
            left.replace(/\\/g,"/"),
            right.replace(/\\/g,"/")
        )
    );
}

function publishClientTrackOrder(){
    window.MusicPlayerSessionOrder = orderTrackFiles(
        baseTrackOrder
    );
}

if(shuffleMode){
    rebuildShuffledTrackRank();
}

publishClientTrackOrder();
window.MusicOrderTrackFiles = items => orderTrackFiles(items);

const restoredPlaybackState = window.MusicPlaybackState.restore(
    savedPlaybackState,trackMeta,activeFolder,
    files => orderTrackFiles(canonicalTrackFiles(files))
);
activeFolder = restoredPlaybackState.activeFolder;

tracks.length = 0;
tracks.push(
    ...restoredPlaybackState.queue
);

const stolenYandexTitle =
    "\u{1F921}\u0421\u041F\u0418\u0417\u0416\u0415\u041D\u041E \u0421 \u042F\u041D\u0414\u0415\u041A\u0421\u0410\u{1F921}";

function getTrackFileStem(file){

    return String(
        file || ""
    )
    .split("/")
    .pop()
    .replace(
        /\.[^/.]+$/,
        ""
    );

}

function getTrackTitle(file){

    if(
        !file
    ){

        return "NO TRACKS FOUND";

    }

    const fileStem =
        getTrackFileStem(
            file
        );

    if(
        /^\d+$/.test(
            fileStem.trim()
        )
    ){

        return stolenYandexTitle;

    }

    const meta =
        trackMeta.get(
            file
        );

    if(
        meta &&
        meta.name
    ){

        return meta.name;

    }

    return fileStem;

}

async function ensureTrackTitles(files){

    const missing = [
        ...new Set(
            files.filter(
                file => {

                    const meta =
                        trackMeta.get(
                            file
                        );

                    return (
                        file &&
                        meta &&
                        meta.metadataLoaded !== true &&
                        !pendingTrackTitles.has(
                            file
                        )
                    );

                }
            )
        )
    ].slice(
        0,
        64
    );

    if(
        missing.length === 0
    ){

        return false;

    }

    missing.forEach(
        file => pendingTrackTitles.add(
            file
        )
    );

    let changed = false;

    try{

        const response = await fetch(
            "/api/track-titles",
            {
                method:"POST",
                headers:{
                    "Content-Type":"application/json"
                },
                body:JSON.stringify({
                    files:missing
                })
            }
        );

        if(
            !response.ok
        ){

            return false;

        }

        const payload =
            await response.json();

        const titles =
            payload &&
            payload.titles &&
            typeof payload.titles === "object"
                ? payload.titles
                : {};

        const metadata =
            payload &&
            payload.metadata &&
            typeof payload.metadata === "object"
                ? payload.metadata
                : {};

        Object.entries(
            metadata
        ).forEach(
            ([file,nextMeta]) => {

                const meta =
                    trackMeta.get(file);

                if(
                    !meta ||
                    !nextMeta ||
                    typeof nextMeta !== "object"
                ){
                    return;
                }

                for(const key of ['metadata','context','file_size','modified_ns']){
                    if(Object.hasOwn(nextMeta,key)) meta[key] = nextMeta[key];
                }
                if(
                    typeof nextMeta.name === "string" &&
                    nextMeta.name
                ){
                    meta.name = nextMeta.name;
                }

                meta.duration = Math.max(
                    0,
                    Number(nextMeta.duration) || 0
                );
                meta.metadataLoaded = true;
                changed = true;

            }
        );

        Object.entries(
            titles
        ).forEach(
            ([file,title]) => {

                const meta =
                    trackMeta.get(
                        file
                    );

                if(
                    meta &&
                    typeof title === "string" &&
                    title
                ){

                    meta.name = title;
                    meta.metadataLoaded = true;
                    changed = true;

                }

            }
        );

    }catch(err){

        console.log(
            "TRACK TITLES ERROR:",
            err
        );

    }finally{

        missing.forEach(
            file => pendingTrackTitles.delete(
                file
            )
        );

    }

    if(changed){

        window.dispatchEvent(
            new CustomEvent(
                "musiclan:titles-updated",
                {
                    detail:{
                        files:missing
                    }
                }
            )
        );

    }

    return changed;

}

function refreshCurrentTrackTitle(file){

    ensureTrackTitles([
        file
    ]).then(
        changed => {

            if(
                changed &&
                tracks[currentTrack] === file
            ){

                setCurrentTrackTitle(
                    getTrackTitle(
                        file
                    )
                );

                updateMediaSession();
                const meta =
                    trackMeta.get(file) || {};

                if(
                    useSessionPlayback &&
                    mobilePlaybackState &&
                    mobilePlaybackState.file === file
                ){
                    mobilePlaybackState.duration =
                        Number(meta.duration) ||
                        Number(mobilePlaybackState.duration) ||
                        0;
                    updatePlaybackTimeline();
                }

            }

        }
    );

}

window.MusicTrackTitles = {
    ensure:ensureTrackTitles,
    title:getTrackTitle
};

function visibleTracksForFolder(folder){

    const normalizedFolder = String(
        folder || ""
    )
        .replace(/\\/g,"/")
        .replace(/^\/+|\/+$/g,"");

    return orderTrackFiles(baseTrackOrder)
        .filter(
            file =>
                !normalizedFolder ||
                String(file || "") === normalizedFolder ||
                String(file || "").startsWith(
                    `${normalizedFolder}/`
                )
        );

}

function tracksForFolder(folder){

    return queuePolicy.automaticQueue(
        visibleTracksForFolder(folder),
        "",
        trackMeta
    );

}

function playLibrarySelection(files,selectedFile,folder,{keepOrder=false}={}){

    const visibleQueue = [
            ...new Set(
                Array.isArray(files)
                    ? files
                    : []
            )
        ].filter(
            file => availableTrackFiles.has(file)
        );
    const requestedFile = String(selectedFile || "");
    const automaticQueue = queuePolicy.automaticQueue(
        visibleQueue,
        requestedFile,
        trackMeta
    );
    const selectedQueue = shuffleMode && !keepOrder
        ? orderTrackFiles(automaticQueue)
        : automaticQueue;

    if(!selectedQueue.length){
        return false;
    }

    const effectiveFile = String(
        requestedFile || selectedQueue[0]
    );

    const selectedIndex = Math.max(
        0,
        selectedQueue.indexOf(
            effectiveFile
        )
    );
    const start = (settled=false) => startLibraryQueue(selectedQueue,selectedIndex,folder,settled);
    return window.MusicConnect?.control({
        kind:'selection',files:selectedQueue,file:selectedQueue[selectedIndex],folder:String(folder || "")
    },() => start(true)) ?? start();
}

function startLibraryQueue(selectedQueue,selectedIndex,folder,settled){
    activeFolder = String(
        folder ||
        (
            trackMeta.get(
                selectedQueue[selectedIndex]
            ) || {}
        ).folder ||
        ""
    );

    try{
        localStorage.setItem(
            activeFolderStateKey,
            activeFolder
        );
    }catch(err){
        console.log(
            "FOLDER STATE ERROR:",
            err
        );
    }

    likesPlaybackContext.release();
    likesMode = false;

    replaceQueueTracks(
        selectedQueue
    );

    return loadTrack(selectedIndex,{queue:selectedQueue,sessionOptions:{settled}});

}

async function restoreSelectionMetadata(files){
    const missing = files.filter(file => !availableTrackFiles.has(file));
    for(let offset=0; offset<missing.length; offset+=64){
        const batch = missing.slice(offset,offset+64);
        const response = await fetch('/api/track-titles',{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({files:batch})
        });
        if(!response.ok) return false;
        const {metadata} = await response.json();
        const records = batch.map(file => metadata?.[file]);
        if(records.some((record,index) => !record?.track_id || record.file !== batch[index])) return false;
        registerPlaybackTrackRecords(records);
        batch.forEach(file => availableTrackFiles.add(file));
    }
    return true;
}

function artistMixFiles(){
    const root = String(window.MusicLibraryRoutes.roots.artists || "").replace(/\\/g,"/").replace(/^\/+|\/+$/g,"");
    if(!root) return [];
    const prefix = root.toLocaleLowerCase() + "/";
    return queuePolicy.automaticQueue(
        [...availableTrackFiles].filter(file => file.toLocaleLowerCase().startsWith(prefix)),
        "",trackMeta
    );
}

function playArtistMix(selectedFile){
    const files = artistMixFiles();
    if(!files.length || selectedFile && !files.includes(selectedFile)) return false;
    const order = queuePolicy.shuffleFiles(files.filter(file => file !== selectedFile));
    if(selectedFile) order.unshift(selectedFile);
    if(!shuffleMode) setShuffleModeState(true);
    return playLibrarySelection(order,order[0],window.MusicLibraryRoutes.roots.artists,{keepOrder:true});
}

function currentPlayingTrackFile(){
    if(
        typeof mobilePlaybackState !== "undefined" &&
        mobilePlaybackState &&
        mobilePlaybackState.file
    ){
        return String(mobilePlaybackState.file);
    }

    if(
        typeof audio !== "undefined" &&
        audio.dataset.trackFile
    ){
        return String(audio.dataset.trackFile);
    }

    return String(tracks[currentTrack] || "");
}

function displayedPlayingTrackFile(localFile = currentPlayingTrackFile()){
    return connectController ? window.MusicConnect?.displayState()?.file || "" : localFile;
}

function publishPlayingTrackChange(file){
    file = displayedPlayingTrackFile(file);
    window.dispatchEvent(
        new CustomEvent(
            "musiclan:playing-track-change",
            {
                detail:{
                    file:String(file || "")
                }
            }
        )
    );
}

window.MusicPlayerLibrary = {
    queueFiles:() => [...(window.MusicConnect?.displayQueue() ?? queueTracks)],
    trackRecord:file => trackMeta.get(file),
    describe:async file => {
        await ensureTrackTitles([file]);
        return trackMeta.get(file) || {};
    },
    artistMixFiles,
    playArtistMix,
    describeTracks:async files => {
        await ensureTrackTitles(files);
        return files.map(file => trackMeta.get(file) || {file});
    },
    playQueueTrack:file => {
        const local = (settled=false) => loadTrack(queueTracks.indexOf(file),{queue:[...queueTracks],sessionOptions:{settled}});
        return window.MusicConnect?.control({kind:'select',file},() => local(true)) ?? local();
    },
    toggleTrackLike,
    tracksForFolder:folder => [
        ...visibleTracksForFolder(
            String(folder || "")
        )
    ],
    activeFolder:() => activeFolder,
    currentFile:() => displayedPlayingTrackFile(),
    playPath:folder => {
        const normalizedFolder = String(folder || "");
        const files = visibleTracksForFolder(normalizedFolder);
        return playLibrarySelection(
            files,
            "",
            normalizedFolder
        );
    },
    playSelection:(files,selectedFile,folder) =>
        playLibrarySelection(
            files,
            selectedFile,
            folder
        )
};

function stageFolderPlaybackQueue(nextQueue){

    const currentFile =
        tracks[currentTrack] || "";

    const selectedQueue = [
        ...nextQueue
    ];

    replaceQueueTracks(
        selectedQueue
    );
    preloadNextTrackArtwork(currentFile,selectedQueue);

    const currentIndex =
        selectedQueue.indexOf(currentFile);

    tracks.length = 0;

    if(currentIndex >= 0){

        tracks.push(
            ...selectedQueue
        );
        currentTrack = currentIndex;

    }else{

        if(currentFile){

            tracks.push(currentFile);

        }

        tracks.push(
            ...selectedQueue
        );
        currentTrack = 0;

    }

    if(
        useSessionPlayback &&
        mobilePlaybackSession
    ){

        return sendMobilePlaybackControl(
            mobilePlaybackSession.queueAfterCurrent(
                playbackQueueEntries(selectedQueue),
                currentIndex >= 0
                    ? currentIndex
                    : 0
            ),
            "QUEUE AFTER CURRENT"
        );

    }

    return Promise.resolve(null);

}

function loadAdjacentTrack(step,{local=false,settled=false}={}){

    const direction = step < 0 ? -1 : 1;
    if(!local){
        const handled = window.MusicConnect?.control({kind:'step',step:direction},
            () => loadAdjacentTrack(direction,{local:true,settled:true}));
        if(handled) return handled;
    }
    const currentFile = tracks[currentTrack] || "";
    const selectedQueue =
        queueTracks;

    if(!selectedQueue.length) return false;
    const index = selectedQueue.indexOf(currentFile);
    return loadTrack(index < 0 ? (direction < 0 ? selectedQueue.length - 1 : 0)
        : index + direction,{queue:selectedQueue,direction,sessionOptions:{settled}});

}

function readPlayerState(){

    try{

        return JSON.parse(
            localStorage.getItem(
                playerStateKey
            ) ||
            "{}"
        );

    }catch(err){

        return {};

    }

}

function savePlayerState(force = false){

    if(connectController || restoringPlayerState || pendingTrackSelections) return;

    if(
        !tracks.length ||
        !tracks[currentTrack]
    ){

        return;

    }

    const now =
        Date.now();

    if(
        !force &&
        now - lastStateSaveAt < 1500
    ){

        return;

    }

    lastStateSaveAt =
        now;

    try{

        localStorage.setItem(
            playerStateKey,
            JSON.stringify(
                window.MusicPlaybackState.snapshot({
                    queue:tracks,
                    visibleQueue:queueTracks,
                    file:tracks[currentTrack],
                    activeFolder,
                    time:getPlaybackPosition(),
                    playing:
                        playbackWanted,
                    shuffleEnabled:shuffleMode,
                    repeatEnabled:repeatMode,
                    likesMode,
                    returnContext:savedLikesPlaybackState()
                })
            )
        );

    }catch(err){

        console.log(
            "PLAYER STATE ERROR:",
            err
        );

    }

}

function syncFirstTrack(){

    replaceQueueTracks(
        tracks
    );
    currentTrack = 0;

    if(
        tracks.length === 0
    ){

        clearLoadedTrack();
        setCurrentTrackTitle(
            "NO TRACKS FOUND"
        );

        return;

    }

    setCurrentTrackTitle(
        getTrackTitle(
            tracks[0]
        )
    );

    refreshCurrentTrackTitle(
        tracks[0]
    );

    setAudioSource(
        tracks[0],
        false
    ).catch(reportInitialPlaybackError);

}

function reportInitialPlaybackError(error){
    if(error?.name !== 'AbortError') console.error('PLAYBACK INIT ERROR:',error);
}

function restoreInitialTrack(){

    if(!savedPlaybackState || typeof savedPlaybackState.file !== "string" || !savedPlaybackState.file){
        syncFirstTrack();
        return;
    }

    const state = restoredPlaybackState;

    const savedFile =
        typeof state.file === "string"
            ? state.file
            : "";

    const savedIndex =
        savedFile
            ? tracks.indexOf(
                savedFile
            )
            : -1;

    if(
        savedIndex < 0
    ){

        syncFirstTrack();

        return;

    }

    restoringPlayerState =
        true;

    currentTrack =
        savedIndex;

    setCurrentTrackTitle(
        getTrackTitle(
            tracks[savedIndex]
        )
    );

    refreshCurrentTrackTitle(
        tracks[savedIndex]
    );

    updateMediaSession();

    setAudioSource(
        tracks[savedIndex],
        state.playing === true,
        Number(
            state.time
        ) || 0,
        tracks,savedIndex,
        {
            restoreFromBookmark:false,
            restoringPlayback:true,
            repeatMode:likesMode && !repeatMode ? "all" : repeatMode ? "one" : "off"
        }
    ).catch(reportInitialPlaybackError).finally(
        () => {
            restoringPlayerState = false;
            savePlayerState(
                true
            );
        }
    );

}

async function enableWakeLock(){

    try{

        if(
            "wakeLock" in navigator
        ){

            wakeLock =
                await navigator.wakeLock.request(
                    "screen"
                );

        }

    }catch(err){

        console.log(
            "WAKE LOCK ERROR:",
            err
        );

    }

}

const audio =
    document.getElementById(
        "audioPlayer"
    );

audio.volume = 1;

const desktopVolumeStateKey =
    "musiclan.desktopVolume";
const mobileVolumeQuery =
    window.matchMedia(
        "(max-width: 768px)"
    );
const mobileAudioDevice =
    navigator.userAgentData?.mobile === true ||
    /Android|iPhone|iPad|iPod/i.test(
        navigator.userAgent || ""
    ) ||
    (
        navigator.platform === "MacIntel" &&
        navigator.maxTouchPoints > 1
    );
const useNativeMobileAudio =
    mobileAudioDevice;
const useSessionPlayback = Boolean(
    window.MusicPlaybackSession ||
    window.MusicMobilePlaybackSession
);
let desktopVolume = 1;
let mobilePlaybackSession = null;
let mobilePlaybackState = null;
const playbackTimeline =
    useSessionPlayback && window.MusicTrackTimeline
        ? new window.MusicTrackTimeline({now:() => Number.isFinite(audio.currentTime) ? audio.currentTime*1000 : 0})
        : null;

function sendMobilePlaybackControl(promise,label){

    if(
        !promise ||
        typeof promise.catch !== "function"
    ){

        return Promise.resolve(null);

    }

    promise.catch(
        error => {
            console.log(`MOBILE SESSION ${label} ERROR:`,error);
            if(error?.name !== 'AbortError') ProjectNotice.error('Не удалось выполнить команду плеера',{key:'music-control'});
        }
    );

    return promise;

}

function getPlaybackDuration(){

    if(
        useSessionPlayback &&
        playbackTimeline
    ){

        return playbackTimeline.snapshot().duration;

    }

    return Number.isFinite(audio.duration)
        ? audio.duration
        : 0;

}

function getPlaybackPosition(){

    if(
        useSessionPlayback &&
        playbackTimeline
    ){

        return playbackTimeline.snapshot().position;

    }

    return Number.isFinite(audio.currentTime)
        ? audio.currentTime
        : 0;

}

function setTrackLocalPaused(paused){

    if(playbackTimeline){
        updatePlaybackTimeline(
            playbackTimeline.setPaused(paused)
        );
    }
    window.MusicConnect?.localChanged();

}

function seekTrackLocalPosition(position){

    if(playbackTimeline){
        updatePlaybackTimeline(
            playbackTimeline.seek(position)
        );
    }

}

function setTrackLocalBuffering(buffering){
    if(playbackTimeline) updatePlaybackTimeline(playbackTimeline.setBuffering(buffering));
    window.MusicConnect?.localChanged();
}

function applyMobilePlaybackState(state){

    if(
        !useSessionPlayback ||
        !state
    ){

        return;

    }

    const previousFile =
        mobilePlaybackState
            ? mobilePlaybackState.file
            : "";
    const previousStream = mobilePlaybackState?.stream_revision;

    mobilePlaybackState = state;
    if(typeof state.repeat_mode === 'string'){
        repeatMode = state.repeat_mode === 'one';
        updateRepeatButton();
    }
    const timelineState = playbackTimeline
        ? playbackTimeline.applyState(state)
        : null;
    playbackWanted = state.paused !== true;

    let trackIndex = tracks.indexOf(
        state.file
    );

    const selectedPlaybackQueue =
        queueTracks;

    if(
        previousFile !== state.file &&
        selectedPlaybackQueue.includes(state.file) &&
        !selectedPlaybackQueue.includes(previousFile)
    ){

        tracks.length = 0;
        tracks.push(
            ...selectedPlaybackQueue
        );
        replaceQueueTracks(
            selectedPlaybackQueue
        );
        trackIndex = tracks.indexOf(
            state.file
        );

    }

    if(trackIndex >= 0){

        currentTrack = trackIndex;

        if(previousFile !== state.file){

            audio.dataset.trackFile = state.file;
            publishPlayingTrackChange(state.file);

            setCurrentTrackTitle(
                getTrackTitle(state.file)
            );
            refreshCurrentTrackTitle(
                state.file
            );
            updateMediaSession(
                trackIndex,
                playbackWanted
            );
            
            savePlayerState(true);

        }

    }

    const nextId = state.window?.[0] === state.track_id ? state.window[1] : null;
    const nextFile = nextId ? mobilePlaybackSession?.recordById(nextId)?.file : "";
    preloadNextTrackArtwork(state.file,selectedPlaybackQueue,nextFile);

    if(durationEl){

        durationEl.textContent =
            formatTime(
                getPlaybackDuration()
            );

    }

    updatePlaybackTimeline(timelineState);
    window.MusicConnect?.localChanged(previousFile !== state.file || previousStream !== state.stream_revision);

}

async function setMobileAudioTrack(
    file,
    shouldPlay,
    startTime = 0,
    playbackQueue = tracks,
    playbackIndex = playbackQueue.indexOf(file),
    sessionOptions = {}
){

    const PlaybackSessionController =
        window.MusicPlaybackSession ||
        window.MusicMobilePlaybackSession;

    if(!PlaybackSessionController){

        throw new Error(
            "mobile playback controller is unavailable"
        );

    }

    const sessionQueue = playbackQueueEntries(playbackQueue);

    if(!mobilePlaybackSession){

        mobilePlaybackSession =
            new PlaybackSessionController(
                audio,
                applyMobilePlaybackState,
                {localState:() => playbackTimeline?.snapshot()}
            );

        mobilePlaybackSession.registerTrackRecords(
            [...likedTrackRecordsByFile.values()]
        );

        if(sessionOptions.restoringPlayback) ensureAudibleAudioOutput();
        await mobilePlaybackSession.initialize(
            sessionQueue,
            Math.max(0,playbackIndex),
            shouldPlay,
            startTime,
            mobilePlaybackState
                ? {...sessionOptions,repeatMode:sessionOptions.repeatMode ?? (repeatMode ? 'one' : likesMode ? 'all' : 'off')}
                : sessionOptions
        );
        if(connectController || sessionOptions.restoringPlayback) return;

    }else{

        sourceChangeInProgress = true;
        try{

            if(
                sessionOptions.restoreContext === true &&
                typeof mobilePlaybackSession.restoreContext === "function"
            ){

                await mobilePlaybackSession.restoreContext(
                    sessionQueue,
                    Math.max(0,playbackIndex),
                    startTime,
                    sessionOptions
                );

            }else{

                await mobilePlaybackSession.select(
                    sessionQueue,
                    Math.max(0,playbackIndex),
                    startTime,
                    {playing:sessionOptions.settled ? shouldPlay : undefined}
                );

            }

        }catch(error){

            sourceChangeInProgress = false;
            throw error;

        }

    }

    if(connectController) return;
    playbackWanted = shouldPlay === true;
    audio.autoplay = playbackWanted;
    ensureAudibleAudioOutput();

    if(sessionOptions.settled) return;

    if(shouldPlay){

        sendMobilePlaybackControl(
            mobilePlaybackSession.play(),
            "PLAY"
        );


    }else{

        sourceChangeInProgress = false;
        audio.pause();
        sendMobilePlaybackControl(
            mobilePlaybackSession.pause(),
            "PAUSE"
        );

    }

}

try{

    const savedValue = localStorage.getItem(desktopVolumeStateKey);
    const savedVolume = Number(savedValue);

    if(savedValue !== null && Number.isFinite(savedVolume)){

        desktopVolume = Math.max(
            0,
            Math.min(1, savedVolume)
        );

    }

}catch(err){

    desktopVolume = 1;

}

function ensureAudibleAudioOutput(){

    const nativeMobile = useNativeMobileAudio || mobileVolumeQuery.matches;
    audio.defaultMuted = false;
    audio.muted = !nativeMobile && audio.dataset.userMuted === 'true';
    audio.removeAttribute(
        "muted"
    );
    audio.volume =
        nativeMobile
            ? 1
            : desktopVolume;

}

function setMediaSessionPlaybackState(state){

    if(!("mediaSession" in navigator)){

        return;

    }

    try{

        navigator.mediaSession.playbackState = state;

    }catch(err){

        // В некоторых старых мобильных браузерах MediaSession реализована частично.

    }

}

function syncMediaSessionPosition(force = false){

    const playbackDuration =
        getPlaybackDuration();
    const playbackPosition =
        getPlaybackPosition();

    if(
        !("mediaSession" in navigator) ||
        typeof navigator.mediaSession.setPositionState !== "function" ||
        !Number.isFinite(playbackDuration) ||
        playbackDuration <= 0
    ){

        return;

    }

    const now = performance.now();

    if(
        !force &&
        now - lastMediaPositionUpdate < 1000
    ){

        return;

    }

    const position = Math.max(
        0,
        Math.min(
            playbackPosition,
            Math.max(0, playbackDuration - 0.001)
        )
    );

    try{

        navigator.mediaSession.setPositionState({
            duration:playbackDuration,
            playbackRate:audio.playbackRate || 1,
            position:position
        });

        lastMediaPositionUpdate = now;

    }catch(err){

        // Метаданные могут ещё меняться, когда подключается следующий файл.

    }

}

function clearLoadedTrack(){

    playbackWanted = false;
    sourceChangeInProgress = false;
    audio.autoplay = false;
    audio.pause();
    setMediaSessionPlaybackState(
        "paused"
    );

    if(useSessionPlayback){

        if(mobilePlaybackSession){

            sendMobilePlaybackControl(
                mobilePlaybackSession.pause(),
                "PAUSE"
            );

        }

        return;

    }

    audio.removeAttribute(
        "src"
    );

    audio.load();

}

async function setAudioSource(
    file,
    shouldPlay,
    startTime = 0,
    playbackQueue = tracks,
    playbackIndex = playbackQueue.indexOf(file),
    sessionOptions = {}
){

    if(connectController) return;
    if(
        !file
    ){

        clearLoadedTrack();

        return;

    }

    if(!useSessionPlayback){
        throw new Error("Music playback session controller is unavailable");
    }

    await setMobileAudioTrack(
        file,
        shouldPlay,
        startTime,
        playbackQueue,
        playbackIndex,
        sessionOptions
    );

}

const progress =
    document.getElementById(
        "progressFill"
    );

const progressBar =
    document.getElementById(
        "progressBar"
    );

if(audio){

    for(const event of ['loadstart','waiting','ended']){
        audio.addEventListener(event,() => setTrackLocalBuffering(true));
    }
    audio.addEventListener('stalled',() => {
        if(audio.readyState < 3 && playbackWanted){
            setTrackLocalBuffering(true);
            mobilePlaybackSession?.markInterrupted();
        }
    });

    audio.addEventListener(
        "timeupdate",
        () => {
            savePlayerState();
            syncMediaSessionPosition();

        }
    );

    audio.addEventListener(
        "play",
        () => {

            playbackWanted = true;
            audio.autoplay = true;
            setTrackLocalPaused(false);
            setMediaSessionPlaybackState(
                "playing"
            );

            setPlaybackUi(
                true
            );

            savePlayerState(
                true
            );

        }
    );

    audio.addEventListener(
        "pause",
        () => {

            if(
                sourceChangeInProgress &&
                playbackWanted
            ){

                setPlaybackUi(
                    true
                );
                setMediaSessionPlaybackState(
                    "playing"
                );
                return;

            }

            if(!playbackWanted){
                setTrackLocalPaused(true);
            }

            setMediaSessionPlaybackState(
                playbackWanted
                    ? "playing"
                    : "paused"
            );

            setPlaybackUi(
                playbackWanted
            );

            savePlayerState(
                true
            );

        }
    );

    audio.addEventListener(
        "playing",
        () => {
            setTrackLocalBuffering(false);
            ProjectNotice.clear('music-play');
            ProjectNotice.clear('music-audio');

            ensureAudibleAudioOutput();
            sourceChangeInProgress = false;
            playbackWanted = true;
            setTrackLocalPaused(false);
            setPlaybackUi(true);
            setMediaSessionPlaybackState("playing");

        }
    );

    audio.addEventListener(
        "error",
        () => {

            if(!audio.error || (mobilePlaybackSession?.pendingStream && !playbackWanted)) return;
            setTrackLocalBuffering(true);
            if(audio.error.code === 2 && mobilePlaybackSession){
                mobilePlaybackSession.markInterrupted();
                ProjectNotice.error('Соединение прервано',{key:'music-audio',passive:true});
                return;
            }

            sourceChangeInProgress = false;
            playbackWanted = false;
            audio.autoplay = false;
            setTrackLocalPaused(true);
            setPlaybackUi(false);
            setMediaSessionPlaybackState("paused");

            if(audio.error){
                ProjectNotice.error('Не удалось воспроизвести трек',{key:'music-audio'});

                console.log(
                    "AUDIO ERROR:",
                    audio.error.code
                );

            }

        }
    );

}

const playBtn =
    document.getElementById(
        "playBtn"
    );

function setPlaybackUi(isPlaying){

    isPlaying = window.MusicConnect?.displayState()?.playing ?? isPlaying;
    if(
        playBtn
    ){

        playBtn.classList.toggle('is-playing',isPlaying);
        playBtn.setAttribute('aria-label',isPlaying ? 'Пауза' : 'Воспроизвести');
        playBtn.title = isPlaying ? 'Пауза' : 'Воспроизвести';

    }

}

async function setLocalPlayback(playing,{settled=false} = {}){
    if(connectController) return false;
    playbackWanted = playing;
    setTrackLocalPaused(!playing);
    let action;
    if(playing){
        if(useSessionPlayback && mobilePlaybackSession){
            action = sendMobilePlaybackControl(mobilePlaybackSession.play(),"PLAY");
        }else if(tracks.length > 0){
            await setAudioSource(tracks[currentTrack],true,getPlaybackPosition(),tracks,currentTrack,
                {restoreFromBookmark:false});
        }
    }else{
        audio.autoplay = false;
        audio.pause();
        if(useSessionPlayback && mobilePlaybackSession){
            action = sendMobilePlaybackControl(mobilePlaybackSession.pause(),"PAUSE");
        }
        setMediaSessionPlaybackState("paused");
    }
    setPlaybackUi(playing);
    if(settled) await action;
    return true;
}

function playbackCommand(playing) {
    return window.MusicConnect?.control({kind:playing?'play':'pause'},
        () => setLocalPlayback(playing,{settled:true})) ?? setLocalPlayback(playing);
}

if(playBtn){
    playBtn.onclick = () => playbackCommand(!(window.MusicConnect?.displayState()?.playing ?? playbackWanted));
}

const currentTimeEl =
    document.getElementById(
        "currentTime"
    );

const durationEl =
    document.getElementById(
        "duration"
    );

function formatTime(sec){

    sec = Number.isFinite(Number(sec)) ? Math.max(0,Number(sec)) : 0;

    const m =
        Math.floor(sec / 60);

    const s =
        Math.floor(sec % 60);

    return (
        m +
        ":" +
        String(s)
        .padStart(2,"0")
    );

}

function updateMediaSession(
    trackIndex = currentTrack,
    forcePlaying = false
){

    if(tracks.length === 0){

        return;

    }

    const trackFile =
        tracks[trackIndex];

    if(!trackFile){

        return;

    }

    const title =
        getTrackTitle(
            trackFile
        );

    const artworkUrl =
        window.MusicArtwork
            ? window.MusicArtwork.trackUrl(trackFile)
            : "/static/icons/icon/music-placeholder.png";

    if(!("mediaSession" in navigator)){

        return;

    }

    const mediaSessionKey = [
        trackFile,
        title
    ].join("\n");

    const nextPlaybackState =
        forcePlaying || playbackWanted
            ? "playing"
            : "paused";

    if(mediaSessionKey === lastMediaSessionKey){

        setMediaSessionPlaybackState(
            nextPlaybackState
        );
        return;

    }

    lastMediaSessionKey = mediaSessionKey;

    navigator.mediaSession.metadata =
        new MediaMetadata({

            title:title,

            artist:"MUSICLAN",

            artwork:[
                {
                    src:new URL(
                        artworkUrl,
                        window.location.href
                    ).href
                }
            ]

        });

    setMediaSessionPlaybackState(
        nextPlaybackState
    );

}

function updatePlaybackTimeline(snapshot = null){

    const timeline = window.MusicConnect?.displayState() || snapshot || (
        playbackTimeline
            ? playbackTimeline.snapshot()
            : {
                position:getPlaybackPosition(),
                duration:getPlaybackDuration()
            }
    );
    const playbackDuration = Number(timeline.duration) || 0;
    const playbackPosition = Number(timeline.position) || 0;

    if(currentTimeEl && !progressBar?.classList.contains('is-seeking')){
        currentTimeEl.textContent =
            formatTime(playbackPosition);
    }

    if(durationEl){
        durationEl.textContent =
            formatTime(playbackDuration);
    }

    if(progress){
        const percent =
            playbackDuration > 0
                ? Math.max(
                    0,
                    Math.min(
                        100,
                        (
                            playbackPosition /
                            playbackDuration
                        ) * 100
                    )
                )
                : 0;

        progress.style.width =
            `${percent}%`;
    }

}

function runMobileTimeline(){

    if(!useSessionPlayback || !playbackTimeline){
        return;
    }

    playbackTimeline.start(updatePlaybackTimeline);

}

audio.addEventListener(
    "loadedmetadata",
    () => {

        durationEl.textContent =
            formatTime(
                getPlaybackDuration()
            );

        syncMediaSessionPosition(
            true
        );

    }
);

function seekPlayback(position, {local=false,settled=false} = {}){
    if(local && connectController) return false;
    if(!local){
        const handled = window.MusicConnect?.control({kind:'seek',position},
            () => seekPlayback(position,{local:true,settled:true}));
        if(handled) return handled;
    }
    const duration = getPlaybackDuration();
    if(!Number.isFinite(duration) || duration <= 0) return false;
    const target = Math.max(0,Math.min(position,duration));
    seekTrackLocalPosition(target);
    let action;
    if(useSessionPlayback && mobilePlaybackSession){
        action = sendMobilePlaybackControl(mobilePlaybackSession.seek(target),"SEEK");
    }
    window.MusicConnect?.localChanged(true);
    syncMediaSessionPosition(true);
    if(settled && action) return action.then(() => true);
    return true;
}

if(progressBar){

    progressBar.addEventListener(
        "click",
        (e) => {

            const rect =
                progressBar.getBoundingClientRect();

            const percent =
                (
                    e.clientX -
                    rect.left
                ) /
                rect.width;

            const duration = window.MusicConnect?.displayState()?.duration ?? getPlaybackDuration();
            seekPlayback(duration * Math.max(0,Math.min(1,percent)));

        }
    );

}

const repeatBtn =
    document.getElementById(
        "repeatBtn"
    );
const shuffleBtn =
    document.getElementById(
        "shuffleBtn"
    );

let repeatMode = restoredPlaybackState.repeatEnabled;

audio.loop = false;

function updateRepeatButton(){
    const enabled = window.MusicConnect?.displayState()?.repeat ?? repeatMode;
    repeatBtn.style.removeProperty('opacity');
    repeatBtn.setAttribute('aria-pressed',String(enabled));
    repeatBtn.title = enabled ? 'Отключить повтор трека' : 'Повторять трек';
}

updateRepeatButton();

function toggleTrackRepeat({settled=false} = {}){
    if(connectController) return false;
    repeatMode = !repeatMode;
    audio.loop = !useSessionPlayback && repeatMode;
    const session = mobilePlaybackSession;
    const mode = repeatMode ? 'one' : likesMode ? 'all' : 'off';
    const change = session?.setRepeatMode(mode);
    updateRepeatButton();
    if(settled && change){
        return change.then(() => {
            savePlayerState(true);
            return true;
        },error => {
            if(mobilePlaybackSession === session){
                repeatMode = session.state?.repeat_mode === 'one';
                updateRepeatButton();
                window.MusicConnect?.localChanged();
            }
            throw error;
        });
    }
    if(change) sendMobilePlaybackControl(change,"REPEAT");
    else window.MusicConnect?.localChanged();
    savePlayerState(true);
    return true;
}

repeatBtn.onclick = () => window.MusicConnect?.control({kind:'toggle_repeat'},
    () => toggleTrackRepeat({settled:true})) ?? toggleTrackRepeat();

function updateShuffleButton(){
    if(!shuffleBtn) return;

    shuffleBtn.setAttribute(
        "aria-pressed",
        String(shuffleMode)
    );
    shuffleBtn.style.removeProperty('opacity');
    shuffleBtn.title = shuffleMode ? 'Отключить случайный порядок' : 'Включить случайный порядок';
}

function setShuffleModeState(enabled){
    shuffleMode = Boolean(enabled);

    if(shuffleMode){
        rebuildShuffledTrackRank();
    }else{
        shuffledTrackRank.clear();
    }

    try{
        localStorage.setItem(
            shuffleStateKey,
            String(shuffleMode)
        );
    }catch(err){
        console.log(
            "SHUFFLE STATE ERROR:",
            err
        );
    }

    publishClientTrackOrder();

    updateShuffleButton();
    window.dispatchEvent(
        new CustomEvent(
            "musiclan:shuffle-change"
        )
    );
}

function applyShuffleMode(enabled){
    setShuffleModeState(enabled);

    const reorderedQueue = shuffleMode
        ? orderTrackFiles(tracks)
        : canonicalTrackFiles(tracks);

    if(reorderedQueue.length){
        stageFolderPlaybackQueue(
            reorderedQueue
        );
        replaceQueueTracks(
            reorderedQueue
        );

    }

    savePlayerState(true);
}

updateShuffleButton();

if(shuffleBtn){
    shuffleBtn.onclick = () =>
        applyShuffleMode(
            !shuffleMode
        );
}

async function loadTrack(index, options = {}){

    if(connectController) return false;
    const selectedQueue = Array.isArray(options.queue)
        ? [...options.queue]
        : [...tracks];

    if(selectedQueue.length === 0){

        syncFirstTrack();

        return;

    }

    if(index < 0)
        index = selectedQueue.length - 1;

    if(index >= selectedQueue.length)
        index = 0;

    const selectedFile = selectedQueue[index];
    window.dispatchEvent(new CustomEvent("musiclan:track-navigation",{
        detail:{file:selectedFile,direction:options.direction === -1 ? -1 : 1}
    }));
    window.MusicArtwork?.preloadTrack(selectedFile,"high");
    preloadNextTrackArtwork(selectedFile,selectedQueue);
    const shouldPlay = options.shouldPlay !== false;
    const selectionRevision = ++trackSelectionRevision;
    pendingTrackSelections += 1;

    try{
        await queuePolicy.commitAfterSuccess(
            () => setAudioSource(
                selectedFile,
                shouldPlay,
                Number(options.startTime) || 0,
                selectedQueue,
                index,
                options.sessionOptions || {}
            ),
            () => {
                if(selectionRevision !== trackSelectionRevision) return;
                tracks.length = 0;
                tracks.push(...selectedQueue);
                replaceQueueTracks(selectedQueue);
                currentTrack = index;
                
                setCurrentTrackTitle(getTrackTitle(selectedFile));
                refreshCurrentTrackTitle(selectedFile);
                updateMediaSession(index,true);
            }
        );
    }catch(error){
        if(error?.name === 'AbortError') return false;
        console.log("TRACK SELECT ERROR:",error);
        ProjectNotice.error('Не удалось открыть трек',{key:'music-select'});
        return false;
    }finally{
        pendingTrackSelections -= 1;
    }

    if(connectController || selectionRevision !== trackSelectionRevision) return false;

    audio.loop =
        useSessionPlayback
            ? false
            : repeatMode;

    setPlaybackUi(
        shouldPlay
    );

    savePlayerState(
        true
    );

    return true;

}

const nextBtn =
    document.getElementById(
        "nextBtn"
    );

const prevBtn =
    document.getElementById(
        "prevBtn"
    );

nextBtn.onclick = () => {

    loadAdjacentTrack(1);

};

if(
    "mediaSession" in navigator
){

    const setMediaAction = (action, handler) => {

        try{

            navigator.mediaSession.setActionHandler(
                action,
                handler
            );

        }catch(err){

            // Некоторые браузеры поддерживают только часть действий MediaSession.

        }

    };

    const seekMedia = position => seekPlayback(position);

    setMediaAction(
        "play",
        () => {
            if(window.MusicConnect?.control({kind:'play'}, () => setLocalPlayback(true,{settled:true}))) return;
            if(!mobilePlaybackSession) return setLocalPlayback(true);

            playbackWanted = true;
            audio.autoplay = true;
            setTrackLocalPaused(false);
            const playPromise =
                audio.play();
            setMediaSessionPlaybackState(
                "playing"
            );

            if(
                useSessionPlayback &&
                mobilePlaybackSession
            ){

                sendMobilePlaybackControl(
                    mobilePlaybackSession.play(),
                    "PLAY"
                );

            }

            playPromise.then(
                () => setMediaSessionPlaybackState(
                    "playing"
                )
            ).catch(
                err => console.log(
                    "MEDIA SESSION PLAY ERROR:",
                    err
                )
            );

            setPlaybackUi(
                true
            );

        }
    );

    setMediaAction(
        "pause",
        () => {
            if(window.MusicConnect?.control({kind:'pause'}, () => setLocalPlayback(false,{settled:true}))) return;

            playbackWanted = false;
            audio.autoplay = false;
            setTrackLocalPaused(true);

            audio.pause();

            if(
                useSessionPlayback &&
                mobilePlaybackSession
            ){

                sendMobilePlaybackControl(
                    mobilePlaybackSession.pause(),
                    "PAUSE"
                );

            }

            setMediaSessionPlaybackState(
                "paused"
            );

            setPlaybackUi(
                false
            );

        }
    );

    setMediaAction(
        "previoustrack",
        () => {

            loadAdjacentTrack(-1);

        }
    );

    setMediaAction(
        "nexttrack",
        () => {

            loadAdjacentTrack(1);

        }
    );

    setMediaAction(
        "seekbackward",
        (details) => seekMedia(
            (window.MusicConnect?.displayState()?.position ?? getPlaybackPosition()) -
            (Number(details.seekOffset) || 10)
        )
    );

    setMediaAction(
        "seekforward",
        (details) => seekMedia(
            (window.MusicConnect?.displayState()?.position ?? getPlaybackPosition()) +
            (Number(details.seekOffset) || 10)
        )
    );

    setMediaAction(
        "seekto",
        (details) => {

            const position = Number(details.seekTime);

            if(!Number.isFinite(position)){

                return;

            }

            seekMedia(position);

        }
    );

    setMediaAction(
        "stop",
        () => {
            if(window.MusicConnect?.control({kind:'pause'}, () => setLocalPlayback(false,{settled:true}))) return;

            playbackWanted = false;
            audio.autoplay = false;
            audio.pause();

            if(
                useSessionPlayback &&
                mobilePlaybackSession
            ){

                sendMobilePlaybackControl(
                    mobilePlaybackSession.pause(),
                    "PAUSE"
                );

            }

            setPlaybackUi(false);
            setMediaSessionPlaybackState("paused");

        }
    );

}

prevBtn.onclick = () => {

    loadAdjacentTrack(-1);

};

const dislikeBtn =
    document.getElementById(
        "dislikeBtn"
    );

const likeBtn =
    document.getElementById(
        "likeBtn"
    );

let likesMode = restoredPlaybackState.likesMode;
let trackMarkBusy = false;

async function changeTrackMark(action,file = currentPlayingTrackFile()){
    if(trackMarkBusy) return;
    const record = trackMeta.get(file);
    if(!file || !record?.track_id) return;
    return withTrackMarkLock(() => action(file,record));
}

async function withTrackMarkLock(action){
    if(trackMarkBusy) return;
    trackMarkBusy = true;
    likeBtn.disabled = true;
    dislikeBtn.disabled = true;

    try{
        await action();
    }catch(error){
        console.error("MusicLAN: не удалось сохранить оценку трека",error);
        ProjectNotice.error("Не удалось сохранить оценку трека",{key:"track-mark"});
    }finally{
        trackMarkBusy = false;
        likeBtn.disabled = false;
        dislikeBtn.disabled = false;

    }
}

function publishTrackLike(file,liked){
    window.dispatchEvent(new CustomEvent("musiclan:track-like-change",{
        detail:{file,liked}
    }));
}

async function refreshMarkedQueue(){
    if(likesMode){
        const response = await fetch("/api/likes",{cache:"no-store"});
        if(!response.ok) throw new Error(`HTTP ${response.status}`);
        const records = queuePolicy.likedRecords(await response.json());
        registerPlaybackTrackRecords(records);
        await stageFolderPlaybackQueue(records.map(record => record.file));
    }else{
        await stageFolderPlaybackQueue(queuePolicy.automaticQueue(queueTracks,"",trackMeta));
    }
    
}

const likesPlaybackContext =
    queuePolicy.createTemporaryPlaybackMode();

if(restoredPlaybackState.returnContext){
    const context = restoredPlaybackState.returnContext;
    likesPlaybackContext.capture({
        queue:context.queue,currentFile:context.file,
        activeFolder:context.activeFolder,position:context.time,
        isPlaying:context.playing,shuffleEnabled:context.shuffleEnabled,
        repeatEnabled:context.repeatEnabled
    });
}

function savedLikesPlaybackState(){
    const context = likesPlaybackContext.peek();
    return context ? {
        queue:context.queue,visibleQueue:context.queue,file:context.currentFile,
        activeFolder:context.activeFolder,time:context.position,
        playing:context.isPlaying,shuffleEnabled:context.shuffleEnabled,
        repeatEnabled:context.repeatEnabled
    } : null;
}

function selectFolder(folder){

    activeFolder =
        String(
            folder ||
            ""
        );

    likesPlaybackContext.release();
    likesMode = false;

    try{

        localStorage.setItem(
            activeFolderStateKey,
            activeFolder
        );

    }catch(err){

        console.log(
            "FOLDER STATE ERROR:",
            err
        );

    }

    replaceQueueTracks(
        tracksForFolder(
            activeFolder
        )
    );

    stageFolderPlaybackQueue(
        queueTracks
    );

}

window.addEventListener(
    "musiclan:folder-select",
    event => selectFolder(
        event.detail &&
        event.detail.folder
    )
);

window.addEventListener(
    "musiclan:track-select",
    event => {

        const file = String(
            event.detail &&
            event.detail.file ||
            ""
        );

        playLibrarySelection(
            visibleTracksForFolder(activeFolder),
            file,
            activeFolder
        );

    }
);

dislikeBtn.onclick =
() => changeTrackMark(async (dislikedFile) => {

    const response = await fetch(
        "/dislike",
        {
            method:"POST",

            headers:{
                "Content-Type":
                    "application/json"
            },

            body:JSON.stringify({

                track:dislikedFile

            })

        }
    );

    if(!response.ok){
        throw new Error(`HTTP ${response.status}`);
    }

    publishTrackLike(dislikedFile,false);
    const visibleFiles = [...queueTracks];
    const visibleIndex = visibleFiles.indexOf(dislikedFile);
    setTrackBlacklisted(dislikedFile,true);
    const automaticFiles = queuePolicy.automaticQueue(visibleFiles,"",trackMeta);
    const automaticFileSet = new Set(automaticFiles);
    const nextFile = [
        ...visibleFiles.slice(Math.max(0,visibleIndex + 1)),
        ...visibleFiles.slice(0,Math.max(0,visibleIndex + 1))
    ].find(file => automaticFileSet.has(file));

    // Запоздалое подтверждение не должно менять уже открытый другой трек.
    if(nextFile && currentPlayingTrackFile() === dislikedFile){
        await playLibrarySelection(
            automaticFiles,
            nextFile,
            activeFolder
        );
    }else{
        await refreshMarkedQueue();
    }

});

function toggleTrackLike(file = displayedPlayingTrackFile()){
    if(!file) return;
    return withTrackMarkLock(async () => {
        const trackId = trackMeta.get(file)?.track_id;
        const liked = !(await window.MusicTrackLikes.isLiked(file));
        const response = await fetch(liked ? "/like" : "/unlike", {
            method:"POST",
            headers:{"Content-Type":"application/json"},
            body:JSON.stringify(trackId ? {track_id:String(trackId)} : {track:file})
        });
        if(!response.ok) throw new Error(`HTTP ${response.status}`);
        if(liked) setTrackBlacklisted(file,false);
        publishTrackLike(file,liked);
        await refreshMarkedQueue();
        savePlayerState(true);
    });
}

likeBtn.onclick = () => toggleTrackLike();

const AudioContextClass =
    window.AudioContext ||
    window.webkitAudioContext;
let audioContext = null;

if(
    AudioContextClass
){

    audioContext =
        new AudioContextClass();

    const source =
        audioContext.createMediaElementSource(
            audio
        );

        const limiter =
            audioContext.createDynamicsCompressor();

        limiter.threshold.value = -2;
        limiter.knee.value = 1;
        limiter.ratio.value = 20;
        limiter.attack.value = .002;
        limiter.release.value = .16;

        if(window.MusicEqualizer) window.MusicEqualizer.connect(audioContext,source,limiter);
        else source.connect(limiter);
        limiter.connect(audioContext.destination);
        window.MusicCoverSpectrum.setAudioOutput(limiter);

}

const desktopVolumeSlider =
    document.getElementById(
        "desktopVolumeSlider"
    );
const desktopVolumeButton = document.getElementById("musicVolumeButton");
const desktopVolumeControl = desktopVolumeSlider?.closest(".desktop-volume-control");
let volumePopupTimer = 0;

function localDesktopVolume(){
    return {level:desktopVolume,muted:audio.dataset.userMuted === 'true'};
}

function renderDesktopVolume(){
    const {level,muted} = window.MusicConnect?.displayVolume() ?? localDesktopVolume();
    if(desktopVolumeSlider){
        const percent = Math.round(level * 100);
        desktopVolumeSlider.value = String(percent);
        desktopVolumeSlider.style.setProperty("--desktop-volume-fill",`${percent}%`);
    }
    if(desktopVolumeButton){
        const label = muted ? 'Включить звук' : 'Выключить звук';
        desktopVolumeButton.setAttribute('aria-pressed',String(muted));
        desktopVolumeButton.setAttribute('aria-label',label);
        desktopVolumeButton.title = label;
    }
    window.MusicEqualizer?.renderRemoteVolume();
}

function applyNativeVolume(){
    ensureAudibleAudioOutput();
    renderDesktopVolume();
    window.MusicConnect?.localChanged();
}

function applyDesktopVolume({level,muted}){
    if(useNativeMobileAudio || mobileVolumeQuery.matches) return;
    audio.dataset.userMuted = String(muted);
    if(level !== desktopVolume){
        desktopVolume = level;
        try{
            localStorage.setItem(desktopVolumeStateKey,String(level));
        }catch{
            // Воспроизведение работает и без доступа к хранилищу браузера.
        }
    }
    applyNativeVolume();
}

function setDesktopVolume(level,muted = false){
    if(useNativeMobileAudio || mobileVolumeQuery.matches) return;
    const volume = {level:Math.max(0,Math.min(1,level)),muted};
    const handled = window.MusicConnect?.setVolume(volume);
    if(handled == null) applyDesktopVolume(volume);
    else if(!handled) renderDesktopVolume();
}

document.addEventListener("keydown", event => {
    if(
        (event.key !== "ArrowUp" && event.key !== "ArrowDown") ||
        useNativeMobileAudio || mobileVolumeQuery.matches ||
        event.defaultPrevented || event.isComposing ||
        event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
        event.target?.closest?.('input,textarea,select,[contenteditable],[role="slider"]') ||
        document.querySelector("dialog[open]")
    ) return;
    event.preventDefault();
    const level = window.MusicConnect?.displayVolume()?.level ?? desktopVolume;
    const step = event.key === "ArrowUp" ? 5 : -5;
    setDesktopVolume((Math.round(level * 100) + step) / 100);
    desktopVolumeControl?.classList.add("volume-keyboard-open");
    clearTimeout(volumePopupTimer);
    volumePopupTimer = setTimeout(() => desktopVolumeControl?.classList.remove("volume-keyboard-open"), 1500);
});

if(desktopVolumeButton){
    desktopVolumeButton.onclick = () => {
        const {level,muted} = window.MusicConnect?.displayVolume() ?? localDesktopVolume();
        setDesktopVolume(level,!muted);
    };
}

if(desktopVolumeSlider){

    desktopVolumeSlider.addEventListener(
        "input",
        () => setDesktopVolume(
            Number(desktopVolumeSlider.value) / 100
        )
    );

    (desktopVolumeControl || desktopVolumeSlider).addEventListener(
        "wheel",
        event => {

            if(useNativeMobileAudio){

                return;

            }

            event.preventDefault();
            setDesktopVolume(
                (window.MusicConnect?.displayVolume()?.level ?? desktopVolume) +
                (event.deltaY < 0 ? 0.05 : -0.05)
            );

        },
        {
            passive:false
        }
    );

}

mobileVolumeQuery.addEventListener(
    "change",
    applyNativeVolume
);

applyNativeVolume();

function resumeAudioProcessing(){
    if(audioContext && ["suspended", "interrupted"].includes(audioContext.state)){
        audioContext.resume().catch(() => {});
    }
}

// Сохраняем тот же элемент медиа и способ передачи. Восстанавливаем его эквалайзер и после прерываний.
document.body.addEventListener("click", resumeAudioProcessing);
audio.addEventListener("play", resumeAudioProcessing);

replaceQueueTracks(
    restoredPlaybackState.visibleQueue
);

updateMediaSession();

restoreInitialTrack();
runMobileTimeline();

window.MusicConnectPlayer = {
    state:() => ({
        file:currentPlayingTrackFile(),
        playing:playbackWanted,
        running:playbackWanted && !audio.paused && !playbackTimeline?.buffering,
        position:getPlaybackPosition(),
        duration:getPlaybackDuration(),
        repeat:repeatMode,
        volume:useNativeMobileAudio || mobileVolumeQuery.matches ? null : localDesktopVolume()
    }),
    desktopAudio:() => !useNativeMobileAudio,
    applyVolume:applyDesktopVolume,
    renderVolume:renderDesktopVolume,
    queue:() => queueTracks,
    subscription:() => mobilePlaybackSession?.connectTicket
        ? {session:mobilePlaybackSession.sessionId,ticket:mobilePlaybackSession.connectTicket}
        : null,
    setPushPlayback:observed => mobilePlaybackSession?.setConnectObserved(observed),
    applyStreamState(state){
        if(!connectController && mobilePlaybackSession?.sessionId === state.session_id
                && state.revision > (mobilePlaybackSession.state?.revision ?? 0)){
            mobilePlaybackSession.applyState(state);
            window.MusicConnect.localChanged(true);
        }
    },
    setController(value){
        if(value === connectController) return;
        if(value){
            playbackWanted = false;
            savePlayerState(true);
            connectController = true;
            trackSelectionRevision++;
            sourceChangeInProgress = false;
            mobilePlaybackSession?.dispose();
            mobilePlaybackSession = null;
            audio.autoplay = false;
            audio.pause();
            audio.preload = 'none';
            audio.removeAttribute('src');
            delete audio.dataset.playbackSession;
            audio.load();
            setTrackLocalPaused(true);
            setMediaSessionPlaybackState('paused');
        }else{
            connectController = false;
        }
    },
    async execute(command,files){
        if(command.kind === 'toggle_repeat') return toggleTrackRepeat({settled:true});
        if(command.kind === 'step') return loadAdjacentTrack(command.step,{local:true,settled:true});
        if(command.kind === 'seek') return seekPlayback(command.position,{local:true,settled:true});
        if(command.kind === 'play' || command.kind === 'pause') return setLocalPlayback(command.kind === 'play',{settled:true});
        if(command.kind === 'select'){
            const index = queueTracks.indexOf(command.file);
            if(index >= 0) return loadTrack(index,{queue:queueTracks,sessionOptions:{settled:true}});
        }
        if(command.kind === 'selection' && files){
            const index = files.indexOf(command.file);
            if(index >= 0 && new Set(files).size === files.length && await restoreSelectionMetadata(files)){
                if(connectController) return false;
                return startLibraryQueue(files,index,command.folder,true);
            }
        }
        return false;
    },
    render(trackChanged,queueChanged){
        setPlaybackUi(playbackWanted);
        updatePlaybackTimeline();
        renderDesktopVolume();
        updateRepeatButton();
        if(trackChanged) publishPlayingTrackChange(currentPlayingTrackFile());
        if(queueChanged) window.dispatchEvent(new Event('musiclan:connect-queue-change'));
    }
};

enableWakeLock();

window.addEventListener(
    "beforeunload",
    () => savePlayerState(
        true
    )
);

window.addEventListener(
    "pagehide",
    () => savePlayerState(
        true
    )
);

document.addEventListener(
    "visibilitychange",
    async () => {

        if(
            document.visibilityState ===
            "visible"
        ){

            enableWakeLock();

        }

        updateMediaSession();
        syncMediaSessionPosition(true);

    }
);

window.addEventListener(
    "pageshow",
    () => {

        updateMediaSession();
        syncMediaSessionPosition(true);

    }
);
