(() => {
    'use strict';
    const byId = id => document.getElementById(id);
    const dock = byId('musicPlayerDock');
    const overlay = byId('musicPlayerOverlay');
    const coverButton = byId('musicPlayerOpen');
    const phoneHandle = byId('musicPlayerHandle');
    const mobile = matchMedia('(max-width:768px)');
    const fullscreen = byId('musicFullscreenLayer');
    const dockHome = document.querySelector('.music-right-pane');
    const sidebar = byId('musicLibrarySidebar');
    const scrim = byId('musicSidebarScrim');
    const menu = byId('musicSidebarToggle');
    const audio = byId('audioPlayer');
    const progress = byId('progressBar');
    const fill = byId('progressFill');
    const current = byId('currentTime');
    const duration = byId('duration');
    const connectIcon = byId('musicConnectButton')?.querySelector('svg')?.innerHTML ?? '';
    const icons = {
        playBtn: '<path class="music-play-shape" fill="currentColor" stroke="none" d="M8 4v16l13-8Z"/><path class="music-pause-shape" fill="currentColor" stroke="none" d="M6 4h4v16H6zm8 0h4v16h-4z"/><g class="music-connect-shape">' + connectIcon + '</g>',
        prevBtn: '<path fill="currentColor" stroke="none" d="M4 4h3v16H4zm15 0L8 12l11 8z"/>',
        nextBtn: '<path fill="currentColor" stroke="none" d="M17 4h3v16h-3zM5 4l11 8L5 20z"/>',
        shuffleBtn: '<path d="M3 6h3c4 0 8 12 12 12h3m-4-4 4 4-4 4M3 18h3c1.6 0 3-2 4.4-4.3M14 8c1.4-1.5 2.5-2 4-2h3m-4-4 4 4-4 4"/>',
        repeatBtn: '<path d="M4 9a5 5 0 0 1 5-5h11m-4-3 4 3-4 3M20 15a5 5 0 0 1-5 5H4m4 3-4-3 4-3"/>',
        dislikeBtn: '<path d="M16 4H7a2 2 0 0 0-2 1.6L3 13a2 2 0 0 0 2 2h5l-1 5c0 1 2 1.4 3 .2l4-5.2ZM16 4h5v11h-5"/>',
        musicEqualizerButton: '<path d="M4 3v7m0 4v7M12 3v12m0 4v2M20 3v2m0 4v12M1 12h6m2 5h6m2-10h6"/>',
        musicQueueButton: '<path d="M3 5h17M3 10h17M3 15h9M3 20h9"/><path fill="currentColor" stroke="none" d="m16 14 7 4-7 4z"/>',
        musicVolumeButton: '<path d="M11 4 5 9H2v6h3l6 5zm4 4c3 2 3 6 0 8m3-11c5 4 5 10 0 14"/>'
    };
    const svg = content => '<svg viewBox="0 0 24 24" aria-hidden="true">' + content + '</svg>';
    for (const [id,content] of Object.entries(icons)) byId(id).innerHTML = svg(content);
    const navIcons = {
        mix:icons.shuffleBtn,
        tracks:'<path d="M20 5a5 5 0 0 0-7 0l-1 1-1-1a5 5 0 0 0-7 7l8 8 8-8a5 5 0 0 0 0-7Z"/>',
        albums:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="12" cy="12" r="5"/>',
        artists:'<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
        playlists:'<path d="M3 5h18M3 11h12M3 17h8m7-6v10l5-3-5-3"/>',
        podcasts_books:'<path d="M12 5C9 3 5 3 2 4v15c3-1 7-1 10 1 3-2 7-2 10-1V4c-3-1-7-1-10 1v15"/>'
    };
    document.querySelectorAll('[data-symbol]').forEach(node => node.innerHTML = svg(navIcons[node.dataset.symbol]));

    function setSidebar(open) {
        sidebar.classList.toggle('is-open',open);
        menu.setAttribute('aria-expanded',String(open));
        scrim.hidden = !open;
    }
    function focusPlayerControl() {
        const target = mobile.matches ? (overlay.hidden ? phoneHandle : byId('musicPlayerClose')) : coverButton;
        target.focus({preventScroll:true});
    }
    function setPlayerOpen(open,{focus=true}={}) {
        if (open) setSidebar(false);
        (open ? fullscreen : dockHome).append(dock);
        fullscreen.hidden = !open;
        overlay.hidden = !open;
        phoneHandle.hidden = open;
        phoneHandle.setAttribute('aria-expanded',String(open));
        coverButton.setAttribute('aria-expanded',String(open));
        coverButton.title = open ? 'Свернуть большой плеер' : 'Открыть большой плеер';
        coverButton.setAttribute('aria-label',coverButton.title);
        byId('musicLibraryPanel').inert = open;
        sidebar.inert = open;
        document.querySelector('.project-header').inert = open;
        if(focus) focusPlayerControl();
        window.dispatchEvent(new Event('musiclan:player-view-change'));
        syncProgress();
    }
    window.MusicPlayerView={setOpen:setPlayerOpen,isOpen:()=>!overlay.hidden,focusControl:focusPlayerControl};
    coverButton.onclick = () => setPlayerOpen(overlay.hidden);
    byId('musicPlayerClose').onclick = () => setPlayerOpen(false);
    menu.onclick = () => setSidebar(!sidebar.classList.contains('is-open'));
    matchMedia('(max-width:700px)').addEventListener('change', () => setSidebar(false));
    scrim.onclick = () => setSidebar(false);
    sidebar.addEventListener('click',event => { if(event.target.closest('[data-library-section],.music-library-nav-shortcut')) setSidebar(false); });
    byId('musicSearchForm').addEventListener('submit',() => setSidebar(false));
    window.addEventListener('resize',() => setSidebar(false));
    document.addEventListener('keydown',event => {
        if(!event.defaultPrevented && !event.isComposing &&
            !event.target.closest?.('input,textarea,select,[contenteditable],[role="slider"]') &&
            !event.ctrlKey && !event.metaKey && !event.altKey &&
            !document.querySelector('dialog[open]')) {
            const action = {ArrowLeft:'prevBtn',ArrowRight:'nextBtn',' ':'playBtn'}[event.key];
            if(action) {
                event.preventDefault();
                if(!event.repeat) byId(action).click();
                return;
            }
        }
        if (event.key === 'Escape') {
            if (!overlay.hidden) setPlayerOpen(false);
            else setSidebar(false);
        }
    });
    for (const dialog of document.querySelectorAll('.music-dialog')) {
        dialog.querySelector('[data-close]').onclick = () => dialog.close();
        dialog.addEventListener('keydown',event => event.stopPropagation());
    }
    function renderProgress(percent) {
        percent = Math.max(0,Math.min(100,percent));
        const width = progress.clientWidth;
        dock.style.setProperty('--music-progress',percent + '%');
        dock.style.setProperty('--music-thumb-position',percent / 100 * Math.max(0,width-12) + 'px');
        const labelPosition = Math.max(current.offsetWidth/2,Math.min(width-current.offsetWidth/2,percent/100*width-22));
        dock.style.setProperty('--music-time-position',labelPosition + 'px');
        progress.setAttribute('aria-valuenow',String(Math.round(percent)));
        progress.setAttribute('aria-valuetext',current.textContent + ' из ' + duration.textContent);
        const mobileSheet = matchMedia('(max-width:768px)').matches && !fullscreen.hidden;
        const overlap = !mobileSheet && Math.max(labelPosition+current.offsetWidth/2,percent/100*Math.max(0,width-12)+12)+8 > width-duration.offsetWidth;
        duration.classList.toggle('is-overlapped',overlap);
        duration.setAttribute('aria-hidden',String(overlap));
    }
    let dragging = false;
    let dragged = false;
    let seekX = 0;
    function syncProgress() {
        if(!dragging) renderProgress(parseFloat(fill.style.width) || 0);
    }
    new MutationObserver(syncProgress).observe(fill,{attributes:true,attributeFilter:['style']});
    new ResizeObserver(syncProgress).observe(dock);
    function displaySeek(event) {
        seekX = event.clientX;
        const box = progress.getBoundingClientRect();
        const percent = Math.max(0,Math.min(1,(seekX - box.left) / box.width));
        seekX = box.left + box.width*percent;
        const duration = window.MusicConnect?.displayState()?.duration ?? window.getPlaybackDuration?.() ?? 0;
        const seconds = Math.max(0,Math.floor(duration*percent));
        current.textContent = Math.floor(seconds/60) + ':' + String(seconds%60).padStart(2,'0');
        renderProgress(percent * 100);
    }
    progress.addEventListener('pointerdown',event => {
        if(event.button !== 0) return;
        dragging = true;
        progress.classList.add('is-seeking');
        dragged = false;
        seekX = event.clientX;
        progress.setPointerCapture(event.pointerId);
    });
    progress.addEventListener('pointermove',event => {
        if(!dragging) return;
        dragged = true;
        displaySeek(event);
    });
    progress.addEventListener('pointerup',event => {
        if(!dragging) return;
        dragging = false;
        progress.classList.remove('is-seeking');
        if(dragged) {
            displaySeek(event);
            progress.dispatchEvent(new MouseEvent('click',{clientX:seekX,bubbles:true}));
        }
    });
    progress.addEventListener('pointercancel',() => { dragging = false; progress.classList.remove('is-seeking'); syncProgress(); });
    progress.addEventListener('click',event => {
        if(dragged && event.isTrusted) {
            dragged = false;
            event.stopImmediatePropagation();
        }
    },true);
    progress.addEventListener('keydown',event => {
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault();
        event.stopPropagation();
        const now = parseFloat(fill.style.width) || 0;
        let percent = now + (event.key === 'ArrowRight' ? 5 : -5);
        if(event.key === 'Home') percent = 0;
        if(event.key === 'End') percent = 100;
        const box = progress.getBoundingClientRect();
        progress.dispatchEvent(new MouseEvent('click',{clientX:box.left + box.width * Math.max(0,Math.min(100,percent))/100,bubbles:true}));
    });

    let syncRevision = 0;
    const paletteCache = new Map();
    function artworkPalette(image) {
        if(!image) return '#303030';
        try {
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 32;
            const ctx = canvas.getContext('2d',{willReadFrequently:true});
            const side = Math.min(image.naturalWidth,image.naturalHeight);
            ctx.drawImage(image,(image.naturalWidth-side)/2,(image.naturalHeight-side)/2,side,side,0,0,32,32);
            const pixels = ctx.getImageData(0,0,32,32).data;
            let red = 0, green = 0, blue = 0, weight = 0;
            for(let index=0;index<pixels.length;index+=4) {
                const saturation = Math.max(...pixels.slice(index,index+3)) - Math.min(...pixels.slice(index,index+3));
                const part = pixels[index+3]/255 * (.5 + saturation/128);
                red += pixels[index]*part; green += pixels[index+1]*part; blue += pixels[index+2]*part; weight += part;
            }
            if(!weight) return '#303030';
            red /= weight*255; green /= weight*255; blue /= weight*255;
            const maximum = Math.max(red,green,blue), minimum = Math.min(red,green,blue);
            const delta = maximum-minimum, light = (maximum+minimum)/2;
            let hue = 0, saturation = 0;
            if(delta) {
                saturation = delta/(1-Math.abs(2*light-1));
                hue = 60*(maximum===red ? ((green-blue)/delta)%6 : maximum===green ? (blue-red)/delta+2 : (red-green)/delta+4);
                if(hue<0) hue+=360;
            }
            return 'hsl(' + hue.toFixed(1) + ' ' + (Math.min(.34,saturation*.72)*100).toFixed(1) + '% ' + (17+light*7).toFixed(1) + '%)';
        } catch { return '#303030'; }
    }
    function trackFolder(file, record) {
        return record?.context?.folder_name || file.split('/').slice(-2,-1)[0] || '';
    }
    const mobileQueueTitle = byId('musicMobileQueueTitle');
    function updateMobileQueueTitle(folder) {
        const label = folder || 'Музыка';
        if(mobileQueueTitle.textContent !== label) mobileQueueTitle.textContent = label;
    }
    async function syncTrack(event) {
        const library = window.MusicPlayerLibrary;
        if (!library) return;
        const file = event?.type === 'musiclan:playing-track-change' ? event.detail.file : library.currentFile();
        const revision = ++syncRevision;
        updateMobileQueueTitle(trackFolder(file,library.trackRecord(file)));
        const artworkReady = window.MusicArtwork.preloadTrack(file,"high").then(({source,image}) => {
            if(revision !== syncRevision) return source;
            const cover = byId('desktopMiniCover');
            if(cover.src !== source) cover.src = source;
            const artwork = {file,source,image};
            window.MusicCurrentArtwork = artwork;
            window.dispatchEvent(new CustomEvent('musiclan:track-artwork',{detail:artwork}));
            if(!paletteCache.has(source)) {
                paletteCache.set(source,artworkPalette(image));
                if(paletteCache.size > 128) paletteCache.delete(paletteCache.keys().next().value);
            }
            const palette = paletteCache.get(source);
            dock.style.setProperty('--music-palette',palette);
            fullscreen.style.setProperty('--music-palette',palette);
            return source;
        });
        const record = await library.describe(file);
        if (revision !== syncRevision) return;
        const profile = record.context?.profile || {};
        const parent = trackFolder(file,record);
        const group = record.context?.category || 'Папка';
        const artist = profile.name || parent;
        const title = record.name || file.split('/').pop()?.replace(/\.[^.]+$/,'') || 'Выберите трек';
        byId('desktopMiniTitle').textContent = title;
        byId('desktopMiniArtist').textContent = artist && group !== 'Папка' ? group + ' — ' + artist : artist;
        updateMobileQueueTitle(parent);
        byId('dislikeBtn').setAttribute('aria-pressed',String(record.blacklisted === true));
        const source = await artworkReady;
        if(revision !== syncRevision) return;
        const described = {file,record,title,artist,group,source};
        window.MusicCurrentTrack = described;
        window.dispatchEvent(new CustomEvent('musiclan:track-described',{detail:described}));
    }
    window.addEventListener('musiclan:playing-track-change',syncTrack);
    window.addEventListener('musiclan:track-like-change',syncTrack);
    window.addEventListener('musiclan:titles-updated',event => {
        const file = window.MusicPlayerLibrary?.currentFile();
        if(file && event.detail.files.includes(file)) syncTrack();
    });
    new MutationObserver(syncTrack).observe(byId('trackName'),{childList:true,subtree:true,characterData:true});
    const queuePanel = byId('musicQueue');
    const queueButton = byId('musicQueueButton');
    const queueItems = byId('musicQueueItems');
    let displayedQueue = [];
    let queueRevision = 0;
    let activeQueueIndex = -1;
    function renderQueue() {
        const library = window.MusicPlayerLibrary;
        if (!library) return;
        const files = library.queueFiles();
        activeQueueIndex = files.indexOf(library.currentFile());
        if(files.length === displayedQueue.length && files.every((file,index) => file === displayedQueue[index])) return;
        displayedQueue = files;
        const revision = ++queueRevision;
        queueItems.replaceChildren();
        window.MusicAppendTrackRows(files,(file,index) => {
            const row = document.createElement('button');
            row.type = 'button';
            row.className = 'music-queue-row';
            const image = document.createElement('img');
            image.loading = 'lazy'; image.alt = ''; image.draggable = false;
            image.src = window.MusicArtwork.trackUrl(file);
            const label = document.createElement('span');
            label.textContent = library.trackRecord(file)?.name || file.split('/').pop().replace(/\.[^.]+$/,'');
            row.title = 'Воспроизвести ' + label.textContent;
            row.append(image,label);
            row.onclick = () => library.playQueueTrack(file);
            markQueueRow(row,index === activeQueueIndex);
            queueItems.append(row);
            if(index === activeQueueIndex && !queuePanel.hidden) revealQueueRow(row);
        },() => revision === queueRevision);
    }
    function markQueueRow(row,playing) {
        row.classList.toggle('is-playing',playing);
        if(playing) row.setAttribute('aria-current','true');
        else row.removeAttribute('aria-current');
    }
    function revealQueueRow(row) {
        const panelTop = queuePanel.getBoundingClientRect().top + queuePanel.clientTop;
        const bounds = row.getBoundingClientRect();
        const below = bounds.bottom - panelTop - queuePanel.clientHeight;
        if(bounds.top < panelTop) queuePanel.scrollTop += bounds.top - panelTop;
        else if(below > 0) queuePanel.scrollTop += below;
    }
    function syncQueue() {
        if(queuePanel.hidden) return;
        renderQueue();
        const rows = queueItems.children;
        for(let index=0;index<rows.length;index++) {
            markQueueRow(rows[index],index === activeQueueIndex);
        }
        window.MusicPlayerPopovers.position();
        const activeRow = rows[activeQueueIndex];
        if(activeRow) revealQueueRow(activeRow);
    }
    new ResizeObserver(() => {
        if(!queuePanel.hidden) window.MusicPlayerPopovers.position();
    }).observe(queuePanel);
    window.addEventListener('musiclan:playing-track-change',syncQueue);
    window.addEventListener('musiclan:connect-queue-change',syncQueue);
    queueButton.onclick = () => {
        window.MusicPlayerPopovers.toggle(queuePanel,queueButton);
        syncQueue();
    };
    syncProgress();
    syncTrack();
})();
