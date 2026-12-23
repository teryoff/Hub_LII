(() => {
    const player = window.MusicConnectPlayer;
    const button = document.getElementById('musicConnectButton');
    if (!player || !button) return;
    const devices = document.getElementById('musicConnectDevices');
    const list = document.getElementById('musicConnectList');
    const status = document.getElementById('musicConnectStatus');
    const fullscreen = document.getElementById('musicFullscreenLayer');
    const popovers = window.MusicPlayerPopovers;

    const randomId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2,'0')).join('');
    const device = randomId();
    const key = randomId();
    let browserId = device;
    try {
        const saved = localStorage.getItem('musiclan.connectBrowser');
        if (/^[a-f0-9]{32}$/.test(saved || '')) browserId = saved;
        else localStorage.setItem('musiclan.connectBrowser',browserId);
    } catch { /* Поиск устройств может работать без хранилища браузера. */ }
    const ua = navigator.userAgent;
    const platform = navigator.userAgentData?.mobile || /Android|iPhone|iPad/i.test(ua) ? 'Телефон' : 'ПК';
    const browser = /Edg(?:A|iOS)?\//.test(ua) ? 'Edge' : /Firefox|FxiOS/.test(ua) ? 'Firefox'
        : /Chrome|CriOS/.test(ua) ? 'Chrome' : /Safari/.test(ua) ? 'Safari' : '';
    const name = browser ? platform + ' · ' + browser : platform;
    let link, connecting, disconnecting, snapshot, socket, reconnectTimer;
    let remote, remoteSample = 0, remoteQueue = [], queueUpload, queueDownload;
    let outgoingSelection, selectionDownload;
    let playbackSubscription, lastState, stateScheduled, forceState;
    let volumeDraft, volumeTimer, volumeSending;
    let available = false;
    let active = true;
    let retryDelay = 150;
    let messageId = 0;
    let applied = 0;
    let commandTail = Promise.resolve();
    let renderedList = '';
    const pending = new Map();

    function send(op, fields = {}) {
        if (socket?.readyState !== WebSocket.OPEN) return false;
        socket.send(JSON.stringify({op,...fields}));
        return true;
    }

    function request(op, fields = {}) {
        return new Promise((resolve,reject) => {
            const id = ++messageId;
            if (!send(op,{id,...fields})) {
                reject(new Error('Связь с MusicLAN недоступна'));
                return;
            }
            const deadline = setTimeout(() => {
                pending.delete(id);
                reject(new Error('Устройство не ответило'));
            },5000);
            pending.set(id,{resolve,reject,deadline});
        });
    }

    function displayState() {
        if (link?.role !== 'controller' || !remote) return null;
        const {position,duration,running} = remote;
        const elapsed = available && link.online && running ? (performance.now() - remoteSample)/1000 : 0;
        return {...remote,position:duration > 0 ? Math.min(duration,position+elapsed) : position};
    }

    function displayQueue() {
        return link?.role === 'controller' ? remoteQueue : null;
    }

    function displayVolume() {
        return link?.role === 'controller' && remote?.volume
            ? volumeDraft ?? remote.volume
            : null;
    }

    function canSetVolume() {
        return Boolean(available && link?.online && displayVolume());
    }

    function clearVolumeDraft() {
        clearTimeout(volumeTimer);
        volumeTimer = volumeDraft = undefined;
    }

    function scheduleVolume() {
        if (volumeTimer || volumeSending) return;
        volumeTimer = setTimeout(async () => {
            volumeTimer = undefined;
            const volume = volumeDraft;
            if (!volume || !canSetVolume()) {
                clearVolumeDraft();
                player.renderVolume();
                return;
            }
            volumeSending = true;
            try {
                await request('volume',{link:link.id,volume});
            } catch (error) {
                if (volumeDraft) report(error);
            } finally {
                volumeSending = false;
                if (volumeDraft === volume) {
                    volumeDraft = undefined;
                    player.renderVolume();
                } else if (volumeDraft) {
                    scheduleVolume();
                }
            }
        },25);
    }

    function setVolume(volume) {
        if (!displayVolume()) return null;
        if (!canSetVolume()) return report(new Error('Устройство переподключается'));
        volumeDraft = volume;
        player.renderVolume();
        scheduleVolume();
        return true;
    }

    function report(error) {
        ProjectNotice.error(error.name === 'AbortError' ? 'Устройство не ответило' : error.message,
            {key:'music-connect'});
        return false;
    }

    function renderDevices() {
        if (devices.hidden) return;
        const items = available && !link ? snapshot?.devices || [] : [];
        status.textContent = !available ? 'Связь с MusicLAN недоступна'
            : connecting || items.length ? ''
            : 'Откройте MusicLAN на другом устройстве под этим же аккаунтом';
        status.hidden = !status.textContent;
        const signature = JSON.stringify([items,connecting]);
        if (signature === renderedList) {
            popovers.position();
            return;
        }
        renderedList = signature;
        list.replaceChildren();
        for (const item of items) {
            const row = document.createElement('button');
            row.type = 'button';
            row.className = 'ui-button music-connect-device';
            row.disabled = item.busy || Boolean(connecting);
            const label = document.createElement('strong');
            const duplicate = items.some(other => other.id !== item.id && other.name === item.name);
            label.textContent = duplicate ? item.name + ' · ' + item.id.slice(-4) : item.name;
            const info = document.createElement('span');
            if (connecting === item.id) {
                row.setAttribute('aria-busy', 'true');
                info.className = 'music-connect-spinner';
                info.setAttribute('aria-label', 'Подключение');
            } else {
                info.textContent = item.busy ? 'Подключено' : item.playing ? 'Сейчас играет' : 'Доступно';
            }
            row.append(label,info);
            row.onclick = () => connectDevice(item.id);
            list.append(row);
        }
        popovers.position();
    }

    async function connectDevice(target) {
        if (connecting || link) return;
        connecting = target;
        renderDevices();
        try {
            await request('connect',{target});
        } catch (error) { report(error); }
        finally {
            connecting = false;
            renderDevices();
        }
    }

    function control(command, local) {
        if (link?.role === 'controller') {
            const id = link.id;
            const run = async () => {
                if (link?.id !== id) return false;
                if (command.kind === 'selection') return uploadSelection(id,command);
                await request('command',{link:id,command});
                return true;
            };
            if (!outgoingSelection && command.kind !== 'selection') return run().catch(report);
            const pending = Promise.resolve(outgoingSelection).then(run).catch(report);
            outgoingSelection = pending;
            void pending.finally(() => {
                if (outgoingSelection === pending) outgoingSelection = undefined;
            });
            return pending;
        }
        if (link?.role === 'output') {
            const id = link.id;
            commandTail = commandTail.then(() => link?.id === id && local()).catch(report);
            return commandTail;
        }
        return null;
    }

    async function transferQueue(files, transmit) {
        const total = files.length;
        const encoder = new TextEncoder();
        let sent = 0;
        for (let offset = 0; offset < total || offset === 0;) {
            let tracks = files.slice(offset,offset+48);
            while (tracks.length > 1 && encoder.encode(JSON.stringify(tracks)).length > 96*1024) {
                tracks = tracks.slice(0,Math.ceil(tracks.length/2));
            }
            if (await transmit({offset,total,tracks}) === false) return false;
            if (!total) break;
            offset += tracks.length;
            if (++sent >= 64 && offset < total) await new Promise(resolve => setTimeout(resolve,20));
        }
        return true;
    }

    async function uploadQueue(job) {
        const {files,id}=job;
        try {
            await transferQueue(files, chunk => {
                if (queueUpload !== job || !available || link?.id !== id || !link.online) return false;
                return request('queue',{link:id,...chunk});
            });
        } catch {
            if (queueUpload === job) queueUpload = null;
        }
    }

    async function uploadSelection(id,{files,file,folder}) {
        const selection = randomId();
        const complete = await transferQueue(files, chunk => {
            if (!available || link?.id !== id || !link.online) throw new Error('Устройство переподключается');
            return request('select_queue',{link:id,selection,...chunk});
        });
        if (!complete || link?.id !== id) return false;
        await request('command',{link:id,command:{kind:'selection',file,folder,selection}});
        return true;
    }

    function receiveSelection(data) {
        if (data.offset === 0) {
            selectionDownload = {id:data.selection,total:data.total,files:[]};
        }
        if (selectionDownload?.id !== data.selection || selectionDownload.total !== data.total
                || selectionDownload.files.length !== data.offset) return;
        selectionDownload.files.push(...data.tracks);
    }

    function localChanged(force = false) {
        forceState ||= force;
        if (stateScheduled) return;
        stateScheduled = true;
        queueMicrotask(() => {
            const forced = forceState;
            forceState = stateScheduled = false;
            if (!available || link?.role === 'controller') return;
            const state = player.state();
            const output = link?.role === 'output';
            const signature = JSON.stringify([state.file,state.playing,state.running,state.duration,state.volume,state.repeat]);
            if (forced || signature !== lastState) {
                if (send(output ? 'state' : 'presence',{link:link?.id,state})) lastState = signature;
            }
            if (!output) return;
            const subscription = player.subscription();
            if (subscription && subscription.ticket !== playbackSubscription) {
                const id = link.id;
                playbackSubscription = subscription.ticket;
                request('observe',{link:id,...subscription}).then(() => {
                    if (available && link?.id === id && playbackSubscription === subscription.ticket) {
                        player.setPushPlayback(true);
                    }
                }).catch(() => {
                    if (link?.id === id && playbackSubscription === subscription.ticket) playbackSubscription = undefined;
                });
            }
            const files = player.queue();
            if (link.online && queueUpload?.files !== files) {
                queueUpload = {files,id:link.id};
                void uploadQueue(queueUpload);
            }
        });
    }

    function applySnapshot(data) {
        const before = link;
        const changed = before?.id !== data.link?.id;
        if (!data.link?.online && before?.online && remote) {
            remote = displayState();
            remoteSample = performance.now();
        }
        snapshot = data;
        link = data.link;
        if (changed) {
            clearVolumeDraft();
            remote = undefined;
            remoteQueue = [];
            queueDownload = undefined;
            outgoingSelection = selectionDownload = undefined;
            playbackSubscription = undefined;
            commandTail = Promise.resolve();
            applied = 0;
            if (before?.role === 'output') player.setPushPlayback(false);
            player.setController(link?.role === 'controller');
            player.render(true,true);
            if (link && !devices.hidden) {
                const returnFocus = devices.contains(document.activeElement) || document.activeElement === document.body;
                popovers.close();
                if (returnFocus) button.focus({preventScroll:true});
            }
        }
        if (changed || before?.online !== link?.online) {
            queueUpload = undefined;
            localChanged(true);
            player.renderVolume();
        }
        button.setAttribute('aria-pressed',String(Boolean(link)));
        button.title = link ? 'Отключиться · ' + link.peer : 'Устройства воспроизведения';
        button.setAttribute('aria-label',button.title);
        fullscreen.classList.toggle('is-connect-output',link?.role === 'output' && player.desktopAudio());
        renderDevices();
    }

    function applyCommand(command, linkId, files) {
        commandTail = commandTail.then(async () => {
            if (link?.id !== linkId || link.role !== 'output') return;
            let failed = false;
            if (command.seq > applied) {
                try {
                    failed = await player.execute(command,files) === false;
                } catch {
                    failed = true;
                }
                if (link?.id !== linkId) return;
                applied = command.seq;
                localChanged();
            }
            send('ack',{link:linkId,seq:command.seq,failed});
        });
    }

    function applyMessage(data) {
        if (data.reply) {
            const waitingReply = pending.get(data.reply);
            if (!waitingReply) return;
            clearTimeout(waitingReply.deadline);
            pending.delete(data.reply);
            if (data.error) waitingReply.reject(new Error(data.error));
            else waitingReply.resolve(data);
            return;
        }
        if (data.event === 'snapshot') {
            applySnapshot(data);
            return;
        }
        if (data.event === 'likes_changed') {
            window.MusicTrackLikes?.resync();
            return;
        }
        if (!link || data.link !== link.id) return;
        if (data.event === 'state') {
            const changed = remote?.file !== data.state.file;
            remote = data.state;
            if (!remote.volume) clearVolumeDraft();
            remoteSample = performance.now();
            player.render(changed);
        } else if (data.event === 'volume' && link.role === 'output') {
            player.applyVolume(data.volume);
        } else if (data.event === 'select_queue' && link.role === 'output') {
            receiveSelection(data);
        } else if (data.event === 'command') {
            const selection = data.command.kind === 'selection' && selectionDownload?.id === data.command.selection
                ? selectionDownload
                : null;
            if (selection) selectionDownload = undefined;
            const files = selection && selection.files.length === selection.total ? selection.files : undefined;
            applyCommand(data.command,data.link,files);
        } else if (data.event === 'command_error') {
            report(new Error('Устройство не выполнило команду'));
        } else if (data.event === 'playback') {
            player.applyStreamState(data.state);
        } else if (data.event === 'queue') {
            if (data.offset === 0) queueDownload = [];
            if (!queueDownload || queueDownload.length !== data.offset) return;
            queueDownload.push(...data.tracks);
            if (queueDownload.length === data.total) {
                remoteQueue = queueDownload;
                queueDownload = undefined;
                player.render(false,true);
            }
        }
    }

    function connect() {
        if (!active || socket) return;
        clearTimeout(reconnectTimer);
        const url = new URL('/api/music-connect',location.href);
        url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        const client = new WebSocket(url);
        socket = client;
        client.onopen = async () => {
            try {
                const desktopAudio = player.desktopAudio();
                await request('hello',{device,key,name,browser:browserId,desktop_audio:desktopAudio,
                    mobile_volume_control:!desktopAudio,state:player.state()});
                if (socket !== client) return;
                available = true;
                retryDelay = 150;
                lastState = queueUpload = playbackSubscription = undefined;
                queueDownload = undefined;
                renderDevices();
                player.renderVolume();
                localChanged(true);
                window.MusicTrackLikes?.resync();
            } catch { client.close(); }
        };
        client.onmessage = event => {
            if (socket === client) applyMessage(JSON.parse(event.data));
        };
        client.onclose = () => {
            if (socket !== client) return;
            remote = displayState() ?? undefined;
            remoteSample = performance.now();
            socket = undefined;
            available = false;
            clearVolumeDraft();
            player.renderVolume();
            if (link?.role === 'output') player.setPushPlayback(false);
            for (const reply of pending.values()) {
                clearTimeout(reply.deadline);
                reply.reject(new Error('Соединение прервано'));
            }
            pending.clear();
            renderDevices();
            if (active) {
                reconnectTimer = setTimeout(connect,retryDelay);
                retryDelay = Math.min(5000,retryDelay*2);
            }
        };
    }

    button.onclick = async () => {
        if (!link) {
            popovers.toggle(devices,button);
            renderDevices();
            connect();
            return;
        }
        if (disconnecting) return;
        disconnecting = true;
        try { await request('disconnect',{link:link.id}); }
        catch (error) { report(error); }
        finally {
            disconnecting = false;
        }
    };
    document.addEventListener('visibilitychange',() => {
        if (!document.hidden) {
            connect();
        }
    });
    window.addEventListener('pagehide',event => {
        active = false;
        clearTimeout(reconnectTimer);
        if (!event.persisted) send('leave');
        socket?.close();
    });
    window.addEventListener('pageshow',event => {
        active = true;
        if (event.persisted) connect();
    });
    window.MusicConnect = {control,displayState,displayQueue,displayVolume,canSetVolume,setVolume,localChanged};
    connect();
})();
