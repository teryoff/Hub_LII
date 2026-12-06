(() => {
    'use strict';
    const grid = document.getElementById('cameraGrid'), gallery = document.getElementById('cameraGallery');
    const cards = new Map(), viewer = window.CamLANViewer, audio = window.CamLANAudio;
    const fallback = new Image(); fallback.src = '/static/icons/icon/OFFLINE.jpg';
    let order = [], loading = false, animation = 0;
    let frameSource = null, frameSelection = '';
    const errors = {connection_failed:'Нет подключения к камере',read_failed:'Ошибка чтения потока',no_frames:'Камера не присылает кадры'};
    const modeLabel = mode => mode === 'DETECT' ? 'ЗАПИСЬ ПО ДВИЖЕНИЮ' : mode === 'OFF' ? 'КАМЕРА ВЫКЛЮЧЕНА' : 'ЗАПИСЬ ВЫКЛ.';
    function button(label, action, cameraId) {
        const item = document.createElement('button'); item.type = 'button'; item.className = 'camera-action';
        item.textContent = label; item.title = {fullscreen:'На весь экран',mute:'Включить или выключить звук',restart:'Перезапустить камеру'}[action]; item.dataset.action = action; item.dataset.cameraId = cameraId; return item;
    }
    function makeCard(camera) {
        const card = document.createElement('article'); card.className = 'camera-card'; card.dataset.cameraId = camera.id;
        const header = document.createElement('div'); header.className = 'camera-header';
        header.innerHTML = '<div class="camera-identity"><span class="camera-icon"><img alt="" aria-hidden="true"></span><div class="camera-title"><h2></h2></div></div>';
        const expand = button('⛶','fullscreen',camera.id); expand.classList.add('camera-expand');
        expand.setAttribute('aria-label','На весь экран'); header.append(expand);
        const video = document.createElement('div'); video.className = 'camera-video';
        const canvas = document.createElement('canvas'); canvas.className = 'camera-canvas'; canvas.setAttribute('role','img');
        const image = document.createElement('img'); image.className = 'camera-stream-source'; image.alt = '';
        image.setAttribute('aria-hidden','true'); image.loading = 'eager';
        image.onerror = () => { card._streamFailed = true; };
        image.onload = () => { card._loadedFrames = (card._loadedFrames || 0) + 1; };
        video.append(canvas,image);
        const footer = document.createElement('div'); footer.className = 'camera-footer';
        const stats = document.createElement('div'); stats.className = 'camera-stats';
        stats.innerHTML = '<span class="camera-mode"></span><span class="camera-fps"></span><span class="camera-motion"></span><span class="camera-error" role="status"></span>';
        const actions = document.createElement('div'); actions.className = 'camera-actions';
        const mute=button('🔇','mute',camera.id);mute.setAttribute('aria-label','Включить звук');mute.setAttribute('aria-pressed','false');
        actions.append(mute,button('ПЕРЕЗАПУСК','restart',camera.id));
        footer.append(stats,actions); card.append(header,video,footer); grid.append(card); cards.set(camera.id,card);
        card._context = canvas.getContext('2d',{alpha:false}); return card;
    }
    function updateCard(camera) {
        const card = cards.get(camera.id) || makeCard(camera); card._camera = camera;
        card.classList.toggle('is-online',camera.online);
        card.classList.toggle('is-error',!camera.online && !['starting','disabled'].includes(camera.status));
        card.querySelector('h2').textContent = camera.name;
        card.querySelector('.camera-icon img').src = '/static/icons/icon/IP%20CAMERA.png';
        const width = Math.max(160,Number(camera.width)||1920), height = Math.max(120,Number(camera.height)||1080);
        const canvas = card.querySelector('canvas'); canvas.setAttribute('aria-label',camera.name);
        if (canvas.width !== width) { canvas.width = width;card._paintedRevision=null; }
        if (canvas.height !== height) { canvas.height = height;card._paintedRevision=null; }
        card.querySelector('.camera-video').style.aspectRatio = `${width} / ${height}`;
        card.querySelector('.camera-mode').textContent = camera.continuous_recording && camera.mode !== 'OFF' ? 'ПОСТОЯННАЯ ЗАПИСЬ' : modeLabel(camera.mode);
        const fpsNode=card.querySelector('.camera-fps');
        fpsNode.dataset.sourceFps=String(camera.source_fps || 0);
        fpsNode.dataset.decodeFps=String(camera.decode_fps || 0);
        fpsNode.dataset.outputFps=String(camera.fps || 0);
        if (!card._paints) fpsNode.textContent='0.0 кадр/с';
        card.querySelector('.camera-motion').textContent = 'Движение: '+(camera.last_motion === 'NONE' ? 'нет' : camera.last_motion);
        if (!card._busy) ProjectNotice.report(card.querySelector('.camera-error'),errors[camera.error] || camera.error || camera.recording_error || '',{key:'camera-'+camera.id,passive:true});
    }
    function stop(card) {
        card.querySelector('.camera-stream-source').removeAttribute('src'); card._nextPaint = 0;card._paints=[];
    }
    function streams() {
        const activeIds = [];
        for (const [id,card] of cards) {
            const active = !document.hidden && (!viewer.selected || viewer.selected === id);
            const image = card.querySelector('.camera-stream-source');
            if (!active) { if (image.hasAttribute('src')) stop(card); continue; }
            activeIds.push(id);
        }
        const audioIds = audio.selection(activeIds);
        const selection = JSON.stringify([activeIds.slice().sort(),audioIds.slice().sort()]);
        if (selection !== frameSelection) {
            frameSource?.close(); frameSource = null; frameSelection = selection;
            if (activeIds.length) {
                const query = new URLSearchParams();
                activeIds.forEach(id => query.append('camera',id));
                audioIds.forEach(id => query.append('audio',id));
                const source = new EventSource('/api/cameras/frames?' + query);
                frameSource = source;
                source.addEventListener('frame',event => {
                    if (source !== frameSource) return;
                    const frame = JSON.parse(event.data), card = cards.get(frame.id);
                    if (!card || document.hidden || (viewer.selected && viewer.selected !== frame.id)) return;
                    card._streamFailed = false;
                    card.querySelector('.camera-stream-source').src = 'data:image/jpeg;base64,' + frame.jpeg;
                });
                source.addEventListener('audio',event=>{
                    if(source!==frameSource)return;
                    try{audio.receive(JSON.parse(event.data));}catch{}
                });
                source.onerror = () => {
                    if (source !== frameSource) return;
                    activeIds.forEach(id => { const card = cards.get(id); if (card) card._streamFailed = true; });
                };
            }
        }
        if (!animation && !document.hidden && cards.size) animation = requestAnimationFrame(draw);
    }
    function draw(now) {
        animation = 0; if (document.hidden) return;
        for (const [id,card] of cards) {
            if (viewer.selected && viewer.selected !== id) continue;
            card._paints=(card._paints || []).filter(time=>now-time<=2000);
            const fps=card._paints.length>1?(card._paints.length-1)*1000/(now-card._paints[0]):0;
            const fpsNode=card.querySelector('.camera-fps');fpsNode.textContent=`${fps.toFixed(1)} кадр/с`;fpsNode.dataset.displayFps=fps.toFixed(2);
            if (now+.5<(card._nextPaint || 0)) continue;
            const image = card.querySelector('.camera-stream-source'), canvas = card.querySelector('canvas');
            const source = card._camera.online && !card._streamFailed && image.naturalWidth ? image : fallback;
            if (source===fallback) card._paints=[];
            const revision=source===image?card._loadedFrames || 0:'fallback';
            if (card._paintedRevision===revision) continue;
            if (source.naturalWidth) {
                try {
                    card._context.drawImage(source,0,0,canvas.width,canvas.height);
                    card._paintedRevision=revision;
                    if(source===image)card._paints.push(now);
                } catch { continue; }
            }
            const period=1000/Math.max(1,Math.min(30,card._camera.requested_fps || 30));
            card._nextPaint=Math.max((card._nextPaint || now)+period,now);
        }
        if (cards.size) animation = requestAnimationFrame(draw);
    }
    function restoreCard(id) {
        const card = cards.get(id); if (!card) return;
        grid.append(card);
        for (const key of order) { const item = cards.get(key); if (item?.parentElement === grid) grid.append(item); }
    }
    viewer.init({getCard:id=>cards.get(id),restoreCard,change:streams});
    audio.init({getCard:id=>cards.get(id),change:streams});
    window.CamLANWall.init({getCard:id=>cards.get(id),restoreCard,closeSingle:()=>viewer.close()});
    async function refresh() {
        if (loading || document.hidden) return;
        loading = true;
        try {
            const response = await fetch('/api/cameras',{cache:'no-store'});
            if (!response.ok) throw new Error('Не удалось получить список камер');
            ProjectNotice.clear('camera-list');
            const data = await response.json(); order = data.cameras.map(camera=>camera.id);
            const incoming = new Set(order);
            for (const [id,card] of cards) if (!incoming.has(id)) { stop(card); card.remove(); cards.delete(id); }
            data.cameras.forEach(updateCard); viewer.update(order);
            audio.sync(data.cameras);
            for (const id of order) { const card = cards.get(id); if (card.parentElement === grid) grid.append(card); }
            document.getElementById('cameraEmpty').hidden = order.length > 0;
            document.getElementById('cameraEmpty').textContent = 'КАМЕРЫ НЕ НАЙДЕНЫ';
            gallery.classList.toggle('is-empty', !order.length); grid.hidden = !order.length;
            window.CamLANWall.update(order);
            streams();
        } catch (error) {
            ProjectNotice.error('Не удалось получить список камер',{key:'camera-list',passive:true});
            if (!cards.size) { document.getElementById('cameraEmpty').hidden = false; document.getElementById('cameraEmpty').textContent = 'КАМЕРЫ НЕДОСТУПНЫ'; gallery.classList.add('is-empty'); grid.hidden = true; }
        } finally {
            document.getElementById('cameraLoading').hidden = true;
            loading = false;
        }
    }
    async function action(event) {
        const target = event.target.closest('button[data-action]'); if (!target) return;
        const id = target.dataset.cameraId, card = cards.get(id); if (!card) return;
        if (target.dataset.action === 'mute') { audio.toggle(id); return; }
        if (target.dataset.action === 'fullscreen') { viewer.open(id); return; }
        if (card._busy) return;
        const controls = [...card.querySelectorAll('.camera-actions button')];
        controls.forEach(item=>item.disabled = true); card._busy = true;
        const feedback = card.querySelector('.camera-error'); feedback.textContent = '';
        try {
            const response = await fetch(`/api/cameras/${encodeURIComponent(id)}/restart`,{method:'POST'});
            if (!response.ok) throw new Error(`Не удалось выполнить команду (${response.status})`);
            await refresh();
        } catch (error) { ProjectNotice.report(feedback, error.message); }
        finally { card._busy = false; controls.forEach(item=>item.disabled = false); }
    }
    grid.addEventListener('click',action);
    document.getElementById('cameraFullscreenSlot').addEventListener('click',action);
    document.getElementById('reconnectCameras')?.addEventListener('click', async event => {
        const control = event.currentTarget; control.disabled = true; control.textContent = 'ПЕРЕПОДКЛЮЧЕНИЕ…';
        try {
            const response = await fetch('/api/cameras/reconnect',{method:'POST'});
            if (!response.ok) throw new Error();
            await refresh();
        } catch { ProjectNotice.error('Не удалось переподключить камеры',{key:'reconnect'}); }
        finally { setTimeout(()=>{control.disabled = false;control.textContent = 'ПЕРЕПОДКЛЮЧИТЬ';},2000); }
    });
    document.addEventListener('visibilitychange',()=>{streams();if (!document.hidden) refresh();});
    window.addEventListener('pagehide',()=>{frameSource?.close();frameSource = null;frameSelection = '';});
    window.addEventListener('pageshow',streams);
    refresh(); setInterval(refresh,2500);
})();
