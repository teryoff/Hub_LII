(() => {
    'use strict';
    // Прослушивание действует только на этой странице и не сохраняется.
    let context = null, changed = () => {}, allowed = new Set(), enabled = new Set(), getCard = () => null;
    const playing = new Map();
    function stop(id) {
        const state = playing.get(id);
        if (state) {
            for (const source of state.sources) { try { source.stop(); } catch {} source.disconnect(); }
            state.gain.disconnect(); playing.delete(id);
        }
    }
    function paint(id) {
        const button = getCard(id)?.querySelector('[data-action="mute"]');
        if (!button) return;
        const audible = enabled.has(id);
        button.textContent = audible ? '🔊' : '🔇';
        button.setAttribute('aria-label', audible ? 'Выключить звук' : 'Включить звук');
        button.setAttribute('aria-pressed', String(audible));
        button.classList.toggle('is-audible', audible);
    }
    function mute(id) { enabled.delete(id); stop(id); paint(id); }
    function muteAll() { for (const id of enabled) mute(id); changed(); }
    async function toggle(id) {
        if (enabled.has(id)) { mute(id); changed(); return; }
        const card = getCard(id);
        if (!card || card._camera.mode === 'OFF') return;
        try {
            const Audio = window.AudioContext || window.webkitAudioContext;
            if (!Audio) throw new Error('В этом браузере звук недоступен');
            if (!context) context = new Audio({latencyHint:'interactive'});
            enabled.add(id); paint(id);
            await context.resume();
            if (!enabled.has(id) || document.hidden) { mute(id); return; }
            if (context.state !== 'running') throw new Error('Браузер не разрешил звук');
            changed();
        } catch (error) {
            mute(id); ProjectNotice.report(card.querySelector('.camera-error'), error.message);
        }
    }
    function selection(ids) {
        allowed = new Set(ids);
        for (const id of playing.keys()) if (!allowed.has(id)) stop(id);
        return ids.filter(id => enabled.has(id) && getCard(id)?._camera.mode !== 'OFF');
    }
    function receive(packet) {
        if (!context || context.state !== 'running' || !enabled.has(packet.id) || !allowed.has(packet.id) || document.hidden) return;
        if (![24000,48000].includes(packet.rate) || typeof packet.pcm !== 'string' || packet.pcm.length > 32768) return;
        const bytes = atob(packet.pcm);
        if (bytes.length % 2) return;
        let state = playing.get(packet.id);
        if (state?.epoch !== packet.epoch) { stop(packet.id); state = null; }
        if (!state) {
            const gain = context.createGain(); gain.connect(context.destination);
            state = {gain, sources:new Set(), next:0, epoch:packet.epoch}; playing.set(packet.id,state);
        }
        // Ограничиваем задержку после переподключения, фоновой паузы или замедления устройства.
        if (state.next > context.currentTime + .4) { stop(packet.id); return; }
        const buffer = context.createBuffer(1,bytes.length/2,packet.rate), output = buffer.getChannelData(0);
        for (let i=0;i<output.length;i++) { let value=bytes.charCodeAt(i*2)|(bytes.charCodeAt(i*2+1)<<8); if (value>=32768) value-=65536; output[i]=value/32768; }
        const source = context.createBufferSource(); source.buffer=buffer; source.connect(state.gain);
        const start = Math.max(context.currentTime+.055,state.next); state.next=start+buffer.duration;
        state.sources.add(source); source.onended=()=>{state.sources.delete(source);source.disconnect();}; source.start(start);
    }
    function sync(cameras) {
        const known = new Set(cameras.map(camera=>camera.id));
        for (const id of enabled) if (!known.has(id) || cameras.find(camera=>camera.id===id).mode==='OFF') mute(id);
        for (const camera of cameras) {
            paint(camera.id);
            if (enabled.has(camera.id) && camera.audio_status==='unavailable') {
                const feedback=getCard(camera.id)?.querySelector('.camera-error');
                if(feedback && !feedback.textContent)feedback.textContent='Звук камеры недоступен';
            }
        }
    }
    document.addEventListener('visibilitychange',()=>{if(document.hidden)muteAll();});
    window.addEventListener('pagehide',muteAll);
    window.addEventListener('pageshow',event=>{if(event.persisted)muteAll();});
    window.CamLANAudio={init(options){getCard=options.getCard;changed=options.change;},toggle,selection,receive,sync,muteAll};
})();
