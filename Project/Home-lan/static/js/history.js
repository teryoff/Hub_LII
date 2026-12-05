(() => {
    const {api, element, snapshot} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const section = $('device-history'), filter = $('history-device');
    const feedback = $('history-feedback'), list = $('history-events'), empty = $('history-empty');
    const more = $('history-more'), reload = $('history-reload');
    const notice = 'homelan-device-history';
    const statuses = {online:'На связи', offline:'Не в сети', stale:'Показания устарели',
        unknown:'Состояние неизвестно', unavailable:'Адаптер не подключён', disabled:'Отключено'};
    const valueText = value => typeof value === 'boolean' ? (value ? 'Вкл' : 'Выкл')
        : value && typeof value === 'object' ? JSON.stringify(value) : String(value ?? '—');
    let before = null, sequence = 0;

    function populateFilter() {
        const value = filter.value;
        filter.replaceChildren(new Option('Все устройства',''),
            ...snapshot().devices.map(device => new Option(device.name,device.id)));
        if ([...filter.options].some(option => option.value===value)) filter.value = value;
    }
    async function load(reset) {
        const token = ++sequence;
        if (reset) {
            before = null;
            list.replaceChildren();
            empty.hidden = true;
            more.hidden = true;
        }
        more.disabled = reload.disabled = true;
        ProjectNotice.clear(notice);
        feedback.textContent = 'Загрузка…';
        const query = new URLSearchParams({device_id:filter.value, limit:50});
        if (before) query.set('before', before);
        try {
            const data = await api('/api/history?' + query);
            if (token !== sequence) return;
            for (const item of data.events) {
                const row = element('article', 'history-event');
                row.append(element('strong', '', item.name),
                    element('time', 'home-hint', new Date(item.timestamp * 1000).toLocaleString()));
                if (item.kind === 'availability') row.append(element('p', '', statuses[item.data.value] || item.data.value));
                else for (const reading of Object.values(item.data)) {
                    row.append(element('p', '', reading.name + ': ' + valueText(reading.value)));
                }
                list.append(row);
            }
            before = data.next_before;
            more.hidden = !before;
            empty.hidden = list.childElementCount > 0 || Boolean(data.error);
            if (data.error) ProjectNotice.error(data.error, {key:notice});
        } catch (error) {
            if (token === sequence) ProjectNotice.error(error, {key:notice});
        } finally {
            if (token === sequence) {
                feedback.textContent = '';
                more.disabled = reload.disabled = false;
            }
        }
    }
    section.addEventListener('toggle', () => {
        if (section.open) {
            populateFilter();
            void load(true);
        } else {
            sequence++;
        }
    });
    filter.onchange = reload.onclick = () => load(true);
    more.onclick = () => load(false);
})();
