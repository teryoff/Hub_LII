(() => {
    const {api, element, button} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const components = {broker: 'Mosquitto', zigbee: 'Zigbee2MQTT'};
    const states = {
        not_started: 'Не запущен', external: 'Внешнее управление', waiting: 'Ожидание MQTT',
        starting: 'Запускается', ready: 'Готов', backoff: 'Ожидает повторного запуска',
        stop_failed: 'Не удалось остановить', stopped: 'Остановлен', disabled: 'Выключено',
        not_configured: 'Не настроено', updating: 'Обновление / восстановление'
    };
    const views = new Map();
    let pending = false;
    let restarting = null;

    function setState(card, availability, description) {
        card.dataset.availability = availability;
        card.title = description;
        card.setAttribute('aria-label', components[card.dataset.component] + ': ' + description);
    }

    function buttons() {
        for (const [id, view] of views) {
            view.action.disabled = restarting !== null || !view.allowed;
            view.action.textContent = restarting === id ? 'ПЕРЕЗАПУСК…' : 'ПЕРЕЗАПУСТИТЬ';
        }
    }

    async function restart(id) {
        if (restarting !== null || !views.get(id)?.allowed) return;
        restarting = id;
        buttons();
        try {
            await api('/api/supervisor/' + encodeURIComponent(id) + '/restart', 'POST', {}, 40000);
            for (const [name, view] of views) {
                if (name !== id && !(id === 'broker' && !view.action.hidden)) continue;
                view.allowed = false;
                setState(view.card, 'unknown', 'Запускается');
            }
            ProjectNotice.show(components[id] + ': перезапуск запущен', {key: 'component-restart', kind: 'status'});
        } catch (error) {
            ProjectNotice.error(error.message, {key: 'component-restart'});
        } finally {
            restarting = null;
            buttons();
            void refresh();
        }
    }

    function createCard(id) {
        const name = components[id];
        const card = element('article', 'device-card component-card');
        card.dataset.component = id;
        const head = element('div', 'component-head');
        const icon = element('img', 'component-icon');
        icon.alt = '';
        icon.draggable = false;
        icon.src = '/static/icons/components/' + id + '.png';
        head.append(icon, element('h3', 'device-name', name));

        const action = button('ПЕРЕЗАПУСТИТЬ', () => restart(id));
        action.title = 'Перезапустить ' + name;
        if (id === 'broker') action.title += ' и подключённый локальный Zigbee2MQTT';
        card.append(head, element('div', 'device-divider'), action);
        $('supervisor-components').append(card);
        const view = {card, action, allowed: false};
        views.set(id, view);
        return view;
    }

    function updateCard(component) {
        const {id, state} = component;
        const view = views.get(id) || createCard(id);
        const label = states[state] || 'Нет данных';
        const availability = component.ready ? 'online' :
            ['external', 'disabled', 'not_configured'].includes(state) ? 'disabled' :
            ['backoff', 'stop_failed', 'stopped'].includes(state) ? 'offline' : 'unknown';
        const description = component.retry_in ? label + ' · Повтор через ' + component.retry_in + ' сек.' : label;
        setState(view.card, availability, description);
        view.action.hidden = component.mode !== 'managed';
        view.allowed = component.restart_allowed === true;
        const hint = state === 'updating' ? 'Обновление или восстановление компонентов' : label;
        if (component.error && component.error !== label && component.error !== hint) {
            ProjectNotice.error(components[id] + ': ' + component.error, {key: 'component-' + id, passive: true});
        } else {
            ProjectNotice.clear('component-' + id);
        }
    }

    async function refresh() {
        if (pending || restarting !== null) return;
        pending = true;
        try {
            const data = await api('/api/supervisor', 'GET', undefined, 40000);
            if (restarting !== null) return;
            const items = data.components.filter(component => Object.hasOwn(components, component.id));
            for (const [id, view] of views) {
                if (items.some(component => component.id === id)) continue;
                view.card.remove();
                views.delete(id);
                ProjectNotice.clear('component-' + id);
            }
            $('supervisor-empty').hidden = items.length > 0;
            items.forEach(updateCard);
            buttons();
            const hint = data.error || (data.restart_required ? 'Настройки компонентов изменены: нужен перезапуск HomeLAN.' : '');
            ProjectNotice.report($('supervisor-feedback'), hint, {passive: true});
        } catch (error) {
            ProjectNotice.report($('supervisor-feedback'), error.message, {passive: true});
        } finally {
            pending = false;
        }
    }

    window.HomeMonitoring = {refresh};
})();
