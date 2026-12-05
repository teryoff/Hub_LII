const allTracks = [];
const tracks = [];

(() => {
    'use strict';

    const scripts = document.currentScript.dataset.playerScripts.trim().split(/\s+/);
    const panel = document.getElementById('musicLibraryPanel');
    const status = document.getElementById('musicStartupStatus');
    let started = false;

    function loadScript(src) {
        return new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.async = false;
            script.src = src;
            script.onload = resolve;
            script.onerror = reject;
            document.head.append(script);
        });
    }

    async function start() {
        if (started) return;
        started = true;
        panel.setAttribute('aria-busy', 'true');
        status.textContent = location.pathname === '/' ? 'ВЫБЕРИТЕ РАЗДЕЛ' : 'Загрузка музыки';

        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 120000);
        let records;
        try {
            const response = await fetch('/api/library-bootstrap', {signal:controller.signal});
            if (!response.ok) throw new Error('Не удалось открыть каталог');
            records = await response.json();
            if (!Array.isArray(records)) throw new Error('Некорректный каталог');
        } catch {
            started = false;
            panel.removeAttribute('aria-busy');
            status.textContent = 'Музыка недоступна';
            status.parentElement.hidden = false;
            ProjectNotice.error('Не удалось загрузить медиатеку', {
                key:'music-startup', actions:[{label:'Повторить', run:start}]
            });
            return;
        } finally {
            clearTimeout(timeout);
        }

        for (const track of records) {
            allTracks.push(track);
            if (track.blacklisted !== true) tracks.push(track.file);
        }
        try {
            // Обычные скрипты сохраняют прежний порядок выполнения и общие переменные плеера.
            await Promise.all(scripts.map(loadScript));
            for (const button of document.querySelectorAll('[data-catalog-control]')) button.disabled = false;
        } catch {
            status.textContent = 'Музыка недоступна';
            status.parentElement.hidden = false;
            ProjectNotice.error('Не удалось загрузить плеер', {
                key:'music-startup', actions:[{label:'Обновить страницу', run:() => location.reload()}]
            });
        } finally {
            panel.removeAttribute('aria-busy');
        }
    }

    if (document.hidden) {
        start();
    } else {
        // Даём странице отрисоваться, даже если вкладка вскоре станет скрытой.
        const fallback = setTimeout(start, 250);
        requestAnimationFrame(() => requestAnimationFrame(() => {
            clearTimeout(fallback);
            start();
        }));
    }
})();
