(() => {
    const get = id => document.getElementById(id);
    const panel = get('updates');
    const placeholder = get('updates-placeholder');
    const check = get('updateCheck');
    const install = get('updateInstall');
    const sourceConfirmation = get('updateSourceConfirmed');
    const result = get('updateResult');
    const resultText = get('updateResultText');
    const groups = [...panel.querySelectorAll('[data-update-kind]')];
    const checkNotice = 'hub-update-check';
    const labels = {
        checked: 'Проверка завершена', installed: 'Обновление установлено', failed: 'Обновление прервано',
        rolled_back: 'Восстановлена предыдущая версия', rollback_failed: 'Требуется ручное восстановление',
    };
    let status, timer, loading = false, submitting = false, lastPlan, lastLog;

    function showText(id, value) { get(id).textContent = value || '—'; }

    function showResult(text, busy = false) {
        result.classList.toggle('is-busy', busy);
        if (resultText.textContent !== text) resultText.textContent = text;
    }

    function draw(data) {
        if (status?.repository !== data.repository || status?.previous_repository !== data.previous_repository
                || status?.candidate?.id !== data.candidate?.id) sourceConfirmation.checked = false;
        status = data;
        if (data.csrf_token) document.querySelector('meta[name="csrf-token"]').content = data.csrf_token;
        const candidate = data.candidate;
        const files = candidate?.files || [];
        showText('updateRepository', data.repository);
        get('updateRepository').title = data.repository || '';
        showText('updateCurrentVersion', data.current_version);
        showText('updateCandidateVersion', candidate?.version);
        showText('updateCurrentSha', data.current_sha && (data.current_sha + (data.sha_from_version ? ' (по метке версии)' : '')));
        showText('updateCandidateSha', candidate?.sha);
        const warning = get('updateSourceWarning');
        const previous = get('updatePreviousSource');
        warning.hidden = !data.previous_repository;
        previous.hidden = warning.hidden;
        previous.textContent = data.previous_repository || '';
        check.disabled = submitting || !data.can_check;
        get('updateSourceConfirm').hidden = warning.hidden;
        install.disabled = submitting || !data.can_install || (!warning.hidden && !sourceConfirmation.checked);
        get('updateFiles').hidden = !candidate?.id || files.length === 0;
        if (candidate?.id !== lastPlan) {
            lastPlan = candidate?.id;
            for (const group of groups) {
                const groupFiles = files.filter(file => file.kind === group.dataset.updateKind);
                group.querySelector('summary span').textContent = `· ${groupFiles.length}`;
                group.querySelector('ul').replaceChildren(...groupFiles.map(file => {
                    const line = document.createElement('li');
                    line.textContent = file.path;
                    return line;
                }));
            }
        }
        const latest = data.entries.at(-1);
        if (latest?.time !== lastLog) {
            lastLog = latest?.time;
            get('updateLog').replaceChildren(...data.entries.slice().reverse().map(entry => {
                const line = document.createElement('li');
                const time = document.createElement('time');
                time.textContent = new Date(entry.time * 1000).toLocaleTimeString('ru-RU');
                line.append(time, entry.text);
                return line;
            }));
        }
        get('updateJournal').hidden = data.entries.length === 0;
        const checkError = data.source_error || (data.result === 'check_failed' ? 'Не удалось проверить репозиторий' : '');
        if (checkError) ProjectNotice.error(checkError, {key:checkNotice, passive:true});
        else ProjectNotice.clear(checkNotice);
        const progress = data.job === 'install' ? 'Установка и проверка запуска' : 'Проверка GitHub';
        showResult(checkError ? '' : (data.busy ? progress :
            labels[data.result] || (data.worker_ready ? '' : 'Системный процесс обновления недоступен')), !checkError && data.busy);
    }

    async function read(response) {
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Сервис обновления недоступен');
        return data;
    }

    function schedule(delay) {
        clearTimeout(timer);
        if (!panel.hidden) timer = setTimeout(refresh, delay);
    }

    async function refresh() {
        if (panel.hidden || loading || submitting) return;
        loading = true;
        try {
            const response = await fetch('/api/update', {signal: AbortSignal.timeout(4500)});
            draw(await read(response));
        } catch {
            check.disabled = install.disabled = true;
            const restarting = status?.job === 'install';
            showResult(restarting ? 'Ожидаем запуска Hub' : 'Не удалось получить состояние обновления', restarting);
        } finally {
            loading = false;
            placeholder.dataset.state = 'ready';
            schedule(status?.busy ? 1800 : 5500);
        }
    }

    async function request(url, data) {
        submitting = true;
        check.disabled = install.disabled = true;
        const checking = url === '/api/update/check';
        if (checking) {
            ProjectNotice.clear(checkNotice);
            showResult('Проверка GitHub', true);
        }
        try {
            const headers = data ? {'Content-Type': 'application/json'} : {};
            await read(await fetch(url, {method: 'POST', headers, body: data ? JSON.stringify(data) : null}));
        } catch (error) {
            if (checking) {
                showResult('');
                ProjectNotice.error(error.message, {key:checkNotice});
            } else showResult(error.message);
            schedule(3500);
            return;
        } finally {
            submitting = false;
        }
        schedule(0);
    }

    check.onclick = () => request('/api/update/check');
    sourceConfirmation.onchange = () => {
        install.disabled = submitting || !status?.can_install || Boolean(status.previous_repository && !sourceConfirmation.checked);
    };
    install.onclick = () => {
        if (!status?.can_install || !status.candidate || (status.previous_repository && !sourceConfirmation.checked)) return;
        const {id, sha} = status.candidate;
        request('/api/update/install', {id, sha, repository: status.repository, sourceChanged: sourceConfirmation.checked});
    };
    get('settingsMain').addEventListener('settings:tab-change', () => schedule(0));
    schedule(0);
})();
