(() => {
    const sizeUnits = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
    const sizeNumber = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});
    const initialRequests = [];

    function formatCatalogSize(bytes) {
        if (!Number.isSafeInteger(bytes) || bytes < 0) return '—';
        let unit = 0;
        while (bytes >= 1024 && unit < sizeUnits.length - 1) {
            bytes /= 1024;
            unit++;
        }
        return `${sizeNumber.format(bytes)} ${sizeUnits[unit]}`;
    }

    for (const card of document.querySelectorAll('[data-catalog]')) {
        const service = card.dataset.catalog;
        const music = service === 'musiclan';
        const scan = card.querySelector('[data-catalog-scan]');
        const endpoint = !scan ? `/api/catalogs/${service}/size`
            : music ? '/api/music/catalog' : `/api/video/${service}/catalog`;
        const refresh = card.querySelector('[data-catalog-refresh]');
        const status = card.querySelector('[role="status"]');
        const title = card.querySelector('.card-title').textContent.trim();
        let timer;
        let busy = false;
        let running = false;

        function show(state, text) {
            card.classList.remove('is-loading');
            card.classList.toggle('online-card', state === 'ready');
            card.classList.toggle('restart-card', state === 'running');
            card.classList.toggle('offline-card', state === 'error');
            if (status.textContent !== text) status.textContent = text;
        }

        function showError(message, passive) {
            show('error', '');
            ProjectNotice.error(`${title} · ${message}`, {key:status.id, passive});
        }

        async function update(method = 'GET', passive = true) {
            if (busy) return;
            clearTimeout(timer);
            busy = true;
            refresh.disabled = true;
            if (scan) scan.disabled = true;
            try {
                const response = await fetch(endpoint, {method, cache:'no-store', signal:AbortSignal.timeout(8000)});
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || 'Не удалось получить состояние каталога');
                running = Boolean(scan && data.status === 'running');
                if (data.status !== 'error') ProjectNotice.clear(status.id);
                if (running) {
                    show('running', 'Сканирование каталога');
                } else if (data.status === 'error') {
                    showError(music
                        ? 'Ошибка сканирования. Подробности в логах MusicLAN.'
                        : 'Ошибка сканирования. Прежний каталог сохранён. Подробности в логах.', passive);
                } else if (scan) {
                    const items = music ? `ТРЕКОВ: ${Number(data.tracks) || 0}` : `ВИДЕО: ${Number(data.videos) || 0}`;
                    show('ready', `${items} · ПАПОК: ${Number(data.folders) || 0} · РАЗМЕР: ${formatCatalogSize(data.catalog_size_bytes)}`);
                } else {
                    show('ready', `РАЗМЕР: ${formatCatalogSize(data.catalog_size_bytes)}`);
                }
            } catch (error) {
                if (!running) {
                    const reason = ProjectNotice.normalize(error);
                    showError(reason ? `Нет данных о каталоге. ${reason}` : 'Нет данных о каталоге.', passive);
                }
                // POST может выполниться, даже если ответ потерялся. Перед повтором проверяем состояние.
                if (method === 'POST' && !running) timer = setTimeout(update, 1500);
            } finally {
                if (running) timer = setTimeout(update, 1500);
                busy = false;
                if (scan) scan.disabled = running;
                refresh.disabled = false;
            }
        }

        if (scan) scan.onclick = () => update('POST', false);
        refresh.onclick = () => update('GET', false);
        window.addEventListener('pagehide', () => clearTimeout(timer));
        window.addEventListener('pageshow', event => { if (event.persisted) update(); });
        initialRequests.push(update());
    }
    Promise.allSettled(initialRequests).then(() => {
        document.getElementById('catalogs-placeholder').dataset.state = 'ready';
    });
})();
