(() => {
    const get = id => document.getElementById(id);
    const panel = get('modules');
    if (!panel) return;
    const placeholder = get('modules-placeholder');
    const form = get('moduleSourceForm');
    const install = get('moduleInstall');
    const sourceConfirmed = get('moduleSourceConfirmed');
    const installed = get('moduleInstalled');
    const grid = get('moduleCards');
    let state, timer, loading = false, submitting = false;
    let lastCards, lastLog, planId;

    function result(message, busy = false) {
        const node = get('moduleResult');
        node.hidden = !message && !busy;
        node.setAttribute('aria-busy', String(busy));
        get('moduleResultText').textContent = message || '';
    }

    function drawCandidate(candidate, busy) {
        get('moduleCandidate').hidden = !candidate;
        if (!candidate) {
            planId = null;
            return;
        }
        if (planId !== candidate.id) {
            planId = candidate.id;
            sourceConfirmed.checked = false;
        }
        get('moduleCandidateName').textContent = candidate.name + ' · ' + candidate.site_id;
        get('moduleCandidateVersion').textContent = [candidate.current_version, candidate.version].filter(Boolean).join(' → ');
        const fallback = Number.isInteger(candidate.requested_port) && candidate.requested_port !== candidate.assigned_port;
        const ports = candidate.ports.map(([protocol, port], index) => {
            const label = `${port}/${protocol}`;
            if (port === candidate.backend_port) return `${label} (внутренний)`;
            return fallback && index === 0 ? `${label} (вместо ${candidate.requested_port})` : label;
        });
        get('moduleCandidatePorts').textContent = ports.join(', ') || '—';
        get('moduleCandidateSha').textContent = candidate.sha;
        get('moduleCandidateSource').textContent = candidate.repository;
        get('moduleSourceChange').hidden = !candidate.previous_source;
        get('modulePreviousSource').textContent = candidate.previous_source ?
            'Подтверждаю смену источника с ' + candidate.previous_source : '';
        install.textContent = candidate.current_version ? 'ОБНОВИТЬ' : 'УСТАНОВИТЬ';
        install.disabled = busy || Boolean(candidate.previous_source && !sourceConfirmed.checked);
    }

    function drawCards(records, busy) {
        const signature = JSON.stringify([records, busy]);
        if (signature === lastCards) return;
        lastCards = signature;
        installed.hidden = records.length === 0;
        const purge = new Set([...grid.querySelectorAll('article')].filter(card => card.querySelector('input').checked).map(card => card.dataset.id));
        grid.replaceChildren(...records.map(site => {
            const card = get('moduleCard').content.firstElementChild.cloneNode(true);
            card.dataset.id = site.id;
            card.classList.add(site.running ? 'online-card' : 'offline-card');
            const fields = key => card.querySelector('[data-module="' + key + '"]');
            fields('name').textContent = site.name;
            fields('description').textContent = site.description;
            fields('description').hidden = !site.description;
            fields('state').textContent = site.running ? 'Работает' : site.enabled ? 'Остановлен' : 'Отключён';
            fields('version').textContent = [site.version, site.port].filter(Boolean).join(' · ');
            fields('source').textContent = site.repository || site.error || '';
            fields('purge').checked = purge.has(site.id);
            fields('purge').disabled = busy;
            const update = card.querySelector('[data-action="update"]');
            update.disabled = busy || !site.repository;
            update.onclick = () => send('/api/modules/check', {site_id: site.id}, 'Проверка GitHub');
            const remove = card.querySelector('[data-action="remove"]');
            remove.disabled = busy;
            remove.onclick = () => send('/api/modules/remove', {site_id: site.id, purge: fields('purge').checked});
            return card;
        }));
    }

    function draw(data) {
        state = data;
        if (data.csrf_token) document.querySelector('meta[name="csrf-token"]').content = data.csrf_token;
        const busy = data.busy || submitting;
        form.querySelector('button').disabled = busy;
        drawCandidate(data.candidate, busy);
        drawCards(data.modules, busy);
        const logSignature = JSON.stringify(data.entries);
        if (lastLog !== logSignature) {
            lastLog = logSignature;
            get('moduleLog').replaceChildren(...data.entries.slice().reverse().map(entry => {
                const line = document.createElement('li');
                const time = document.createElement('time');
                time.textContent = new Date(entry.time * 1000).toLocaleString('ru-RU');
                line.append(time, entry.text);
                return line;
            }));
        }
        get('moduleJournal').hidden = data.entries.length === 0;
        const labels = {check: 'Проверка GitHub', install: 'Подготовка и установка модуля', remove: 'Удаление модуля'};
        result(labels[data.job] || data.result, data.busy);
    }

    async function read(response) {
        const data = await response.json();
        if (!response.ok || data.success === false) throw new Error(data.error || data.message || 'Не удалось выполнить операцию');
        return data;
    }

    function schedule(delay) {
        clearTimeout(timer);
        if (!panel.hidden && !document.hidden) timer = setTimeout(refresh, delay);
    }

    async function refresh() {
        if (panel.hidden || loading || submitting) return;
        loading = true;
        try {
            const data = await read(await fetch('/api/modules', {signal: AbortSignal.timeout(6000)}));
            if (!submitting) draw(data);
        } catch (error) {
            if (!submitting) result(error.message);
        } finally {
            loading = false;
            placeholder.dataset.state = 'ready';
            schedule(state?.busy ? 1200 : 4500);
        }
    }

    async function send(url, data, progress) {
        if (submitting || state?.busy) return;
        submitting = true;
        clearTimeout(timer);
        form.querySelector('button').disabled = true;
        install.disabled = true;
        grid.querySelectorAll('button').forEach(button => { button.disabled = true; });
        lastCards = null;
        if (progress) result(progress, true);
        let failure = false;
        try {
            const options = {method: 'POST'};
            if (data) {
                options.headers = {'Content-Type': 'application/json'};
                options.body = JSON.stringify(data);
            }
            await read(await fetch(url, options));
        } catch (error) {
            failure = true;
            if (error.message !== 'Действие отменено') result(error.message);
            if (state) {
                drawCandidate(state.candidate, false);
                drawCards(state.modules, false);
                form.querySelector('button').disabled = false;
            }
        } finally {
            submitting = false;
            schedule(failure ? 4500 : 0);
        }
    }

    form.onsubmit = event => {
        event.preventDefault();
        const repository = get('moduleRepository').value.trim();
        if (!repository) {
            get('moduleRepository').focus();
            return;
        }
        void send('/api/modules/check', {repository}, 'Проверка GitHub');
    };
    sourceConfirmed.onchange = () => drawCandidate(state?.candidate, state?.busy || submitting);
    install.onclick = () => {
        if (!state?.candidate || install.disabled) return;
        void send('/api/modules/install', {...state.candidate, source_changed: sourceConfirmed.checked});
    };
    get('settingsMain').addEventListener('settings:tab-change', () => schedule(0));
    document.addEventListener('visibilitychange', () => schedule(0));
    schedule(0);
})();
