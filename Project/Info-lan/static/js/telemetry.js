(() => {
    'use strict';
    const history = new Map(), WINDOW = 60, MAX_GAP = 15, TRANSITION = .9;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0, lastFrame = -Infinity;
    const observer = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
        for (const entry of entries) {
            const job = entry.target.infoChart;
            if (!job) continue;
            job.visible = entry.isIntersecting;
            if (job.visible) drawJob(job, job.item, cursor(job.item));
        }
        schedule();
    }) : null;
    function cursor(item, now = performance.now()) {
        return item.stoppedAt ?? (reducedMotion.matches ? item.reducedAt : now / 1000);
    }
    const visible = job => job.node?.isConnected && job.visible && (!job.small || job.details?.open);
    function drawJob(job, item, time) {
        const node = job.node;
        if (!visible(job)) return;
        if (job.revision !== item.revision) {
            job.origin = time; job.revision = item.revision;
            node.innerHTML = job.lines.map((line, index) => series(item, line.get, job.maximum, line.color, index === 0, time)).join('');
        }
        node.setAttribute('transform', `translate(${(-1000 * (time - job.origin) / WINDOW).toFixed(3)} 0)`);
    }
    function draw(item, time) { for (const job of item.jobs || []) drawJob(job, item, time); }
    function running(item) {
        return item.online && performance.now() / 1000 < item.liveUntil + WINDOW && item.jobs?.some(visible);
    }
    function animate(now) {
        frame = 0;
        if (document.hidden || reducedMotion.matches) return;
        if (now - lastFrame >= 1000 / 30) {
            lastFrame = now;
            for (const item of history.values()) if (running(item)) draw(item, cursor(item, now));
        }
        schedule();
    }
    function schedule() {
        if (!frame && !document.hidden && !reducedMotion.matches && Array.from(history.values()).some(running)) frame = requestAnimationFrame(animate);
    }
    function blend(left, right, fraction) {
        if (fraction <= 0) return left;
        if (fraction >= 1) return right;
        const weights = new Map();
        for (const [parts, factor] of [[left, 1 - fraction], [right, fraction]]) {
            for (const part of parts) weights.set(part.metrics, (weights.get(part.metrics) || 0) + part.weight * factor);
        }
        return Array.from(weights, ([metrics, weight]) => ({metrics, weight}));
    }
    function partsAt(points, time) {
        let previous = null;
        for (const point of points) {
            if (point.time > time) {
                if (!previous || point.breakBefore) return null;
                return blend(previous.parts, point.parts, (time - previous.time) / (point.time - previous.time));
            }
            previous = point;
        }
        return previous?.parts || null;
    }
    function appendPlot(item, sample, time, connected) {
        const end = Math.min(time, item.liveUntil ?? time), tail = partsAt(item.plot, end);
        item.plot = item.plot.filter(point => point.time < end && point.time >= time - WINDOW - MAX_GAP);
        if (tail) item.plot.push({time: end, parts: tail});
        item.plot.push({time: time + (connected && !reducedMotion.matches ? TRANSITION : 0),
            parts: [{metrics: sample.metrics, weight: 1}], breakBefore: !connected});
        item.liveUntil = time + MAX_GAP;
    }
    const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const numeric = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
    const percent = value => numeric(value) === null ? null : Math.min(100, Math.max(0, value));
    const speed = value => {
        if (numeric(value) === null) return '—';
        for (const [unit, scale] of [['ГБ/с', 1024 ** 3], ['МБ/с', 1024 ** 2], ['КБ/с', 1024]]) {
            if (value >= scale) return (value / scale).toFixed(1) + ' ' + unit;
        }
        return Math.round(value) + ' Б/с';
    };
    const valueLabel = (value, unit = '%') => numeric(value) === null ? 'Нет данных' : value.toFixed(1) + unit;
    function uptime(metrics, online) {
        const base = numeric(metrics.uptime_seconds);
        if (base === null || base < 0) return '—';
        const elapsed = online ? Math.min(30, Math.max(0, Date.now() / 1000 - metrics.timestamp)) : 0;
        const seconds = Math.floor(base + elapsed), days = Math.floor(seconds / 86400);
        const clock = [Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60].map(n => String(n).padStart(2, '0')).join(':');
        return (days ? days + ' дн. ' : '') + clock;
    }
    function record(hostname, metrics, online) {
        let item = history.get(hostname);
        const stamp = numeric(metrics.timestamp), boot = numeric(metrics.uptime_seconds);
        if (!item || (stamp !== null && stamp < item.stamp) || (boot !== null && item.boot !== null && boot + 2 < item.boot)) {
            if (item) detach(item);
            item = {stamp: null, boot: null, samples: [], plot: [], revision: 0}; history.set(hostname, item);
        }
        const previous = item.stamp, now = performance.now() / 1000;
        if (Array.isArray(metrics.history)) {
            const samples = new Map();
            for (const row of metrics.history) {
                const time = numeric(row?.timestamp);
                if (time !== null) samples.set(time, {time, metrics: row});
            }
            item.samples = Array.from(samples.values()).sort((a, b) => a.time - b.time).slice(-120);
            item.stamp = item.samples.at(-1)?.time ?? null;
        }
        if (online && stamp !== null && stamp !== item.stamp) {
            item.stamp = stamp; item.boot = boot;
            const {history: ignored, ...current} = metrics;
            item.samples.push({time: stamp, metrics: current});
            item.samples = item.samples.filter(p => stamp - p.time <= WINDOW).slice(-120);
        }
        item.boot = boot;
        if (item.stamp !== previous && item.stamp !== null) {
            if (previous === null) {
                // Воссоздаём те же участки удержания и короткие переходы, что на графике в реальном времени.
                // Если соединить исходные пятисекундные показания напрямую, форма изменится после перезагрузки.
                const age = online ? Math.max(0, Date.now() / 1000 - item.stamp) : 0;
                item.lastReceived = now - age;
                for (const [index, point] of item.samples.entries()) {
                    appendPlot(item, point, item.lastReceived + point.time - item.stamp,
                        index > 0 && point.time - item.samples[index - 1].time <= MAX_GAP);
                }
            } else {
                const pending = item.samples.filter(point => point.time > previous);
                if (pending.length > 1) {
                    // Опрос в скрытой вкладке приостанавливается. При возвращении воспроизводим все полученные реальные показания,
                    // сохраняя пропуски источника вместо скачка к последней точке.
                    const received = now - Math.max(0, Date.now() / 1000 - item.stamp);
                    let prior = previous;
                    for (const point of pending) {
                        const time = received + point.time - item.stamp;
                        appendPlot(item, point, time, point.time - prior <= MAX_GAP && time <= item.liveUntil);
                        prior = point.time;
                    }
                    item.lastReceived = received;
                } else {
                    const connected = online && item.stamp - previous <= MAX_GAP && now <= item.liveUntil;
                    appendPlot(item, item.samples.at(-1), now, connected);
                    item.lastReceived = now;
                }
            }
            item.reducedAt = now; item.revision++;
        } else if (item.stamp === null && item.plot.length) {
            item.plot = []; item.liveUntil = now; item.revision++;
        }
        if (!online && item.online !== false) item.stoppedAt = now;
        if (online) item.stoppedAt = null;
        item.online = online;
        return item;
    }
    function grid() {
        return '<g class="chart-grid">' + Array.from({length: 9}, (_, i) => `<line x1="${i * 125}" y1="0" x2="${i * 125}" y2="200"/>`).join('') +
            Array.from({length: 5}, (_, i) => `<line x1="0" y1="${i * 50}" x2="1000" y2="${i * 50}"/>`).join('') + '</g>';
    }
    function series(item, get, maximum, color, fill, end) {
        const start = (end ?? 0) - WINDOW, span = WINDOW;
        const segments = []; let current = [];
        const points = item.plot.slice();
        if (points.length && points.at(-1).time < item.liveUntil) points.push({time: item.liveUntil, parts: points.at(-1).parts});
        for (const sample of points) {
            let value = 0;
            for (const part of sample.parts) {
                const number = numeric(get(part.metrics));
                if (number === null) { value = null; break; }
                value += number * part.weight;
            }
            if (value === null || sample.breakBefore) {
                if (current.length) segments.push(current); current = [];
            }
            if (value !== null) {
                const x = 1000 * (sample.time - start) / span;
                const y = 200 * (1 - Math.min(maximum, Math.max(0, value)) / maximum);
                current.push([x, y]);
            }
        }
        if (current.length) segments.push(current);
        return segments.map(points => {
            if (points.length === 1) return `<circle cx="${points[0][0]}" cy="${points[0][1]}" r="2" fill="${color}" vector-effect="non-scaling-stroke"/>`;
            let path = `M${points[0][0].toFixed(2)},${points[0][1].toFixed(2)}`;
            for (let i = 1; i < points.length; i++) {
                const [x, y] = points[i];
                path += ` L${x.toFixed(2)},${y.toFixed(2)}`;
            }
            const area = fill ? `<path class="chart-fill" fill="${color}" d="${path} L${points.at(-1)[0].toFixed(2)},200 L${points[0][0].toFixed(2)},200 Z"/>` : '';
            return `${area}<path class="chart-line" stroke="${color}" d="${path}"/>`;
        }).join('');
    }
    function panel(item, title, lines, maximum = 100, scale = '100%', small = false) {
        const key = item.jobs.push({item, lines, maximum, small, visible: true, origin: cursor(item), revision: item.revision}) - 1;
        const present = item.samples.some(p => lines.some(line => numeric(line.get(p.metrics)) !== null));
        const period = `${WINDOW} секунд`;
        return `<section class="performance-panel${small ? ' performance-mini' : ''}" style="--performance-color:${lines[0].color}">
            <div class="performance-heading"><h3>${escape(title)}</h3><span>${escape(scale)}</span></div>
            <div class="performance-chart"><svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label="${escape(title)} — ${period}">${grid()}<g data-telemetry-chart="${key}">${lines.map((line, index) => series(item, line.get, maximum, line.color, index === 0, cursor(item))).join('')}</g></svg>${present ? '' : '<span class="performance-empty">Нет данных</span>'}</div>
            <div class="performance-axis"><span>${period}</span><span>Сейчас</span></div>
            <div class="performance-values">${lines.map(line => `<span><i style="background:${line.color}"></i>${escape(line.label)} <b>${escape(line.value)}</b></span>`).join('')}</div>
        </section>`;
    }
    function throughput(item, metrics) {
        const specs = [['network', 'recv_speed', 'Сеть · приём', '#bd80db'], ['network', 'sent_speed', 'Сеть · отправка', '#8e60b0'],
            ['disk_io', 'read_speed', 'Диски · чтение', '#7bb04a'], ['disk_io', 'write_speed', 'Диски · запись', '#b6cf76']];
        const values = item.samples.flatMap(p => specs.map(([kind, key]) => numeric(p.metrics[kind]?.[key]) ?? 0));
        const maximum = Math.max(1024, 2 ** Math.ceil(Math.log2(Math.max(...values, 1))));
        return panel(item, 'Передача данных', specs.map(([kind, key, label, color]) => ({color, label, get: m => m[kind]?.[key], value: speed(metrics[kind]?.[key])})), maximum, speed(maximum));
    }
    function render(item, metrics, online, expanded = false, showDiskUsageGraph = true, showModuleProcesses = false) {
        detach(item); item.jobs = [];
        const loads = [{color: '#55a9d6', label: 'ЦП', get: m => percent(m.cpu?.percent), value: valueLabel(metrics.cpu?.percent)}];
        const memory = [{color: '#b38bd1', label: 'ОЗУ', get: m => percent(m.ram?.percent), value: valueLabel(metrics.ram?.percent)}];
        const temperatures = [{color: '#df9a64', label: 'ЦП', get: m => numeric(m.cpu?.temperature), value: valueLabel(metrics.cpu?.temperature, ' °C')}];
        (Array.isArray(metrics.gpu) ? metrics.gpu : []).forEach((gpu, index) => {
            const get = m => m.gpu?.[index];
            const label = `GPU ${index}`;
            loads.push({color: '#5eaf9d', label, get: m => percent(get(m)?.load), value: valueLabel(gpu.load)});
            memory.push({color: '#8b9fdb', label: `VRAM ${index}`, get: m => percent(get(m)?.memory_percent), value: valueLabel(gpu.memory_percent)});
            temperatures.push({color: '#d37e82', label, get: m => numeric(get(m)?.temperature), value: valueLabel(gpu.temperature, ' °C')});
        });
        const diskId = disk => disk.mountpoint || disk.device || disk.name;
        const colors = ['#7bb04a', '#d2b76b', '#60b5bd', '#db858e', '#b0bf7b', '#9da8df', '#c792dc', '#edac78', '#85b5a5'];
        (showDiskUsageGraph && Array.isArray(metrics.disks) ? metrics.disks : []).forEach((disk, index) => {
            const get = m => m.disks?.find(row => diskId(row) === diskId(disk));
            memory.push({color: colors[index % colors.length], label: disk.name || diskId(disk) || `Диск ${index + 1}`,
                get: m => get(m)?.available === false ? null : percent(get(m)?.percent), value: disk.available === false ? 'Нет данных' : valueLabel(disk.percent)});
        });
        const panels = [panel(item, 'Нагрузка', loads), panel(item, showDiskUsageGraph ? 'Память и диски' : 'Память', memory),
            panel(item, 'Температуры', temperatures, 150, '150 °C'), throughput(item, metrics)];
        const cores = Array.isArray(metrics.cpu?.per_core) ? metrics.cpu.per_core.slice(0, 256) : [];
        const cpuGraphs = cores.length ? `<details class="core-performance"${expanded ? ' open' : ''}><summary>Логические процессоры · ${cores.length}</summary><div class="core-performance-grid">${cores.map((value, index) => panel(item, `ЦП ${index}`, [{color: '#55a9d6', label: '', get: m => percent(m.cpu?.per_core?.[index]), value: valueLabel(value)}], 100, '100%', true)).join('')}</div></details>` : '';
        const modules = showModuleProcesses ? '<div data-module-processes></div>' : '';
        return `<div class="performance-grid${online ? '' : ' performance-stale'}">${panels.join('')}</div>${modules}${cpuGraphs}`;
    }
    function detach(item) {
        for (const job of item.jobs || []) if (job.node) { observer?.unobserve(job.node); job.node.infoChart = null; }
    }
    function mount(container) {
        for (const card of container.querySelectorAll('[data-hostname]')) {
            const item = history.get(card.dataset.hostname);
            if (!item) continue;
            for (const node of card.querySelectorAll('[data-telemetry-chart]')) {
                const job = item.jobs[Number(node.dataset.telemetryChart)];
                if (job.node === node) continue;
                job.node = node; job.details = node.closest('details'); node.infoChart = job; observer?.observe(node);
            }
            draw(item, cursor(item));
        }
        schedule();
    }
    document.addEventListener('toggle', event => {
        if (!event.target.matches?.('.core-performance[open]')) return;
        const item = history.get(event.target.closest('[data-hostname]')?.dataset.hostname);
        if (item) { draw(item, cursor(item)); schedule(); }
    }, true);
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) { cancelAnimationFrame(frame); frame = 0; }
        else { for (const item of history.values()) draw(item, cursor(item)); schedule(); }
    });
    reducedMotion.addEventListener('change', () => {
        for (const item of history.values()) { item.reducedAt = performance.now() / 1000; draw(item, cursor(item)); }
        schedule();
    });
    window.InfoTelemetry = {record, render, mount, uptime, speed, prune(names) {
        for (const [name, item] of history) if (!names.includes(name)) { detach(item); history.delete(name); }
    }};
})();
