"use strict";

window.createNetlan = ({selectMonitor, bindMonitorLink, setMonitorResources}) => {
    const byId = id => document.getElementById(id);
    const view = byId('netlanView');
    const overview = byId('netlanOverview');
    const detail = byId('netlanDetail');
    const title = byId('netlanTitle');
    const overviewCrumb = byId('netlanOverviewCrumb');
    const resourceCrumb = byId('netlanResourceCrumb');
    const overviewTrail = document.querySelectorAll('[data-netlan-crumb]');
    const resourceTrail = document.querySelectorAll('[data-netlan-resource-crumb]');
    const selector = byId('netlanCheck');
    const editor = byId('netlanEditor');
    const dialog = byId('netlanDialog');
    const statuses = {
        up:'Доступен', unstable:'Нестабилен', down:'Недоступен', pending:'Нет актуальных замеров', disabled:'Выключен',
    };
    const checks = {all:'Все проверки', resource:'Ресурс', icmp:'ICMP', http:'HTTP / HTTPS', tcp:'TCP', dns:'DNS'};
    const periods = [['1h','1Ч'],['6h','6Ч'],['24h','24Ч'],['7d','7Д'],['30d','30Д'],['90d','90Д'],['1y','1Г'],['all','ВСЁ']];
    const number = new Intl.NumberFormat('ru', {maximumFractionDigits:2});
    const dateTime = new Intl.DateTimeFormat('ru', {dateStyle:'short',timeStyle:'medium'});
    const value = (metric, unit = '') => metric == null ? '—' : `${number.format(metric)}${unit}`;
    const date = stamp => stamp == null ? '—' : dateTime.format(stamp * 1000);
    let selected = null, resource = null, editing = null, period = '24h', cursor = null, read = null;
    let busyAction = null, poll = null, incidentRows = [];
    let resourcesById = new Map(), resourcesLoaded = false;

    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    async function api(path, options = {}) {
        const response = await fetch('/api/netlan/resources' + path, {cache:'no-store', ...options});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const error = new Error(data.error || `HTTP ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return data;
    }

    const resourcePath = id => '/' + encodeURIComponent(id);
    const report = error => ProjectNotice.error(error, {key:'netlan'});
    const saved = message => ProjectNotice.show(message, {key:'netlan', kind:'status'});

    function metrics(node, rows) {
        node.replaceChildren(...rows.map(([label, text]) => {
            const item = document.createElement('div');
            item.append(element('dt', label), element('dd', text));
            return item;
        }));
    }

    function empty(text) {
        const node = element('div', null, 'empty-state');
        node.append(element('strong', text));
        return node;
    }

    function syncMenu() {
        setMonitorResources([...resourcesById.values()]);
    }

    function renderBreadcrumbs(row) {
        const inMonitor = selected !== null;
        const onOverview = selected === '';
        overviewCrumb.classList.toggle('breadcrumb-current', onOverview);
        if (onOverview) overviewCrumb.setAttribute('aria-current', 'page');
        else overviewCrumb.removeAttribute('aria-current');
        for (const crumb of overviewTrail) crumb.hidden = !inMonitor;
        for (const crumb of resourceTrail) crumb.hidden = !row;
        resourceCrumb.firstElementChild.textContent = row?.name || '';
        resourceCrumb.title = row?.name || '';
    }

    function renderResourceTitle(row) {
        title.textContent = row?.name || 'МОНИТОРИНГ';
        renderBreadcrumbs(row);
    }

    function loadMenu(rows) {
        resourcesById = new Map(rows.map(row => [row.id, row]));
        resourcesLoaded = true;
        syncMenu();
    }

    function renderOverview({resources, availability = {}}) {
        const grid = byId('netlanResources');
        if (!resources.length) {
            grid.replaceChildren(byId('netlanResourcesEmpty').content.cloneNode(true));
            return;
        }
        grid.replaceChildren(...resources.map(row => {
            const card = element('a', null, 'device-card netlan-card');
            card.dataset.status = row.status;
            const info = element('span', null, 'netlan-card-info');
            info.append(element('strong', row.name), element('span', row.address, 'netlan-subtitle'),
                element('span', statuses[row.status], 'netlan-subtitle'));
            const history = availability[row.id];
            const label = 'Доступность за последний час';
            const panel = element('span', null, 'netlan-card-availability');
            panel.title = label;
            const caption = element('span', null, 'netlan-mini-caption');
            caption.append(element('span', '1 ч'), element('span', value(history?.percent, '%')));
            panel.append(caption, window.renderNetlanAvailability(history, label));
            card.append(info, panel);
            bindMonitorLink(card, row.id);
            return card;
        }));
    }

    function renderChecks(row) {
        byId('netlanChecks').replaceChildren(...row.checks.map(check => {
            const current = row.latest[check];
            const card = element('article');
            card.append(element('strong', checks[check]));
            if (!current) {
                card.append(element('small', 'Нет замеров'));
                return card;
            }
            const delay = value(current.latency_avg_ms, ' мс');
            const received = current.received_ips?.join(', ') || current.received_ip;
            const lines = [
                [current.ok === true ? 'Успешно' : (current.error || 'Проверка не выполнена'), date(current.checked_at)].join(' · '),
                ...(current.latency_avg_ms == null ? [] : ['Задержка · ' + delay]),
                ...(current.packets_sent == null ? [] : [`Потеряно пакетов · ${current.packets_lost} / ${current.packets_sent}`]),
                ...(received ? ['IP · ' + received] : []),
                ...[['http_code','HTTP',''],['dns_ms','DNS',' мс'],['tcp_ms','TCP',' мс'],
                    ['tls_ms','TLS',' мс'],['http_wait_ms','Ожидание ответа',' мс']]
                    .filter(([key]) => current[key] != null)
                    .map(([key,label,unit]) => `${label} · ${value(current[key], unit)}`),
                ...(current.certificate_expires_at == null ? [] : ['Сертификат до · ' + date(current.certificate_expires_at)]),
            ];
            card.append(...lines.map(line => element('small', line)));
            return card;
        }));
    }

    function elapsed(seconds) {
        const whole = Math.round(seconds);
        const parts = [[86400,'д'],[3600,'ч'],[60,'мин'],[1,'с']];
        const text = parts.map(([size, unit], index) => {
            const part = Math.floor(whole / size) % (index ? parts[index - 1][0] / size : Infinity);
            return part ? `${part} ${unit}` : '';
        }).filter(Boolean).join(' ');
        return text || '0 с';
    }

    function renderIncidents() {
        byId('netlanIncidents').replaceChildren(...(incidentRows.length ? incidentRows.map(row => {
            const card = element('article');
            card.dataset.state = row.state;
            const status = row.state === 'active' ? 'Продолжается' : {
                recovered:'Связь восстановлена', cause_changed:'Причина изменилась',
                removed:'Ресурс удалён', settings_changed:'Мониторинг изменён',
            }[row.state === 'recovery' ? 'recovered' : row.end_reason];
            const facts = [elapsed(row.duration_seconds)];
            if (row.latency_max_ms != null) facts.push('Макс. ' + value(row.latency_max_ms, ' мс'));
            if (row.packets_sent) facts.push(`Потери ${value(row.packets_lost * 100 / row.packets_sent, '%')}`);
            card.append(element('strong', `${checks[row.check_type]} · ${row.description}`),
                element('span', [date(row.started_at), row.ended_at && date(row.ended_at), status].filter(Boolean).join(' · '), 'netlan-subtitle'),
                element('span', facts.join(' · '), 'netlan-subtitle'));
            return card;
        }) : [empty('Нет инцидентов')]));
        byId('netlanMore').hidden = !cursor;
    }

    function renderDetails(data, replaceHistory) {
        resource = data.resource;
        resourcesById.set(resource.id, resource);
        syncMenu();
        renderResourceTitle(resource);
        byId('netlanTarget').textContent = `${resource.address} · ${statuses[resource.status]}`;
        const summary = data.summary;
        metrics(byId('netlanSummary'), [
            ['Доступность за период', value(summary.availability_percent, '%')],
            ['Мин. задержка', value(summary.latency_min_ms, ' мс')],
            ['Сред. задержка', value(summary.latency_avg_ms, ' мс')],
            ['Макс. задержка', value(summary.latency_max_ms, ' мс')],
            ['Потери', value(summary.loss_percent, '%')],
            ['Jitter', value(summary.jitter_ms, ' мс')],
            ['Последняя успешная проверка', date(data.last_success_at)],
        ]);
        const totals = data.incident_totals;
        metrics(byId('netlanIncidentTotals'), [
            ['Всего', totals.count], ['Продолжаются', totals.active], ['Время недоступности', elapsed(totals.downtime_seconds)],
        ]);
        renderChecks(resource);
        window.renderNetlanCharts(byId('netlanCharts'), data, selector.value === 'all' ? resource.checks : [selector.value]);
        if (replaceHistory || incidentRows.length <= 50) {
            incidentRows = data.incidents.rows;
            cursor = data.incidents.next;
        } else {
            const current = new Map(incidentRows.map(row => [row.id, row]));
            for (const row of data.incidents.rows) current.set(row.id, row);
            incidentRows = [...current.values()].sort((a,b) => b.started_at - a.started_at || b.id - a.id);
        }
        renderIncidents();
    }

    function schedule() {
        clearTimeout(poll);
        poll = setTimeout(() => {
            if (document.hidden) schedule();
            else refresh();
        }, selected === null ? 30000 : 10000);
    }

    async function refresh(replaceHistory = false) {
        clearTimeout(poll);
        read?.abort();
        const controller = new AbortController();
        read = controller;
        const id = selected;
        try {
            if (id) {
                const params = new URLSearchParams({period, check:selector.value || 'all'});
                const [data, list] = await Promise.all([
                    api(`${resourcePath(id)}?${params}`, {signal:controller.signal}),
                    resourcesLoaded ? null : api('', {signal:controller.signal}),
                ]);
                if (read === controller) {
                    if (list) loadMenu(list.resources);
                    if (resource?.id !== id) showResource(data.resource);
                    renderDetails(data, replaceHistory);
                }
            } else {
                const data = await api(selected === null ? '' : '?availability=1', {signal:controller.signal});
                if (read === controller) {
                    loadMenu(data.resources);
                    if (selected !== null) renderOverview(data);
                }
            }
        } catch (error) {
            if (read === controller && selected !== null && error.name !== 'AbortError') {
                if (id && error.status === 404) {
                    resourcesById.delete(id);
                    syncMenu();
                    selectMonitor('', true);
                }
                report(error);
            }
        } finally {
            if (read === controller) {
                read = null;
                schedule();
            }
        }
    }

    function showResource(row) {
        const check = selector.value;
        resource = row;
        detail.hidden = !row;
        overview.hidden = Boolean(selected);
        renderResourceTitle(row);
        byId('netlanContent').scrollTop = 0;
        if (row) {
            const options = ['all', ...row.checks];
            selector.replaceChildren(...options.map(key => new Option(checks[key], key)));
            selector.value = options.includes(check) ? check : 'all';
            const exportLink = byId('netlanExport');
            if (exportLink) exportLink.href = '/api/netlan/resources' + resourcePath(row.id) + '/export';
            renderChecks(row);
            byId('netlanTarget').textContent = row.address;
            for (const id of ['netlanSummary','netlanCharts','netlanIncidentTotals','netlanIncidents']) byId(id).replaceChildren();
            incidentRows = [];
            cursor = null;
            byId('netlanMore').hidden = true;
        }
    }

    for (const [key,label] of periods) {
        const button = element('button', label, 'ui-button');
        button.type = 'button';
        button.setAttribute('aria-pressed', String(key === period));
        button.addEventListener('click', () => {
            period = key;
            for (const item of byId('netlanPeriods').children) item.setAttribute('aria-pressed', String(item === button));
            refresh();
        });
        byId('netlanPeriods').append(button);
    }
    selector.addEventListener('change', () => refresh());
    bindMonitorLink(overviewCrumb);
    byId('netlanMore').addEventListener('click', async event => {
        const button = event.currentTarget;
        const id = resource.id;
        const [before_time,before_id] = cursor;
        button.disabled = true;
        try {
            const page = await api(`${resourcePath(id)}/incidents?${new URLSearchParams({before_time,before_id})}`);
            if (resource?.id !== id) return;
            const ids = new Set(incidentRows.map(row => row.id));
            incidentRows.push(...page.rows.filter(row => !ids.has(row.id)));
            cursor = page.next;
            renderIncidents();
        } catch (error) { report(error); }
        finally { button.disabled = false; }
    });

    function openEditor(row) {
        const form = byId('netlanForm');
        form.reset();
        editing = row;
        byId('netlanEditorTitle').textContent = row ? 'ИЗМЕНИТЬ РЕСУРС' : 'ДОБАВИТЬ РЕСУРС';
        if (row) {
            for (const control of form.elements) {
                if (control.name === 'checks') control.checked = row.checks.includes(control.value);
                else if (control.name === 'enabled') control.checked = row.enabled;
                else if (control.name && Object.hasOwn(row, control.name)) control.value = row[control.name] ?? '';
            }
        }
        editor.showModal();
    }

    byId('netlanAdd')?.addEventListener('click', () => { selectMonitor(); openEditor(null); });
    byId('netlanEdit')?.addEventListener('click', () => openEditor(resource));
    byId('netlanForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        if (busyAction) return;
        const form = event.currentTarget;
        const fields = new FormData(form);
        const body = Object.fromEntries([...fields].filter(([key]) => !['checks','enabled'].includes(key)));
        body.checks = fields.getAll('checks');
        body.enabled = fields.has('enabled');
        if (!body.checks.length) return report('Выберите хотя бы одну проверку');
        for (const key of ['port','interval_seconds','timeout_seconds','latency_threshold_ms','loss_threshold_percent']) {
            body[key] = body[key] === '' ? null : Number(body[key]);
        }
        const submit = form.querySelector('button[type="submit"]');
        busyAction = editor;
        submit.disabled = true;
        try {
            const row = await api(editing ? resourcePath(editing.id) : '', {
                method:editing ? 'PUT' : 'POST',
                headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
            });
            editor.close();
            saved(editing ? 'Ресурс сохранён' : 'Ресурс добавлен');
            const item = {...row, latest:{}};
            resourcesById.set(row.id, item);
            syncMenu();
            if (selected === row.id) {
                showResource(item);
                refresh(true);
            }
            else selectMonitor(row.id);
        } catch (error) { report(error); }
        finally { submit.disabled = false; busyAction = null; }
    });

    let confirmAction = null, traceRequest = null;
    function openDialog(title, message, action = null) {
        byId('netlanDialogTitle').textContent = title;
        byId('netlanDialogText').textContent = message;
        byId('netlanTraceOutput').hidden = true;
        byId('netlanConfirmation').hidden = !action;
        confirmAction = action;
        dialog.showModal();
    }
    for (const modal of [editor, dialog].filter(Boolean)) {
        modal.querySelector('[data-netlan-close]').addEventListener('click', () => {
            if (busyAction !== modal) modal.close();
        });
        modal.addEventListener('cancel', event => {
            if (busyAction === modal) event.preventDefault();
        });
    }
    dialog?.addEventListener('close', () => traceRequest?.abort());
    byId('netlanDelete')?.addEventListener('click', () => {
        const {id,name} = resource;
        openDialog('УДАЛИТЬ РЕСУРС', `Удалить «${name}» из мониторинга?`, async () => {
            await api(resourcePath(id), {method:'DELETE'});
            saved('Ресурс удалён');
            resourcesById.delete(id);
            syncMenu();
            selectMonitor('', true);
        });
    });
    byId('netlanClear')?.addEventListener('click', () => {
        const {id,name} = resource;
        openDialog('ОЧИСТИТЬ СТАТИСТИКУ', `Удалить замеры «${name}» за все периоды? История инцидентов сохранится.`, async () => {
            await api(resourcePath(id) + '/statistics', {method:'DELETE'});
            saved('Статистика очищена');
            refresh();
        });
    });
    byId('netlanConfirm')?.addEventListener('click', async event => {
        if (!confirmAction || busyAction) return;
        const button = event.currentTarget;
        button.disabled = true;
        busyAction = dialog;
        try {
            await confirmAction();
            dialog.close();
        } catch (error) { report(error); }
        finally { button.disabled = false; busyAction = null; }
    });
    byId('netlanTrace')?.addEventListener('click', async () => {
        const notice = 'netlan-traceroute';
        const controller = new AbortController();
        traceRequest = controller;
        ProjectNotice.clear(notice);
        openDialog('TRACEROUTE', 'Диагностика маршрута');
        const spinner = document.createElement('span');
        spinner.className = 'netlan-trace-spinner';
        spinner.setAttribute('aria-hidden', 'true');
        byId('netlanDialogText').append(spinner);
        try {
            const result = await api(resourcePath(resource.id) + '/traceroute',
                {method:'POST', signal:controller.signal});
            if (controller.signal.aborted || traceRequest !== controller) return;
            byId('netlanDialogText').textContent = result.ip;
            const output = byId('netlanTraceOutput');
            output.textContent = result.output || 'Маршрут не получен';
            output.hidden = false;
        } catch (error) {
            if (error.name !== 'AbortError' && traceRequest === controller && dialog.open) {
                dialog.close();
                ProjectNotice.error(error, {key:notice});
            }
        } finally {
            spinner.remove();
            if (traceRequest === controller) traceRequest = null;
        }
    });

    refresh();
    return {
        setView(id) {
            if (id === selected) return;
            selected = id;
            view.hidden = id === null;
            if (id !== null) {
                showResource(resourcesById.get(id) || null);
                refresh(true);
            }
            else {
                resource = null;
                renderBreadcrumbs(null);
                read?.abort();
                read = null;
                schedule();
            }
        },
    };
};
