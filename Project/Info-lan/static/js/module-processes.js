(() => {
    'use strict';
    const details = document.getElementById('moduleProcessesTemplate').content.firstElementChild.cloneNode(true);
    const summary = details.querySelector('summary');
    const status = details.querySelector('.module-process-status');
    const list = details.querySelector('.module-process-list');
    const states = {
        running: 'Активен', sleeping: 'Спит', disk_wait: 'Ждёт ввод-вывод',
        suspended: 'Приостановлен', offline: 'Остановлен',
    };
    const unavailable = '—';
    const number = value => Number.isFinite(value) ? String(value) : unavailable;
    const duration = value => window.InfoTelemetry.uptime({uptime_seconds: value}, false);
    const waitDuration = value => Number.isFinite(value) && value < 1 ? Math.round(value * 1000) + ' мс' : duration(value);
    let activeSlot = null, timer = null, request = null;

    function bytes(value) {
        if (!Number.isFinite(value)) return unavailable;
        for (const [unit, scale] of [['ГБ', 1024 ** 3], ['МБ', 1024 ** 2], ['КБ', 1024]]) {
            if (value >= scale) return (value / scale).toFixed(1) + ' ' + unit;
        }
        return value + ' Б';
    }

    function renderItem(row) {
        const item = document.createElement('li');
        item.className = 'module-process-row';
        const identity = document.createElement('div');
        const name = document.createElement('strong');
        name.textContent = row.name;
        const state = document.createElement('small');
        state.textContent = states[row.state] || unavailable;
        identity.append(name, state);
        item.append(identity);
        if (row.state === 'offline') return item;
        const stats = document.createElement('dl');
        for (const [label, value, hint] of [
            ['Время работы', duration(row.uptime_seconds)],
            ['ЦП', Number.isFinite(row.cpu_percent) ? row.cpu_percent + '%' : unavailable, 'Доля общей мощности всех логических процессоров'],
            ['ОЗУ (RSS)', bytes(row.rss_bytes), 'Сумма резидентной памяти процессов, включая общую память'],
            ['Ожидание ЦП', waitDuration(row.wait_seconds), 'Суммарное время живых потоков в очереди планировщика'],
            ['Процессы / потоки', number(row.processes) + ' / ' + number(row.threads)],
            ['Диск · чтение', window.InfoTelemetry.speed(row.read_speed)],
            ['Диск · запись', window.InfoTelemetry.speed(row.write_speed)],
        ]) {
            const cell = document.createElement('div');
            const labelNode = document.createElement('dt');
            labelNode.textContent = label;
            const valueNode = document.createElement('dd');
            valueNode.textContent = value;
            if (hint) cell.title = hint;
            cell.append(labelNode, valueNode);
            stats.append(cell);
        }
        item.append(stats);
        return item;
    }

    function active() {
        return activeSlot?.isConnected && details.open && !document.hidden;
    }

    async function load() {
        timer = null;
        if (!active() || request) return;
        const controller = new AbortController();
        request = controller;
        const deadline = setTimeout(() => controller.abort(), 8000);
        try {
            const response = await fetch('/api/module-processes', {cache: 'no-store', signal: controller.signal});
            if (!response.ok) throw new Error('module processes');
            const {supported, modules} = await response.json();
            if (!active() || controller.signal.aborted) return;
            const running = modules.filter(row => row.state !== 'offline');
            summary.textContent = modules.length ? `Процессы модулей · ${running.length}/${modules.length}` : 'Процессы модулей';
            status.textContent = supported ? 'Нет доступных модулей' : 'Монитор процессов доступен на Linux';
            status.hidden = modules.length > 0;
            const ordered = [...running, ...modules.filter(row => row.state === 'offline')];
            list.replaceChildren(...ordered.map(renderItem));
        } catch {
            if (active()) {
                status.textContent = 'Данные процессов недоступны';
                status.hidden = false;
                summary.textContent = 'Процессы модулей';
                list.replaceChildren();
            }
        } finally {
            clearTimeout(deadline);
            request = null;
            if (active()) timer = setTimeout(load, 5000);
        }
    }

    function sync() {
        if (active()) {
            if (!timer && !request) load();
        } else {
            clearTimeout(timer);
            timer = null;
            request?.abort();
        }
    }

    details.addEventListener('toggle', sync);
    document.addEventListener('visibilitychange', sync);
    window.addEventListener('info:device-view', event => {
        activeSlot = event.detail?.querySelector('[data-module-processes]') || null;
        if (activeSlot && details.parentElement !== activeSlot) activeSlot.append(details);
        sync();
    });
})();
