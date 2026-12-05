(() => {
    const {api, refresh, element, button} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const form = $('lan-form'), fields = form.elements, fieldset = form.querySelector('fieldset');
    const scan = $('lan-scan'), save = $('lan-save'), close = $('lan-edit-close');
    const revoke = $('lan-revoke'), confirmRevoke = $('lan-revoke-confirm');
    const feedback = $('lan-feedback'), results = $('lan-results');
    const panel = $('settings-connections');
    const notice = 'homelan-lan';
    let admin = false, available = false, busy = false, loading = false;
    let defaultPort, expectedId, existing = null;

    function update() {
        fieldset.disabled = save.disabled = !admin || busy || !defaultPort;
        close.disabled = busy;
        scan.disabled = !admin || busy || !available || !defaultPort;
        confirmRevoke.disabled = !admin || busy;
    }
    async function load() {
        if (!admin || loading || defaultPort) return;
        loading = true;
        try {
            const {settings} = await api('/api/lan/settings');
            defaultPort = settings.device_http_port;
            ProjectNotice.clear(notice);
            if (!existing) fields.port.value = defaultPort;
        } catch(error) {
            ProjectNotice.error(error, {key:notice, passive:true});
        } finally {
            loading = false;
            update();
        }
    }
    function mode(device = null) {
        existing = device;
        expectedId = undefined;
        fields.host.value = device?.host || '';
        fields.port.value = device?.port || defaultPort;
        fields.key.value = '';
        fields.key.required = !device?.key_set;
        fields.key.placeholder = device?.key_set ? 'Пусто — оставить текущий' : '64 шестнадцатеричных символа';
        $('connection-lan-status').textContent = device ? 'Подключение · '+(device.name || device.source_id) : 'Добавление устройства HomeLAN';
        save.textContent = device ? 'СОХРАНИТЬ' : 'ДОБАВИТЬ';
        save.title = device ? 'Сохранить настройки LAN-устройства' : 'Добавить LAN-устройство';
        scan.hidden = Boolean(device);
        close.hidden = !device;
        revoke.hidden = !device?.key_set;
        revoke.open = false;
        results.replaceChildren();
        feedback.textContent = '';
    }
    const manual = () => { expectedId = undefined; };
    fields.host.addEventListener('input', manual);
    fields.port.addEventListener('input', manual);

    scan.onclick = async () => {
        if (scan.disabled || existing) return;
        busy = true;
        results.replaceChildren();
        feedback.textContent = 'Ищем устройства HomeLAN…';
        update();
        try {
            const {devices} = await api('/api/lan/discover', 'POST', {});
            for (const found of devices) {
                const row = element('div','connection-result'), detail = element('div');
                detail.append(element('strong','',found.name),element('small','',found.host+':'+found.port));
                const choose = button('ВЫБРАТЬ',() => {
                    if (busy || !admin) return;
                    fields.host.value = found.host;
                    fields.port.value = found.port;
                    expectedId = found.device_id;
                    feedback.textContent = 'Выбрано «'+found.name+'». Введите ключ.';
                    fields.key.focus();
                });
                choose.title = 'Подставить адрес устройства '+found.name;
                row.append(detail,choose);
                results.append(row);
            }
            feedback.textContent = devices.length ? 'Выберите устройство или укажите адрес вручную.' : 'Устройства не найдены. Укажите адрес вручную.';
        } catch (error) {
            feedback.textContent = '';
            ProjectNotice.error(error, {key:notice});
        } finally {
            busy = false;
            update();
        }
    };
    close.onclick = () => mode();
    form.onsubmit = async event => {
        event.preventDefault();
        if (save.disabled) return;
        const invalid = form.querySelector('input:invalid');
        if (invalid) {
            ProjectNotice.error('Проверьте IP, порт и ключ устройства.', {key:notice});
            invalid.focus();
            return;
        }
        const device = existing;
        const body = {host:fields.host.value.trim(), port:Number(fields.port.value), key:fields.key.value.trim()};
        if (expectedId) body.expected_id = expectedId;
        busy = true;
        update();
        try {
            await api('/api/lan/devices'+(device ? '/'+encodeURIComponent(device.id) : ''), device ? 'PUT' : 'POST', body);
            mode();
            feedback.textContent = device ? 'Подключение сохранено.' : 'Устройство добавлено.';
            void refresh(true);
        } catch(error) {
            ProjectNotice.error(error, {key:notice});
        } finally {
            busy = false;
            update();
        }
    };
    confirmRevoke.onclick = async () => {
        if (busy || !admin || !existing?.key_set) return;
        busy = true;
        update();
        try {
            await api('/api/lan/devices/'+encodeURIComponent(existing.id),'DELETE');
            mode();
            feedback.textContent = 'Подключение отозвано.';
            void refresh(true);
        } catch(error) {
            ProjectNotice.error(error, {key:notice});
        } finally {
            busy = false;
            update();
        }
    };
    document.addEventListener('homelan:settings-section', event => {
        if (event.detail===panel.id) void load();
    });
    window.HomeLANSetup = {
        refresh(status) {
            const firstAccess = !admin && status.admin;
            admin = status.admin;
            available = status.integrations.find(item => item.id==='lan')?.state==='registered';
            update();
            if (firstAccess && panel.classList.contains('is-active')) void load();
        },
        async connection(device) {
            if (busy || !admin) return;
            try {
                const {devices} = await api('/api/lan/connections');
                const item = devices.find(entry => entry.id===device.id);
                if (!item) throw new Error('Устройство не зарегистрировано через LAN HTTP.');
                window.HomeSettingsNavigation.showSection(panel.id);
                mode({...item, name:device.name});
                await load();
                $('lan-card').scrollIntoView({block:'start'});
                fields.host.focus({preventScroll:true});
            } catch(error) {
                ProjectNotice.report($('home-feedback'),error.message);
            }
        },
    };
})();
