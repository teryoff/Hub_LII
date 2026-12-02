(() => {
    const sizeUnits = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
    const sizeNumber = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});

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
        const endpoint = music ? '/api/music/catalog' : `/api/video/${service}/catalog`;
        const scan = card.querySelector('[data-catalog-scan]');
        const refresh = card.querySelector('[data-catalog-refresh]');
        const status = card.querySelector('[role="status"]');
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

        async function update(method = 'GET') {
            if (busy) return;
            clearTimeout(timer);
            busy = true;
            scan.disabled = refresh.disabled = true;
            try {
                const response = await fetch(endpoint, {method, cache:'no-store', signal:AbortSignal.timeout(8000)});
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || 'Не удалось получить состояние каталога');
                running = data.status === 'running';
                if (running) {
                    show('running', 'Сканирование каталога');
                } else if (data.status === 'error') {
                    show('error', music
                        ? 'ОШИБКА СКАНИРОВАНИЯ · ПОДРОБНОСТИ В ЛОГАХ MUSICLAN'
                        : 'ОШИБКА СКАНИРОВАНИЯ · ПРЕЖНИЙ КАТАЛОГ СОХРАНЁН · ПОДРОБНОСТИ В ЛОГАХ');
                } else {
                    const items = music ? `ТРЕКОВ: ${Number(data.tracks) || 0}` : `ВИДЕО: ${Number(data.videos) || 0}`;
                    show('ready', `${items} · ПАПОК: ${Number(data.folders) || 0} · РАЗМЕР: ${formatCatalogSize(data.catalog_size_bytes)}`);
                }
            } catch (error) {
                if (!running) {
                    show('error', 'НЕТ ДАННЫХ О КАТАЛОГЕ');
                    ProjectNotice.error(error.message, {key:status.id});
                }
                // POST может выполниться, даже если ответ потерялся. Перед повтором проверяем состояние.
                if (method === 'POST' && !running) timer = setTimeout(update, 1500);
            } finally {
                if (running) timer = setTimeout(update, 1500);
                busy = false;
                scan.disabled = running;
                refresh.disabled = false;
            }
        }

        scan.onclick = () => update('POST');
        refresh.onclick = () => update();
        window.addEventListener('pagehide', () => clearTimeout(timer));
        window.addEventListener('pageshow', event => { if (event.persisted) update(); });
        update();
    }
})();
