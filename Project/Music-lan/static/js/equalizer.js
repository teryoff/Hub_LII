(() => {
    'use strict';
    const frequencies = [31,62,125,250,500,1000,2000,4000,8000,16000];
    const keys = ['preamp',...frequencies.map(String)];
    const panel = document.getElementById('musicEqualizer');
    const button = document.getElementById('musicEqualizerButton');
    const remoteBand = document.getElementById('musicConnectVolumeBand');
    const remoteInput = document.getElementById('musicConnectVolume');
    const inputs = new Map();
    let state = {enabled:true,preamp_db:-3,bands:Object.fromEntries(frequencies.map(hz => [String(hz),0]))};
    let graph = null;
    let revision = 0;
    let saveTimer = 0;
    let pending = {};
    let saving = false;
    function apply() {
        if(!graph) return;
        const time = graph.context.currentTime;
        graph.preamp.gain.setTargetAtTime(Math.pow(10,(state.enabled ? state.preamp_db : 0)/20),time,.012);
        graph.filters.forEach((filter,index) => {
            filter.gain.setTargetAtTime(state.enabled ? state.bands[String(frequencies[index])] : 0,time,.012);
        });
    }
    function render() {
        for(const [key,input] of inputs) {
            const value = key === 'preamp' ? state.preamp_db : state.bands[key];
            input.value = String(value);
            input.style.setProperty('--eq-fill',(value+12)/(Number(input.max)+12)*100+'%');
            input.closest('label').querySelector('output').textContent = (value>0?'+':'')+value+' дБ';
        }
    }
    async function request(options) {
        const response = await fetch('/api/equalizer',options);
        const payload = await response.json();
        if(!response.ok) throw new Error(payload.error || 'Не удалось сохранить настройки звука');
        return payload;
    }
    async function save() {
        if(saving) return;
        saving = true;
        try {
            await loading;
            while(Object.keys(pending).length) {
                const changes = pending;
                const sentRevision = revision;
                pending = {};
                try {
                    const payload = await request({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)});
                    if(sentRevision === revision) { state = payload.equalizer; render(); apply(); }
                    ProjectNotice.clear('music-equalizer-save');
                } catch(error) {
                    pending = {...changes,...pending,bands:{...changes.bands,...pending.bands}};
                    ProjectNotice.error(error,{key:'music-equalizer-save'});
                    break;
                }
            }
        } finally { saving = false; }
    }
    const loading = request({cache:'no-store'}).then(payload => {
        state = {...payload,...pending,bands:{...payload.bands,...pending.bands}};
        render(); apply();
    }).catch(error => ProjectNotice.error(error,{key:'music-equalizer-load',passive:true}));
    for(const key of keys) {
        const column = document.createElement('label');
        column.className = 'music-eq-band';
        const output = document.createElement('output');
        const slot = document.createElement('span'); slot.className = 'music-eq-slot';
        const caption = document.createElement('span');
        caption.className = 'music-eq-label';
        caption.textContent = key === 'preamp' ? 'PRE' : Number(key)>=1000 ? Number(key)/1000+'K' : key;
        const input = document.createElement('input');
        input.type = 'range'; input.min = '-12'; input.max = key === 'preamp' ? '6' : '12'; input.step = '.5';
        input.dataset.eq = key;
        input.setAttribute('aria-label',key === 'preamp' ? 'Предусиление' : key+' Гц');
        input.title = key === 'preamp' ? 'Предусиление' : key+' Гц';
        input.addEventListener('input',() => {
            const value = Number(input.value);
            revision++;
            state.enabled = true; pending.enabled = true;
            if(key === 'preamp') { state.preamp_db = value; pending.preamp_db = value; }
            else { state.bands[key] = value; pending.bands = {...pending.bands,[key]:value}; }
            render(); apply();
            clearTimeout(saveTimer); saveTimer = setTimeout(save,250);
        });
        slot.addEventListener('wheel',event => {
            if(!event.deltaY || event.ctrlKey) return;
            event.preventDefault();
            const previous = input.value;
            input.stepUp(event.deltaY < 0 ? 1 : -1);
            if(input.value !== previous) input.dispatchEvent(new Event('input',{bubbles:true}));
        },{passive:false});
        slot.append(input); column.append(output,slot,caption);
        inputs.set(key,input);
        document.getElementById('musicEqualizerBands').insertBefore(column,remoteBand);
    }
    function renderRemoteVolume() {
        if (!remoteInput) return;
        remoteBand.hidden = window.MusicConnectPlayer?.desktopAudio() !== false;
        if (remoteBand.hidden) return;
        const volume = window.MusicConnect?.displayVolume();
        const enabled = Boolean(window.MusicConnect?.canSetVolume());
        const level = volume && !volume.muted ? Math.round(volume.level*100) : 0;
        remoteInput.disabled = !enabled;
        remoteInput.value = String(level);
        remoteInput.style.setProperty('--eq-fill',level+'%');
        const label = enabled ? level+'%' : '—';
        remoteBand.querySelector('output').textContent = label;
        remoteInput.setAttribute('aria-valuetext',label);
    }
    remoteInput?.addEventListener('input',() => {
        if (!window.MusicConnect?.setVolume({level:Number(remoteInput.value)/100,muted:false})) {
            renderRemoteVolume();
        }
    });
    button.addEventListener('click',() => {
        renderRemoteVolume();
        window.MusicPlayerPopovers.toggle(panel,button);
    });
    function connect(context,source,limiter) {
        const preamp = context.createGain();
        const filters = frequencies.map((hz,index) => {
            const filter = context.createBiquadFilter();
            filter.frequency.value = hz;
            filter.Q.value = 1.25;
            filter.type = index === 0 ? 'lowshelf' : index === frequencies.length-1 ? 'highshelf' : 'peaking';
            return filter;
        });
        source.connect(preamp);
        let tail = preamp;
        for(const filter of filters) { tail.connect(filter); tail = filter; }
        tail.connect(limiter);
        graph = {context,preamp,filters};
        apply();
        return graph;
    }
    window.MusicEqualizer = {connect,renderRemoteVolume};
    render();
})();
