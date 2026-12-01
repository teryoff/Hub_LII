'use strict';

window.MusicMix = (() => {
    const laneOffsets = [48/148,118/172,33/148,79/172];
    const placeholder = '/static/icons/icon/music-placeholder.png';
    const statusMarkup = '<div class="music-library-status is-empty"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 3v18M12 7h4"/></svg><strong>В разделе «Исполнители» пока нет треков</strong></div>';
    const sceneMarkup = `
        <div class="music-mix-scene">
            <section class="music-mix-intro" aria-labelledby="musicMixTitle">
                <p class="music-mix-source"></p>
                <h2 id="musicMixTitle">Джем</h2>
                <div class="music-mix-actions">
                    <button class="ui-button music-mix-random" type="button"><span class="music-mix-icon is-play" aria-hidden="true"></span>Случайный трек</button>
                </div>
            </section>
            <div class="music-mix-board" aria-label="Случайные треки из раздела Исполнители">
                <div class="music-mix-world"></div>
            </div>
        </div>`;
    const cardMarkup = `
        <div class="music-mix-cover"><img alt="" draggable="false"></div>
        <div class="music-mix-info"><strong></strong><span></span></div>
        <div class="music-mix-footer"><time></time><button class="music-mix-play" type="button" tabindex="-1"><span class="music-mix-icon is-play" aria-hidden="true"></span></button></div>`;

    function timeLabel(value) {
        const seconds = Math.max(0,Math.floor(Number(value) || 0));
        return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
    }

    function mount(content) {
        const library = window.MusicPlayerLibrary;
        const {shuffleFiles} = window.MusicPlaybackQueuePolicy;
        const audio = document.getElementById('audioPlayer');
        const streamFiles = library.artistMixFiles();
        if (!streamFiles.length) {
            content.innerHTML = statusMarkup;
            return {destroy(){}};
        }

        content.innerHTML = sceneMarkup;
        const board = content.querySelector('.music-mix-board');
        const world = board.firstElementChild;
        const listeners = new AbortController();
        const {signal} = listeners;
        const slotsByCard = new Map();
        const pending = [];
        const count = new Intl.NumberFormat('ru').format(streamFiles.length);
        const plurals = {one:'трек',few:'трека',many:'треков',other:'треков'};
        content.querySelector('.music-mix-source').textContent =
            'Исполнители · '+count+' '+plurals[new Intl.PluralRules('ru').select(streamFiles.length)];
        let deck = shuffleFiles(streamFiles);
        let loading = false;
        let mixStarted = false;

        function syncCard(card,record) {
            const playing = mixStarted && library.currentFile()===record.file && !audio.paused;
            const button = card.querySelector('button');
            card.classList.toggle('is-current',library.currentFile()===record.file);
            button.firstElementChild.classList.toggle('is-play',!playing);
            button.firstElementChild.classList.toggle('is-pause',playing);
            button.title = (playing ? 'Пауза: ' : 'Воспроизвести: ')+card.querySelector('strong').textContent;
            button.setAttribute('aria-label',button.title);
        }

        function syncCards() {
            for (const [card,slot] of slotsByCard) syncCard(card,slot.record);
        }

        async function play(file) {
            if (file && mixStarted && library.currentFile()===file) {
                document.getElementById('playBtn').click();
                return;
            }
            if (await library.playArtistMix(file)) {
                mixStarted = true;
                syncCards();
            }
        }

        function paint(card,record) {
            card.dataset.file = record.file;
            const image = card.querySelector('img');
            image.src = window.MusicArtwork.trackUrl(record.file);
            const name = record.name || record.file.split('/').pop().replace(/\.[^.]+$/,'');
            const artist = record.metadata?.artist || record.context?.profile?.name ||
                record.context?.folder_name || record.file.split('/').at(-2) || '';
            card.querySelector('strong').textContent = name;
            card.querySelector('.music-mix-info span').textContent = artist;
            card.querySelector('time').textContent = timeLabel(record.duration);
            syncCard(card,record);
        }

        function outsideBoard(slot) {
            const bounds = board.getBoundingClientRect();
            return slot.cards.every(card => {
                const box = card.getBoundingClientRect();
                return box.right<=bounds.left || box.left>=bounds.right || box.bottom<=bounds.top || box.top>=bounds.bottom;
            });
        }

        function refresh(slot) {
            if (!slot.seen || slot.visible.size || slot.pending || signal.aborted) return;
            if (slot.next) {
                if (!outsideBoard(slot)) return;
                slot.record = slot.next;
                slot.next = null;
                slot.seen = false;
                for (const card of slot.cards) paint(card,slot.record);
                return;
            }
            if (!deck.length) {
                const used = new Set([...slotsByCard.values()].flatMap(item =>
                    [item.record.file,item.pending,item.next?.file]));
                deck = shuffleFiles(library.artistMixFiles().filter(file=>!used.has(file)));
            }
            const file = deck.shift();
            if (!file) return;
            slot.pending = file;
            pending.push(slot);
            queueMicrotask(loadPending);
        }

        async function loadPending() {
            if (loading || !pending.length || signal.aborted) return;
            loading = true;
            const batch = pending.splice(0,6);
            try {
                const records = await library.describeTracks(batch.map(slot=>slot.pending));
                await Promise.all(records.map(async (record,index) => {
                    const slot = batch[index];
                    const image = new Image();
                    image.fetchPriority = 'low';
                    image.src = window.MusicArtwork.trackUrl(record.file);
                    await image.decode().catch(()=>{});
                    if (signal.aborted) return;
                    slot.next = record;
                    slot.pending = '';
                    refresh(slot);
                }));
            } catch {
                for (const slot of batch) slot.pending = '';
            } finally {
                loading = false;
                loadPending();
            }
        }

        const keyboard = new IntersectionObserver(entries=>{
            for (const {target,intersectionRatio} of entries) {
                target.querySelector('button').tabIndex = intersectionRatio>=.9 ? 0 : -1;
            }
        },{root:board,threshold:.9});
        const stream = new IntersectionObserver(entries=>{
            const changed = new Set();
            for (const entry of entries) {
                const slot = slotsByCard.get(entry.target);
                changed.add(slot);
                if (entry.isIntersecting) {
                    slot.seen = true;
                    slot.visible.add(entry.target);
                } else {
                    slot.visible.delete(entry.target);
                }
            }
            for (const slot of changed) refresh(slot);
        },{root:board,rootMargin:'50px'});

        function makeCard(slot) {
            const card = document.createElement('article');
            card.className = 'music-mix-card';
            card.innerHTML = cardMarkup;
            const image = card.querySelector('img');
            image.loading = 'lazy';
            image.fetchPriority = 'low';
            image.decoding = 'async';
            image.addEventListener('error',()=>{
                if(!image.src.endsWith(placeholder)) image.src = placeholder;
            });
            card.querySelector('button').addEventListener('click',()=>play(slot.record.file));
            slot.cards.push(card);
            slotsByCard.set(card,slot);
            paint(card,slot.record);
            keyboard.observe(card);
            stream.observe(card);
            return card;
        }

        function renderWall(records,columns) {
            const durations = shuffleFiles([105,142,180,218].map(start=>start+Math.random()*24));
            for(let row=0;row<laneOffsets.length;row++){
                const lane=document.createElement('div');
                lane.className='music-mix-lane';
                const duration=durations[row] * columns / 7;
                lane.style.setProperty('--duration',duration+'s');
                lane.style.setProperty('--delay',-(duration*laneOffsets[row])+'s');
                const slots = Array.from({length:columns},(_,column)=>({
                    record:records[(column*laneOffsets.length+row)%records.length],cards:[],visible:new Set(),
                    seen:false,pending:'',next:null,
                }));
                for(let copy=0;copy<2;copy++){
                    const segment=document.createElement('div');
                    segment.className='music-mix-segment';
                    segment.append(...slots.map(makeCard));
                    lane.append(segment);
                }
                world.append(lane);
            }
        }

        function wheel(event) {
            if (event.ctrlKey) return;
            const lane=event.target.closest('.music-mix-lane');
            if (!lane) return;
            const [animation]=lane.getAnimations();
            const timing=animation?.effect.getTiming();
            const width=lane.firstElementChild.offsetWidth;
            if (!width || !timing?.duration) return;
            const delta=Math.abs(event.deltaX)>Math.abs(event.deltaY)?event.deltaX:event.deltaY;
            const unit=event.deltaMode===1?24:event.deltaMode===2?board.clientWidth:1;
            const direction=timing.direction==='reverse'?-1:1;
            const time=(animation.currentTime+delta*unit*direction*timing.duration/width)%timing.duration;
            animation.currentTime=(time+timing.duration)%timing.duration;
            event.preventDefault();
        }

        content.querySelector('.music-mix-random').addEventListener('click',()=>play(),{signal});
        board.addEventListener('wheel',wheel,{signal,passive:false});
        window.addEventListener('musiclan:playing-track-change',syncCards,{signal});
        for(const event of ['play','pause']) audio.addEventListener(event,syncCards,{signal});

        const columns=Math.min(20,Math.max(7,Math.ceil(board.clientWidth/184)+2));
        const initial=deck.splice(0,columns*laneOffsets.length);
        const batches=[initial.slice(0,64)];
        if(initial.length>64) batches.push(initial.slice(64));
        Promise.all(batches.map(files=>library.describeTracks(files))).then(records=>{
            if(!signal.aborted) renderWall(records.flat(),columns);
        });

        return {destroy(){
            listeners.abort();
            keyboard.disconnect();
            stream.disconnect();
        }};
    }

    return {mount};
})();
