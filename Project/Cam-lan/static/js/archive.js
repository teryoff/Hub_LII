(() => {
    'use strict';
    const list = document.getElementById('archiveList'), dialog = document.getElementById('archiveViewer');
    const video = document.getElementById('archiveVideo'), image = document.getElementById('archiveLive');
    const day = document.getElementById('archiveDate'), seek = document.getElementById('archiveSeek');
    const clock = document.getElementById('archiveTime'), message = document.getElementById('archiveMessage');
    const liveButton = document.getElementById('archiveGoLive'), controls = document.querySelector('.archive-controls');
    const navigation = window.CamLANNavigation;
    const fallbackUrl = '/static/icons/icon/OFFLINE.jpg';
    const canArchive = document.body.dataset.cameraArchive !== 'false';
    const canLive = document.body.dataset.cameraLive !== 'false';
    let recording = null;
    let archiveCameras = new Map(), recordings = new Map();
    let cameras = [], current = null, clips = [], clip = null, live = true, generation = 0, loading = false;
    const hasLive = camera => canLive && camera && cameras.some(item => item.id === camera.id);
    const dateValue = date => `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
    const timeLabel = seconds => new Date(seconds*1000).toLocaleTimeString('ru-RU');
    async function json(url) {
        const response = await fetch(url,{cache:'no-store'}), data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Не удалось загрузить архив');
        return data;
    }
    function stopVideo() { video.onloadedmetadata = null; video.pause(); video.removeAttribute('src'); video.load(); clip = null; }
    function liveControl() { liveButton.hidden = !hasLive(current) || live || recording !== null; }
    function bounds() {
        const start = new Date(`${day.value}T00:00:00`), end = new Date(start);
        end.setDate(end.getDate()+1);
        return [start.getTime()/1000, Math.min(end.getTime()/1000,Date.now()/1000)];
    }
    async function timeline() {
        if (!canArchive || !current || recording || !day.value) return;
        const token = ++generation, [start,end] = bounds();
        try {
            const data = await json(`/api/archive/${encodeURIComponent(current.archive_id || current.id)}?start=${start}&end=${end}`);
            if (token !== generation || !dialog.open || recording) return;
            clips = data.clips;
            seek.min = clips.length ? Math.max(start,clips[0].start) : start;
            seek.max = clips.length ? Math.min(end,clips.at(-1).end-.01) : end;
            seek.disabled = !clips.length;
            if (live) seek.value = seek.max;
            if (!clips.length && !live) message.textContent = 'За эту дату записей нет';
        } catch (error) { if (token === generation) ProjectNotice.report(message,'Не удалось загрузить архив. Проверьте связь с сервером',{key:'archive-load',passive:true}); }
    }
    function play(item, timestamp) {
        window.CamLANAudio?.muteAll();
        image.hidden = true; image.removeAttribute('src'); video.hidden = false; live = false;
        liveControl();
        message.textContent = ''; clip = item;
        const offset = Math.max(0,timestamp-item.start);
        const url = `/api/archive-files/${item.file.split('/').map(encodeURIComponent).join('/')}`;
        const position = () => { video.currentTime = Math.min(offset,Math.max(0,video.duration-.05)); video.play().catch(()=>{}); };
        if (video.getAttribute('src') === url && video.readyState >= 1) position();
        else { video.onloadedmetadata = position; video.src = url; video.load(); }
        clock.textContent = timeLabel(timestamp);
    }
    function at(timestamp) {
        const item = clips.find(entry=>entry.start <= timestamp && entry.end > timestamp);
        if (item) play(item,timestamp);
        else {
            live = false; image.hidden = true; image.removeAttribute('src'); stopVideo();
            liveControl();
            message.textContent = 'В это время записи нет'; clock.textContent = timeLabel(timestamp);
        }
    }
    function goLive() {
        if (!hasLive(current) || recording) return;
        live = true; stopVideo(); video.hidden = true; image.hidden = false;
        liveControl();
        image.src = `/api/cameras/${encodeURIComponent(current.id)}/stream`;
        clock.textContent = 'ПРЯМОЙ ЭФИР';
        message.textContent = current.online ? '' : 'Камера недоступна. Сохранённый архив доступен на шкале времени';
        if (day.value !== dateValue(new Date())) { day.value = dateValue(new Date()); timeline(); }
        seek.value = seek.max;
    }
    async function open(camera, date = '', timestamp = NaN) {
        ++generation; stopVideo(); recording = null; controls.hidden = false;
        window.CamLANViewer.close(); current = camera; clips = []; seek.disabled = true; day.value = dateValue(new Date()); day.max = day.value;
        if (canArchive && /^\d{4}-\d{2}-\d{2}$/.test(date) && date <= day.max) day.value = date;
        const selectedDate = date && day.value === date && canArchive;
        if (!day.value) day.value = day.max;
        document.getElementById('archiveTitle').textContent = camera.name;
        if (!dialog.open) dialog.showModal();
        if (!selectedDate && hasLive(current)) goLive();
        else { live = false; image.hidden = true; image.removeAttribute('src'); video.hidden = true; liveControl(); message.textContent = ''; }
        const loadingTimeline = timeline();
        const token = generation;
        await loadingTimeline;
        if (token !== generation || !dialog.open || live || !clips.length) return;
        const start = Number(seek.min), end = Number(seek.max);
        const position = Number.isFinite(timestamp) ? Math.min(end, Math.max(start, timestamp)) : start;
        seek.value = position;
        at(position);
    }
    function openRecording(item) {
        if (!item || typeof item.name !== 'string') return;
        window.CamLANAudio?.muteAll();
        ++generation; window.CamLANViewer.close(); stopVideo();
        current = null; clips = []; recording = item; live = false;
        controls.hidden = true; liveControl(); image.hidden = true; image.removeAttribute('src'); video.hidden = false;
        message.textContent = '';
        document.getElementById('archiveTitle').textContent = item.name.replace(/\.mp4$/i,'');
        video.onloadedmetadata = ()=>video.play().catch(()=>{});
        video.src = `/api/recordings/${encodeURIComponent(item.name)}`; video.load();
        if (!dialog.open) dialog.showModal();
    }
    function close() { ++generation; current = null; recording = null; clips = []; image.removeAttribute('src'); stopVideo(); }
    async function refresh() {
        if (loading || document.hidden) return;
        loading = true;
        try {
            const [source,archive] = await Promise.all([
                canLive ? json('/api/cameras') : {cameras:[]}, canArchive ? json('/api/archive') : {cameras:[]}
            ]);
            ProjectNotice.clear('archive-list');
            cameras = source.cameras;
            const merged = new Map(cameras.map(camera=>[camera.archive_id || camera.id,camera]));
            for (const item of archive.cameras) {
                const camera = cameras.find(camera=>(camera.archive_id || camera.id)===item.camera) || {id:item.camera,archive_id:item.camera,name:item.name,online:false};
                camera.archive = item; merged.set(item.camera,camera);
            }
            list.replaceChildren();
            for (const camera of merged.values()) {
                const item = document.createElement('button'); item.className = 'recording-item archive-item'; item.type = 'button';
                const icon = document.createElement('span'); icon.className = 'recording-play'; icon.textContent = '▶';
                const copy = document.createElement('span'); copy.className = 'recording-copy';
                const name = document.createElement('span'); name.className = 'recording-name'; name.textContent = camera.name; item.title = 'Открыть эфир и архив: ' + camera.name;
                const meta = document.createElement('span'); meta.className = 'recording-meta';
                meta.textContent = camera.archive ? (hasLive(camera) ? 'ЭФИР · АРХИВ' : 'АРХИВ') : 'ПРЯМОЙ ЭФИР';
                copy.append(name,meta); item.append(icon,copy); item.onclick = () => {
                    navigation.open('archive', {camera:camera.archive_id || camera.id});
                    open(camera);
                };
                list.append(item);
            }
            if (!merged.size) { const empty = document.createElement('p'); empty.className = 'empty-state'; empty.textContent = 'КАМЕРЫ НЕ НАЙДЕНЫ'; list.append(empty); }
            if (dialog.open && !recording && current) { current = merged.get(current.archive_id || current.id) || current; await timeline(); }
            archiveCameras = merged;
            navigation.ready('archive');
        } catch (error) {
            ProjectNotice.error('Не удалось загрузить эфир и архив',{key:'archive-list',passive:true});
            if (!list.querySelector('button')) {
                const unavailable = document.createElement('p');
                unavailable.className = 'recordings-message';
                unavailable.textContent = 'ЭФИР И АРХИВ НЕДОСТУПНЫ';
                list.replaceChildren(unavailable);
            }
        } finally { loading = false; }
    }
    seek.addEventListener('input',()=>{ clock.textContent = timeLabel(Number(seek.value)); });
    seek.addEventListener('change', () => {
        if (!current) return;
        const timestamp = Number(seek.value);
        navigation.open('archive', {camera:current.archive_id || current.id, date:day.value, time:timestamp}, true);
        at(timestamp);
    });
    day.addEventListener('change', () => {
        if (!current || !day.value) return;
        navigation.open('archive', {camera:current.archive_id || current.id, date:day.value}, true);
        image.removeAttribute('src');
        open(current, day.value);
    });
    video.addEventListener('timeupdate',()=>{ if (!recording && !live && clip && !seek.matches(':active')) { const now = clip.start+video.currentTime; seek.value = now; clock.textContent = timeLabel(now); } });
    video.addEventListener('ended',()=>{ if (recording || !clip) return; const next = clips.find(item=>item.start >= clip.end-.1 && item.file !== clip.file); if (next) play(next,next.start); else message.textContent = 'Конец доступного архива'; });
    video.addEventListener('error',()=>{ if (video.hasAttribute('src')) ProjectNotice.report(message,recording ? 'Не удалось открыть запись' : 'Не удалось открыть фрагмент записи'); });
    image.addEventListener('error',()=>{ if (!image.src.endsWith(fallbackUrl)) image.src = fallbackUrl; });
    liveButton.onclick = () => {
        if (!hasLive(current)) return;
        navigation.open('archive', {camera:current.archive_id || current.id}, true);
        goLive();
    };
    document.getElementById('archiveClose').onclick = ()=>dialog.close();
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        close();
        navigation.closed('archive', 'recording');
    });
    dialog.addEventListener('click',event=>{if (event.target === dialog) { const r=dialog.getBoundingClientRect(); if (event.clientX<r.left || event.clientX>r.right || event.clientY<r.top || event.clientY>r.bottom) dialog.close(); }});
    navigation.register('archive', params => {
        const camera = archiveCameras.get(params.get('camera'));
        if (!camera) return false;
        open(camera, params.get('date') || '', parseFloat(params.get('time')));
        return true;
    }, () => dialog.close());
    if (canArchive) {
        navigation.register('recording', params => {
            const item = recordings.get(params.get('record'));
            if (!item || item.camera_id !== params.get('camera')) return false;
            openRecording(item);
            return true;
        }, () => dialog.close());
        document.addEventListener('camlan:recordings', event => {
            recordings = new Map(event.detail.map(item => [item.id, item]));
            navigation.ready('recording');
        });
        document.addEventListener('camlan:open-recording', event => {
            navigation.open('recording', {camera:event.detail.camera_id, record:event.detail.id});
            openRecording(event.detail);
        });
    }
    window.addEventListener('pageshow',event=>{if(event.persisted)video.muted=true;});
    document.addEventListener('visibilitychange',()=>{if (document.hidden) image.removeAttribute('src'); else {if(dialog.open && live && !recording) goLive(); refresh();}});
    refresh(); setInterval(refresh,10000);
})();
