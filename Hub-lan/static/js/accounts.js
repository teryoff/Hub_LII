(() => {
    const form = document.getElementById('create-account');
    const feedback = document.getElementById('accounts-feedback');
    const button = form.querySelector('[type="submit"]');
    const show = document.getElementById('show-account-password');
    const copy = document.getElementById('copy-account-data');
    const permissionsAccount = document.getElementById('permissions-account');
    const permissionRows = document.getElementById('account-permission-rows');
    const permissionsFeedback = document.getElementById('permissions-feedback');
    const accountsPlaceholder = document.getElementById('accounts-placeholder');
    const permissionsPlaceholder = document.getElementById('permissions-placeholder');
    const banDates = new Intl.DateTimeFormat('ru-RU', {dateStyle:'short', timeStyle:'short'});
    const banTimers = new Map();
    let createdCredentials = null;
    show.onclick = () => {
        const visible = form.elements.password.type === 'password';
        form.elements.password.type = visible ? 'text' : 'password';
        show.textContent = visible ? 'СКРЫТЬ ПАРОЛЬ' : 'ПОКАЗАТЬ ПАРОЛЬ';
        show.setAttribute('aria-pressed', String(visible));
    };
    form.addEventListener('input', () => { createdCredentials = null; });
    copy.onclick = async () => {
        const data = createdCredentials || {username:form.elements.username.value, password:form.elements.password.value};
        await copyCredentials(data, feedback, copy);
    };
    async function copyCredentials(data, output, trigger) {
        if (!data.username || !data.password) { output.textContent = 'Укажите логин и пароль'; return; }
        const text = `Логин: ${data.username}\nПароль: ${data.password}`;
        try {
            if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
            else {
                const area = document.createElement('textarea');
                area.value = text; area.style.cssText = 'position:fixed;left:-9999px';
                document.body.append(area); area.select();
                try { if (!document.execCommand('copy')) throw new Error(); }
                finally { area.remove(); trigger.focus(); }
            }
            output.textContent = 'Логин и пароль скопированы';
        } catch { output.textContent = 'Браузер запретил копирование'; }
    }
    let sites = [];
    async function json(url, options) {
        const response = await fetch(url, options ?? {signal:AbortSignal.timeout(8000)});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Не удалось загрузить аккаунты');
        return data;
    }
    function addBanControls(row, name, actions, account, serverTime) {
        const endpoint = '/api/accounts/' + encodeURIComponent(account.user_id) + '/ban';
        const status = document.createElement('small');
        status.className = 'account-ban-status';
        name.append(status);
        const toggle = document.createElement('button');
        toggle.className = 'settings-action warning';
        toggle.type = 'button';
        actions.prepend(toggle);
        const editor = document.createElement('form');
        editor.className = 'account-ban-form';
        editor.hidden = true;
        editor.innerHTML = `
            <div class="account-ban-fields">
                <label class="settings-field"><span>БЛОКИРОВКА</span>
                    <select name="mode"><option value="temporary">Временная</option><option value="permanent">Бессрочная</option></select>
                </label>
                <label class="settings-field"><span>СРОК</span><input name="duration" type="number" min="1" step="1" value="1" required></label>
                <label class="settings-field"><span>ЕДИНИЦА</span>
                    <select name="unit"><option value="60">Минуты</option><option value="3600" selected>Часы</option><option value="86400">Дни</option></select>
                </label>
            </div>
            <div class="settings-actions">
                <button type="submit" class="settings-action warning">ЗАБЛОКИРОВАТЬ</button>
            </div>`;
        row.append(editor);
        const {mode, duration, unit} = editor.elements;
        const submit = editor.querySelector('[type="submit"]');
        let ban = account.ban;
        let offset = serverTime - performance.now();

        function updateBanToggle() {
            const open = !ban && !editor.hidden;
            toggle.textContent = ban ? 'СНЯТЬ БАН' : open ? '×' : 'ЗАБЛОКИРОВАТЬ';
            toggle.classList.toggle('account-ban-close', open);
            toggle.classList.toggle('warning', !open);
            if (open) toggle.setAttribute('aria-label', 'Закрыть форму блокировки');
            else toggle.removeAttribute('aria-label');
            if (ban) toggle.removeAttribute('aria-expanded');
            else toggle.setAttribute('aria-expanded', String(open));
        }
        function setEditorOpen(open) {
            editor.hidden = !open;
            updateBanToggle();
            if (open) mode.focus();
        }
        function showBanStatus() {
            clearTimeout(banTimers.get(row));
            banTimers.delete(row);
            const remaining = ban?.expires_at_ms == null ? null : ban.expires_at_ms - (performance.now() + offset);
            if (remaining !== null && remaining <= 0) ban = null;
            status.hidden = !ban;
            status.textContent = !ban ? '' : ban.expires_at_ms === null ? 'Бан · бессрочно'
                : 'Бан до ' + banDates.format(ban.expires_at_ms);
            status.title = ban ? 'Начало блокировки: ' + banDates.format(ban.started_at_ms) : '';
            updateBanToggle();
            if (ban && remaining !== null) {
                banTimers.set(row, setTimeout(showBanStatus, Math.min(2147483647, Math.ceil(remaining))));
            }
        }
        async function changeBan(method, seconds) {
            toggle.disabled = submit.disabled = true;
            try {
                const result = await json(endpoint, method === 'POST' ? {
                    method, headers:{'Content-Type':'application/json'}, body:JSON.stringify({duration_seconds:seconds})
                } : {method});
                ban = result.ban;
                offset = result.server_time_ms - performance.now();
                setEditorOpen(false);
                showBanStatus();
                feedback.textContent = method === 'POST' ? 'Аккаунт заблокирован' : 'Блокировка снята';
            } catch (error) { ProjectNotice.report(feedback, error.message); }
            finally { toggle.disabled = submit.disabled = false; }
        }
        toggle.onclick = () => {
            showBanStatus();
            if (ban) changeBan('DELETE');
            else setEditorOpen(editor.hidden);
        };
        mode.onchange = () => {
            duration.disabled = unit.disabled = mode.value === 'permanent';
            duration.closest('label').hidden = unit.closest('label').hidden = duration.disabled;
        };
        editor.onsubmit = event => {
            event.preventDefault();
            changeBan('POST', mode.value === 'permanent' ? null : duration.valueAsNumber * Number(unit.value));
        };
        showBanStatus();
    }
    function showAccountPermissions() {
        for (const row of permissionRows.children) {
            row.hidden = row.dataset.accountId !== permissionsAccount.value;
        }
    }
    permissionsAccount.addEventListener('change', () => {
        permissionsFeedback.textContent = '';
        showAccountPermissions();
    });
    async function renderAccounts() {
        const data = await json('/api/accounts');
        const currentAccountId = permissionsAccount.value;
        const list = document.getElementById('accounts-list');
        for (const timer of banTimers.values()) clearTimeout(timer);
        banTimers.clear();
        list.replaceChildren();
        permissionRows.replaceChildren();
        permissionsAccount.replaceChildren();
        for (const account of data.accounts) {
            const row = document.createElement('div');
            row.className = 'account-row';
            const name = document.createElement('div');
            const username = document.createElement('strong');
            username.textContent = account.username;
            name.append(username);
            const access = document.createElement('span');
            access.textContent = account.is_admin ? 'АДМИНИСТРАТОР' :
                (account.allowed_services.map(id => sites.find(s => s.id === id)?.name || id).join(', ') || 'НЕТ ДОСТУПА');
            row.append(name, access);
            if (!account.is_admin) {
                const permissionRow = document.createElement('div');
                permissionRow.className = 'account-row account-permission-row';
                permissionRow.dataset.accountId = account.user_id;
                const serviceAccess = document.createElement('div');
                serviceAccess.className = 'account-service-buttons';
                const accessHeading = document.createElement('strong');
                accessHeading.textContent = 'ДОСТУП К СЕРВИСАМ';
                serviceAccess.append(accessHeading);
                permissionRows.append(permissionRow);
                permissionsAccount.add(new Option(account.username, account.user_id));
                const selected = new Set(account.allowed_services);
                const drive = {upload:false, delete:false, modify:false, roots:[], ...account.drive_permissions};
                const driveRoots = new Set(drive.roots);
                const hub = {start:true, autostart:false, restart:false, stop:false, ...account.hub_permissions};
                let logoutDisabled = account.logout_disabled === true;
                const info = {wake:false, restart:false, shutdown:false,
                    wake_add:false, wake_delete:false, client_add:false, client_delete:false, ...account.info_permissions};
                const share = {download:false, upload:false, delete:false, ...account.share_permissions};
                const home = {control:false, dashboard_control:account.home_permissions?.control === true, ...account.home_permissions};
                const who = {scan:false, register:false, modify:false, delete:false, ping:false, ...account.who_permissions};
                const cam = {restart:false, settings:false, add:false, hide:false, ...account.cam_permissions};
                const rules = {...account.access_rules};
                const addRule = (container, key, label) => {
                    const toggle = document.createElement('button');
                    toggle.type = 'button';
                    toggle.className = 'settings-action';
                    toggle.textContent = label;
                    toggle.title = 'Разрешение: ' + label.toLocaleLowerCase('ru-RU');
                    const update = () => toggle.setAttribute('aria-pressed', String(rules[key] === true));
                    toggle.onclick = () => { rules[key] = rules[key] !== true; update(); changed(); };
                    update();
                    container.append(toggle);
                };
                const addScope = (container, key, label) => {
                    const group = document.createElement('details');
                    group.className = 'account-access-scope';
                    const summary = document.createElement('summary');
                    const options = data.access_choices?.[key] || [];
                    const all = document.createElement('input');
                    all.type = 'checkbox';
                    all.checked = rules[key] == null;
                    const allLabel = document.createElement('label');
                    allLabel.append(all, ' Все, включая новые');
                    const items = document.createElement('div');
                    const sync = () => {
                        summary.textContent = `${label} · ${all.checked ? 'Все' : rules[key].length}`;
                        items.hidden = all.checked;
                    };
                    for (const entry of options) {
                        const choice = document.createElement('input');
                        choice.type = 'checkbox';
                        choice.checked = rules[key]?.includes(entry.id) || false;
                        choice.onchange = () => {
                            const selectedIds = new Set(rules[key] || []);
                            if (choice.checked) selectedIds.add(entry.id); else selectedIds.delete(entry.id);
                            rules[key] = [...selectedIds];
                            sync(); changed();
                        };
                        const choiceLabel = document.createElement('label');
                        choiceLabel.append(choice, ' ' + entry.name);
                        items.append(choiceLabel);
                    }
                    all.onchange = () => {
                        rules[key] = all.checked ? null : [];
                        items.querySelectorAll('input').forEach(input => { input.checked = false; });
                        sync(); changed();
                    };
                    sync();
                    group.append(summary, allLabel, items);
                    container.append(group);
                };
                const simpleRow = title => {
                    const wrapper = document.createElement('div');
                    wrapper.className = 'account-control-settings account-service-buttons';
                    const heading = document.createElement('strong');
                    heading.textContent = title;
                    wrapper.append(heading);
                    return wrapper;
                };
                let photoQuota = Number(account.photo_quota_gb || 0);
                const photoRow = document.createElement('div');
                photoRow.className = 'account-control-settings account-service-buttons';
                const photoLabel = document.createElement('label');
                photoLabel.className = 'settings-field';
                photoLabel.style.width = '100%'; photoLabel.style.maxWidth = '360px';
                photoLabel.textContent = 'PHOTOLAN — ОБЪЁМ В ГБ (0 — БЕЗ ЛИМИТА)';
                const photoInput = document.createElement('input');
                photoInput.type = 'number'; photoInput.min = '0'; photoInput.step = 'any';
                photoInput.value = String(photoQuota); photoInput.setAttribute('aria-label','Объём PhotoLAN в ГБ');
                photoLabel.append(photoInput); photoRow.append(photoLabel);
                addRule(photoRow, 'photo_download', 'СКАЧИВАНИЕ');
                const save = document.createElement('button');
                save.type = 'button'; save.className = 'settings-action';
                save.textContent = 'СОХРАНИТЬ'; save.title = 'Сохранить права и настройки аккаунта'; save.disabled = true;
                const snapshot = () => JSON.stringify({services:[...selected].sort(),
                    hub, info, share, home, who, cam, rules, photoQuota, logout_disabled:logoutDisabled, upload:drive.upload, delete:drive.delete, modify:drive.modify, roots:[...driveRoots].sort()});
                const baseline = snapshot();
                const changed = () => { save.disabled = snapshot() === baseline; };
                photoInput.addEventListener('input',()=>{ photoQuota = photoInput.value === '' ? NaN : Number(photoInput.value); changed(); });
                for (const site of sites) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action';
                    toggle.textContent = site.name || site.title || site.id;
                    toggle.title = 'Разрешить или запретить доступ к сервису ' + toggle.textContent;
                    toggle.setAttribute('aria-pressed', String(selected.has(site.id)));
                    toggle.onclick = () => {
                        if (selected.has(site.id)) selected.delete(site.id); else selected.add(site.id);
                        toggle.setAttribute('aria-pressed', String(selected.has(site.id)));
                        changed();
                    };
                    serviceAccess.append(toggle);
                }
                const driveRow = document.createElement('div');
                const hubRow = document.createElement('div');
                hubRow.className = 'account-control-settings account-service-buttons';
                const hubHeading = document.createElement('strong');
                hubHeading.textContent = 'УПРАВЛЕНИЕ КАРТОЧКАМИ'; hubRow.append(hubHeading);
                for (const [key, label] of [['start','ЗАПУСК'],['autostart','АВТОСТАРТ'],['restart','ПЕРЕЗАПУСК'],['stop','ОСТАНОВКА']]) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action'; toggle.textContent = label; toggle.title = 'Разрешение: ' + (label === 'PING' ? 'проверка связи' : label.toLocaleLowerCase('ru-RU'));
                    toggle.setAttribute('aria-pressed', String(hub[key]));
                    toggle.onclick = () => { hub[key] = !hub[key]; toggle.setAttribute('aria-pressed', String(hub[key])); changed(); };
                    hubRow.append(toggle);
                }
                const sessionRow = document.createElement('div');
                sessionRow.className = 'account-control-settings account-service-buttons';
                const sessionHeading = document.createElement('strong');
                sessionHeading.textContent = 'СЕССИЯ';
                const logoutToggle = document.createElement('button');
                logoutToggle.type = 'button'; logoutToggle.className = 'settings-action';
                logoutToggle.textContent = 'ЗАПРЕТИТЬ ВЫХОД'; logoutToggle.title = 'Разрешить или запретить выход из аккаунта';
                logoutToggle.setAttribute('aria-pressed', String(logoutDisabled));
                logoutToggle.onclick = () => {
                    logoutDisabled = !logoutDisabled;
                    logoutToggle.setAttribute('aria-pressed', String(logoutDisabled)); changed();
                };
                sessionRow.append(sessionHeading, logoutToggle);
                driveRow.className = 'account-drive-settings account-service-buttons';
                const driveHeading = document.createElement('strong');
                driveHeading.textContent = 'DRIVELAN';
                driveRow.append(driveHeading);
                function addDriveToggle(label, pressed, toggleValue) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action';
                    toggle.textContent = label; toggle.title = 'Разрешение: ' + (label === 'PING' ? 'проверка связи' : label.toLocaleLowerCase('ru-RU')); toggle.setAttribute('aria-pressed', String(pressed()));
                    toggle.onclick = () => { toggleValue(); toggle.setAttribute('aria-pressed', String(pressed())); changed(); };
                    driveRow.append(toggle);
                }
                for (const [key, label] of [['upload','ЗАГРУЗКА'], ['delete','УДАЛЕНИЕ'], ['modify','ИЗМЕНЕНИЕ']]) {
                    addDriveToggle(label, () => drive[key], () => { drive[key] = !drive[key]; });
                }
                addRule(driveRow, 'drive_download', 'СКАЧИВАНИЕ');
                const disksHeading = document.createElement('strong');
                disksHeading.textContent = 'ДИСКИ'; driveRow.append(disksHeading);
                for (const root of data.drive_roots || []) {
                    addDriveToggle(root.label, () => driveRoots.has(root.id), () => {
                        if (driveRoots.has(root.id)) driveRoots.delete(root.id); else driveRoots.add(root.id);
                    });
                }
                const infoRow = document.createElement('div');
                infoRow.className = 'account-info-settings account-service-buttons';
                const infoHeading = document.createElement('strong');
                infoHeading.textContent = 'INFOLAN'; infoRow.append(infoHeading);
                for (const [key, label] of [['wake','РАЗБУДИТЬ'],['restart','ПЕРЕЗАПУСК КЛИЕНТА'],['shutdown','ВЫКЛЮЧЕНИЕ КЛИЕНТА'],
                    ['wake_add','ДОБАВЛЕНИЕ WAKELAN'],['wake_delete','УДАЛЕНИЕ WAKELAN'],
                    ['client_add','ДОБАВЛЕНИЕ КЛИЕНТОВ'],['client_delete','УДАЛЕНИЕ КЛИЕНТОВ']]) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action'; toggle.textContent = label; toggle.title = 'Разрешение: ' + (label === 'PING' ? 'проверка связи' : label.toLocaleLowerCase('ru-RU'));
                    toggle.setAttribute('aria-pressed', String(info[key]));
                    toggle.onclick = () => { info[key] = !info[key]; toggle.setAttribute('aria-pressed', String(info[key])); changed(); };
                    infoRow.append(toggle);
                }
                addScope(infoRow, 'info_clients', 'Клиенты');
                const whoRow = document.createElement('div');
                whoRow.className = 'account-who-settings account-service-buttons';
                const whoHeading = document.createElement('strong');
                whoHeading.textContent = 'WHOLAN'; whoRow.append(whoHeading);
                for (const [key, label] of [['scan','СКАНИРОВАНИЕ'],['register','РЕГИСТРАЦИЯ'],
                    ['modify','ИЗМЕНЕНИЕ'],['delete','УДАЛЕНИЕ'],['ping','PING']]) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action'; toggle.textContent = label; toggle.title = 'Разрешение: ' + (label === 'PING' ? 'проверка связи' : label.toLocaleLowerCase('ru-RU'));
                    toggle.setAttribute('aria-pressed', String(who[key]));
                    toggle.onclick = () => { who[key] = !who[key]; toggle.setAttribute('aria-pressed', String(who[key])); changed(); };
                    whoRow.append(toggle);
                }
                const camRow = document.createElement('div');
                camRow.className = 'account-cam-settings account-service-buttons';
                const camHeading = document.createElement('strong');
                camHeading.textContent = 'CAMLAN'; camRow.append(camHeading);
                for (const [key,label] of [['restart','ПЕРЕЗАПУСК КАМЕР'],['settings','НАСТРОЙКИ И ЗАПИСЬ'],
                    ['add','ДОБАВЛЕНИЕ КАМЕР'],['hide','СКРЫТИЕ И ВОССТАНОВЛЕНИЕ']]) {
                    const toggle=document.createElement('button');
                    toggle.type='button';toggle.className='settings-action';toggle.textContent=label;toggle.title='Разрешение: '+label.toLocaleLowerCase('ru-RU');
                    toggle.setAttribute('aria-pressed',String(cam[key]));
                    toggle.onclick=()=>{cam[key]=!cam[key];toggle.setAttribute('aria-pressed',String(cam[key]));changed();};
                    camRow.append(toggle);
                }
                addRule(camRow, 'cam_live', 'ПРЯМОЙ ЭФИР');
                addRule(camRow, 'cam_archive', 'АРХИВ');
                addScope(camRow, 'cam_cameras', 'Камеры');
                const shareRow = document.createElement('div');
                shareRow.className = 'account-share-settings account-service-buttons';
                const shareHeading = document.createElement('strong');
                shareHeading.textContent = 'SHARELAN'; shareRow.append(shareHeading);
                for (const [key, label] of [['download','СКАЧИВАНИЕ'],['upload','ЗАГРУЗКА'],['delete','УДАЛЕНИЕ']]) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action'; toggle.textContent = label; toggle.title = 'Разрешение: ' + (label === 'PING' ? 'проверка связи' : label.toLocaleLowerCase('ru-RU'));
                    toggle.setAttribute('aria-pressed', String(share[key]));
                    toggle.onclick = () => { share[key] = !share[key]; toggle.setAttribute('aria-pressed', String(share[key])); changed(); };
                    shareRow.append(toggle);
                }
                const homeRow = document.createElement('div');
                homeRow.className = 'account-home-settings account-service-buttons';
                const homeHeading = document.createElement('strong');
                homeHeading.textContent = 'HOMELAN'; homeRow.append(homeHeading);
                const homeButtons = new Map();
                function refreshHomeButtons() {
                    if (home.control) home.dashboard_control = true;
                    for (const [key, toggle] of homeButtons) {
                        toggle.setAttribute('aria-pressed', String(home[key]));
                        toggle.disabled = key === 'dashboard_control' && home.control;
                        toggle.classList.toggle('permission-implied', key === 'dashboard_control' && home.control);
                        if (key === 'dashboard_control') toggle.title = home.control ?
                            'Включено вместе с доступом к настройкам HomeLAN' :
                            'Управление устройствами и запуск сценариев с главной страницы HomeLAN';
                    }
                }
                for (const [key, label, title] of [
                    ['control', 'НАСТРОЙКИ', 'Настройки устройств, комнат и подключений HomeLAN'],
                    ['dashboard_control', 'УПРАВЛЕНИЕ С ГЛАВНОЙ', 'Управление устройствами в доступных комнатах HomeLAN']
                ]) {
                    const toggle = document.createElement('button');
                    toggle.type = 'button'; toggle.className = 'settings-action'; toggle.textContent = label; toggle.title = title;
                    toggle.setAttribute('aria-pressed', String(home[key]));
                    toggle.onclick = () => { home[key] = !home[key]; refreshHomeButtons(); changed(); };
                    homeButtons.set(key, toggle);
                    homeRow.append(toggle);
                }
                refreshHomeButtons();
                addRule(homeRow, 'home_run_scenarios', 'ЗАПУСК СЦЕНАРИЕВ');
                addRule(homeRow, 'home_edit_scenarios', 'РЕДАКТОР СЦЕНАРИЕВ');
                homeRow.lastElementChild.title = 'Редактирование и публикация автоматики всего HomeLAN';
                addRule(homeRow, 'home_components', 'УПРАВЛЕНИЕ КОМПОНЕНТАМИ');
                addRule(homeRow, 'home_relays', 'VPS УВЕДОМЛЕНИЙ');
                addScope(homeRow, 'home_rooms', 'Комнаты');
                addScope(homeRow, 'home_scenarios', 'Сценарии');
                const financeRow = simpleRow('FINANCELAN');
                for (const [key, label] of [['read','ПРОСМОТР'], ['edit','ДОБАВЛЕНИЕ И ИЗМЕНЕНИЕ'],
                    ['delete','УДАЛЕНИЕ'], ['import','ИМПОРТ'], ['export','ЭКСПОРТ']]) addRule(financeRow, `finance_${key}`, label);
                const noteRow = simpleRow('NOTELAN');
                addRule(noteRow, 'note_publish', 'ПУБЛИКОВАТЬ ЗАПИСКИ');
                const boardRow = simpleRow('BOARDLAN');
                addRule(boardRow, 'board_draw', 'РИСОВАТЬ');
                const extraRows = [financeRow, noteRow, boardRow, photoRow];
                save.onclick = async () => {
                    if(!Number.isFinite(photoQuota) || photoQuota < 0){
                        ProjectNotice.error('Укажите неотрицательный объём PhotoLAN; 0 — без ограничения',{key:'photo-quota'}); photoInput.focus(); return;
                    }
                    photoInput.disabled = true;
                    save.disabled = true;
                    serviceAccess.querySelectorAll('button').forEach(b => b.disabled = true);
                    driveRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    hubRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    infoRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    whoRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    camRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    shareRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    homeRow.querySelectorAll('button').forEach(b => b.disabled = true);
                    const extraControls = [infoRow, camRow, homeRow, ...extraRows].flatMap(el => [...el.querySelectorAll('input, .settings-action')]);
                    extraControls.forEach(control => { control.disabled = true; });
                    logoutToggle.disabled = true;
                    try {
                        await json('/api/accounts/' + encodeURIComponent(account.user_id), {
                            method:'PATCH', headers:{'Content-Type':'application/json'},
                            body:JSON.stringify({allowed_services:[...selected].filter(id => sites.some(s => s.id === id)),
                                logout_disabled:logoutDisabled,
                                photo_quota_gb:photoQuota,
                                access_rules:rules,
                                hub_permissions:hub, info_permissions:info, share_permissions:share, home_permissions:home, who_permissions:who, cam_permissions:cam, drive_permissions:{upload:drive.upload, delete:drive.delete, modify:drive.modify,
                                    roots:[...driveRoots].filter(id => (data.drive_roots || []).some(root => root.id === id))}})
                        });
                        permissionsFeedback.textContent = `Разрешения для ${account.username} сохранены`;
                        await renderAccounts();
                    } catch (e) { ProjectNotice.report(permissionsFeedback, e.message); save.disabled = false; }
                    finally { photoInput.disabled = false; serviceAccess.querySelectorAll('button').forEach(b => b.disabled = false);
                        extraControls.forEach(control => { control.disabled = false; });
                        logoutToggle.disabled = false;
                        homeRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        refreshHomeButtons();
                        driveRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        infoRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        whoRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        camRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        shareRow.querySelectorAll('button').forEach(b => b.disabled = false);
                        hubRow.querySelectorAll('button').forEach(b => b.disabled = false); }
                };
                const remove = document.createElement('button');
                remove.type = 'button'; remove.className = 'settings-action warning';
                remove.textContent = 'УДАЛИТЬ'; remove.title = `Удалить ${account.username}`;
                remove.onclick = async () => {
                    remove.disabled = true;
                    try {
                        await json('/api/accounts/' + encodeURIComponent(account.user_id), {method:'DELETE'});
                        feedback.textContent = 'Аккаунт удалён'; await renderAccounts();
                    } catch (e) { ProjectNotice.report(feedback, e.message); }
                    finally { remove.disabled = false; }
                };
                const actions = document.createElement('div');
                actions.className = 'account-row-actions'; actions.append(remove);
                row.append(actions);
                addBanControls(row, name, actions, account, data.server_time_ms ?? Date.now());
                const permissionActions = document.createElement('div');
                permissionActions.className = 'account-row-actions';
                permissionActions.append(save);
                permissionRow.append(serviceAccess, hubRow, sessionRow, driveRow, infoRow, whoRow, camRow, shareRow, homeRow, ...extraRows, permissionActions);
                const reset = document.createElement('button');
                reset.type = 'button'; reset.className = 'settings-action'; reset.textContent = 'СБРОСИТЬ ПАРОЛЬ'; reset.title = 'Изменить пароль аккаунта';
                reset.setAttribute('aria-expanded', 'false');
                actions.insertBefore(reset, remove);
                const passwordForm = document.createElement('form');
                passwordForm.className = 'account-password-form'; passwordForm.hidden = true; passwordForm.noValidate = true;
                passwordForm.innerHTML = '<label class="settings-field"><span>НОВЫЙ ПАРОЛЬ</span><input name="password" type="password" autocomplete="new-password" maxlength="1024" required></label><div class="settings-actions"><button title="Показать или скрыть пароль" type="button" class="settings-action" aria-pressed="false">ПОКАЗАТЬ ПАРОЛЬ</button><button title="Сохранить новый пароль" type="submit" class="settings-action warning">СОХРАНИТЬ ПАРОЛЬ</button></div><p class="settings-feedback" role="status"></p>';
                const input = passwordForm.elements.password;
                const reveal = passwordForm.querySelector('[type=button]');
                const status = passwordForm.querySelector('[role=status]');
                let savedPassword = null;
                const copyReset = document.createElement('button');
                copyReset.type = 'button'; copyReset.className = 'settings-action';
                copyReset.textContent = 'КОПИРОВАТЬ ЛОГИН И ПАРОЛЬ'; copyReset.title = 'Копировать логин и пароль';
                copyReset.dataset.action = 'copy-credentials';
                reveal.after(copyReset);
                copyReset.onclick = () => copyCredentials({username:account.username,
                    password:savedPassword ?? input.value}, status, copyReset);
                input.addEventListener('input', () => { savedPassword = null; });
                reset.onclick = () => {
                    passwordForm.hidden = !passwordForm.hidden;
                    reset.setAttribute('aria-expanded', String(!passwordForm.hidden));
                    if (passwordForm.hidden) { savedPassword = null; status.textContent = ''; passwordForm.reset(); input.type = 'password'; reveal.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed','false'); }
                    else input.focus();
                };
                reveal.onclick = () => {
                    const visible = input.type === 'password'; input.type = visible ? 'text' : 'password';
                    reveal.textContent = visible ? 'СКРЫТЬ ПАРОЛЬ' : 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed',String(visible));
                };
                passwordForm.onsubmit = async event => {
                    event.preventDefault();
                    if (!input.value.trim()) { status.textContent = 'Укажите новый пароль'; return; }
                    const submit = passwordForm.querySelector('[type=submit]'); submit.disabled = true;
                    const newPassword = input.value;
                    input.disabled = true;
                    try {
                        await json('/api/accounts/' + encodeURIComponent(account.user_id) + '/password', {
                            method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({password:newPassword})
                        });
                        savedPassword = newPassword;
                        passwordForm.reset(); input.type = 'password'; reveal.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed','false');
                        status.textContent = 'Пароль сохранён. Логин и пароль можно скопировать.';
                        feedback.textContent = `Пароль ${account.username} изменён. Старые сессии отозваны.`;
                    } catch (e) { ProjectNotice.report(status, e.message); }
                    finally { submit.disabled = false; input.disabled = false; }
                };
                row.append(passwordForm);
            }
            list.append(row);
        }
        permissionsAccount.disabled = permissionsAccount.options.length === 0;
        permissionsPlaceholder.dataset.state = permissionsAccount.disabled ? 'empty' : 'ready';
        document.getElementById('permissions-content').hidden = permissionsAccount.disabled;
        if (permissionsAccount.disabled) {
            permissionsAccount.add(new Option('Нет пользовательских аккаунтов', ''));
            permissionsFeedback.textContent = '';
        } else if ([...permissionsAccount.options].some(option => option.value === currentAccountId)) {
            permissionsAccount.value = currentAccountId;
        }
        showAccountPermissions();
    }
    form.addEventListener('submit', async event => {
        event.preventDefault();
        button.disabled = true;
        feedback.textContent = '';
        try {
            const credentials = {username:form.elements.username.value, password:form.elements.password.value};
            const result = await json('/api/accounts', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({
                username:form.elements.username.value,
                password:form.elements.password.value,
                allowed_services:[...form.querySelectorAll('[name="service"]:checked')].map(input => input.value)
            })});
            createdCredentials = {username:result.account.username, password:credentials.password};
            form.reset();
            form.elements.password.type = 'password'; show.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; show.setAttribute('aria-pressed','false');
            feedback.textContent = 'Аккаунт создан';
            await renderAccounts();
        } catch (error) {
            ProjectNotice.report(feedback, error.message);
        } finally {
            button.disabled = false;
        }
    });
    (async () => {
        try {
            const adminOnly = new Set((await json('/api/accounts')).admin_only_services || []);
            sites = (await json('/api/sites/config')).sites.filter(site => !adminOnly.has(site.id));
            const container = document.getElementById('account-services');
            for (const site of sites) {
                const label = document.createElement('label');
                const input = document.createElement('input');
                input.type = 'checkbox'; input.name = 'service'; input.value = site.id;
                const caption = document.createElement('span');
                caption.className = 'settings-action'; caption.textContent = site.name || site.title || site.id;
                label.append(input, caption);
                container.append(label);
            }
            await renderAccounts();
            accountsPlaceholder.dataset.state = 'ready';
            document.getElementById('accounts-content').hidden = false;
            button.disabled = false;
        } catch (error) {
            accountsPlaceholder.dataset.state = permissionsPlaceholder.dataset.state = 'error';
            ProjectNotice.report(feedback, error.message);
        }
    })();
})();
