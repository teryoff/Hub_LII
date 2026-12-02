/* Уведомления: обычные скрываются через 3 секунды, требующие действия остаются на экране. */
(() => {
    'use strict';
    if (window.ProjectNotice) return;
    const AUTO_HIDE_MS = 3000;
    const entries = new Map(), remembered = new Map(), owners = new WeakMap();
    let panel = null, serial = 0;
    function normalize(value) {
        let text = String(value?.message || value || '').trim();
        const known = {"SELECT TEXT": "Сначала выделите текст", "LINK ERROR": "Не удалось добавить ссылку", "SAVE ERROR": "Не удалось сохранить изменения", "LOAD ERROR": "Не удалось загрузить данные", "DELETE ERROR": "Не удалось удалить объект", "AUTOSTART UPDATE FAILED": "Не удалось изменить автозапуск", "SITES CONFIG LOAD FAILED": "Не удалось загрузить список сервисов", "SETTINGS LOAD FAILED": "Не удалось загрузить настройки", "SETTINGS SAVE FAILED": "Не удалось сохранить настройки", "BACKUP FAILED": "Не удалось создать резервную копию", "HUB RESTART FAILED": "Не удалось перезапустить Hub", "SAVE FAILED": "Не удалось сохранить изменения", "DELETE FAILED": "Не удалось удалить объект", "PINS LOAD ERROR": "Не удалось загрузить закреплённые объекты", "OBJECT NOT FOUND": "Объект не найден"};
        const messages = {
            "Необходим вход": "Войдите в аккаунт",
            "Не удалось выполнить действие для сервисов": "Не удалось выполнить действие с сервисами",
            "Сначала завершите текущее подтверждение": "Завершите текущее подтверждение",
            "Укажите неотрицательный объём PhotoLAN; 0 — без ограничения": "Укажите объём PhotoLAN: от 0 ГБ",
            "Выход и смена аккаунта запрещены администратором": "Выход и смена аккаунта запрещены",
            "Выход запрещён администратором": "Выход из аккаунта запрещён",
            "MusicLAN отключён в Hub": "MusicLAN отключён",
            "Нет ответа MusicLAN. Проверьте, что сервис запущен, и обновите состояние.": "Нет ответа MusicLAN",
            "MusicLAN отклонил запрос. Обновите вход или перезапустите MusicLAN.": "MusicLAN отклонил запрос",
            "Перезапустите MusicLAN для обновления управления каталогом": "Обновите MusicLAN для управления каталогом",
            "MusicLAN отклонил пересканирование каталога": "Не удалось запустить сканирование MusicLAN",
            "Сервис отключён в Hub": "Сервис отключён",
            "Нет ответа сервиса. Проверьте запуск и обновите состояние.": "Нет ответа сервиса",
            "Сервис отклонил запрос состояния каталога": "Не удалось получить состояние каталога",
            "Перезапустите сервис для обновления управления каталогом": "Обновите сервис для управления каталогом",
            "Сервис отклонил пересканирование": "Не удалось запустить сканирование",
            "Hub не ответил за 15 секунд. Результат неизвестен; проверьте состояние перед повтором.": "Нет ответа Hub. Проверьте результат перед повтором",
            "Не удалось выполнить запрос. Проверьте состояние перед повтором.": "Нет ответа. Проверьте результат перед повтором",
            "Не удалось открыть подтверждение. Обновите страницу.": "Не удалось открыть подтверждение"
};
        if (Object.hasOwn(known, text)) text = known[text];
        if (Object.hasOwn(messages, text)) return messages[text];
        if (/^(Failed to fetch|Load failed|NetworkError.*|Network request failed)$/i.test(text)) return 'Нет связи с сервером';
        if (/^(API ERROR|import error)$/i.test(text)) return 'Не удалось выполнить запрос';
        if (/^(?:.*\s)?HTTP\s+\d{3}$/i.test(text)) {
            const code = Number(text.match(/\d{3}$/)[0]);
            return ({400:'Проверьте данные',401:'Войдите в аккаунт',403:'Нет права на действие',404:'Объект не найден',409:'Данные изменились. Повторите действие',413:'Превышен допустимый размер',429:'Слишком много запросов',503:'Сервис временно недоступен'})[code] || `Ошибка сервера (${code})`;
        }
        if (/^IMPORT ERROR:/i.test(text)) return 'Ошибка импорта: ' + normalize(text.replace(/^IMPORT ERROR:\s*/i,''));
        if (text && !/[А-Яа-яЁё]/.test(text)) return 'Не удалось выполнить действие';
        
        return text;
    }
    function container() {
        return document.fullscreenElement || document.webkitFullscreenElement ||
            document.activeElement?.closest('dialog[open]') ||
            [...document.querySelectorAll('dialog[open]')].at(-1) || document.body;
    }
    function place() {
        if (!panel || !document.body) return;
        const parent = container();
        if (panel.parentNode !== parent) parent.append(panel);
        if (typeof panel.showPopover === 'function') {
            panel.setAttribute('popover', 'manual');
            try { if (!panel.matches(':popover-open')) panel.showPopover(); }
            catch { panel.removeAttribute('popover'); panel.style.zIndex = '2147483646'; }
        } else panel.style.zIndex = '2147483646';
    }
    let modalObserver = null;
    function ensurePanel() {
        if (panel) return;
        panel = document.createElement('div');
        panel.id = 'project-notice'; panel.className = 'notice-stack';
        for (const event of ['click','dblclick','keydown']) panel.addEventListener(event, e => e.stopPropagation());
        modalObserver = new MutationObserver(records => {
            if (records.some(record => record.target.matches('dialog'))) place();
        });
        modalObserver.observe(document.body, {subtree:true,attributes:true,attributeFilter:['open']});
    }
    function remove(key, forget = false, animated = false) {
        const entry = entries.get(key);
        if (entry) {
            clearTimeout(entry.timer);
            if (animated) {
                if (entry.leaving) return;
                entry.leaving = true; entry.node.classList.add('is-leaving');
                entry.exitTimer = setTimeout(() => {
                    if (entries.get(key) === entry) remove(key, forget);
                }, 200);
                return;
            }
            clearTimeout(entry.exitTimer); entry.node.remove(); entries.delete(key);
        }
        if (forget) remembered.delete(key);
        if (!entries.size) {
            modalObserver?.disconnect(); modalObserver = null;
            panel?.remove(); panel = null;
        }
    }
    function clear(key) { remove(String(key), true); }
    function clearAll() { for (const key of [...entries.keys()]) remove(key, true); remembered.clear(); }
    function icon() {
        const node = document.createElement('span'); node.className = 'notice-icon'; node.setAttribute('aria-hidden','true');
        node.innerHTML = '<svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.7"/><path d="M12 6.8v6.4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="16.8" r="1.15" fill="currentColor"/></svg>';
        return node;
    }
    function show(message, options = {}) {
        const key = String(options.key || 'message'), text = normalize(message);
        if (!text) { clear(key); return; }
        if (document.getElementById('csrf-notice') && !options.session) return;
        if (!document.body) { document.addEventListener('DOMContentLoaded', () => show(message, options), {once:true}); return; }
        const actions = (options.actions || []).filter(action => typeof action.run === 'function' || action.href);
        const required = options.required === true || actions.length > 0;
        const signature = JSON.stringify([text,required,actions.map(action => [action.label,action.href || ''])]);
        if (options.passive && remembered.get(key) === signature) return;
        remove(key); remembered.set(key, signature);
        if (remembered.size > 256) remembered.delete(remembered.keys().next().value);
        ensurePanel();
        const node = document.createElement('div'); node.className = 'notice'; node.dataset.noticeKey = key;
        node.setAttribute('role', options.kind === 'status' ? 'status' : 'alert');
        if (options.session) node.id = 'csrf-notice';
        const copy = document.createElement('span'); copy.className = 'notice-message'; copy.textContent = text;
        for (const action of actions) {
            let trigger;
            if (action.href) {
                let url; try { url = new URL(action.href, location.href); } catch { continue; }
                if (url.origin !== location.origin || !['http:','https:'].includes(url.protocol)) continue;
                trigger = document.createElement('a'); trigger.href = url.href;
                if (action.newTab) { trigger.target = '_blank'; trigger.rel = 'noopener'; }
            } else {
                trigger = document.createElement('button'); trigger.type = 'button';
                trigger.onclick = () => {
                    remove(key);
                    Promise.resolve().then(action.run).catch(failure => {
                        if (failure?.name !== 'AbortError') show(failure, {key});
                    });
                };
            }
            trigger.className = 'notice-action'; trigger.textContent = action.label || 'Повторить';
            trigger.title = /[А-Яа-яЁё]/.test(trigger.textContent) ? trigger.textContent : 'Выполнить действие';
            copy.append(document.createTextNode(' '), trigger);
        }
        if (!required) copy.addEventListener('click', () => remove(key, false, true));
        const close = document.createElement('button'); close.type = 'button'; close.className = 'notice-close';
        close.title = 'Закрыть уведомление'; close.setAttribute('aria-label', close.title);
        close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
        close.onclick = () => remove(key, false, true);
        node.append(icon(), copy, close); panel.append(node);
        const entry = {node,timer:null,exitTimer:null,leaving:false}; entries.set(key, entry); place();
        if (!required) entry.timer = setTimeout(() => remove(key, false, true), AUTO_HIDE_MS);
        return node;
    }
    function session(href = '') {
        const current = entries.get('session');
        if (current) return current.node;
        if (!document.body) {
            document.addEventListener('DOMContentLoaded', () => session(href), {once:true});
            return;
        }
        clearAll();
        const action = href ? {label:'Обновить страницу',href} : {label:'Обновить страницу',run:() => location.reload()};
        return show('Запрос устарел', {key:'session',session:true,required:true,actions:[action]});
    }
    function report(target, message, options = {}) {
        let key = options.key;
        if (target && typeof target === 'object') {
            target.textContent = ''; target.dataset.noticeSource = 'true';
            if (!key) {
                key = target.id || owners.get(target);
                if (!key) { key = 'source-' + (++serial); owners.set(target, key); }
            }
        } else key = key || String(target || 'message');
        return show(message, {...options,key});
    }
    function error(message, options = {}) { return show(message, {...options,kind:'error'}); }
    window.ProjectNotice = {show,error,report,clear,clearAll,session,normalize,AUTO_HIDE_MS};
    document.addEventListener('fullscreenchange', place);
    document.addEventListener('webkitfullscreenchange', place);
    window.addEventListener('unhandledrejection', event => {
        if (event.reason?.name === 'AbortError') return;
        error(event.reason?.message || 'Не удалось выполнить действие', {key:'unhandled',passive:true});
    });
    function initial() {
        const seed = document.querySelector('[data-notice-session]');
        if (seed) { const href = seed.dataset.noticeHref || ''; seed.remove(); session(href); return; }
        document.querySelectorAll('[data-notice-error]').forEach(node => report(node, node.textContent, {
            required:node.hasAttribute('data-notice-required'),
            actions:node.dataset.noticeHref ? [{label:'Обновить страницу',href:node.dataset.noticeHref}] : []
        }));
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initial, {once:true}); else initial();
})();
