(() => {
    const {api, refresh} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const panel = $('settings-connections');
    const join = $('zigbee-join'), close = $('zigbee-close');
    const zigbeeNotice = 'homelan-zigbee-status';
    const pairingNotice = 'homelan-zigbee-pairing';
    let admin = false, current, pairingBusy = false;

    function editor(id, url, fill, read) {
        const form = $(id), fields = form.elements, fieldset = form.querySelector('fieldset');
        const submit = form.querySelector('button[type="submit"]'), feedback = form.querySelector('[role="status"]');
        let loaded = false, loading = false, saving = false;
        function update() {
            fieldset.disabled = submit.disabled = !admin || !loaded || saving;
        }
        async function load() {
            if (!admin || loaded || loading) return;
            loading = true;
            try {
                const {settings} = await api(url);
                if (!admin) return;
                fill(fields, settings);
                loaded = true;
                feedback.textContent = '';
                ProjectNotice.clear(id);
            } catch (error) {
                ProjectNotice.error(error, {key:id, passive:true});
            } finally {
                loading = false;
                update();
            }
        }
        form.onsubmit = async event => {
            event.preventDefault();
            if (submit.disabled) return;
            feedback.textContent = '';
            const invalid = form.querySelector(':invalid:not(form):not(fieldset)');
            if (invalid) {
                ProjectNotice.error('Проверьте заполнение полей.', {key:id});
                invalid.focus();
                return;
            }
            const body = read(fields);
            ProjectNotice.clear(id);
            saving = true;
            update();
            try {
                await api(url, 'PATCH', body);
                if (fields.password) {
                    fields.clear_password.options[0].textContent = body.clear_password ? 'Не задан' :
                        body.password ? 'Оставить текущий' : fields.clear_password.options[0].textContent;
                    fields.clear_password.value = 'false';
                    fields.password.value = '';
                }
                feedback.textContent = 'Сохранено. Перезапустите HomeLAN через Hub.';
                void refresh(true);
            } catch (error) {
                ProjectNotice.error(error, {key:id});
            } finally {
                saving = false;
                update();
            }
        };
        return {load, update};
    }
    const coordinator = editor('coordinator-form', '/api/zigbee/coordinator', (fields, settings) => {
        fields.coordinator.value = settings.coordinator || '';
        fields.coordinator_port.value = settings.coordinator_port;
    }, fields => ({coordinator:fields.coordinator.value.trim(), coordinator_port:Number(fields.coordinator_port.value)}));

    const mqtt = editor('mqtt-form', '/api/zigbee/settings', (fields, settings) => {
        for (const key of ['host','port','base_topic','enabled','tls','username']) fields[key].value = String(settings[key] ?? '');
        fields.clear_password.options[0].textContent = settings.password_set ? 'Оставить текущий' : 'Не задан';
    }, fields => ({
        host:fields.host.value, port:Number(fields.port.value), base_topic:fields.base_topic.value,
        enabled:fields.enabled.value==='true', tls:fields.tls.value==='true', username:fields.username.value,
        password:fields.password.value, clear_password:fields.clear_password.value==='true',
    }));

    function load() { void coordinator.load(); void mqtt.load(); }
    function renderZigbee(zigbee) {
        const state = zigbee?.state;
        const healthy = state==='ready', connected = zigbee?.connected;
        const labels = {ready:'Сеть готова',degraded:'Сеть не готова',offline:'Нет связи с MQTT',disabled:'Выключено',not_started:'Нужен перезапуск'};
        $('zigbee-card').dataset.availability = healthy ? 'online' : state==='disabled' ? 'disabled' : state==='offline' ? 'offline' : 'unknown';
        $('mqtt-card').dataset.availability = connected ? 'online' : state==='disabled' ? 'disabled' : state==='offline' ? 'offline' : 'unknown';
        $('connection-zigbee-status').textContent = labels[state] || 'Не подключён';
        $('connection-mqtt-status').textContent = connected ? 'Брокер подключён' : labels[state] || 'Не подключён';
        const pairing = zigbee?.pairing || {};
        join.disabled = !admin || pairingBusy || !healthy ||
            ['pending','closing','open','interviewing','settling'].includes(pairing.status) || Boolean(pairing.close_required);
        close.disabled = !admin || pairingBusy || !healthy || pairing.status==='closing' ||
            (!pairing.close_required && pairing.status==='closed');
        const remaining = pairing.remaining || 0;
        const states = {
            pending:'Ожидание ответа на добавление…', open:'Добавление открыто · '+remaining+' сек.',
            interviewing:'Опрос устройства · '+remaining+' сек.', settling:'Обмен ключами · '+remaining+' сек.',
            closing:'Закрываем добавление…', closed:'Добавление закрыто', unknown:'Статус добавления неизвестен',
        };
        $('zigbee-pairing').textContent = zigbee?.enabled ? states[pairing.status] || '' : '';
        $('zigbee-restart').textContent = zigbee?.restart_required ? 'Настройки изменены. Перезапустите HomeLAN через Hub.' : '';
        const error = pairing.error || (pairing.status === 'error' ? 'Запрос добавления не подтверждён' : zigbee?.error);
        if (!error) ProjectNotice.clear(zigbeeNotice);
        else if (panel.classList.contains('is-active')) ProjectNotice.error(error, {key:zigbeeNotice, passive:true});
    }
    async function changePairing(seconds) {
        if (pairingBusy) return;
        pairingBusy = true;
        ProjectNotice.clear(pairingNotice);
        renderZigbee(current);
        try {
            const {pairing} = await api('/api/zigbee/permit-join','POST',{seconds});
            if (current && pairing) current = {...current, pairing};
            await refresh(true);
        } catch(error) {
            ProjectNotice.error(error, {key:pairingNotice});
        } finally {
            pairingBusy = false;
            renderZigbee(current);
        }
    }
    join.onclick = () => changePairing(Number($('zigbee-duration').value));
    close.onclick = () => changePairing(0);

    document.addEventListener('homelan:settings-section', event => {
        if (event.detail===panel.id) {
            renderZigbee(current);
            load();
        }
    });
    window.HomeConnections = {refresh(status) {
        const firstAccess = !admin && status.admin;
        admin = status.admin;
        current = status.integrations.find(item => item.id==='zigbee');
        coordinator.update();
        mqtt.update();
        renderZigbee(current);
        if (firstAccess && panel.classList.contains('is-active')) load();
    }};
})();
