(() => {
    'use strict';
    const board = document.querySelector('.hub-metrics-board');
    if (!board) return;

    const rows = [...board.querySelectorAll('.hub-metric-row')];
    const byMetric = new Map(rows.map(row => [row.dataset.metric, row]));
    const welcome = 'WELCOME TO HUB';
    const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    const fullHeight = matchMedia('(min-height: 431px)');
    const clock = new Intl.DateTimeFormat('ru-RU', {
        hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
    });
    const values = {welcome: '', time: '', online: '—', offline: '—'};
    let visible = false;
    let greetingTimer;
    let loading = false;

    function createFlap(char, label, animate) {
        const cell = document.createElement('span');
        cell.className = 'hub-flap';
        cell.classList.toggle('hub-flap-empty', char === ' ');
        cell.classList.toggle('hub-flap-dimmed', label);
        cell.classList.toggle('hub-flap-changing', animate);
        cell.setAttribute('aria-hidden', 'true');
        cell.dataset.char = char;
        cell.textContent = char === ' ' ? '\u00a0' : char;
        return cell;
    }

    function renderRow(row, animate = false) {
        const style = getComputedStyle(row);
        const width = parseFloat(style.getPropertyValue('--hub-flap-width'));
        const gap = parseFloat(style.columnGap);
        const columns = Math.max(18, Math.floor((row.clientWidth + gap) / (width + gap)));
        const chars = Array(columns).fill(' ');
        const metric = row.dataset.metric;
        const label = row.dataset.label || '';
        const value = values[metric] || '';

        let labelStart = Math.floor(columns * .2);
        let valueStart = Math.ceil(columns * .8) - value.length;
        if (metric === 'welcome') {
            valueStart = Math.floor((columns - welcome.length) / 2);
        } else if (labelStart + label.length + 2 > valueStart) {
            labelStart = 0;
            valueStart = columns - value.length;
        }

        [...label].forEach((char, index) => { chars[labelStart + index] = char; });
        [...value].forEach((char, index) => { chars[valueStart + index] = char; });
        if (label) row.setAttribute('aria-label', label + ' ' + value);
        const isLabel = index => index >= labelStart && index < labelStart + label.length;

        if (row.children.length !== columns) {
            row.style.setProperty('--hub-flap-columns', columns);
            row.replaceChildren(...chars.map((char, index) => createFlap(char, isLabel(index), false)));
            return;
        }

        chars.forEach((char, index) => {
            const cell = row.children[index];
            if (cell.dataset.char !== char) cell.replaceWith(createFlap(char, isLabel(index), animate));
        });
    }

    function setValue(metric, value, animate = true) {
        if (values[metric] === value) return;
        values[metric] = value;
        renderRow(byMetric.get(metric), animate);
    }

    function greet() {
        if (reducedMotion.matches) {
            setValue('welcome', welcome, false);
            return;
        }
        let frame = 0;
        function scramble() {
            const text = [...welcome].map((letter, index) => {
                if (letter === ' ' || frame >= 4 + index) return letter;
                return alphabet[Math.floor(Math.random() * alphabet.length)];
            }).join('');
            const finished = frame >= 3 + welcome.length;
            setValue('welcome', text, finished);
            frame += 1;
            if (!finished) greetingTimer = setTimeout(scramble, 65);
        }
        scramble();
    }

    function updateClock() {
        if (visible && !document.hidden) setValue('time', clock.format(new Date()));
    }

    async function updateCounts() {
        if (!visible || document.hidden || loading) return;
        loading = true;
        try {
            const response = await fetch('/api/login-status', {cache: 'no-store', signal: AbortSignal.timeout(6000)});
            if (!response.ok) return;
            const counts = await response.json();
            for (const metric of ['online', 'offline']) {
                if (Number.isSafeInteger(counts[metric]) && counts[metric] >= 0) setValue(metric, String(counts[metric]));
            }
        } catch {
            // Следующий опрос повторит запрос, сохранив последние полученные значения.
        } finally {
            loading = false;
        }
    }

    new ResizeObserver(() => rows.forEach(row => renderRow(row))).observe(board);
    new IntersectionObserver(([entry]) => {
        const inView = entry.intersectionRatio >= .1;
        if (visible === inView) return;
        visible = inView;
        if (!visible) {
            clearTimeout(greetingTimer);
            setValue('welcome', '', false);
            return;
        }
        greet();
        updateClock();
        void updateCounts();
    }, {threshold: .1}).observe(board);
    window.addEventListener('wheel', event => {
        if (!fullHeight.matches || reducedMotion.matches || !event.cancelable || event.ctrlKey ||
            !event.deltaY || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
        const top = event.deltaY > 0 ? document.documentElement.scrollHeight - innerHeight : 0;
        if (Math.abs(window.scrollY - top) <= 1) return;
        event.preventDefault();
        window.scrollTo({top, behavior: 'smooth'});
    }, {passive: false});
    document.addEventListener('visibilitychange', () => {
        updateClock();
        void updateCounts();
    });
    setInterval(updateClock, 1000);
    setInterval(updateCounts, 10000);
})();
