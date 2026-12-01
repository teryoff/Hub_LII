(() => {
    const panel = document.getElementById('maintenance');
    const grid = document.getElementById('service-monitor');
    const template = document.getElementById('service-monitor-card');
    const message = document.getElementById('service-monitor-status');
    const killAll = document.getElementById('kill-all-button');
    const restartAll = document.getElementById('restart-all-button');
    const editor = document.getElementById('service-card-editor');
    const form = editor.querySelector('form');
    const nameInput = form.elements.namedItem('name');
    const descriptionInput = form.elements.namedItem('description');
    const editorError = form.querySelector('.settings-feedback');
    const saveButton = form.querySelector('[type=submit]');
    const closeButton = form.querySelector('.settings-dialog-close');
    const records = new Map();
    const labels = {start:'Запускается…', stop:'Останавливается…', restart:'Перезапускается…'};
    let available = false;
    let bulkAction = null;
    let refreshing = false;
    let refreshAgain = false;
    let poll;
    let ticker;
    let editing;
    const visible = () => !panel.hidden && !document.hidden;

    function duration(seconds) {
        const time = [[86400,'д'],[3600,'ч'],[60,'мин'],[1,'с']];
        return time.flatMap(([unit,label]) => {
            const value = Math.floor(seconds / unit);
            seconds %= unit;
            return value || unit === 1 ? [value + ' ' + label] : [];
        }).join(' ');
    }

    function renderStatus(record) {
        const {state, uptime_seconds: uptime} = record.site;
        const elapsed = available ? Math.floor((performance.now() - record.sample) / 1000) : 0;
        const action = record.pending || (record.restarting ? 'restart' : null);
        const text = action ? labels[action]
            : state === 'running' ? (uptime === null ? 'Работает · время недоступно' : 'Работает ' + duration(uptime + elapsed))
            : state === 'starting' ? 'Запускается…' : 'Выключен';
        if (record.status.textContent !== text) record.status.textContent = text;
    }

    function render(record) {
        const {element, site, buttons, pending, restarting} = record;
        if (record.title.textContent !== site.name) record.title.textContent = site.name;
        const description = site.description || '';
        if (record.description.textContent !== description) record.description.textContent = description;
        record.description.hidden = !description;
        record.edit.disabled = !available || Boolean(bulkAction);
        record.edit.setAttribute('aria-label', 'Изменить карточку · ' + site.name);
        element.classList.toggle('online-card', !pending && site.state === 'running');
        element.classList.toggle('offline-card', !pending && site.state === 'stopped');
        element.classList.toggle('restart-card', Boolean(pending) || site.state === 'starting');
        element.classList.toggle('is-restarting', pending === 'restart' || Boolean(restarting));
        element.setAttribute('aria-busy', String(Boolean(pending || restarting)));
        for (const button of buttons) {
            const starts = button.dataset.action === 'start';
            button.disabled = !available || !site.manageable || Boolean(bulkAction || pending || restarting) || starts !== (site.state === 'stopped');
        }
        renderStatus(record);
    }

    function renderBulkControls() {
        const disabled = !available || !records.size || Boolean(bulkAction)
            || [...records.values()].some(record => record.pending);
        killAll.disabled = restartAll.disabled = disabled;
        killAll.setAttribute('aria-busy', String(bulkAction === 'stop'));
        restartAll.setAttribute('aria-busy', String(bulkAction === 'restart'));
    }

    async function runBulkAction(action) {
        if (killAll.disabled || restartAll.disabled) return;
        bulkAction = action;
        renderBulkControls();
        for (const record of records.values()) render(record);
        try {
            const response = await fetch('/api/' + action + '-all', {
                method:'POST', signal:AbortSignal.timeout(45000),
            });
            const result = await response.json();
            if (!response.ok || !result.success) throw new Error(result.error || result.message || 'Не удалось выполнить действие для всех сервисов');
        } catch (error) {
            ProjectNotice.error(error.message, {key:'hub-bulk'});
        } finally {
            await refresh();
            bulkAction = null;
            for (const record of records.values()) render(record);
            renderBulkControls();
        }
    }

    killAll.onclick = () => runBulkAction('stop');
    restartAll.onclick = () => runBulkAction('restart');

    function showEditorError(text) {
        editorError.textContent = text;
        editorError.hidden = !text;
    }

    function editCard(record) {
        editing = record;
        nameInput.value = record.site.name;
        descriptionInput.value = record.site.description || '';
        showEditorError('');
        editor.showModal();
        nameInput.focus();
    }

    closeButton.onclick = () => editor.close();
    editor.oncancel = event => {
        if (saveButton.disabled) event.preventDefault();
    };
    form.onsubmit = async event => {
        event.preventDefault();
        if (!editing || saveButton.disabled) return;
        const name = nameInput.value.trim();
        const description = descriptionInput.value.trim();
        if (!name) {
            showEditorError('Введите название сервиса');
            nameInput.focus();
            return;
        }
        const record = editing;
        const {id} = record.site;
        showEditorError('');
        saveButton.disabled = closeButton.disabled = true;
        nameInput.readOnly = descriptionInput.readOnly = true;
        try {
            const response = await fetch('/api/sites/' + encodeURIComponent(id) + '/card', {
                method:'PATCH', headers:{'Content-Type':'application/json'},
                body:JSON.stringify({name, description}), signal:AbortSignal.timeout(8000),
            });
            const result = await response.json();
            if (!response.ok) {
                showEditorError(result.error || 'Не удалось сохранить карточку');
                return;
            }
            record.site = {...record.site, name:result.name, description:result.description};
            render(record);
            editor.close();
            editing = null;
            refresh();
        } catch {
            showEditorError('Не удалось сохранить карточку');
        } finally {
            saveButton.disabled = closeButton.disabled = false;
            nameInput.readOnly = descriptionInput.readOnly = false;
        }
    };

    function updateCards(sites) {
        const ids = new Set(sites.map(site => site.id));
        for (const [id, record] of records) {
            if (!ids.has(id)) {
                record.element.remove();
                records.delete(id);
            }
        }
        const sample = performance.now();
        for (const site of sites) {
            let record = records.get(site.id);
            if (!record) {
                const element = template.content.firstElementChild.cloneNode(true);
                element.dataset.service = site.id;
                const icon = element.querySelector('.card-icon');
                if (Object.hasOwn(CARD_ICON_FILES,site.id)) {
                    const image = new Image(44,44);
                    image.src = '/static/img/' + CARD_ICON_FILES[site.id];
                    image.alt = '';
                    image.loading = 'lazy';
                    icon.append(image);
                } else {
                    icon.textContent = site.name.slice(0,2).toUpperCase();
                }
                record = {
                    element,
                    title: element.querySelector('.card-title'),
                    description: element.querySelector('.card-description'),
                    edit: element.querySelector('.service-card-edit'),
                    status: element.querySelector('.service-monitor-uptime'),
                    buttons: element.querySelectorAll('.card-controls button'),
                };
                record.edit.onclick = () => editCard(record);
                for (const button of record.buttons) {
                    button.onclick = () => runAction(record, button.dataset.action);
                }
                records.set(site.id, record);
                grid.append(element);
            }
            record.site = site;
            if (site.state !== 'starting') record.restarting = false;
            record.sample = sample;
            render(record);
        }
    }

    async function refresh() {
        if (!visible()) return;
        if (refreshing) {
            refreshAgain = true;
            return;
        }
        clearTimeout(poll);
        refreshing = true;
        try {
            const response = await fetch('/api/service-uptimes', {cache:'no-store', signal:AbortSignal.timeout(8000)});
            if (!response.ok) throw new Error();
            const sites = await response.json();
            if (!Array.isArray(sites)) throw new Error();
            available = true;
            updateCards(sites);
            message.dataset.state = sites.length ? 'ready' : 'empty';
            ProjectNotice.clear('hub-uptimes');
        } catch {
            available = false;
            for (const record of records.values()) render(record);
            if (!records.size) message.dataset.state = 'error';
            ProjectNotice.error('Не удалось обновить состояние сервисов', {key:'hub-uptimes',passive:true});
        } finally {
            renderBulkControls();
            refreshing = false;
            if (visible()) poll = setTimeout(refresh, refreshAgain ? 0 : 5000);
            refreshAgain = false;
        }
    }

    async function runAction(record, action) {
        if (bulkAction || record.pending) return;
        const {id, name} = record.site;
        record.pending = action;
        render(record);
        renderBulkControls();
        try {
            const response = await fetch('/api/' + action + '/' + encodeURIComponent(id), {
                method:'POST', signal:AbortSignal.timeout(45000),
            });
            const result = await response.json();
            if (!response.ok || !result.success) throw new Error(result.message || 'Команда не выполнена');
            record.restarting = action === 'restart';
            record.site = {...record.site, state:action === 'stop' ? 'stopped' : 'starting', uptime_seconds:null};
        } catch (error) {
            ProjectNotice.error(name + ' — ' + error.message, {key:'service-monitor-' + id});
        } finally {
            record.pending = null;
            render(record);
            renderBulkControls();
            refresh();
        }
    }

    function syncVisibility() {
        clearTimeout(poll);
        clearInterval(ticker);
        if (!visible()) return;
        ticker = setInterval(() => {
            for (const record of records.values()) renderStatus(record);
        }, 1000);
        refresh();
    }

    document.getElementById('settingsMain').addEventListener('settings:tab-change',syncVisibility);
    document.addEventListener('visibilitychange',syncVisibility);
    syncVisibility();
})();

