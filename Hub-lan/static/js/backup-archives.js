(() => {
    const section = document.getElementById('general');
    const list = document.getElementById('backup-archive-list');
    const status = document.getElementById('backup-archives-status');
    const template = document.getElementById('backup-archive-row');
    const endpoint = '/api/backups';
    const jobs = new Map();
    const rows = new Map();
    const dateFormat = new Intl.DateTimeFormat('ru-RU', {dateStyle:'short', timeStyle:'short'});
    const numberFormat = new Intl.NumberFormat('ru-RU', {maximumFractionDigits:1});
    let revision = 0;

    function formatSize(size) {
        const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
        let unit = 0;
        while (size >= 1024 && unit < units.length - 1) {
            size /= 1024;
            unit++;
        }
        return numberFormat.format(size) + ' ' + units[unit];
    }

    function syncButtons(name) {
        const row = rows.get(name);
        if (!row) return;
        const download = row.querySelector('.backup-download');
        download.disabled = row.querySelector('.backup-delete').disabled = jobs.has(name);
        if (jobs.get(name) === 'download') download.setAttribute('aria-busy', 'true');
        else download.removeAttribute('aria-busy');
    }

    async function downloadArchive(url, name) {
        const response = await fetch(url + '/download');
        if (!response.ok || !/^attachment\b/i.test(response.headers.get('Content-Disposition') || '')) {
            throw new Error('Не удалось скачать резервную копию');
        }
        const objectUrl = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = objectUrl;
        link.download = name;
        document.body.append(link);
        try { link.click(); }
        finally {
            link.remove();
            setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
        }
    }

    async function run(name, action) {
        if (jobs.has(name)) return;
        jobs.set(name, action);
        syncButtons(name);
        const url = endpoint + '/' + encodeURIComponent(name);
        const visibleUntil = performance.now() + 390;
        try {
            if (action === 'download') await downloadArchive(url, name);
            else {
                const response = await fetch(url, {method:'DELETE'});
                const data = await response.json().catch(() => ({}));
                if (!response.ok || !data.success) throw new Error(data.error || 'Не удалось удалить резервную копию');
                ProjectNotice.show(`Удалена резервная копия «${name}»`, {key:'backup-archive', kind:'status'});
                await load();
            }
        } catch (error) {
            ProjectNotice.error(error.message, {key:'backup-archive'});
        } finally {
            const remaining = visibleUntil - performance.now();
            if (action === 'download' && remaining > 0) await new Promise(resolve => setTimeout(resolve, remaining));
            jobs.delete(name);
            syncButtons(name);
        }
    }

    async function load() {
        const loading = ++revision;
        try {
            const response = await fetch(endpoint, {signal:AbortSignal.timeout(8000)});
            if (!response.ok) throw new Error();
            const {backups} = await response.json();
            if (loading !== revision) return;
            rows.clear();
            list.replaceChildren(...backups.map(({name,date,size}) => {
                const row = template.content.firstElementChild.cloneNode(true);
                row.querySelector('strong').textContent = name;
                row.querySelector('.backup-archive-info span').textContent = `${dateFormat.format(new Date(date))} · ${formatSize(size)}`;
                for (const action of ['download','delete']) {
                    const button = row.querySelector('.backup-' + action);
                    button.setAttribute('aria-label', button.title + ' ' + name);
                    button.onclick = () => run(name, action);
                }
                rows.set(name, row);
                syncButtons(name);
                return row;
            }));
            list.hidden = backups.length === 0;
            status.hidden = !list.hidden;
            status.textContent = 'Резервных копий пока нет';
        } catch {
            if (loading !== revision) return;
            status.hidden = false;
            status.textContent = 'Не удалось загрузить список резервных копий';
        }
    }

    document.addEventListener('hub:backup-created', load);
    document.getElementById('settingsMain').addEventListener('settings:tab-change', () => {
        if (!section.hidden) load();
    });
    if (!section.hidden) load();
})();
