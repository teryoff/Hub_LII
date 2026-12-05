(() => {
    const {element, button, capability} = window.HomeControls;
    const $ = id => document.getElementById(id);
    let rights = {}, snapshot = {rooms: [], devices: []}, filter = '*', search = '', signature = '', controls = [], refreshing = false;
    let activeDetails = null;
    let refreshFinished = Promise.resolve();
    const labels = {online:'На связи', offline:'Не в сети', unknown:'Состояние неизвестно', stale:'Показания устарели', unavailable:'Адаптер не подключён', disabled:'Отключено администратором'};
    async function api(path, method = 'GET', body, timeoutMs = 15000) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), timeoutMs);
        try {
            const response = await fetch(path, {method, signal:controller.signal, headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
            const data = await response.json().catch(error => {
                if (controller.signal.aborted) throw error;
                return {};
            });
            if (!response.ok) throw Object.assign(new Error(data.error || 'Ошибка запроса'), {code:data.code});
            return data;
        } catch (error) {
            if (controller.signal.aborted) throw new Error('HomeLAN не ответил вовремя. Результат неизвестен; команда автоматически не повторяется.');
            throw error;
        } finally { clearTimeout(timer); }
    }
    const path = id => encodeURIComponent(id);
    function field(label, value, options) {
        const wrapper = element('label', 'dialog-field'); wrapper.append(element('span', '', label));
        const input = element(options ? 'select' : 'input');
        input.setAttribute('aria-label', label);
        if (options) for (const [key, text] of options) { const option = element('option', '', text); option.value = key; input.append(option); }
        else input.maxLength = 120;
        input.value = value; wrapper.append(input); $('dialog-fields').append(wrapper); return input;
    }
    function dialog(title, build, save, destructive = false) {
        activeDetails = null;
        $('dialog-title').textContent = title; $('dialog-fields').replaceChildren(); $('dialog-feedback').textContent = '';
        const close = $('dialog-close'), submit = $('dialog-save');
        $('dialog-actions').replaceChildren(submit);
        const data = build();
        submit.hidden = false;
        submit.textContent = destructive ? 'УДАЛИТЬ' : 'СОХРАНИТЬ'; submit.classList.toggle('warning', destructive);
        submit.disabled = close.disabled = false;
        $('home-form').onsubmit = async event => {
            event.preventDefault();
            if (submit.hidden || submit.disabled) return;
            const actions = [close, ...$('dialog-actions').querySelectorAll('button:enabled')];
            actions.forEach(action => action.disabled = true);
            try { await save(data); $('home-dialog').close(); signature = ''; await refresh(); }
            catch (error) { ProjectNotice.report($('dialog-feedback'), error.message); }
            finally { actions.forEach(action => action.disabled = false); }
        };
        $('home-dialog').showModal();
    }
    $('dialog-close').onclick = () => $('home-dialog').close();
    $('home-dialog').addEventListener('close', () => {
        if (!$('home-dialog').open) {
            activeDetails = null;
            $('dialog-fields').querySelectorAll('input[type=password]').forEach(input => input.value='');
        }
    });
    $('home-dialog').addEventListener('cancel', event => { if ($('dialog-close').disabled) event.preventDefault(); });
    $('add-room').onclick = () => dialog('НОВАЯ КОМНАТА', () => field('Название', ''), input => api('/api/rooms', 'POST', {name:input.value}));
    function editRoom(room) {
        dialog('КОМНАТА', () => {
            const input = field('Название', room.name);
            const remove = button('УДАЛИТЬ КОМНАТУ', () => {
                $('home-dialog').close();
                dialog('УДАЛИТЬ КОМНАТУ', () => $('dialog-fields').append(element('p', '', 'Устройства останутся в доме без привязки к комнате.')), () => api('/api/rooms/' + path(room.id), 'DELETE'), true);
            });
            remove.classList.add('warning'); $('dialog-actions').prepend(remove); return input;
        }, input => api('/api/rooms/' + path(room.id), 'PATCH', {name:input.value}));
    }
    $('room-settings').onclick = () => {
        const room = snapshot.rooms.find(item => item.id === filter);
        if (rights.admin && !search.trim() && room) editRoom(room);
    };
    function deviceDetails(device) {
        const root = element('section','device-details');
        root.addEventListener('keydown', event => {
            if (event.key === 'Enter' && event.target.matches('input,select')) event.preventDefault();
        });
        root.append(element('p', 'device-location', (snapshot.rooms.find(r => r.id === device.room_id)?.name || 'Без комнаты') + ' · ' + device.connection_type.toUpperCase()));
        const metadata = [device.metadata?.manufacturer,device.metadata?.model,device.metadata?.interview_label].filter(Boolean);
        if (metadata.length) root.append(element('p','device-location',metadata.join(' · ')));
        const status = element('p','device-location'), seen = element('p','device-location'); root.append(status,seen);
        root.append(element('h3','section-title','ПОКАЗАНИЯ И УПРАВЛЕНИЕ'));
        const items = device.capabilities.map(cap => capability(cap, (c,v,o) => send(device,c,v,o), async id => {
            await api('/api/commands/' + path(id) + '/cancel', 'POST', {}); await refresh();
        }));
        items.forEach(item => root.append(item.root));
        if (!items.length) {
            const empty = element('div','settings-empty settings-empty-compact');
            window.HomeSettingsNavigation.empty(empty,'Возможности пока не определены','components'); root.append(empty);
        }
        return {id:device.id,root,items,status,seen};
    }
    function updateDetails() {
        if (!activeDetails?.root.isConnected) return;
        const device = snapshot.devices.find(d => d.id === activeDetails.id);
        activeDetails.status.textContent = device ? labels[device.availability] || 'Состояние неизвестно' : 'Устройство удалено';
        if (!device) {
            activeDetails.items.forEach(item => item.update({state:{},pending:[],enabled:false}, {control:false}));
            $('dialog-save').disabled = true;
            return;
        }
        if (device.battery_powered && device.battery_level != null) activeDetails.status.textContent += ' · Батарея: ' + device.battery_level + '%';
        activeDetails.seen.hidden = !device.observed_at;
        activeDetails.seen.textContent = device.observed_at ? 'Последнее сообщение: ' + new Date(device.observed_at * 1000).toLocaleString() : '';
        activeDetails.items.forEach(item => item.update(device, rights));
    }
    function showDevice(device) {
        dialog(device.name, () => {
            activeDetails = deviceDetails(device); $('dialog-fields').append(activeDetails.root);
            if (!rights.admin) return null;
            $('dialog-fields').append(element('h3','section-title device-settings-title','НАСТРОЙКИ УСТРОЙСТВА'));
            const data = {
                name:field('Название', device.name),
                room:field('Комната', device.room_id, [['','Без комнаты'], ...snapshot.rooms.map(r => [r.id,r.name])]),
                enabled:field('Управление', String(device.enabled), [['true','Включено'],['false','Отключено']]),
                labels:[]
            };
            if (device.connection_type === 'lan') $('dialog-fields').append(button('ПОДКЛЮЧЕНИЕ', () => {
                $('home-dialog').close(); window.HomeLANSetup.connection(device);
            }));
            const channels = device.capabilities.filter(cap => cap.label_editable || cap.quick_control);
            if (channels.length) {
                $('dialog-fields').append(element('h3','section-title','НАЗВАНИЯ КЛАВИШ'));
                $('dialog-fields').append(element('p','home-hint','Например, «Свет» и «Вытяжка». Подписи видны на карточке и в сценариях. Пустое поле вернёт стандартное название.'));
                for (const cap of channels) {
                    const input = field('Подпись: ' + cap.default_name, cap.custom_name || '');
                    input.placeholder = cap.default_name;
                    data.labels.push([cap.id, input]);
                }
            }
            if (device.connection_type === 'zigbee') {
                const configure = button('ПОВТОРНАЯ НАСТРОЙКА ZIGBEE', () => {
                    $('home-dialog').close();
                    dialog('ПОВТОРНАЯ НАСТРОЙКА ZIGBEE', () => {
                        $('dialog-fields').append(element('p','home-hint','Повторно настроить «' + device.name + '» через Zigbee2MQTT? Выполнится штатная инициализация устройства, включая Tuya. Это может помочь, если клавиши переключают все выходы вместе.'));
                        $('dialog-fields').append(element('p','home-hint','Устройство останется в сети. Название, комната и сценарии сохранятся. Это не сброс к заводским настройкам. Для устройства на батарейке сначала включите режим пробуждения.'));
                    }, async () => {
                        let result = (await api('/api/zigbee/devices/' + path(device.id) + '/configure', 'POST', {})).configuration;
                        const deadline = Date.now() + 125000;
                        while (result.status === 'pending' && Date.now() < deadline) {
                            $('dialog-feedback').textContent = 'Zigbee2MQTT настраивает устройство…';
                            await new Promise(resolve => setTimeout(resolve, 1000));
                            result = (await api('/api/zigbee/configurations/' + path(result.id))).configuration;
                        }
                        if (result.status !== 'configured') throw new Error(result.error || 'Подтверждение настройки не получено. Результат неизвестен.');
                        $('zigbee-result').textContent = 'Zigbee2MQTT подтвердил повторную настройку «' + device.name + '». Проверьте работу клавиш.';
                    });
                    $('dialog-save').textContent = 'НАСТРОИТЬ';
                });
                $('dialog-fields').append(configure);
                const remove = button('УДАЛИТЬ ZIGBEE', () => {
                    $('home-dialog').close();
                    dialog('УДАЛИТЬ ZIGBEE', () => {
                        $('dialog-fields').append(element('p','home-hint','Удалить «' + device.name + '» из Zigbee2MQTT и HomeLAN? Связанные сценарии будут выключены. Для повторного добавления переведите устройство в режим сопряжения.'));
                        const force = field('Удаление', 'false', [['false','Обычное удаление'],['true','Принудительно забыть']]);
                        $('dialog-fields').append(element('p','home-hint','Принудительное забывание удаляет запись даже без ответа устройства. Самому устройству может понадобиться сброс перед сопряжением.'));
                        return force;
                    }, async force => {
                        let result = (await api('/api/zigbee/devices/' + path(device.id), 'DELETE', {force:force.value === 'true'})).removal;
                        const deadline = Date.now() + 35000;
                        while (result.status === 'pending' && Date.now() < deadline) {
                            $('dialog-feedback').textContent = 'Zigbee2MQTT удаляет устройство…';
                            await new Promise(resolve => setTimeout(resolve, 1000));
                            result = (await api('/api/zigbee/removals/' + path(result.id))).removal;
                        }
                        if (result.status !== 'removed') throw new Error(result.error || 'Удаление не подтверждено');
                        ProjectNotice.report($('zigbee-result'), result.error || 'Устройство удалено из Zigbee2MQTT и HomeLAN. Можно спарить заново.');
                    }, true);
                });
                remove.classList.add('warning');$('dialog-fields').append(remove);
            }
            return data;
        }, data => {
            if (!rights.admin || !data) throw new Error('Настройки доступны администратору');
            return api('/api/devices/' + path(device.id), 'PATCH', {
                name:data.name.value, room_id:data.room.value, enabled:data.enabled.value === 'true',
                capability_labels:Object.fromEntries(data.labels.map(([id,input]) => [id,input.value]))
            });
        });
        $('dialog-save').hidden = !rights.admin;
        updateDetails();
    }
    async function send(device, cap, value, options = {}) {
        // На обычном HTTP в локальной сети randomUUID недоступен. Используем getRandomValues.
        const bytes = new Uint8Array(16); crypto.getRandomValues(bytes);
        const request_id = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
        const started = performance.now(), deadline = started + 5000;
        const remaining = () => {
            const value = deadline - performance.now();
            if (value <= 0) throw new Error('Состояние не подтверждено');
            return value;
        };
        try {
            let command = (await api('/api/devices/' + path(device.id) + '/commands', 'POST',
                {capability_id:cap.id, value, request_id, ...options, wait_for_device:false,
                    confirmation_timeout_seconds:4}, remaining())).command;
            if (command.status === 'queued') return 'Ожидает появления устройства; настройка ещё не применена';
            while (command.status === 'sent') {
                await new Promise(resolve => setTimeout(resolve, Math.min(remaining(), performance.now()-started < 2000 ? 150 : 500)));
                command = (await api('/api/commands/' + path(command.id), 'GET', undefined, remaining())).command;
            }
            if (['confirmed','reported'].includes(command.status)) return '';
            throw new Error(command.error || 'Состояние не подтверждено');
        } catch (error) {
            if (performance.now() >= deadline) throw new Error('Состояние не подтверждено');
            throw error;
        } finally { void refresh(true); }
    }
    function render() {
        const activeRoom = snapshot.rooms.find(room => room.id === filter);
        if (filter !== '*' && filter !== '' && !activeRoom) filter = '*';
        $('home-rooms').replaceChildren();
        $('home-system-rooms').replaceChildren();
        for (const room of [{id:'*',name:'Все устройства'}, ...snapshot.rooms, {id:'',name:'Без комнаты'}]) {
            const count = snapshot.devices.filter(d => room.id === '*' || d.room_id === room.id).length;
            const select = button('', () => {
                filter = room.id; search = ''; window.HomeSettingsNavigation.clearSearch(); render();
                window.HomeSettingsNavigation.showDevices();
            });
            select.title = 'Открыть комнату: ' + room.name; select.className = 'settings-room-select';
            select.dataset.room = room.id; select.dataset.selected = String(!search && filter === room.id);
            select.append(room.id && room.id !== '*' ? element('span','settings-room-dot') :
                window.HomeSettingsNavigation.icon(room.id === '*' ? 'all' : 'unassigned'),
                element('span','settings-room-label',room.name),element('span','settings-room-count',String(count)));
            $(room.id && room.id !== '*' ? 'home-rooms' : 'home-system-rooms').append(select);
        }
        const query = search.trim().toLocaleLowerCase('ru-RU');
        const devices = snapshot.devices.filter(d => query ? d.name.toLocaleLowerCase('ru-RU').includes(query) : filter === '*' || d.room_id === filter);
        $('devices-heading').textContent = query ? 'ПОИСК' : filter === '*' ? 'УСТРОЙСТВА' :
            (activeRoom?.name || 'Без комнаты').toLocaleUpperCase('ru-RU');
        $('room-settings').hidden = !rights.admin || !activeRoom || Boolean(query);
        $('home-empty').hidden = devices.length > 0;
        const empty = $('home-empty');
        empty.classList.toggle('is-search',Boolean(query));
        window.HomeSettingsNavigation.empty(empty,query ? 'НЕЧЕГО НЕ НАЙДЕНО' : 'Устройств пока нет',query ? 'search' : 'all');
        $('home-devices').replaceChildren(); controls = [];
        for (const device of devices) {
            const card = element('article', 'device-card'); card.dataset.device = device.id;
            const top = element('div', 'device-top');
            top.append(window.HomeDeviceIcons.card(device, rights.admin, () => {
                const current = snapshot.devices.find(d => d.id === device.id);
                if (current && rights.admin) window.HomeDeviceIcons.open(current, api, refresh);
            }), element('h3', 'device-name', device.name));
            const divider = element('div','device-divider'); divider.setAttribute('aria-hidden','true');
            const overview = element('div','device-overview'); card.append(top,divider,overview);
            const main = element('div','device-main-actions'); overview.append(main);
            const quick = [];
            const primary = device.capabilities.filter(c => c.quick_control);
            for (const cap of primary) {
                const row = element('div','device-main-row');
                if (primary.length > 1 || cap.custom_name) row.append(element('span','device-main-label',cap.name));
                const control = button('—', () => {
                    const current = snapshot.devices.find(d => d.id === device.id);
                    dispatch(current?.state[cap.id] !== true);
                });
                control.classList.add('device-main-button');
                const feedback = element('p','capability-message'); feedback.hidden = true;
                let busy = false, feedbackTimer;
                function enabled() {
                    const current = snapshot.devices.find(d => d.id === device.id);
                    const allowed = rights.control && current?.enabled && !current.pending.includes(cap.id);
                    control.disabled = busy || !allowed;
                }
                async function dispatch(value) {
                    clearTimeout(feedbackTimer);
                    busy = true; enabled(); feedback.hidden = true; feedback.textContent = '';
                    try {
                        const result = await send(device,cap,value);
                        const queued = result.startsWith('Ожидает появления устройства');
                        feedback.hidden = !queued; feedback.textContent = queued ? 'В очереди' : '';
                        if (queued) feedbackTimer = setTimeout(() => { feedback.hidden = true; feedback.textContent = ''; },3500);
                    }
                    catch(error) { feedback.hidden = false; ProjectNotice.report(feedback, error.message); }
                    finally { busy = false; enabled(); }
                }
                row.append(control); main.append(row,feedback);
                quick.push({update(current) {
                    const value = current.state[cap.id];
                    control.textContent = value === true ? 'ВКЛ' : value === false ? 'ВЫКЛ' : '—';
                    control.dataset.action = value === true ? 'on' : value === false ? 'off' : 'unknown';
                    control.setAttribute('aria-pressed',String(value === true));
                    control.setAttribute('aria-label',cap.name+' — '+(value === true ? 'выключить' : 'включить'));
                    control.title = control.getAttribute('aria-label');
                    enabled();
                }});
            }
            const preview = element('div','device-preview'); overview.append(preview);
            const summaryCaps = device.capabilities.filter(c => c.readable && c.compact_reading).slice(0,2);
            const summaries = summaryCaps.map(cap => {
                const row = element('p','device-preview-row'), value = element('span');
                row.append(element('span','',cap.name),value);preview.append(row);return {cap,value};
            });
            const toggle = button('РАЗВЕРНУТЬ', () => showDevice(snapshot.devices.find(d => d.id === device.id) || device));
            toggle.classList.add('device-disclosure'); toggle.setAttribute('aria-controls','home-dialog'); toggle.setAttribute('aria-haspopup','dialog');
            card.append(toggle);
            controls.push({id:device.id, root:card, quick, summaries}); $('home-devices').append(card);
        }
        window.HomeSettingsNavigation.syncSelection();
        update();
    }
    function update() {
        for (const card of controls) {
            const device = snapshot.devices.find(d => d.id === card.id);
            if (!device) continue;
            card.root.dataset.availability = device.availability;
            card.root.dataset.lowBattery = String(device.battery_powered && typeof device.battery_level === 'number' && device.battery_level < 10);
            card.root.setAttribute('aria-label', device.name + ' · ' + (labels[device.availability] || 'Состояние неизвестно'));
            card.quick.forEach(item => item.update(device));
            card.summaries.forEach(({cap,value}) => {
                value.textContent = window.HomeControls.formatValue(cap,device.state[cap.id])+(device.state[cap.id] != null && cap.unit ? ' '+(cap.display_unit ?? cap.unit) : '');
                value.classList.toggle('cached-reading',device.state[cap.id]!=null && !device.state_fresh?.[cap.id]);
                value.title = !device.state_fresh?.[cap.id] ? 'Последнее известное показание; не используется как свежее' : '';
            });
        }
        updateDetails();
    }
    async function refresh(force = false) {
        if (refreshing) {
            await refreshFinished;
            // Опрос, начатый до выполнения команды, может вернуть старое состояние.
            // Сразу запрашиваем его ещё раз, не дожидаясь очередного четырёхсекундного опроса.
            if (force) return refresh(true);
            return;
        }
        refreshing = true;
        let finish;
        refreshFinished = new Promise(resolve => { finish = resolve; });
        try {
            const [status, data] = await Promise.all([api('/api/status'), api('/api/devices')]);
            rights = status; snapshot = data;
            $('add-room').hidden = !status.admin || status.all_rooms === false;
            window.HomeConnections?.refresh(status);
            window.HomeLANSetup?.refresh(status);
            const next = JSON.stringify([status.admin, data.rooms, data.devices.map(({state, state_fresh, field_times, observed_at, availability, pending, queued, commands, battery_level, ...config}) => config)]);
            if (signature !== next) { signature = next; render(); } else update();
            $('home-feedback').textContent = ''; ProjectNotice.clear('home-feedback');
            window.HomeScenarios?.refresh({...rights, admin:rights.edit_scenarios ?? rights.admin}, snapshot);
            window.HomeMonitoring?.refresh({...rights, admin:rights.manage_components ?? rights.admin});
            window.HomeUpdates?.refresh({...rights, admin:rights.manage_components ?? rights.admin});
            window.HomeAlerts?.refresh({...rights, admin:rights.manage_relays ?? rights.admin});
        } catch (error) {
            ProjectNotice.report($('home-feedback'), error.message,{passive:true});
            if (!snapshot.devices.length) {
                window.HomeSettingsNavigation.empty($('home-empty'),'Устройства недоступны','all'); $('home-empty').hidden = false;
            }
            rights.control = false; update();
        } finally { refreshing = false; finish(); }
    }
    window.HomeLANUI = {api, field, dialog, refresh, element, button, snapshot: () => snapshot};
    document.addEventListener('homelan:search', event => {
        search = typeof event.detail === 'string' ? event.detail : ''; render();
        window.HomeSettingsNavigation.showDevices({close:false});
    });
    (async function poll() { await refresh(); setTimeout(poll, 4000); })();
})();
