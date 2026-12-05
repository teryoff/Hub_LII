(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const {icon, paint} = window.HomeDashboardVisuals;
    const account = JSON.parse($('home-account').textContent);
    const number = new Intl.NumberFormat('ru-RU', {maximumFractionDigits:1});
    const availability = {offline:'Нет связи', stale:'Давно не отвечал', unknown:'Состояние неизвестно',
        disabled:'Отключено', unavailable:'Недоступно'};
    const kinds = {
        temperature:['Температура','thermo'], humidity:['Влажность','drop'],
        illuminance:['Освещённость','sun'], illuminance_lux:['Освещённость','sun'],
        co2:['Углекислый газ','air'], carbon_dioxide:['Углекислый газ','air'],
        pm25:['Частицы PM2.5','air'], voc:['Качество воздуха','air'], pressure:['Давление','air'],
        contact:['Двери и окна','door'], occupancy:['Движение','motion'],
        water_leak:['Протечка','water'], smoke:['Дым','air']
    };
    const leakStorageKey = 'homelan-leak-ack:' + account.id;
    const houseRoom = '$house';
    const scenariosRoom = '$scenarios';
    const tapGestures = ['single', 'double', 'triple'];
    const gestureLabels = {single:'1×', double:'2×', triple:'3×', hold:'Удержание'};
    const tapWindowMs = 320;
    const holdMs = 550;
    const loadingFrames = ['⠙','⠸','⠴','⠦','⠇','⠋'];
    const leakHighlightMs = 3 * 60 * 1000;
    let selected = null, rooms = [], snapshot = {rooms:[], devices:[]}, rights = {control:false},
        online = false, signature = '', polling = false, pollTimer, stopped = false, loaderTimer, switchLoaderTimer;
    const busy = new Set(), views = [], sceneBusy = new Set();
    let scenarioData = [], scenarioError = false, serverClock = null;
    const sceneResults = new Map();
    const sceneHighlights = new Map();
    let houseLeak = null;
    const leakAcks = new Map();
    const lightDialog = window.HomeDashboardLights.create({
        getDevice:id => snapshot.devices.find(device => device.id === id),
        canControl:(device, cap) => !!device && cap.writable && !cap.event_only && allowed(device, cap),
        send:(deviceId, capabilityId, value) => sendValue(deviceId, capabilityId, value)
    });
    selected = roomFromUrl();
    try {
        const entries = JSON.parse(localStorage.getItem(leakStorageKey) || '[]');
        for (const [key, time] of entries) if (typeof key === 'string' && Number.isFinite(time)) leakAcks.set(key, time);
    } catch (_) {}

    function node(tag, className, text) {
        const result = document.createElement(tag);
        if (className) result.className = className;
        if (text !== undefined) result.textContent = text;
        return result;
    }
    function requestId() {
        const bytes = crypto.getRandomValues(new Uint8Array(16));
        return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    }
    async function api(path, method = 'GET', body, timeoutMs = 15000) {
        const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), timeoutMs);
        try {
            const response = await fetch(path, {method, signal:controller.signal, cache:'no-store',
                headers:{'Content-Type':'application/json'}, body:body === undefined ? undefined : JSON.stringify(body)});
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Не удалось выполнить запрос');
            return data;
        } catch (error) {
            if (controller.signal.aborted) throw new Error('HomeLAN не ответил вовремя. Результат неизвестен.');
            throw error;
        } finally { clearTimeout(timeout); }
    }
    function notice(key, text, passive = false) { window.ProjectNotice.show(text, {key, passive}); }
    function roomDevices() { return snapshot.devices.filter(d => (d.room_id || '') === selected); }
    function capKind(cap) {
        if (cap.property === 'illuminance_lux') return 'illuminance';
        if (cap.property === 'carbon_dioxide') return 'co2';
        return cap.property;
    }
    function fresh(device, cap) {
        return online && device.availability === 'online' && device.state_fresh?.[cap.id] === true && device.state[cap.id] != null;
    }
    function leakKey(device, cap) { return device.id + '\0' + cap.id; }
    function leakReport(device, cap) {
        const time = device.field_times?.[cap.id];
        return device.state[cap.id] === true && Number.isFinite(time) && time > 0 ? time : null;
    }
    function leakAcknowledged(device, cap) {
        return leakAcks.get(leakKey(device, cap)) === leakReport(device, cap);
    }
    function leakAlarmUntil(device, cap) {
        const reported = leakReport(device, cap);
        return reported !== null && !leakAcknowledged(device, cap) ? reported * 1000 + leakHighlightMs : 0;
    }
    function acknowledgeLeak(deviceId, cap) {
        const device = snapshot.devices.find(current => current.id === deviceId);
        if (!device) return;
        const time = leakReport(device, cap);
        if (time === null || leakAcknowledged(device, cap)) return;
        leakAcks.set(leakKey(device, cap), time);
        try { localStorage.setItem(leakStorageKey, JSON.stringify([...leakAcks])); } catch (_) {}
        update();
    }
    function display(cap, value) {
        if (value == null) return '—';
        if (cap.boolean_labels && typeof value === 'boolean') return cap.boolean_labels[Number(value)];
        if (cap.value_labels) return cap.value_labels[cap.values.indexOf(value)] ?? String(value);
        if (typeof value === 'number') return Number.isFinite(value) ? number.format(value) : '—';
        if (typeof value === 'boolean') return value ? 'Да' : 'Нет';
        if (typeof value === 'object') return 'Данные получены';
        return String(value);
    }
    function unit(cap) { return cap.display_unit ?? cap.unit ?? ''; }
    function readableValue(cap, value) {
        return display(cap, value) + (value != null && unit(cap) ? ' ' + unit(cap) : '');
    }
    function artwork(device, name) {
        if (!device.icon || /[\\/]/.test(device.icon)) return icon(name, 'device-icon');
        const image = node('img', 'device-icon'); image.alt = ''; image.draggable = false;
        image.src = '/static/icons/icon/' + encodeURIComponent(device.icon);
        image.addEventListener('error', () => image.replaceWith(icon(name, 'device-icon')), {once:true});
        return image;
    }
    function deviceIcon(device) {
        const name = device.name.toLocaleLowerCase('ru-RU');
        if (/розет|socket|outlet/.test(name)) return 'plug';
        if (/лент|подсвет/.test(name)) return 'strip';
        if (/торшер|лампа|бра\b/.test(name)) return 'lamp';
        return 'bulb';
    }
    function empty(title) {
        const root = node('div', 'empty'); root.append(icon('home'), node('strong', '', title));
        return root;
    }
    function roomFromUrl() {
        const params = new URLSearchParams(location.search);
        if (params.get('view') === 'scenarios') return scenariosRoom;
        return params.get('room') ?? houseRoom;
    }
    function roomUrl(id) {
        if (id === houseRoom) return '/';
        const params = id === scenariosRoom ? {view:'scenarios'} : {room:id};
        return '/?' + new URLSearchParams(params);
    }
    function mountRooms() {
        rooms = snapshot.rooms.map(room => ({id:room.id, name:room.name}));
        if (snapshot.devices.some(d => !d.room_id)) rooms.push({id:'', name:'Без комнаты'});
        if (![houseRoom,scenariosRoom].includes(selected) && !rooms.some(r => r.id === selected)) selected = rooms[0]?.id ?? houseRoom;
        rooms.unshift({id:houseRoom, name:'Дом'}, {id:scenariosRoom, name:'Сценарии'});
        const dock = $('room-tabs'), scrollLeft = dock.scrollLeft; dock.replaceChildren();
        rooms.forEach(room => {
            const roomIcon = room.id === houseRoom ? 'home' : room.id === scenariosRoom ? 'scenarios' : null;
            const button = node('a', 'room-tab'); button.href = roomUrl(room.id);
            button.dataset.room = room.id;
            if (roomIcon) {
                button.classList.add('room-icon-tab');
                button.append(icon(roomIcon));
                button.setAttribute('aria-label', room.name);
                button.title = room.id === houseRoom ? 'Показания по всему дому' : 'Открыть сценарии';
            } else {
                button.textContent = room.name;
                button.title = 'Открыть комнату: ' + room.name;
            }
            button.classList.toggle('active', room.id === selected);
            if (room.id === selected) button.setAttribute('aria-current', 'page');
            button.addEventListener('click', event => {
                if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                event.preventDefault();
                if (dragged) return;
                if (location.href !== button.href) history.pushState(null, '', button.href);
                selected = room.id;
                signature = ''; render();
                $('room-tabs').querySelector('[aria-current]')?.scrollIntoView({block:'nearest', inline:'center', behavior:'smooth'});
                window.scrollTo({top:0, behavior:'smooth'});
            });
            dock.append(button);
        });
        dock.scrollLeft = scrollLeft;
        $('room-name').textContent = rooms.find(r => r.id === selected)?.name || 'Мой дом';
        document.querySelector('.dock-settings').hidden = !(rights.settings_access ?? rights.admin);
    }
    function readingGroups(devices) {
        const groups = new Map();
        for (const device of devices) for (const cap of device.capabilities) {
            const kind = capKind(cap);
            if (!cap.readable || cap.event_only || !kinds[kind]) continue;
            // Если устройство отдаёт и сырое значение освещённости, используем показания в люксах.
            if (cap.property === 'illuminance' && device.capabilities.some(c => c.property === 'illuminance_lux' && c.readable)) continue;
            const key = kind + ':' + unit(cap);
            if (!groups.has(key)) groups.set(key, {kind, cap, samples:[]});
            groups.get(key).samples.push({device, cap, value:device.state[cap.id]});
        }
        return [...groups.values()];
    }
    function readingDetail(device, cap, value) {
        return device.name + ': ' + readableValue(cap, value) +
            (value != null && !fresh(device, cap) ? ' · последнее показание' : '') +
            (device.field_times?.[cap.id] ? ' · ' + new Date(device.field_times[cap.id] * 1000).toLocaleString('ru-RU') : '');
    }
    function renderSummary() {
        const strip = $('sensor-strip');
        strip.replaceChildren();
        if (selected === scenariosRoom) {strip.hidden = true;return;}
        if (selected === houseRoom) {
            strip.hidden = true;
            renderHouse();
            return;
        }
        const groups = readingGroups(roomDevices());
        strip.hidden = !groups.length;
        for (const group of groups) {
            // Сервер сохраняет показания во время сна, разрывов связи и перезапуска.
            // Свежесть хранится отдельно от последнего отображаемого значения.
            const known = group.samples.filter(sample => sample.value != null);
            const missing = group.samples.length - known.length;
            let value = 'Нет показаний';
            if (known.length) {
                if (group.kind === 'contact') {
                    const open = known.some(({cap, value}) => /открыт/i.test(display(cap, value)));
                    value = open ? 'Есть открытые' : missing ? known.length + ' закрыто · ' + missing + ' без данных' : 'Всё закрыто';
                } else if (['occupancy','water_leak','smoke'].includes(group.kind)) {
                    const active = known.filter(sample => sample.value === true);
                    value = active.length ? {occupancy:'Есть движение', water_leak:'Обнаружена', smoke:'Обнаружен'}[group.kind] :
                        missing ? 'Часть датчиков без показаний' : {occupancy:'Нет движения', water_leak:'Не обнаружена', smoke:'Не обнаружен'}[group.kind];
                    if (group.kind === 'water_leak' && active.length && active.every(({device, cap}) => leakAcknowledged(device, cap)))
                        value = 'Сброшено';
                } else {
                    const values = known.map(s => s.value).filter(v => typeof v === 'number' && Number.isFinite(v));
                    if (values.length) {
                        const low = Math.min(...values), high = Math.max(...values);
                        value = number.format(low) + (low !== high ? '–' + number.format(high) : '') + (unit(group.cap) ? ' ' + unit(group.cap) : '');
                    }
                }
            }
            const summary = node('article', 'summary'); summary.append(icon(kinds[group.kind][1]));
            const text = node('div'); text.append(node('div', 'summary-name', kinds[group.kind][0]), node('div', 'summary-value', value));
            summary.append(text);
            summary.dataset.cached = String(known.some(({device, cap}) => !fresh(device, cap)));
            summary.title = group.samples.map(({device, cap, value}) => readingDetail(device, cap, value)).join('\n');
            strip.append(summary);
        }
    }
    function roomLabel(device) {
        return snapshot.rooms.find(room => room.id === device.room_id)?.name || 'Без комнаты';
    }
    function roomList(samples) {
        const names = [...new Set(samples.map(({device}) => roomLabel(device)))];
        return names.slice(0, 2).join(', ') + (names.length > 2 ? ' +' + (names.length - 2) : '');
    }
    function summarizeHouse(group) {
        const {kind, samples} = group;
        if (!samples.length) return {value:'Нет датчиков', detail:''};
        const known = samples.filter(sample => sample.value != null);
        if (!known.length) return {value:'Нет показаний', detail:'Без данных: ' + samples.length};

        if (kind === 'contact') {
            const open = known.filter(({cap, value}) => /^(открыт|open)/i.test(display(cap, value)));
            const closed = known.filter(({cap, value}) => /^(закрыт|closed)/i.test(display(cap, value)));
            const missing = samples.length - open.length - closed.length;
            const cached = [...open, ...closed].filter(({device, cap}) => !fresh(device, cap)).length;
            const value = open.length ? 'Открыто: ' + open.length :
                closed.length === samples.length && !cached ? 'Всё закрыто' :
                    closed.length ? 'Закрыто: ' + closed.length : 'Нет показаний';
            const detail = [roomList(open), open.length && closed.length ? 'Закрыто: ' + closed.length : '',
                missing ? 'Без данных: ' + missing : '', cached ? 'Последних: ' + cached : ''].filter(Boolean).join(' · ');
            return {value, detail:detail || 'Датчиков: ' + samples.length};
        }
        const labels = {
            water_leak:['Обнаружена','Не обнаружена'], occupancy:['Есть движение','Нет движения'], smoke:['Обнаружен','Не обнаружен']
        };
        if (labels[kind]) {
            const reports = known.filter(({value}) => typeof value === 'boolean');
            if (!reports.length) return {value:'Нет показаний', detail:'Без данных: ' + samples.length};
            let active = reports.filter(({value}) => value);
            if (kind === 'water_leak' && active.length) {
                const unacknowledged = active.filter(({device, cap}) => !leakAcknowledged(device, cap));
                if (!unacknowledged.length) return {value:'Сброшено', detail:roomList(active) + ' · датчик сообщил «Да»'};
                active = unacknowledged;
            }
            const missing = samples.length - reports.length;
            if (active.length) {
                return {value:labels[kind][0], detail:roomList(active) +
                    (active.some(({device, cap}) => fresh(device, cap)) ? '' : ' · последнее')};
            }
            const cached = reports.filter(({device, cap}) => !fresh(device, cap)).length;
            const detail = [missing ? 'Без данных: ' + missing : '', cached ? 'Последних: ' + cached : ''].filter(Boolean).join(' · ');
            return {value:labels[kind][1], detail:detail || 'Датчиков: ' + reports.length};
        }

        const numeric = known.flatMap(({device, cap, value}) => {
            if (!Number.isFinite(value)) return [];
            if (kind !== 'temperature') return [{device, cap, value}];
            const scale = unit(cap).toUpperCase().replace(/^°/, '');
            if (!['', 'C', 'С', 'F'].includes(scale)) return [];
            return [{device, cap, value:scale === 'F' ? (value - 32) * 5 / 9 : value}];
        });
        if (!numeric.length) return {value:'Нет показаний', detail:''};
        const live = numeric.filter(({device, cap}) => fresh(device, cap));
        const readings = live.length ? live : numeric;
        const average = readings.reduce((total, reading) => total + reading.value, 0) / readings.length;
        const suffix = kind === 'temperature' ? '°C' : unit(group.cap);
        return {value:number.format(average) + (suffix ? ' ' + suffix : ''),
            detail:(live.length ? 'Датчиков: ' : 'Последних показаний: ') + readings.length};
    }
    function renderHouse() {
        const grid = $('house-overview');
        if (!grid) return;
        const groups = readingGroups(snapshot.devices.filter(device => device.enabled));
        const mandatory = ['water_leak', 'contact', 'temperature'];
        const core = mandatory.map(kind => ({
            kind, samples:groups.filter(group => group.kind === kind).flatMap(group => group.samples)
        }));
        houseLeak = null;
        grid.replaceChildren(...[...core, ...groups.filter(group => !mandatory.includes(group.kind))].map(group => {
            const {kind, samples} = group;
            const card = node('article', 'device house-card');
            card.dataset.reading = kind;
            const head = node('div', 'house-heading');
            const title = kind === 'temperature' ? 'Средняя температура' : kind === 'humidity' ? 'Средняя влажность' : kinds[kind][0];
            head.append(icon(kinds[kind][1], 'device-icon'), node('h2', '', title));
            const {value, detail} = summarizeHouse(group);
            card.append(head, node('div', 'house-value', value));
            if (detail) card.append(node('p', 'device-detail', detail));
            card.title = samples.map(({device, cap, value}) =>
                roomLabel(device) + ' · ' + readingDetail(device, cap, value)).join('\n');
            if (kind === 'water_leak') {
                houseLeak = {card, until:samples.reduce((until, {device, cap}) => Math.max(until, leakAlarmUntil(device, cap)), 0)};
            }
            return card;
        }));
        const epoch = serverEpoch();
        if (epoch !== null) updateHouseAlarm(epoch);
    }
    function updateHouseAlarm(epoch) {
        if (houseLeak) houseLeak.card.classList.toggle('alarm', epoch < houseLeak.until);
    }
    function pendingState(device, cap) {
        if (!device.pending?.includes(cap.id)) return false;
        const commands = device.commands?.filter(command => command.capability_id === cap.id && command.status === 'sent');
        if (!serverClock || !commands?.length) return true;
        const now = serverEpoch() / 1000;
        return commands.some(command => !Number.isFinite(command.expires_at) || command.expires_at > now);
    }
    function allowed(device, cap) {
        return online && rights.dashboard_control && device.enabled && !pendingState(device, cap) && !busy.has(device.id + '\0' + cap.id);
    }
    function addSwitchLoader(button) {
        const loader = node('span', 'switch-loader', loadingFrames[0]);
        loader.hidden = true;
        loader.setAttribute('aria-hidden', 'true');
        button.append(loader);
    }
    function setSwitchPending(button, pending) {
        button.setAttribute('aria-busy', String(pending));
        const loader = button.querySelector('.switch-loader');
        if (!pending) loader.textContent = loadingFrames[0];
        loader.hidden = !pending;
    }
    function syncSwitchLoaders() {
        const selector = '.switch-loader:not([hidden])';
        if (!document.querySelector(selector)) {
            clearInterval(switchLoaderTimer);
            switchLoaderTimer = undefined;
        } else if (!switchLoaderTimer && !stopped) {
            let frame = 0;
            switchLoaderTimer = setInterval(() => {
                frame = (frame + 1) % loadingFrames.length;
                document.querySelectorAll(selector).forEach(loader => { loader.textContent = loadingFrames[frame]; });
            }, 130);
        }
    }
    function switchView(device, caps) {
        const bank = caps.length > 1, root = node(bank ? 'article' : 'button', 'device' + (bank ? ' switch-bank wide' : ''));
        root.dataset.device = device.id;
        lightDialog.attach(root, device.id);
        const name = node(bank ? 'h3' : 'h3', bank ? 'bank-title' : 'device-name', device.name);
        const top = node('div', bank ? 'bank-heading' : 'device-top'); top.append(artwork(device, bank ? 'switch' : deviceIcon(device)));
        const status = node('span', 'device-state');
        if (bank) top.append(name, status); else top.append(node('span', 'power-dot'));
        root.append(top);
        const controls = [];
        if (bank) {
            const keys = node('div', 'keys'); keys.style.setProperty('--keys', Math.min(caps.length, 4));
            for (const cap of caps) {
                const button = node('button', 'key'); button.type = 'button'; button.dataset.capability = cap.id;
                const label = node('span', '', cap.name), state = node('span', '', '—'); button.append(label, state);
                addSwitchLoader(button);
                button.onclick = () => sendSwitch(device.id, cap.id); keys.append(button); controls.push({cap, button, state});
            }
            root.append(keys);
        } else {
            root.type = 'button'; root.dataset.capability = caps[0].id; root.onclick = () => sendSwitch(device.id, caps[0].id);
            const state = node('p', 'device-detail'); root.append(name, state); addSwitchLoader(root);
            controls.push({cap:caps[0], button:root, state});
        }
        const update = current => {
            root.classList.toggle('offline', current.availability !== 'online');
            status.textContent = availability[current.availability] || '';
            controls.forEach(({cap, button, state}) => {
                const value = current.state[cap.id], pending = busy.has(current.id + '\0' + cap.id) || pendingState(current, cap);
                button.classList.toggle('on', value === true);
                if (!bank) state.classList.toggle('cached-reading', value != null && !fresh(current, cap));
                button.disabled = !allowed(current, cap) || typeof value !== 'boolean' && (bank || !lightDialog.supports(current));
                button.setAttribute('aria-pressed', String(value === true));
                setSwitchPending(button, pending);
                button.title = current.name + (bank ? ' · ' + cap.name : '') + ' · ' + (typeof value === 'boolean' ? value ? 'Выключить' : 'Включить' : 'Состояние неизвестно') +
                    (!fresh(current, cap) ? ' · нет свежих данных' : '');
                if (lightDialog.supports(current)) button.title += ' · Удерживайте для настройки света';
                button.setAttribute('aria-label', button.title);
                state.hidden = typeof value === 'boolean';
                state.textContent = state.hidden ? '' : (bank ? '—' : 'Нет данных');
            });
        };
        views.push({id:device.id, update}); update(device); return root;
    }
    function addBattery(card, device) {
        const cap = device.capabilities.find(cap => cap.readable && cap.property === 'battery' && cap.type === 'number');
        if (!cap) return;
        const badge = node('span', 'device-battery');
        const gauge = node('span', 'device-battery-icon');
        gauge.setAttribute('aria-hidden', 'true');
        const percent = node('span');
        badge.append(gauge, percent);
        card.append(badge);
        const update = current => {
            const level = current.battery_level ?? current.state[cap.id];
            const known = Number.isFinite(level) && level >= 0 && level <= 100;
            badge.hidden = !known;
            card.classList.toggle('has-battery', known);
            if (!known) return;
            const text = Math.round(level) + '%';
            percent.textContent = text;
            gauge.style.setProperty('--charge', text);
            badge.classList.toggle('cached-reading', !fresh(current, cap));
            badge.title = 'Заряд батареи: ' + text + (!fresh(current, cap) ? ' · последнее показание' : '');
        };
        views.push({id:device.id, update});
        update(device);
    }
    function sensorView(device, cap) {
        const kind = capKind(cap), contact = kind === 'contact';
        const root = node('article', contact ? 'device' : 'device sensor-card');
        root.dataset.device = device.id; root.dataset.sensor = cap.id;
        lightDialog.attach(root, device.id);
        const top = node('div', 'device-top'), status = node('span', 'device-state');
        top.append(artwork(device, kinds[kind]?.[1] || 'switch'), contact ? node('span', 'power-dot') : status);
        const value = node(contact ? 'p' : 'div', contact ? 'device-detail' : cap.type === 'number' ? 'reading' : 'contact-title');
        if (contact) root.append(top, node('h3', 'device-name', device.name), value);
        else root.append(top, value, node('h3', 'device-name', cap.name), node('p', 'device-detail', device.name));
        let alarmUntil = 0;
        const leak = kind === 'water_leak';
        if (leak) {
            root.addEventListener('click', () => acknowledgeLeak(device.id, cap));
            root.addEventListener('keydown', event => {
                if (root.getAttribute('role') !== 'button' || event.repeat || !['Enter', ' '].includes(event.key)) return;
                event.preventDefault();
                acknowledgeLeak(device.id, cap);
            });
        }
        const tickAlarm = leak ? epoch => {
            root.classList.toggle('alarm', epoch !== null && epoch < alarmUntil);
        } : undefined;
        const update = current => {
            const observed = current.state[cap.id], cached = observed != null && !fresh(current, cap);
            const acknowledged = leak && leakAcknowledged(current, cap);
            const canReset = leak && leakReport(current, cap) !== null && !acknowledged;
            if (leak) {
                alarmUntil = leakAlarmUntil(current, cap);
                tickAlarm(serverEpoch());
                root.classList.toggle('leak-reset', canReset);
                if (canReset) {
                    root.setAttribute('role', 'button');
                    root.setAttribute('aria-label', 'Сбросить индикацию протечки: ' + current.name);
                    root.tabIndex = 0;
                } else {
                    root.removeAttribute('role');
                    root.removeAttribute('aria-label');
                    root.removeAttribute('tabindex');
                }
            }
            value.replaceChildren(document.createTextNode(acknowledged ? 'Сброшено' : display(cap, observed)));
            if (contact) {
                const closed = typeof observed === 'boolean' && /^закрыт/i.test(display(cap, observed));
                root.classList.toggle('on', closed);
                value.classList.toggle('bright', closed);
                root.setAttribute('aria-label', current.name + ' · ' + display(cap, observed));
            } else if (observed != null && unit(cap)) value.append(node('small', '', unit(cap)));
            value.classList.toggle('cached-reading', cached);
            status.textContent = acknowledged ? 'Сигнал: Да' : cached ? 'Последнее' : observed == null ? 'Нет данных' : 'Сейчас';
            root.title = current.name + ' · ' + cap.name + (cached ? ' · последнее известное показание' : '') +
                (current.field_times?.[cap.id] ? '\n' + new Date(current.field_times[cap.id] * 1000).toLocaleString('ru-RU') : '');
            if (canReset) root.title += '\nНажмите, чтобы сбросить индикацию';
            if (acknowledged) root.title += '\nИндикация сброшена. Датчик сообщил «Да».';
            root.classList.toggle('offline', current.availability !== 'online');
        };
        views.push({id:device.id, update, tickAlarm}); update(device); return root;
    }
    function bindScenarioGestures(card, id, gestures) {
        const maxTaps = Math.max(0, ...tapGestures.map((gesture, index) => gestures.includes(gesture) ? index + 1 : 0));
        let taps = 0, tapTimer, holdTimer, press = null, suppressClick = false;
        const usable = () => !stopped && !document.hidden && card.isConnected && !card.disabled;
        function resetTaps() {
            clearTimeout(tapTimer);
            taps = 0;
        }
        function finishTaps() {
            const gesture = tapGestures[taps - 1];
            resetTaps();
            if (usable() && gestures.includes(gesture)) runScene(id, gesture);
        }
        function cancelPress(event) {
            if (press?.id !== event.pointerId) return;
            clearTimeout(holdTimer);
            press = null;
            suppressClick = true;
            resetTaps();
        }
        card.addEventListener('pointerdown', event => {
            if (!event.isPrimary || event.button !== 0 || !usable()) return;
            suppressClick = false;
            press = {id:event.pointerId, x:event.clientX, y:event.clientY};
            clearTimeout(tapTimer);
            if (!gestures.includes('hold')) return;
            holdTimer = setTimeout(() => {
                if (!press || !usable()) return;
                suppressClick = true;
                resetTaps();
                runScene(id, 'hold');
            }, holdMs);
        });
        card.addEventListener('pointermove', event => {
            if (press?.id === event.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 10) cancelPress(event);
        });
        card.addEventListener('pointerup', event => {
            if (press?.id !== event.pointerId) return;
            clearTimeout(holdTimer);
            press = null;
            if (taps) tapTimer = setTimeout(finishTaps, tapWindowMs);
        });
        card.addEventListener('pointerleave', cancelPress);
        card.addEventListener('pointercancel', cancelPress);
        card.addEventListener('lostpointercapture', cancelPress);
        card.addEventListener('contextmenu', event => {
            if (event.pointerType === 'touch' || event.sourceCapabilities?.firesTouchEvents) event.preventDefault();
        });
        card.addEventListener('click', event => {
            if (!usable() || !maxTaps || suppressClick && event.detail > 0) return;
            clearTimeout(tapTimer);
            taps += 1;
            if (taps === maxTaps) finishTaps();
            else tapTimer = setTimeout(finishTaps, tapWindowMs);
        });
    }
    function renderScenarios(content, switches) {
        const scenes = scenarioData.filter(scene => scene.enabled && scene.dashboard);
        if (!scenes.length && !switches.length) {content.append(empty(scenarioError ? 'Сценарии недоступны' : 'Сценариев пока нет'));return;}
        const grid = node('section', 'device-grid'); grid.setAttribute('aria-label', 'Сценарии на главной');
        for (const {scene,card} of switches) grid.append(scenarioSwitchView(scene,card));
        for (const scene of scenes) {
            const gestures = scene.dashboard_gestures || ['single'];
            const card = node('button', 'device scenario-device'); card.type = 'button'; card.dataset.scenario = scene.id;
            const hint = gestures.map(gesture => gestureLabels[gesture]).join(' · ');
            card.title = scene.name + ' · ' + hint;
            const top = node('div', 'device-top');top.append(icon('home','device-icon'),node('span','device-state'));
            card.append(top,node('h3','device-name',scene.name));
            bindScenarioGestures(card, scene.id, gestures);
            grid.append(card);
        }
        content.append(grid);
    }
    function switchCards(room) {
        return scenarioData.flatMap(scene=>(scene.switches||[]).filter(card=>card.room_id===room)
            .map(card=>({scene,card})));
    }
    const switchControlId = (graphId,nodeId,number) => JSON.stringify([graphId,nodeId,number]);
    function findSwitch(graphId,nodeId,keyNumber) {
        const scene=scenarioData.find(item=>item.id===graphId);
        const card=scene?.switches?.find(item=>item.id===nodeId);
        return {scene,card,key:card?.keys.find(item=>item.number===keyNumber)};
    }
    function scenarioSwitchView(scene,card) {
        const bank=card.keys.length>1;
        const root=node(bank?'article':'button','device'+(bank?' switch-bank wide':''));
        const top=node('div',bank?'bank-heading':'device-top');
        const name=node('h3',bank?'bank-title':'device-name',card.name);
        top.append(icon('switch','device-icon'),bank?name:node('span','power-dot'));
        root.append(top);
        const bind=(button,key)=>{
            button.type='button';
            addSwitchLoader(button);
            button.dataset.switchControl=switchControlId(scene.id,card.id,key.number);
            button.dataset.switchGraph=scene.id;
            button.dataset.switchNode=card.id;
            button.dataset.switchKey=key.number;
            button.onclick=()=>runScene(scene.id,null,card.id,key.number);
        };
        if(bank){
            const keys=node('div','keys');keys.style.setProperty('--keys',card.keys.length);
            for(const key of card.keys){
                const button=node('button','key');
                button.append(node('span','',key.label||'Клавиша '+key.number));
                bind(button,key);keys.append(button);
            }
            root.append(keys);
        }else{
            root.append(name);
            const key=card.keys[0];
            if(key.label&&key.label!==card.name)root.append(node('p','device-detail',key.label));
            bind(root,key);
        }
        return root;
    }
    function render() {
        mountRooms();
        const content = $('room-content'); content.replaceChildren(); views.length = 0;
        houseLeak = null;
        const devices = roomDevices();
        const roomSwitches = switchCards(selected);
        if (selected === scenariosRoom) renderScenarios(content, roomSwitches);
        else if (selected === houseRoom) {
            const grid = node('section', 'house-grid'); grid.id = 'house-overview';
            grid.setAttribute('aria-label', 'Показания по всему дому');
            content.append(grid);
        } else if (!devices.length&&!roomSwitches.length) content.append(empty('В комнате пока нет устройств'));
        else {
            const grid = node('section', 'device-grid'); grid.setAttribute('aria-label', 'Устройства комнаты');
            for (const {scene,card} of roomSwitches) grid.append(scenarioSwitchView(scene,card));
            const readings = document.createDocumentFragment();
            for (const device of devices) {
                const caps = device.capabilities.filter(c => c.quick_control);
                let primary = caps.length ? switchView(device, caps) : null;
                if (primary) grid.append(primary);
                const sensors = device.capabilities.filter(c => c.readable && !c.event_only && !c.quick_control && c.property !== 'battery' &&
                    (c.compact_reading || kinds[capKind(c)]) && !(c.property === 'illuminance' &&
                        device.capabilities.some(other => other.property === 'illuminance_lux' && other.readable)));
                for (const cap of sensors) {
                    const card = sensorView(device, cap);
                    primary ??= card;
                    readings.append(card);
                }
                if (!primary) {
                    const root = node(rights.admin ? 'a' : 'article', 'device');
                    if (rights.admin) root.href = '/settings';
                    lightDialog.attach(root, device.id);
                    root.title = 'Показания и настройки: ' + device.name;
                    root.append(artwork(device, 'switch'), node('h3', 'device-name', device.name), node('p', 'device-detail', 'Открыть в настройках'));
                    readings.append(root);
                    primary = root;
                }
                addBattery(primary, device);
            }
            grid.append(readings);
            content.append(grid);
        }
        renderSummary();
        updateScenes();
        content.setAttribute('aria-busy', 'false');
        lightDialog.refresh();
    }
    function update() {
        renderSummary();
        document.querySelector('.dock-settings').hidden = !(rights.settings_access ?? rights.admin);
        for (const view of views) {
            const device = snapshot.devices.find(d => d.id === view.id);
            if (device) view.update(device);
        }
        updateScenes();
        lightDialog.refresh();
    }
    function updateScenes() {
        const states = {running:'В работе',waiting:'Ожидание',succeeded:'Выполнено',reported:'Подтверждено',
            dispatched:'Отправлено',failed:'Ошибка',unknown:'Неизвестно',cancelled:'Отменено',skipped:'Пропущено'};
        document.querySelectorAll('[data-scenario]').forEach(card => {
            const id = card.dataset.scenario;
            const scene = scenarioData.find(item => item.id === id), pending = sceneBusy.has(id);
            const permitted = online && (rights.run_scenarios ?? rights.dashboard_control) && scene?.can_run_dashboard;
            card.disabled = !permitted || pending;card.setAttribute('aria-busy',String(pending));
            card.classList.toggle('on', !!permitted && (pending || sceneHighlights.has(id)));
            card.querySelector('.device-state').textContent = pending ? states.running : !online ? 'Нет связи' : !permitted ? 'Нет доступа' : states[sceneResults.get(scene.id)] || 'Готово';
        });
        document.querySelectorAll('[data-switch-control]').forEach(button=>{
            const {scene,card,key}=findSwitch(button.dataset.switchGraph,button.dataset.switchNode,Number(button.dataset.switchKey));
            const pending=sceneBusy.has(button.dataset.switchControl);
            button.disabled=!(online&&(rights.run_scenarios??rights.dashboard_control)&&scene?.can_run_switch&&key?.wired)||pending;
            button.classList.toggle('on',!!key?.value);
            setSwitchPending(button,pending);
            if(card?.mode==='toggle')button.setAttribute('aria-pressed',String(!!key?.value));
            if(!card||!key)return;
            const label=key.label||(card.keys.length>1?'Клавиша '+key.number:'');
            const name=label&&label!==card.name?card.name+' · '+label:card.name;
            const action=!key.wired?'Не подключена':card.mode==='toggle'?(key.value?'Выключить':'Включить'):'Нажать';
            button.title=name+' · '+action;
            button.setAttribute('aria-label',button.title);
        });
        syncSwitchLoaders();
    }
    function layoutSignature() {
        return JSON.stringify([rights.dashboard_control, rights.admin, rights.settings_access, rights.run_scenarios, snapshot.rooms,
            snapshot.devices.map(({state, state_fresh, field_times, observed_at, availability, pending, queued, commands, battery_level, ...config}) => config),
            scenarioError, scenarioData.map(({id, name, enabled, dashboard, dashboard_gestures, can_run_dashboard, switches, can_run_switch}) =>
                ({id, name, enabled, dashboard, dashboard_gestures, can_run_dashboard, can_run_switch,
                  switches:switches?.map(card=>({...card,keys:card.keys.map(({number,wired,label})=>({number,wired,label}))}))}))]);
    }
    async function refresh() {
        if (polling) return false;
        polling = true;
        try {
            const [status, data] = await Promise.all([
                api('/api/status').then(status => { syncServerClock(status.server_time); return status; }),
                api('/api/devices')
            ]);
            rights = status; snapshot = data; online = true;
            const next = layoutSignature();
            if (signature !== next) { signature = next; render(); } else update();
            window.ProjectNotice.clear('home-dashboard');
            clearInterval(loaderTimer);
            return true;
        } catch (error) {
            online = false; update();
            if (!signature) {
                clearInterval(loaderTimer);
                $('room-content').replaceChildren(empty('Не удалось загрузить устройства'));
                $('room-content').setAttribute('aria-busy', 'false');
            }
            notice('home-dashboard', error.message, true); return false;
        } finally { polling = false; }
    }
    async function refreshAfterCommand() {
        // Текущий опрос мог начаться до команды, поэтому после неё всегда читаем состояние заново.
        while (polling && !stopped) await new Promise(resolve => setTimeout(resolve, 40));
        if (!stopped) await refresh();
    }
    async function sendSwitch(deviceId, capabilityId) {
        const device = snapshot.devices.find(d => d.id === deviceId), cap = device?.capabilities.find(c => c.id === capabilityId);
        if (!device || !cap || !allowed(device, cap) || typeof device.state[cap.id] !== 'boolean') return;
        return sendValue(deviceId, capabilityId, !device.state[cap.id]);
    }
    async function sendValue(deviceId, capabilityId, value) {
        const device = snapshot.devices.find(d => d.id === deviceId), cap = device?.capabilities.find(c => c.id === capabilityId);
        if (!device || !cap || !cap.writable || cap.event_only || !allowed(device, cap)) return false;
        const key = deviceId + '\0' + capabilityId; busy.add(key); update();
        const deadline = performance.now() + 5000;
        const remaining = () => {
            const value = deadline - performance.now();
            if (value <= 0) throw new Error('Состояние не подтверждено');
            return value;
        };
        try {
            let command = (await api('/api/devices/' + encodeURIComponent(deviceId) + '/commands', 'POST',
                {capability_id:capabilityId, value, request_id:requestId(), wait_for_device:false,
                    confirmation_timeout_seconds:4}, remaining())).command;
            if (command.status === 'queued') {
                notice('home-command:' + key, 'Команда ожидает появления устройства'); return false;
            }
            const started = performance.now();
            while (command.status === 'sent' && !stopped) {
                await new Promise(resolve => setTimeout(resolve, Math.min(remaining(), performance.now() - started < 2000 ? 150 : 500)));
                if (stopped) break;
                command = (await api('/api/commands/' + encodeURIComponent(command.id), 'GET', undefined, remaining())).command;
            }
            if (!stopped && !['confirmed','reported'].includes(command.status)) throw new Error(command.error || 'Состояние не подтверждено');
            window.ProjectNotice.clear('home-command:' + key);
            return true;
        } catch (error) { notice('home-command:' + key, performance.now() >= deadline ? 'Состояние не подтверждено' : error.message); return false; }
        finally {
            busy.delete(key); update();
            // Медленный опрос состояния не должен удерживать локальную блокировку команды.
            void refreshAfterCommand();
        }
    }
    async function loadScenarios() {
        try {
            scenarioData = (await api('/api/scenarios')).scenarios || []; scenarioError = false;
            window.ProjectNotice.clear('home-scenarios');
        } catch (error) { scenarioError = true; notice('home-scenarios', error.message, true); }
    }
    async function runScene(id, gesture, nodeId=null, keyNumber=null) {
        const scene = scenarioData.find(item => item.id === id);
        const controlId=nodeId?switchControlId(id,nodeId,keyNumber):id;
        if (stopped || !online || !(rights.run_scenarios ?? rights.dashboard_control) || !(nodeId?scene?.can_run_switch:scene?.can_run_dashboard) || sceneBusy.has(controlId)) return;
        clearTimeout(sceneHighlights.get(controlId));
        sceneHighlights.delete(controlId);
        sceneResults.set(controlId,'running');
        sceneBusy.add(controlId); update();
        try {
            const action=nodeId?'dashboard-switch':'dashboard-run';
            const data=nodeId?{request_id:requestId(),entry_id:nodeId,key:keyNumber}:{request_id:requestId(),gesture};
            const response=await api('/api/automation/graphs/'+encodeURIComponent(id)+'/'+action,'POST',data);
            let run=response.run;
            if(nodeId){
                const {card,key}=findSwitch(id,nodeId,keyNumber);
                if(card?.mode==='toggle'&&key)key.value=response.value;
                updateScenes();
            }
            while (['queued','running','waiting'].includes(run.status) && !stopped) {
                await new Promise(resolve => setTimeout(resolve, 500));
                if (!stopped) run = (await api('/api/scenario-runs/' + encodeURIComponent(run.id))).run;
            }
            sceneResults.set(controlId,run.status);
            if (!stopped && !['succeeded','reported','dispatched','skipped'].includes(run.status)) throw new Error(run.error || 'Результат сценария пока не подтверждён');
            if (!nodeId && !stopped && ['succeeded','reported','dispatched'].includes(run.status)) {
                sceneHighlights.set(id, setTimeout(() => {
                    sceneHighlights.delete(id);
                    updateScenes();
                }, 1000));
            }
        } catch (error) {
            if (sceneResults.get(controlId) === 'running') sceneResults.set(controlId,'failed');
            notice('home-scenario:' + controlId, error.message);
        }
        finally {
            if(nodeId&&!stopped)await loadScenarios();
            if(nodeId)sceneResults.delete(controlId);
            sceneBusy.delete(controlId); updateScenes(); await refreshAfterCommand(); update();
        }
    }
    function syncServerClock(value) {
        if (typeof value !== 'string') return;
        const offset = value.match(/(Z|([+-])(\d{2}):(\d{2}))$/);
        const epoch = Date.parse(value);
        if (!offset || !Number.isFinite(epoch)) return;
        const minutes = offset[1] === 'Z' ? 0 : (offset[2] === '-' ? -1 : 1) * (Number(offset[3]) * 60 + Number(offset[4]));
        serverClock = {epoch, offset:minutes * 60000, received:performance.now()};
        clock();
    }
    function serverEpoch() {
        // Момент времени и смещение UTC приходят с сервера.
        // Между синхронизациями местные часы и часовой пояс клиента не используются.
        return serverClock ? serverClock.epoch + Math.max(0, performance.now() - serverClock.received) : null;
    }
    function clock() {
        const epoch = serverEpoch();
        if (epoch === null) { $('clock').textContent = '—'; return; }
        for (const view of views) view.tickAlarm?.(epoch);
        updateHouseAlarm(epoch);
        const date = new Date(epoch + serverClock.offset), hour = date.getUTCHours();
        $('greeting').textContent = (hour < 5 || hour >= 23 ? 'Доброй ночи' : hour < 11 ? 'Доброе утро' : hour < 17 ? 'Добрый день' : 'Добрый вечер') + ', ' + account.username;
        $('clock').textContent = date.toLocaleTimeString('ru-RU', {timeZone:'UTC', hour:'2-digit', minute:'2-digit', hourCycle:'h23'});
        $('clock').dateTime = new Date(epoch).toISOString();
        $('date').textContent = date.toLocaleDateString('ru-RU', {timeZone:'UTC', weekday:'long', day:'numeric', month:'long'});
        $('date').dateTime = date.toISOString().slice(0, 10);
        paint(hour + date.getUTCMinutes() / 60 + date.getUTCSeconds() / 3600);
    }
    const dock = $('room-tabs'); let drag = null, dragged = false;
    dock.addEventListener('wheel', event => {
        if (dock.scrollWidth <= dock.clientWidth) return;
        const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
        const scale = event.deltaMode === 1 ? 18 : event.deltaMode === 2 ? dock.clientWidth : 1;
        dock.scrollLeft += delta * scale; event.preventDefault();
    }, {passive:false});
    dock.addEventListener('pointerdown', event => {
        if (event.pointerType !== 'mouse' || event.button !== 0) return;
        drag = {id:event.pointerId, x:event.clientX, scroll:dock.scrollLeft}; dragged = false;
    });
    dock.addEventListener('pointermove', event => {
        if (!drag || event.pointerId !== drag.id) return;
        const delta = event.clientX - drag.x;
        if (Math.abs(delta) > 5) { dragged = true; dock.classList.add('dragging'); dock.setPointerCapture(event.pointerId); }
        if (dragged) { dock.scrollLeft = drag.scroll - delta; event.preventDefault(); }
    });
    const endDrag = () => { drag = null; dock.classList.remove('dragging'); setTimeout(() => { dragged = false; }, 0); };
    dock.addEventListener('pointerup', endDrag); dock.addEventListener('pointercancel', endDrag); dock.addEventListener('lostpointercapture', endDrag);
    function stepRoom(direction, keepFocus = false) {
        if (rooms.length < 2 || dragged) return false;
        const current = rooms.findIndex(room => room.id === selected);
        const next = (current + direction + rooms.length) % rooms.length;
        const button = dock.querySelectorAll('.room-tab')[next];
        if (!button) return false;
        button.click();
        if (keepFocus) dock.querySelector('[aria-current="page"]')?.focus({preventScroll:true});
        return true;
    }
    window.addEventListener('popstate', () => {
        selected = roomFromUrl();
        signature = '';
        render();
    });
    document.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || event.defaultPrevented || event.repeat ||
            event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.isComposing) return;
        const target = event.target instanceof Element ? event.target : document.activeElement;
        if (target?.isContentEditable || target?.closest('input,textarea,select,[role="slider"],[role="spinbutton"],[role="textbox"],[role="combobox"]') ||
            document.querySelector('dialog[open],[aria-modal="true"]')) return;
        if (stepRoom(event.key === 'ArrowRight' ? 1 : -1, !!target?.closest('.room-tabs'))) event.preventDefault();
    });
    const content = document.body, contacts = new Set();
    const swipeExcluded = '.room-dock,.sensor-strip,dialog,[aria-modal="true"],input,textarea,select,[contenteditable],[role="slider"]';
    let swipe = null, suppressClickUntil = 0;
    content.addEventListener('pointerdown', event => {
        if (!['touch','pen'].includes(event.pointerType)) return;
        contacts.add(event.pointerId);
        if (contacts.size !== 1 || !event.isPrimary ||
            event.target.closest(swipeExcluded)) { swipe = null; return; }
        swipe = {id:event.pointerId, x:event.clientX, y:event.clientY, horizontal:false};
    }, {passive:true});
    content.addEventListener('pointermove', event => {
        if (!swipe || swipe.id !== event.pointerId) return;
        const dx = Math.abs(event.clientX - swipe.x), dy = Math.abs(event.clientY - swipe.y);
        if (!swipe.horizontal) {
            if (dy > 12 && dy > dx) { swipe = null; return; }
            if (dx < 12 || dx < dy * 1.2) return;
            swipe.horizontal = true; content.setPointerCapture(event.pointerId);
        }
        suppressClickUntil = performance.now() + 500;
        if (event.cancelable) event.preventDefault();
    });
    function finishSwipe(event) {
        contacts.delete(event.pointerId);
        if (!swipe || swipe.id !== event.pointerId) return;
        const gesture = swipe; swipe = null;
        if (!gesture.horizontal) return;
        suppressClickUntil = performance.now() + 500;
        if (event.type !== 'pointerup') return;
        const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
        if (Math.abs(dx) >= 32 && Math.abs(dx) >= Math.abs(dy) * 1.2) stepRoom(dx < 0 ? 1 : -1);
    }
    content.addEventListener('pointerup', finishSwipe);
    content.addEventListener('pointercancel', finishSwipe);
    content.addEventListener('lostpointercapture', event => {
        if (event.target === content && swipe?.id === event.pointerId) swipe = null;
    });
    content.addEventListener('click', event => {
        if (event.detail && !event.target.closest(swipeExcluded) && performance.now() < suppressClickUntil) {
            suppressClickUntil = 0; event.preventDefault(); event.stopImmediatePropagation();
        }
    }, true);
    let pollCount = 0;
    async function poll() {
        if (stopped) return;
        if (!document.hidden) {
            const reloadScenes = pollCount++ % 5 === 0 || scenarioError;
            await Promise.all([refresh(), reloadScenes ? loadScenarios() : Promise.resolve()]);
            if (reloadScenes && signature && !stopped) {
                const next = layoutSignature();
                if (next !== signature) { signature = next; render(); }
                else updateScenes();
            }
        }
        if (!stopped) pollTimer = setTimeout(poll, 4000);
    }
    window.addEventListener('pagehide', () => {
        stopped = true; clearTimeout(pollTimer); clearInterval(loaderTimer); clearInterval(switchLoaderTimer); switchLoaderTimer = undefined;
    });
    window.addEventListener('pageshow', event => { if (event.persisted) { stopped = false; clock(); poll(); } });
    document.addEventListener('visibilitychange', () => { if (!document.hidden && !stopped) { clock(); refresh(); } });
    let frame = 0;
    loaderTimer = setInterval(() => {
        const loader = document.querySelector('.loader');
        if (loader) {frame = (frame + 1) % loadingFrames.length;loader.textContent = loadingFrames[frame];}
    }, 130);
    clock(); setInterval(clock, 1000); poll();
})();
