(() => {
    const original = window.fetch.bind(window);
    const dialog = document.getElementById('admin-confirm');
    const form = document.getElementById('admin-confirm-form');
    const error = document.getElementById('admin-confirm-error');
    const submit = form.querySelector('[type=submit]');
    const closeButton = document.getElementById('admin-confirm-close');
    const backupOptions = document.getElementById('backup-options');
    const names = {'/api/music/catalog':'Пересканировать музыкальный каталог', '/api/settings':'Изменить настройки Hub', '/api/backups/create':'Создать бэкап конфигов',
        '/restart-hub':'Перезапустить Hub', '/api/sessions/reset':'Сбросить все сессии', '/api/board/reset':'Сбросить доску — удалить весь рисунок',
        '/api/share/reset':'Очистить все файлы ShareLAN. Если корзина отключена, файлы удалятся безвозвратно. Сама корзина сохраняется.', '/api/accounts':'Создать аккаунт',
        '/api/logs/auth/clear':'Удалить все записи журнала AUTH?', '/api/logs/log/clear':'Удалить все записи журнала LOG?',
        '/api/update/install':'Установить обновление Hub',
        '/api/modules/install':'Установить модуль',
        '/api/modules/remove':'Удалить модуль'};
    for (const service of ['animelan','filmlan','youtubelan']) {
        names[`/api/video/${service}/catalog`] = `Пересканировать каталог ${service.toUpperCase()}`;
    }
    let busy = false;
    window.fetch = async (input, options = {}) => {
        const url = new URL(input instanceof Request ? input.url : input, location.href);
        const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
        const deletingBackup = method === 'DELETE' && url.pathname.startsWith('/api/backups/');
        if (url.origin !== location.origin || ['GET','HEAD','OPTIONS'].includes(method) ||
            !(deletingBackup || url.pathname in names || url.pathname.startsWith('/api/accounts/'))) return original(input, options);
        if (busy) throw new Error('Сначала завершите текущее подтверждение');
        const creatingBackup = url.pathname === '/api/backups/create';
        busy = true;
        return new Promise((resolve, reject) => {
            let sending = false, settled = false, controller, timer, cooldownTimer, cooldownEnd = 0;
            const signal = options.signal || (input instanceof Request ? input.signal : null);
            function updateCooldown() {
                const seconds = Math.max(0, Math.ceil((cooldownEnd - Date.now()) / 1000));
                submit.disabled = sending || seconds > 0;
                if (seconds) error.textContent = 'Повторите через ' + seconds + ' сек.';
                else if (cooldownTimer) {
                    clearInterval(cooldownTimer); cooldownTimer = null;
                    error.textContent = 'Введите пароль администратора ещё раз.';
                    form.elements.password.focus();
                }
            }
            function finish(response, reason) {
                if (settled) return;
                settled = true;
                clearTimeout(timer); clearInterval(cooldownTimer);
                signal?.removeEventListener('abort', aborted);
                dialog.removeEventListener('close', closed);
                form.onsubmit = null; dialog.oncancel = null; closeButton.onclick = null;
                if (reason) controller?.abort();
                error.textContent = '';
                form.reset(); dialog.close(); busy = false; submit.disabled = false;
                if (reason) reject(new Error(reason)); else resolve(response);
            }
            function cancel(event) {
                event?.preventDefault();
                finish(null, sending ? 'Ожидание отменено. Результат запроса неизвестен; проверьте состояние перед повтором.' : 'Действие отменено');
            }
            function aborted() { cancel(); }
            function closed() { cancel(); }
            dialog.oncancel = cancel;
            closeButton.onclick = cancel;
            dialog.addEventListener('close', closed);
            signal?.addEventListener('abort', aborted, {once:true});
            form.onsubmit = async event => {
                event.preventDefault(); if (sending || settled || Date.now() < cooldownEnd) return;
                sending = true; submit.disabled = true;
                backupOptions.disabled = true;
                error.textContent = creatingBackup ? 'Создаётся резервная копия' : 'Проверка пароля';
                const spinner = document.createElement('span');
                spinner.className = 'settings-card-spinner';
                spinner.setAttribute('aria-hidden', 'true');
                error.append(spinner);
                controller = new AbortController();
                try {
                    const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
                    headers.set('X-Admin-Password', form.elements.password.value);
                    const requestOptions = {...options, headers, signal:controller.signal};
                    if (creatingBackup) {
                        headers.set('Content-Type', 'application/json');
                        requestOptions.body = JSON.stringify({
                            catalogs: [...backupOptions.querySelectorAll('input[name="backup_catalog"]:checked')].map(input => input.value),
                            modules_config: form.elements.backup_modules.checked,
                        });
                    }
                    // Тайм-аут учитывает работу auth.js и чтение тела ответа, включая время получения заголовков.
                    const request = (async () => {
                        const response = await original(input instanceof Request ? input.clone() : input, requestOptions);
                        const data = await response.clone().json().catch(() => null);
                        return {response, data};
                    })();
                    const {response, data} = creatingBackup ? await request : await Promise.race([
                        request,
                        new Promise((resolve, reject) => {
                            timer = setTimeout(() => {
                                reject(new Error('timeout'));
                                controller.abort();
                            }, 15000);
                        }),
                    ]);
                    if (settled) return;
                    if (data?.code === 'admin_password_required') {
                        ProjectNotice.report(error, data.error || 'Неверный пароль администратора');
                        form.elements.password.value = '';
                        const wait = Number(data.retry_after);
                        if (Number.isFinite(wait) && wait > 0) {
                            cooldownEnd = Date.now() + Math.min(Math.ceil(wait), 300) * 1000;
                            cooldownTimer = setInterval(updateCooldown, 250);
                        }
                        form.elements.password.focus();
                    } else finish(response);
                } catch (e) {
                    finish(null, e.message === 'timeout' ?
                        'Hub не ответил за 15 секунд. Результат неизвестен; проверьте состояние перед повтором.' :
                        'Не удалось выполнить запрос. Проверьте состояние перед повтором.');
                } finally {
                    clearTimeout(timer);
                    if (!settled) { sending = false; backupOptions.disabled = !creatingBackup; updateCooldown(); }
                }
            };
            try {
                let caption = names[url.pathname] ||
                    (url.pathname.endsWith('/password') ? 'Сбросить пароль аккаунта' :
                        url.pathname.endsWith('/ban') ? (method === 'DELETE' ? 'Снять блокировку аккаунта' : 'Заблокировать аккаунт и завершить его сессии') :
                        method === 'PATCH' ? 'Изменить доступ к сервисам' : 'Удалить аккаунт и всю его личную папку');
                if (deletingBackup) caption = `Удалить резервную копию «${decodeURIComponent(url.pathname.split('/').at(-1))}»`;
                if (url.pathname === '/api/update/install') {
                    const update = JSON.parse(options.body);
                    caption += ` из ${update.repository}\nКоммит ${update.sha}`;
                    if (update.sourceChanged) caption += '\nИсточник обновлений изменился.';
                }
                if (url.pathname === '/api/modules/install') {
                    const module = JSON.parse(options.body);
                    caption = module.current_version ? 'Обновить модуль' : caption;
                    caption += ` ${module.site_id} до ${module.version}\n${module.repository}\nКоммит ${module.sha}`;
                    if (module.source_changed) caption += `\nПодтвердите смену источника с ${module.previous_source}`;
                    else if (!module.current_version) caption += '\nHub запустит код этого репозитория с правами своего пользователя.';
                }
                if (url.pathname === '/api/modules/remove') {
                    const module = JSON.parse(options.body);
                    caption += ` ${module.site_id}\n${module.purge ? 'Настройки и данные модуля будут удалены.' : 'Настройки и данные будут сохранены.'}`;
                }
                document.getElementById('admin-confirm-action').textContent = caption;
                error.textContent = ''; form.reset(); submit.disabled = false;
                backupOptions.disabled = backupOptions.hidden = !creatingBackup;
                if (signal?.aborted) { aborted(); return; }
                dialog.showModal(); form.elements.password.focus();
            } catch (e) { finish(null, 'Не удалось открыть подтверждение. Обновите страницу.'); }
        });
    };
})();
