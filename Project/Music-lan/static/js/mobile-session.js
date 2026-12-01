(function(){

    const SESSION_STORAGE_KEY =
        "musiclan.playbackSession.v2";

    function createSessionId(){

        let suffix = "";

        if(
            window.crypto &&
            typeof window.crypto.randomUUID === "function"
        ){

            suffix = window.crypto.randomUUID();

        }else{

            suffix = [
                Date.now().toString(36),
                Math.random().toString(36).slice(2)
            ].join("-");

        }

        return `browser-${suffix}`;

    }

    function storedSessionId(){

        try{

            const current = localStorage.getItem(
                SESSION_STORAGE_KEY
            );

            if(current){

                return current;

            }

            const created = createSessionId();

            localStorage.setItem(
                SESSION_STORAGE_KEY,
                created
            );

            return created;

        }catch(error){

            return createSessionId();

        }

    }

    class PlaybackSessionController{

        constructor(audio,onState,options = {}){

            this.audio = audio;
            this.onState = onState;
            this.readLocalState = options.localState;
            this.needsReconcile = false;
            this.streamInterrupted = false;
            this.pendingStream = null;
            this.playIntent = false;
            this.sessionId = storedSessionId();
            this.initializing = null;
            this.state = null;
            this.queueKey = "";
            this.sessionQueue = [];
            this.recoveryPromise = null;
            this.restorePause = null;
            this.connectedStreamRevision = 0;
            this.switchRequest = 0;
            this.switchController = null;
            this.pollTimer = 0;
            this.polling = false;
            this.lifetime = new AbortController();
            this.connectTicket = "";
            this.connectObserved = false;
            this.lastStateSignature = "";
            this.streamNonce = 0;
            this.indexedTrackRecords = null;
            this.indexedTrackRecordCount = -1;
            this.trackRecordsByFile = new Map();
            this.trackRecordsById = new Map();
            this.registeredTrackRecords = new Map();

        }

        trackRecords(){

            return (
                typeof allTracks !== "undefined" &&
                Array.isArray(allTracks)
            )
                ? allTracks
                : [];

        }

        refreshTrackIndexes(){

            const records = this.trackRecords();

            if(
                records === this.indexedTrackRecords &&
                records.length === this.indexedTrackRecordCount
            ){

                return;

            }

            this.trackRecordsByFile.clear();
            this.trackRecordsById.clear();

            for(const record of records){

                const file = String(record && record.file || "");
                const trackId = String(record && record.track_id || "");

                if(file){

                    this.trackRecordsByFile.set(file,record);

                }

                if(trackId){

                    this.trackRecordsById.set(trackId,record);

                }

            }

            for(const record of this.registeredTrackRecords.values()){

                const file = String(record && record.file || "");
                const trackId = String(record && record.track_id || "");

                if(file){

                    this.trackRecordsByFile.set(file,record);

                }

                if(trackId){

                    this.trackRecordsById.set(trackId,record);

                }

            }

            this.indexedTrackRecords = records;
            this.indexedTrackRecordCount = records.length;

        }

        recordById(trackId){

            const normalized = String(trackId || "");
            this.refreshTrackIndexes();

            return this.trackRecordsById.get(normalized) || null;

        }

        registerTrackRecords(records){

            for(const record of Array.isArray(records) ? records : []){

                const trackId = String(record && record.track_id || "");
                const file = String(record && record.file || "");

                if(!trackId || !file){

                    continue;

                }

                this.registeredTrackRecords.set(trackId,{
                    ...record,
                    track_id:trackId,
                    file:file
                });

            }

            this.indexedTrackRecords = null;
            this.indexedTrackRecordCount = -1;
            this.refreshTrackIndexes();

        }

        normalizeQueue(files){

            const result = [];
            const seen = new Set();
            this.refreshTrackIndexes();

            for(const item of Array.isArray(files) ? files : []){

                const value = String(
                    item && typeof item === "object"
                        ? item.track_id || item.file || ""
                        : item || ""
                );
                const record =
                    this.trackRecordsById.get(value) ||
                    this.trackRecordsByFile.get(value);
                const trackId = String(
                    record && record.track_id || ""
                );

                if(!trackId || seen.has(trackId)){

                    continue;

                }

                seen.add(trackId);
                result.push(trackId);

            }

            return result;

        }

        makeQueueKey(trackIds){

            return trackIds.join("\u0000");

        }

        shuffleEnabled(){

            return typeof window.MusicPlayerShuffleEnabled === "function"
                ? window.MusicPlayerShuffleEnabled() === true
                : false;

        }

        normalizeState(payload){

            const trackId = String(
                payload && payload.current_track_id || ""
            );
            const record = this.recordById(trackId) || {};

            return {
                ...(payload || {}),
                track_id:trackId,
                file:String(record.file || ""),
                index:Math.max(
                    0,
                    Number(payload && payload.current_index) || 0
                ),
                duration:Math.max(
                    0,
                    Number(record.duration) || 0
                ),
                position:Math.max(
                    0,
                    Number(payload && payload.position_seconds) || 0
                ),
                paused:!(payload && payload.is_playing)
            };

        }

        stateSignature(state){

            return [
                state.track_id,
                state.revision,
                state.stream_revision,
                state.position,
                state.paused
            ].join("|");

        }

        applyState(payload){

            if(this.lifetime.signal.aborted) return this.state;
            const state = this.normalizeState(payload);
            const currentRevision = Math.max(
                0,
                Number(this.state && this.state.revision) || 0
            );
            const nextRevision = Math.max(
                0,
                Number(state.revision) || 0
            );
            const currentCreatedAt = Number(
                this.state && this.state.session_created_at
            ) || 0;
            const nextCreatedAt = Number(state.session_created_at) || 0;

            if(
                this.state &&
                nextRevision < currentRevision &&
                (
                    !currentCreatedAt ||
                    !nextCreatedAt ||
                    nextCreatedAt === currentCreatedAt
                )
            ){

                return this.state;

            }
            const signature = this.stateSignature(state);

            this.state = state;

            if(signature === this.lastStateSignature){

                return state;

            }

            this.lastStateSignature = signature;
            this.onState(state);

            return state;

        }

        async request(url,options = {}){

            const lifetime = this.lifetime.signal;
            if(lifetime.aborted) throw lifetime.reason;
            const signal = options.signal && AbortSignal.any
                ? AbortSignal.any([lifetime,options.signal])
                : options.signal || lifetime;
            const response = await fetch(url,{...options,signal});
            const payload = await response.json();
            if(lifetime.aborted) throw lifetime.reason;

            if(!response.ok){

                const error = new Error(
                    payload.error ||
                    `playback request failed: ${response.status}`
                );
                error.status = response.status;
                error.code = payload.code;
                throw error;

            }

            if(payload.connect_ticket) this.connectTicket = payload.connect_ticket;
            return payload;

        }

        isMissingSession(error){

            return Boolean(
                error &&
                error.status === 404 &&
                String(error.message || "") === "session_not_found"
            );

        }

        localSnapshot(){
            const previous = this.state || {};
            const local = this.readLocalState?.();
            return local?.track_id ? {...previous,...local} : previous;
        }

        markInterrupted(stream = true){
            if(this.state){
                this.needsReconcile = true;
                this.streamInterrupted = this.streamInterrupted || stream;
                if(this.connectObserved) this.startPolling();
            }
        }

        reconnectLocal(paused = this.localSnapshot().paused){
            const state = this.localSnapshot();
            return this.immediateSwitch('reconnect',{},signal => this.request(this.sessionUrl(),{
                method:'PUT',signal,headers:{'Content-Type':'application/json'},
                body:JSON.stringify({queue:[...this.sessionQueue],track_id:state.track_id,
                    position_seconds:Number(state.position) || 0,is_playing:paused !== true,
                    shuffle_enabled:state.shuffle_enabled,repeat_mode:state.repeat_mode,
                    source_kind:state.source_kind,source_ref:state.source_ref,
                    restore_from_bookmark:false,bookmark_activity:false})
            }));
        }

        async recoverSession(){

            if(this.recoveryPromise){

                return this.recoveryPromise;

            }

            const trackIds = [...this.sessionQueue];

            if(!trackIds.length){

                throw new Error("playback recovery has no logical queue");

            }

            const previousState = this.localSnapshot();
            const previousTrackId = String(previousState.track_id || "");
            const selectedIndex = previousTrackId && trackIds.includes(previousTrackId)
                ? trackIds.indexOf(previousTrackId)
                : Math.max(
                    0,
                    Math.min(
                        Number(previousState.index) || 0,
                        trackIds.length - 1
                    )
                );

            this.recoveryPromise = (async () => {

                const payload = await this.request(
                    this.sessionUrl(),
                    {
                        method:"PUT",
                        headers:{
                            "Content-Type":"application/json"
                        },
                        body:JSON.stringify({
                            queue:trackIds,
                            track_id:trackIds[selectedIndex],
                            index:selectedIndex,
                            position_seconds:Number(previousState.position) || 0,
                            is_playing:previousState.paused !== true,
                            shuffle_enabled:null,
                            repeat_mode:null,
                            restore_from_bookmark:false,
                            bookmark_activity:false
                        })
                    }
                );

                this.queueKey = this.makeQueueKey(trackIds);
                const state = this.applyState(payload);
                this.connectStream(payload,state.paused !== true);
                this.startPolling();
                return state;

            })().finally(() => {

                this.recoveryPromise = null;

            });

            return this.recoveryPromise;

        }

        async withSessionRecovery(operation){

            try{

                return await operation();

            }catch(error){

                if(!this.isMissingSession(error)){

                    throw error;

                }

                await this.recoverSession();
                return operation();

            }

        }

        sessionUrl(suffix = ""){

            return [
                "/api/playback/sessions/",
                encodeURIComponent(this.sessionId),
                suffix
            ].join("");

        }

        connectStream(payload,shouldPlay,restoringPlayback = false){

            if(this.lifetime.signal.aborted) return;
            const revision = Math.max(
                1,
                Number(payload.stream_revision) || 1
            );
            const nonce = ++this.streamNonce;
            const streamUrl = `${this.sessionUrl("/stream")}?v=${revision}&n=${nonce}`;

            this.connectedStreamRevision = revision;
            this.needsReconcile = false;
            this.streamInterrupted = false;
            this.playIntent = shouldPlay === true;
            this.audio.dataset.playbackSession = this.sessionId;
            this.audio.autoplay = this.playIntent;
            if(!this.playIntent){
                this.pendingStream = payload;
                this.audio.pause();
                this.audio.removeAttribute('src');
                this.audio.load();
                return;
            }
            this.pendingStream = null;
            this.audio.preload = "auto";
            this.audio.src = streamUrl;
            this.audio.load();

            this.playAudio(nonce,restoringPlayback);

        }

        playAudio(nonce = this.streamNonce,restoringPlayback = false){
            const source = this.audio.src;
            const playRequest = this.audio.play();

            if(
                playRequest &&
                typeof playRequest.catch === "function"
            ){

                playRequest.catch(error => {

                    if(error && error.name !== "AbortError" && nonce === this.streamNonce &&
                        this.playIntent && this.state?.paused !== true && this.audio.paused && this.audio.src === source){

                        if(restoringPlayback && error.name === "NotAllowedError"){
                            const state = this.applyState({...this.state,is_playing:false});
                            this.connectStream(state,false);
                            this.restorePause = this.reconnectLocal(true).catch(error => {
                                this.markInterrupted();
                                console.log("PLAYBACK RESTORE PAUSE ERROR:",error);
                                ProjectNotice.error('Не удалось восстановить состояние плеера',{key:'music-state'});
                            }).finally(() => {
                                this.restorePause = null;
                            });
                            return;
                        }

                        console.log(
                            "PLAYBACK STREAM PLAY ERROR:",
                            error
                        );
                        ProjectNotice.error('Не удалось начать воспроизведение',{key:'music-play'});

                    }

                });

            }

        }

        async configure(queue,index,playing,position,options = {}){

            const trackIds = this.normalizeQueue(queue);

            if(!trackIds.length){

                throw new Error("playback queue has no track ids");

            }

            const selectedIndex = Math.max(
                0,
                Math.min(
                    Number(index) || 0,
                    trackIds.length - 1
                )
            );
            const payload = await this.request(
                this.sessionUrl(),
                {
                    method:"PUT",
                    headers:{
                        "Content-Type":"application/json"
                    },
                    body:JSON.stringify({
                        queue:trackIds,
                        track_id:trackIds[selectedIndex],
                        index:selectedIndex,
                        position_seconds:Number(position) || 0,
                        is_playing:playing === true,
                        shuffle_enabled:this.shuffleEnabled(),
                        restore_from_bookmark:options.restoreFromBookmark !== false,
                        repeat_mode:options.repeatMode ?? null,
                        bookmark_activity:false
                    })
                }
            );

            this.queueKey = this.makeQueueKey(trackIds);
            this.sessionQueue = [...trackIds];
            const state = this.applyState(payload);
            this.connectStream(payload,playing === true,options.restoringPlayback === true);
            this.startPolling();

            return state;

        }

        async waitUntilReady(){

            if(this.initializing){

                await this.initializing;

            }

            if(!this.state){

                throw new Error("playback session is not initialized");

            }

            return this.state;

        }

        initialize(queue,index,playing,position,options = {}){

            if(this.initializing){

                return this.initializing;

            }

            if(this.state){

                return Promise.resolve(this.state);

            }

            this.initializing = this.configure(
                queue,
                index,
                playing,
                position,
                options
            ).finally(() => {

                this.initializing = null;

            });

            return this.initializing;

        }

        startPolling(){

            if(this.lifetime.signal.aborted || this.pollTimer || this.polling){

                return;

            }
            if(this.connectObserved && !this.needsReconcile) return;

            const poll = async () => {

                this.pollTimer = 0;

                if(this.lifetime.signal.aborted || this.polling){

                    return;

                }

                this.polling = true;
                let retry = true;

                try{

                    const payload = await this.withSessionRecovery(
                        () => this.request(
                            this.sessionUrl(),
                            {cache:"no-store"}
                        )
                    );
                    if(this.switchController) return;
                    if(this.needsReconcile && this.state &&
                        Number(payload.stream_revision) === Number(this.state.stream_revision) &&
                        (this.streamInterrupted || this.audio.error || this.audio.paused || this.audio.readyState < 3)){
                        await this.reconnectLocal();
                        ProjectNotice.clear('music-state');
                        return;
                    }
                    this.needsReconcile = false;
                    this.streamInterrupted = false;
                    ProjectNotice.clear('music-state');
                    const state = this.applyState(payload);

                    if(
                        this.connectedStreamRevision &&
                        Number(payload.stream_revision) !==
                            this.connectedStreamRevision
                    ){

                        this.connectStream(
                            payload,
                            state.paused !== true
                        );

                    }

                }catch(error){

                    if(this.lifetime.signal.aborted) return;
                    retry = error?.code !== 'csrf_failed';
                    if(error?.name !== 'AbortError' && !error?.status) this.markInterrupted(false);

                    console.log(
                        "PLAYBACK STATE POLL ERROR:",
                        error
                    );
                    ProjectNotice.error('Не удалось обновить состояние плеера',{key:'music-state',passive:true});

                }finally{

                    this.polling = false;
                    if (retry && !this.lifetime.signal.aborted && (!this.connectObserved || this.needsReconcile)) this.pollTimer = window.setTimeout(
                        poll,
                        document.hidden ? 1500 : 500
                    );

                }

            };

            this.pollTimer = window.setTimeout(poll,500);

        }

        async control(action,extra = {},options = {}){

            await this.waitUntilReady();

            const payload = await this.withSessionRecovery(
                () => this.request(
                    this.sessionUrl("/control"),
                    {
                        method:"POST",
                        signal:options.signal,
                        headers:{
                            "Content-Type":"application/json"
                        },
                        body:JSON.stringify({
                            action:action,
                            ...extra
                        })
                    }
                )
            );

            if(
                typeof options.isCurrent === "function" &&
                !options.isCurrent()
            ){

                return this.normalizeState(payload);

            }

            return this.applyState(payload);

        }

        async immediateSwitch(action,extra = {},configure = null){

            await this.waitUntilReady();
            if(this.lifetime.signal.aborted) return null;

            const requestId = ++this.switchRequest;

            if(this.switchController){

                this.switchController.abort();

            }

            const controller = new AbortController();
            this.switchController = controller;

            try{

                const payload = configure
                    ? await configure(controller.signal)
                    : await this.withSessionRecovery(
                        () => this.request(
                            this.sessionUrl("/control"),
                            {
                                method:"POST",
                                signal:controller.signal,
                                headers:{
                                    "Content-Type":"application/json"
                                },
                                body:JSON.stringify({
                                    action:action,
                                    ...extra
                                })
                            }
                        )
                    );

                if(requestId !== this.switchRequest){

                    return null;

                }

                const state = this.applyState(payload);
                this.connectStream(
                    payload,
                    state.paused !== true
                );

                return state;

            }catch(error){

                if(error && error.name === "AbortError"){

                    return null;

                }

                throw error;

            }finally{

                if(
                    requestId === this.switchRequest &&
                    this.switchController === controller
                ){

                    this.switchController = null;

                }

            }

        }

        async select(queue,index,position = 0,{playing} = {}){

            const trackIds = this.normalizeQueue(queue);

            if(!trackIds.length){

                throw new Error("playback queue has no track ids");

            }

            const selectedIndex = Math.max(
                0,
                Math.min(
                    Number(index) || 0,
                    trackIds.length - 1
                )
            );
            const nextQueueKey = this.makeQueueKey(trackIds);

            if(nextQueueKey !== this.queueKey){

                return this.immediateSwitch(
                    "configure",
                    {},
                    async signal => {

                        const payload = await this.request(
                            this.sessionUrl(),
                            {
                                method:"PUT",
                                signal:signal,
                                headers:{
                                    "Content-Type":"application/json"
                                },
                                body:JSON.stringify({
                                    queue:trackIds,
                                    track_id:trackIds[selectedIndex],
                                    index:selectedIndex,
                                    position_seconds:Number(position) || 0,
                                    is_playing:playing ?? (this.state
                                        ? this.state.paused !== true
                                        : !this.audio.paused),
                                    shuffle_enabled:this.shuffleEnabled(),
                                    repeat_mode:this.state?.repeat_mode,
                                    restore_from_bookmark:false,
                                    bookmark_activity:true
                                })
                            }
                        );

                        this.queueKey = nextQueueKey;
                        this.sessionQueue = [...trackIds];
                        return payload;

                    }
                );

            }

            return this.immediateSwitch("select",{
                track_id:trackIds[selectedIndex],
                index:selectedIndex,
                position_seconds:Number(position) || 0,
                is_playing:playing
            });

        }

        restoreContext(queue,index,position = 0,options = {}){

            const trackIds = this.normalizeQueue(queue);

            if(!trackIds.length){

                return Promise.reject(
                    new Error("playback context has no track ids")
                );

            }

            const selectedIndex = Math.max(
                0,
                Math.min(
                    Number(index) || 0,
                    trackIds.length - 1
                )
            );
            const selectedRepeat = String(
                options.repeatMode || "off"
            );

            if(!["off","all","one"].includes(selectedRepeat)){

                return Promise.reject(
                    new Error("invalid repeat mode")
                );

            }

            return this.immediateSwitch(
                "restore_context",
                {},
                async signal => {

                    const payload = await this.request(
                        this.sessionUrl(),
                        {
                            method:"PUT",
                            signal:signal,
                            headers:{
                                "Content-Type":"application/json"
                            },
                            body:JSON.stringify({
                                queue:trackIds,
                                track_id:trackIds[selectedIndex],
                                index:selectedIndex,
                                position_seconds:Number(position) || 0,
                                is_playing:options.isPlaying === true,
                                shuffle_enabled:options.shuffleEnabled === true,
                                repeat_mode:selectedRepeat,
                                source_kind:String(options.sourceKind || ""),
                                source_ref:String(options.sourceRef || ""),
                                restore_from_bookmark:false,
                                bookmark_activity:true
                            })
                        }
                    );

                    this.queueKey = this.makeQueueKey(trackIds);
                    this.sessionQueue = [...trackIds];
                    return payload;

                }
            );

        }

        queueAfterCurrent(queue,index = 0){

            const trackIds = this.normalizeQueue(queue);

            const currentTrackId = String(
                this.state && this.state.track_id || ""
            );

            return this.control("queue_after_current",{
                queue:trackIds,
                index:Number(index) || 0,
                shuffle_enabled:this.shuffleEnabled()
            }).then(state => {

                if(currentTrackId && trackIds.includes(currentTrackId)){

                    this.sessionQueue = [...trackIds];

                }else{

                    const currentIndex = Math.max(
                        0,
                        Math.min(
                            Number(this.state && this.state.index) || 0,
                            Math.max(0,this.sessionQueue.length - 1)
                        )
                    );
                    const prefix = this.sessionQueue.slice(0,currentIndex + 1);
                    const prefixIds = new Set(prefix);
                    this.sessionQueue = [
                        ...prefix,
                        ...trackIds.filter(trackId => !prefixIds.has(trackId))
                    ];

                }

                this.queueKey = currentTrackId && trackIds.includes(currentTrackId)
                    ? this.makeQueueKey(trackIds)
                    : "";
                return state;

            });

        }

        async play(){
            if(this.restorePause) await this.restorePause;
            this.playIntent = true;
            if(this.needsReconcile) return this.reconnectLocal(false);
            return this.control("play").then(state => {
                if(state.paused || !this.playIntent) return state;
                if(this.pendingStream || !this.audio.getAttribute('src') ||
                    Number(state.stream_revision) !== this.connectedStreamRevision){
                    this.connectStream(state,true);
                }else{
                    this.playAudio();
                }
                return state;
            });

        }

        pause(){
            this.playIntent = false;
            this.streamNonce++;
            this.audio.pause();
            return this.control("pause");

        }

        next(){

            return this.immediateSwitch("next");

        }

        previous(){

            return this.immediateSwitch("previous");

        }

        seek(position){

            return this.immediateSwitch("seek",{
                position_seconds:Number(position) || 0
            });

        }

        repeat(enabled){

            return this.setRepeatMode(
                enabled === true ? "one" : "off"
            );

        }

        setRepeatMode(mode){

            const selectedMode = String(mode || "off");

            if(!["off","all","one"].includes(selectedMode)){

                return Promise.reject(
                    new Error("invalid repeat mode")
                );

            }

            return this.control("repeat",{
                repeat_mode:selectedMode
            });

        }

        dispose(){
            this.lifetime.abort();
            this.switchController?.abort();
            clearTimeout(this.pollTimer);
            this.streamNonce++;
            this.pendingStream = null;
            this.playIntent = false;
        }

        setConnectObserved(observed){
            this.connectObserved = observed;
            if(observed && !this.needsReconcile){
                clearTimeout(this.pollTimer);
                this.pollTimer = 0;
            }else{
                this.startPolling();
            }
        }

    }

    window.MusicPlaybackSession =
        PlaybackSessionController;

    window.MusicMobilePlaybackSession =
        PlaybackSessionController;

})();
