(() => {
    const form = document.getElementById('create-account');
    const button = form.querySelector('[type="submit"]');
    const show = document.getElementById('show-account-password');
    const copy = document.getElementById('copy-account-data');
    const permissionsAccount = document.getElementById('permissions-account');
    const permissionsSave = document.getElementById('permissions-save');
    const permissionRows = document.getElementById('account-permission-rows');
    const permissionEditors = new Map();
    let savingPermissions = false;
    const accountsPlaceholder = document.getElementById('accounts-placeholder');
    const permissionsPlaceholder = document.getElementById('permissions-placeholder');
    const banDialog = document.getElementById('account-ban-dialog');
    const banForm = banDialog.querySelector('form');
    const banFields = banForm.querySelector('fieldset');
    const banClose = banForm.querySelector('.settings-dialog-close');
    const banSubmit = banForm.querySelector('[type=submit]');
    const banTitle = document.getElementById('account-ban-title');
    const banTarget = document.getElementById('account-ban-target');
    const {mode:banMode, duration:banDuration, unit:banUnit} = banForm.elements;
    const banDates = new Intl.DateTimeFormat('ru-RU', {dateStyle:'short', timeStyle:'short'});
    const banTimers = new Map();
    const noticeKey = 'accounts';
    const showStatus = text => ProjectNotice.show(text, {key:noticeKey, kind:'status'});
    const showError = text => ProjectNotice.error(text, {key:noticeKey});
    let createdCredentials = null;
    let activeBan = null;
    let banSaving = false;
    show.onclick = () => {
        const visible = form.elements.password.type === 'password';
        form.elements.password.type = visible ? 'text' : 'password';
        show.textContent = visible ? 'СКРЫТЬ ПАРОЛЬ' : 'ПОКАЗАТЬ ПАРОЛЬ';
        show.setAttribute('aria-pressed', String(visible));
    };
    form.addEventListener('input', () => { createdCredentials = null; });
    copy.onclick = async () => {
        const data = createdCredentials || {username:form.elements.username.value, password:form.elements.password.value};
        await copyCredentials(data, copy);
    };
    async function copyCredentials(data, trigger) {
        if (!data.username || !data.password) { showError('Укажите логин и пароль'); return; }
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
            showStatus('Логин и пароль скопированы');
        } catch { showError('Браузер запретил копирование'); }
    }
    let sites = [];
    async function json(url, options) {
        const response = await fetch(url, options ?? {signal:AbortSignal.timeout(8000)});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Не удалось загрузить аккаунты');
        return data;
    }
    function updateBanStatus(control) {
        clearTimeout(banTimers.get(control));
        banTimers.delete(control);
        const expires = control.ban?.expires_at_ms;
        const remaining = expires == null ? null : expires - (performance.now() + control.offset);
        if (remaining !== null && remaining <= 0) control.ban = null;
        const {ban, status, toggle} = control;
        status.hidden = !ban;
        status.textContent = !ban ? '' : ban.expires_at_ms === null ? 'Бан · бессрочно ☠️'
            : 'Бан до ' + banDates.format(ban.expires_at_ms);
        status.title = ban ? 'Начало блокировки: ' + banDates.format(ban.started_at_ms) : '';
        toggle.textContent = ban ? 'СНЯТЬ БАН' : 'ЗАБЛОКИРОВАТЬ';
        if (ban && remaining !== null) {
            banTimers.set(control, setTimeout(() => updateBanStatus(control), Math.min(2147483647, Math.ceil(remaining))));
        } else if (!ban && activeBan?.control === control && activeBan.remove && banDialog.open && !banSaving) {
            banDialog.close();
        }
    }

    function syncBanDuration() {
        const temporary = banMode.value === 'temporary';
        for (const field of [banDuration, banUnit]) {
            field.disabled = !temporary;
            field.closest('label').hidden = !temporary;
        }
    }

    function addBanControls(name, actions, account, serverTime) {
        const status = document.createElement('small');
        status.className = 'account-ban-status';
        name.append(status);
        const toggle = document.createElement('button');
        toggle.className = 'settings-action warning';
        toggle.type = 'button';
        toggle.setAttribute('aria-haspopup', 'dialog');
        toggle.setAttribute('aria-controls', banDialog.id);
        actions.prepend(toggle);
        const control = {
            toggle, status, username:account.username, ban:account.ban,
            endpoint:'/api/accounts/' + encodeURIComponent(account.user_id) + '/ban',
            offset:serverTime - performance.now()
        };
        updateBanStatus(control);
        toggle.onclick = () => {
            updateBanStatus(control);
            const remove = Boolean(control.ban);
            activeBan = {control, remove};
            banForm.reset();
            syncBanDuration();
            banFields.hidden = remove;
            banFields.disabled = remove;
            banTitle.textContent = remove ? 'СНЯТЬ БАН' : 'БЛОКИРОВКА АККАУНТА';
            banTarget.textContent = remove ? 'Снять блокировку аккаунта «' + control.username + '»?'
                : 'Аккаунт «' + control.username + '»';
            banSubmit.textContent = toggle.textContent;
            banDialog.showModal();
            (remove ? banClose : banMode).focus();
        };
    }

    banMode.addEventListener('change', syncBanDuration);
    banClose.onclick = () => banDialog.close();
    banDialog.addEventListener('cancel', event => { if (banSaving) event.preventDefault(); });
    banDialog.addEventListener('close', () => { if (!banDialog.open) activeBan = null; });
    banForm.onsubmit = async event => {
        event.preventDefault();
        if (!activeBan || banSaving) return;
        const {control, remove} = activeBan;
        let seconds = null;
        if (!remove && banMode.value !== 'permanent') {
            seconds = banDuration.valueAsNumber * Number(banUnit.value);
            if (!banDuration.validity.valid || !Number.isSafeInteger(seconds) || seconds < 1) {
                showError('Укажите целый положительный срок блокировки');
                banDuration.focus();
                return;
            }
        }
        banSaving = banFields.disabled = banClose.disabled = banSubmit.disabled = true;
        try {
            const result = await json(control.endpoint, remove ? {method:'DELETE'} : {
                method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({duration_seconds:seconds})
            });
            control.ban = result.ban;
            control.offset = result.server_time_ms - performance.now();
            updateBanStatus(control);
            banDialog.close();
            showStatus(remove ? 'Блокировка снята' : 'Аккаунт заблокирован');
        } catch (error) {
            showError(error.message);
        } finally {
            banSaving = banClose.disabled = banSubmit.disabled = false;
            banFields.disabled = remove;
            if (remove && !control.ban && banDialog.open) banDialog.close();
        }
    };

    function permissionCheck(text, checked = false) {
        const label = document.createElement('label');
        label.className = 'permission-check';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = checked;
        const caption = document.createElement('span');
        caption.textContent = text;
        label.append(input, caption);
        return {label, input};
    }
    function updatePermissionSave() {
        const editor = permissionEditors.get(permissionsAccount.value);
        permissionsSave.disabled = savingPermissions || !editor?.hasChanges();
    }

    function showAccountPermissions() {
        for (const row of permissionRows.children) {
            row.hidden = row.dataset.accountId !== permissionsAccount.value;
        }
        updatePermissionSave();
    }
    permissionsAccount.addEventListener('change', () => {
        showAccountPermissions();
    });
    permissionsSave.onclick = () => permissionEditors.get(permissionsAccount.value)?.save();
    function renderPermissions(account, data) {
        const panel = document.createElement('fieldset');
        panel.className = 'account-permission-row';
        panel.dataset.accountId = account.user_id;
        panel.setAttribute('aria-label', 'Разрешения для ' + account.username);
        const selected = new Set(account.allowed_services);
        const moduleGroups = sites.filter(site => Object.keys(site.hub_module?.permissions || {}).length);
        const moduleGrants = new Map(moduleGroups.map(site => [site.id,
            new Set((account.module_permissions?.[site.id] || []).filter(key => Object.hasOwn(site.hub_module.permissions, key)))]));
        const drive = {upload:false, delete:false, modify:false, roots:[], ...account.drive_permissions};
        const driveRoots = new Set(drive.roots);
        const hub = {start:true, autostart:false, restart:false, stop:false, ...account.hub_permissions};
        const info = {wake:false, restart:false, shutdown:false, server_restart:false, wake_add:false, wake_delete:false,
            client_add:false, client_delete:false, ...account.info_permissions};
        const share = {download:false, upload:false, delete:false, ...account.share_permissions};
        const home = {control:false, dashboard_control:account.home_permissions?.control === true, ...account.home_permissions};
        const who = {scan:false, network_add:false, register:false, modify:false, delete:false, ping:false, ...account.who_permissions};
        const cam = {restart:false, settings:false, add:false, hide:false, ...account.cam_permissions};
        const rules = {...account.access_rules};
        const roots = data.drive_roots || [];
        let logoutDisabled = account.logout_disabled === true;
        let photoQuota = Number(account.photo_quota_gb || 0);

        function payload() {
            return {
                allowed_services: [...selected].filter(id => sites.some(site => site.id === id)),
                logout_disabled: logoutDisabled,
                photo_quota_gb: photoQuota,
                access_rules: rules,
                hub_permissions: hub, info_permissions: info, share_permissions: share,
                home_permissions: home, who_permissions: who, cam_permissions: cam,
                module_permissions: Object.fromEntries([...moduleGrants].filter(([, keys]) => keys.size)
                    .map(([id, keys]) => [id, [...keys].sort()])),
                drive_permissions: {upload:drive.upload, delete:drive.delete, modify:drive.modify,
                    roots:[...driveRoots].filter(id => roots.some(root => root.id === id))}
            };
        }

        function snapshot() {
            const current = payload();
            current.allowed_services.sort();
            current.drive_permissions.roots.sort();
            return JSON.stringify(current);
        }

        function card(title) {
            const section = document.createElement('section');
            section.className = 'settings-block permissions-card';
            const heading = document.createElement('h2');
            heading.textContent = title;
            section.append(heading);
            panel.append(section);
            return section;
        }

        function grid(section, title) {
            const group = document.createElement('div');
            group.className = 'permissions-subgroup';
            if (title) {
                const heading = document.createElement('h3');
                heading.textContent = title;
                group.append(heading);
            }
            const list = document.createElement('div');
            list.className = 'permissions-grid';
            group.append(list);
            section.append(group);
            return list;
        }

        function checkbox(container, text, checked, onChange) {
            const {label, input} = permissionCheck(text, checked);
            input.addEventListener('change', () => { onChange(input.checked); updatePermissionSave(); });
            container.append(label);
            return input;
        }

        function flags(container, state, entries) {
            for (const [key, label] of entries) {
                checkbox(container, label, state[key] === true, checked => { state[key] = checked; });
            }
        }

        function membership(container, id, label, current) {
            checkbox(container, label, current.has(id), checked => {
                if (checked) current.add(id);
                else current.delete(id);
            });
        }

        function scope(section, key, title) {
            const list = grid(section, title);
            const all = checkbox(list, 'Все, включая новые', rules[key] == null, checked => {
                rules[key] = checked ? null : [];
                sync();
            });
            all.parentElement.classList.add('permission-all');
            const choices = (data.access_choices?.[key] || []).map(entry => ({
                id: entry.id,
                input: checkbox(list, entry.name, false, checked => {
                    const ids = new Set(rules[key] || []);
                    if (checked) ids.add(entry.id);
                    else ids.delete(entry.id);
                    rules[key] = [...ids];
                })
            }));
            function sync() {
                for (const {id, input} of choices) {
                    input.checked = all.checked || rules[key]?.includes(id) === true;
                    input.disabled = all.checked;
                }
            }
            sync();
        }

        const services = grid(card('Доступ к сервисам'));
        for (const site of sites) membership(services, site.id, site.name || site.title || site.id, selected);

        const hubCard = card('Управление Hub');
        flags(grid(hubCard, 'Карточки сервисов'), hub, [
            ['start','Запуск'], ['autostart','Автостарт'], ['restart','Перезапуск'], ['stop','Остановка']
        ]);
        checkbox(grid(hubCard, 'Сессия'), 'Запретить выход', logoutDisabled, checked => { logoutDisabled = checked; });

        const driveCard = card('DriveLAN');
        const driveActions = grid(driveCard, 'Действия');
        flags(driveActions, drive, [['upload','Загрузка'], ['delete','Удаление'], ['modify','Изменение']]);
        flags(driveActions, rules, [['drive_download','Скачивание']]);
        if (roots.length) {
            const disks = grid(driveCard, 'Диски');
            for (const root of roots) membership(disks, root.id, root.label, driveRoots);
        }

        const infoCard = card('InfoLAN');
        flags(grid(infoCard, 'Действия'), info, [
            ['wake','Разбудить'], ['restart','Перезапуск клиента'], ['shutdown','Выключение клиента'],
            ['server_restart','Перезагрузка сервера'],
            ['wake_add','Добавление WakeLAN'], ['wake_delete','Удаление WakeLAN'],
            ['client_add','Добавление клиентов'], ['client_delete','Удаление клиентов']
        ]);
        scope(infoCard, 'info_clients', 'Клиенты');

        const whoCard = card('WhoLAN');
        flags(grid(whoCard, 'Устройства и сети'), who, [
            ['scan','Сканирование'], ['network_add','Добавление сетей'], ['register','Регистрация'],
            ['modify','Изменение'], ['delete','Удаление'], ['ping','Проверка связи']
        ]);
        const monitoring = [
            ['netlan_view','Просмотр мониторинга'], ['netlan_add','Добавление ресурсов'],
            ['netlan_edit','Редактирование ресурсов'], ['netlan_delete','Удаление ресурсов'],
            ['netlan_diagnose','Диагностика NETLAN'], ['netlan_clear','Очистка статистики'],
            ['netlan_export','Экспорт статистики']
        ];
        for (const [key] of monitoring) who[key] = who[key] === true;
        flags(grid(whoCard, 'NETLAN'), who, monitoring);

        const camCard = card('CamLAN');
        const camActions = grid(camCard, 'Действия');
        flags(camActions, cam, [
            ['restart','Перезапуск камер'], ['settings','Настройки и запись'],
            ['add','Добавление камер'], ['hide','Скрытие и восстановление']
        ]);
        flags(camActions, rules, [['cam_live','Прямой эфир'], ['cam_archive','Архив']]);
        scope(camCard, 'cam_cameras', 'Камеры');

        flags(grid(card('ShareLAN')), share, [['download','Скачивание'], ['upload','Загрузка'], ['delete','Удаление']]);

        const homeCard = card('HomeLAN');
        const homeActions = grid(homeCard, 'Действия');
        const settings = checkbox(homeActions, 'Настройки', home.control, checked => {
            home.control = checked;
            syncHome();
        });
        settings.title = 'Настройки устройств, комнат и подключений HomeLAN';
        const dashboard = checkbox(homeActions, 'Управление с главной', home.dashboard_control, checked => {
            home.dashboard_control = checked;
        });
        function syncHome() {
            if (home.control) home.dashboard_control = true;
            dashboard.checked = home.dashboard_control;
            dashboard.disabled = home.control;
            dashboard.title = home.control ? 'Включено вместе с доступом к настройкам HomeLAN' :
                'Управление устройствами в доступных комнатах HomeLAN';
        }
        syncHome();
        flags(homeActions, rules, [
            ['home_run_scenarios','Запуск сценариев'], ['home_edit_scenarios','Редактор сценариев'],
            ['home_components','Управление компонентами'], ['home_relays','VPS уведомлений']
        ]);
        scope(homeCard, 'home_rooms', 'Комнаты');
        scope(homeCard, 'home_scenarios', 'Сценарии');

        flags(grid(card('NoteLAN')), rules, [['note_publish','Публиковать записки']]);
        flags(grid(card('BoardLAN')), rules, [['board_draw','Рисовать']]);
        const photo = card('PhotoLAN');
        flags(grid(photo, 'Альбомы'), rules, [
            ['photo_view_shared','Просмотр общих'], ['photo_create_album','Создание личных'],
            ['photo_create_shared','Создание общих'], ['photo_create_encrypted','Создание зашифрованных'],
            ['photo_rename_album','Переименование'], ['photo_change_cover','Смена обложки'],
            ['photo_delete_album','Удаление альбомов']
        ]);
        flags(grid(photo, 'Файлы и корзина'), rules, [
            ['photo_download','Скачивание'], ['photo_upload','Загрузка'],
            ['photo_delete_file','Удаление файлов'], ['photo_restore','Восстановление из корзины'],
            ['photo_purge','Очистка корзины']
        ]);
        const photoLabel = document.createElement('label');
        photoLabel.className = 'permission-quota';
        photoLabel.textContent = 'Лимит, ГБ';
        const photoInput = document.createElement('input');
        photoInput.type = 'number';
        photoInput.min = '0';
        photoInput.step = 'any';
        photoInput.value = String(photoQuota);
        photoInput.setAttribute('aria-describedby', 'photo-quota-' + account.user_id);
        photoInput.addEventListener('input', () => { photoQuota = photoInput.valueAsNumber; updatePermissionSave(); });
        const photoHint = document.createElement('span');
        photoHint.id = 'photo-quota-' + account.user_id;
        photoHint.textContent = '0 — без лимита';
        photoLabel.append(photoInput);
        const quota = document.createElement('div');
        quota.className = 'permission-quota-row';
        quota.append(photoLabel, photoHint);
        photo.append(quota);

        for (const site of moduleGroups) {
            const list = grid(card(site.name || site.id));
            for (const [key, label] of Object.entries(site.hub_module.permissions)) {
                membership(list, key, label, moduleGrants.get(site.id));
            }
        }

        const baseline = snapshot();
        const hasChanges = () => snapshot() !== baseline;
        async function save() {
            if (savingPermissions || !hasChanges()) return;
            if (!Number.isFinite(photoQuota) || photoQuota < 0) {
                ProjectNotice.error('Укажите неотрицательный объём PhotoLAN; 0 — без ограничения', {key:'photo-quota'});
                photoInput.focus();
                return;
            }
            savingPermissions = true;
            panel.disabled = true;
            permissionsAccount.disabled = true;
            updatePermissionSave();
            try {
                await json('/api/accounts/' + encodeURIComponent(account.user_id), {
                    method:'PATCH', headers:{'Content-Type':'application/json'},
                    body:JSON.stringify(payload())
                });
                await renderAccounts();
                showStatus('Разрешения сохранены');
            } catch (error) {
                showError(error.message);
            } finally {
                savingPermissions = false;
                panel.disabled = false;
                permissionsAccount.disabled = !permissionsAccount.value;
                updatePermissionSave();
            }
        }
        return {panel, hasChanges, save};
    }

    async function renderAccounts() {
        const data = await json('/api/accounts');
        const adminOnly = new Set(data.admin_only_services || []);
        sites = (await json('/api/sites/config')).sites.filter(site => !adminOnly.has(site.id));
        const container = document.getElementById('account-services');
        const checkedServices = new Set([...container.querySelectorAll('input:checked')].map(input => input.value));
        container.replaceChildren();
        for (const site of sites) {
            const {label, input} = permissionCheck(site.name || site.title || site.id, checkedServices.has(site.id));
            input.name = 'service';
            input.value = site.id;
            container.append(label);
        }
        const currentAccountId = permissionsAccount.value;
        const list = document.getElementById('accounts-list');
        for (const timer of banTimers.values()) clearTimeout(timer);
        banTimers.clear();
        list.replaceChildren();
        permissionRows.replaceChildren();
        permissionEditors.clear();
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
                const editor = renderPermissions(account, data);
                permissionEditors.set(account.user_id, editor);
                permissionRows.append(editor.panel);
                permissionsAccount.add(new Option(account.username, account.user_id));
                const remove = document.createElement('button');
                remove.type = 'button'; remove.className = 'settings-action warning';
                remove.textContent = 'УДАЛИТЬ'; remove.title = `Удалить ${account.username}`;
                remove.onclick = async () => {
                    remove.disabled = true;
                    try {
                        await json('/api/accounts/' + encodeURIComponent(account.user_id), {method:'DELETE'});
                        showStatus('Аккаунт удалён'); await renderAccounts();
                    } catch (e) { showError(e.message); }
                    finally { remove.disabled = false; }
                };
                const actions = document.createElement('div');
                actions.className = 'account-row-actions'; actions.append(remove);
                row.append(actions);
                addBanControls(name, actions, account, data.server_time_ms ?? Date.now());
                const reset = document.createElement('button');
                reset.type = 'button'; reset.className = 'settings-action'; reset.textContent = 'СБРОСИТЬ ПАРОЛЬ'; reset.title = 'Изменить пароль аккаунта';
                reset.setAttribute('aria-expanded', 'false');
                actions.insertBefore(reset, remove);
                const passwordForm = document.createElement('form');
                passwordForm.className = 'account-password-form'; passwordForm.hidden = true; passwordForm.noValidate = true;
                passwordForm.innerHTML = '<label class="settings-field"><span>НОВЫЙ ПАРОЛЬ</span><input name="password" type="password" autocomplete="new-password" maxlength="1024" required></label><div class="settings-actions"><button title="Показать или скрыть пароль" type="button" class="settings-action" aria-pressed="false">ПОКАЗАТЬ ПАРОЛЬ</button><button title="Сохранить новый пароль" type="submit" class="settings-action warning">СОХРАНИТЬ ПАРОЛЬ</button></div>';
                const input = passwordForm.elements.password;
                const reveal = passwordForm.querySelector('[type=button]');
                let savedPassword = null;
                const copyReset = document.createElement('button');
                copyReset.type = 'button'; copyReset.className = 'settings-action';
                copyReset.textContent = 'КОПИРОВАТЬ ЛОГИН И ПАРОЛЬ'; copyReset.title = 'Копировать логин и пароль';
                copyReset.dataset.action = 'copy-credentials';
                reveal.after(copyReset);
                copyReset.onclick = () => copyCredentials({username:account.username,
                    password:savedPassword ?? input.value}, copyReset);
                input.addEventListener('input', () => { savedPassword = null; });
                reset.onclick = () => {
                    passwordForm.hidden = !passwordForm.hidden;
                    reset.setAttribute('aria-expanded', String(!passwordForm.hidden));
                    if (passwordForm.hidden) { savedPassword = null; passwordForm.reset(); input.type = 'password'; reveal.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed','false'); }
                    else input.focus();
                };
                reveal.onclick = () => {
                    const visible = input.type === 'password'; input.type = visible ? 'text' : 'password';
                    reveal.textContent = visible ? 'СКРЫТЬ ПАРОЛЬ' : 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed',String(visible));
                };
                passwordForm.onsubmit = async event => {
                    event.preventDefault();
                    if (!input.value.trim()) { showError('Укажите новый пароль'); return; }
                    const submit = passwordForm.querySelector('[type=submit]'); submit.disabled = true;
                    const newPassword = input.value;
                    input.disabled = true;
                    try {
                        await json('/api/accounts/' + encodeURIComponent(account.user_id) + '/password', {
                            method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({password:newPassword})
                        });
                        savedPassword = newPassword;
                        passwordForm.reset(); input.type = 'password'; reveal.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; reveal.setAttribute('aria-pressed','false');
                        showStatus(`Пароль ${account.username} изменён. Старые сессии отозваны.`);
                    } catch (e) { showError(e.message); }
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
        } else if ([...permissionsAccount.options].some(option => option.value === currentAccountId)) {
            permissionsAccount.value = currentAccountId;
        }
        showAccountPermissions();
    }
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const {username, password} = form.elements;
        if (!username.value.trim()) { showError('Укажите логин'); username.focus(); return; }
        if (!password.value.trim()) { showError('Укажите пароль'); password.focus(); return; }
        button.disabled = true;
        ProjectNotice.clear(noticeKey);
        try {
            const credentials = {username:username.value, password:password.value};
            const result = await json('/api/accounts', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({
                ...credentials,
                allowed_services:[...form.querySelectorAll('[name="service"]:checked')].map(input => input.value)
            })});
            createdCredentials = {username:result.account.username, password:credentials.password};
            form.reset();
            form.elements.password.type = 'password'; show.textContent = 'ПОКАЗАТЬ ПАРОЛЬ'; show.setAttribute('aria-pressed','false');
            showStatus('Аккаунт создан');
            await renderAccounts();
        } catch (error) {
            showError(error.message);
        } finally {
            button.disabled = false;
        }
    });
    (async () => {
        try {
            await renderAccounts();
            accountsPlaceholder.dataset.state = 'ready';
            document.getElementById('accounts-content').hidden = false;
            button.disabled = false;
        } catch (error) {
            accountsPlaceholder.dataset.state = permissionsPlaceholder.dataset.state = 'error';
            showError(error.message);
        }
    })();
    document.getElementById('settingsMain').addEventListener('settings:tab-change', async () => {
        if (button.disabled || savingPermissions || [...permissionEditors.values()].some(editor => editor.hasChanges())) return;
        if (document.getElementById('accounts').hidden && document.getElementById('permissions').hidden) return;
        try { await renderAccounts(); }
        catch (error) { showError(error.message); }
    });
})();
