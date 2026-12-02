/* Прогресс отдельного файла в браузере. save() вызывает только основной плеер. */
(() => {
    'use strict';
    window.createVideoWatchHistory = function(scope) {
        const storageKey = 'lan-media-progress-v1:' + scope;
        const limit = 2000, listeners = new Set();
        const identity = (folder, file) => JSON.stringify([folder, file]);
        function valid(row) {
            return row && Number.isFinite(row.time) && row.time >= 0 &&
                Number.isFinite(row.duration) && row.duration > 0 && Number.isFinite(row.updated);
        }
        function read() {
            try {
                const raw = JSON.parse(localStorage.getItem(storageKey) || '{}');
                return new Map(Object.entries(raw).filter(([key, row]) => {
                    try { const pair = JSON.parse(key); return Array.isArray(pair) && pair.length === 2 &&
                        pair.every(part => typeof part === 'string') && valid(row); } catch { return false; }
                }).sort((a, b) => b[1].updated - a[1].updated).slice(0, limit));
            } catch { return new Map(); }
        }
        let entries = read();
        let legacy = null;
        try {
            const state = JSON.parse(localStorage.getItem('lan-media-playback-v1') || 'null');
            if (state && typeof state.folder === 'string' && typeof state.file === 'string' &&
                    Number.isFinite(Number(state.time)) && Number(state.time) >= 0) legacy = state;
        } catch {}
        const notify = () => { for (const listener of listeners) listener(); };
        window.addEventListener('storage', event => {
            if (event.key === storageKey) { entries = read(); notify(); }
        });
        return {
            get(folder, file) {
                const row = entries.get(identity(folder, file));
                const time = legacy?.folder === folder && legacy?.file === file ? Number(legacy.time) : 0;
                return row ? {...row} : {time, duration: 0, updated: 0};
            },
            save(folder, file, time, duration) {
                if (!folder || !file || !Number.isFinite(time) || time < 0 || !Number.isFinite(duration) || duration <= 0) return;
                const key = identity(folder, file), row = {time: Math.min(time, duration), duration, updated: Date.now()};
                const previous = entries.get(key);
                if (previous && Math.abs(previous.time - row.time) < .05 && previous.duration === duration) return;
                // Перед записью учитываем данные других вкладок, чтобы файлы не затирали прогресс друг друга.
                const merged = read();
                for (const [name, value] of entries) if (!merged.has(name) || value.updated > merged.get(name).updated) merged.set(name, value);
                merged.set(key, row);
                entries = new Map([...merged].sort((a, b) => b[1].updated - a[1].updated).slice(0, limit));
                try { localStorage.setItem(storageKey, JSON.stringify(Object.fromEntries(entries))); } catch {}
                notify();
            },
            subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); }
        };
    };
})();
