"use strict";

const netlanSvg = (tag, attributes) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [attribute, value] of Object.entries(attributes)) node.setAttribute(attribute, value);
    return node;
};

window.renderNetlanAvailability = (availability, label) => {
    const chart = netlanSvg('svg', {viewBox:'0 0 100 30', preserveAspectRatio:'none',
        role:'img', 'aria-label':label});
    chart.append(netlanSvg('path', {d:'M0 3H100 M0 15H100 M0 27H100', class:'netlan-mini-grid'}));
    const values = availability?.values || [];
    let path = '', previous = false;
    for (const [index, percent] of values.entries()) {
        if (!Number.isFinite(percent)) {
            previous = false;
            continue;
        }
        const x = 1 + 98 * (index + 0.5) / values.length;
        const y = 27 - 24 * percent / 100;
        path += previous ? ` L${x} ${y}` : ` M${x} ${y}h0.1`;
        previous = true;
    }
    if (path) chart.append(netlanSvg('path', {d:path, class:'netlan-mini-line'}));
    return chart;
};

window.renderNetlanCharts = (container, data, checks) => {
    const definitions = [
        ['Задержка', 'мс', null, null, [
            ['latency_min_ms','Мин.','#5b8fd4'], ['latency_avg_ms','Сред.','#fc0'], ['latency_max_ms','Макс.','#ef777e'],
        ]],
        ['Потери пакетов', '%', 100, 'icmp', [['loss_percent','Потери','#ef777e']]],
        ['Jitter', 'мс', null, 'icmp', [['jitter_ms','Jitter','#b38ce4']]],
        ['Доступность', '%', 100, null, [['availability_percent','Доступность','#4bb886']]],
        ['Ожидание HTTP-ответа', 'мс', null, 'http', [['http_wait_ms','HTTP','#5b8fd4']]],
    ];
    const number = new Intl.NumberFormat('ru', {maximumFractionDigits:2});
    const timeLabel = new Intl.DateTimeFormat('ru', data.step >= 3600 && data.until - data.since > 86400
        ? {day:'2-digit', month:'2-digit', year:'2-digit'}
        : {day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'});
    const width = 400, height = 110;
    const span = Math.max(1, data.until - data.since);
    const x = t => Math.max(3, Math.min(width - 3, 3 + (width - 6) * (t - data.since) / span));

    const applicable = definitions.filter(([, , , check]) => !check || checks.includes(check));
    container.replaceChildren(...applicable.map(([title, unit, fixedMax, , lines]) => {
        const chart = document.createElement('article');
        chart.className = 'netlan-chart';
        const heading = document.createElement('h3');
        heading.textContent = title;
        chart.append(heading);
        const values = data.points.flatMap(point => lines.map(([key]) => point[key]).filter(Number.isFinite));
        if (!values.length) {
            const empty = document.createElement('div');
            empty.className = 'netlan-empty';
            empty.textContent = 'Нет замеров';
            chart.append(empty);
            return chart;
        }
        const max = fixedMax ?? Math.max(1, Math.ceil(Math.max(...values) * 1.1));
        const y = value => height - 4 - (height - 8) * value / max;
        const chartLabel = `${title}, 0–${number.format(max)} ${unit}`;
        const graphic = netlanSvg('svg', {viewBox:`0 0 ${width} ${height}`, preserveAspectRatio:'none',
            role:'img', 'aria-label':chartLabel, tabindex:0});
        for (let index = 0; index <= 4; index += 1) {
            const row = y(max * index / 4);
            graphic.append(netlanSvg('line', {x1:0, x2:width, y1:row, y2:row, stroke:'#373737'}));
        }
        for (const [key, ,color] of lines) {
            let path = '', previous = null;
            for (const point of data.points) {
                if (!Number.isFinite(point[key])) {
                    previous = null;
                    continue;
                }
                const px = x(point.time), py = y(point[key]);
                const continues = previous !== null && point.time - previous <= data.step * 1.1;
                path += continues ? ` L${px} ${py}` : ` M${px} ${py}h0.1`;
                previous = point.time;
            }
            if (path) graphic.append(netlanSvg('path', {d:path, fill:'none', stroke:color, 'stroke-width':1.5,
                'stroke-linecap':'round', 'vector-effect':'non-scaling-stroke'}));
        }
        const marker = netlanSvg('line', {y1:4,y2:height - 4,stroke:'#aaa',visibility:'hidden'});
        graphic.append(marker);
        const axes = document.createElement('div');
        axes.className = 'netlan-axes';
        for (const value of [timeLabel.format(data.since * 1000), `0–${number.format(max)} ${unit}`, timeLabel.format(data.until * 1000)]) {
            const label = document.createElement('span');
            label.textContent = value;
            axes.append(label);
        }
        const legend = document.createElement('p');
        legend.className = 'netlan-legend';
        const names = lines.map(([,label]) => label).join(' · ');
        legend.textContent = names;
        const visible = data.points.filter(point => lines.some(([key]) => Number.isFinite(point[key])));
        let selection = -1;
        function select(index) {
            selection = index;
            const point = visible[index];
            marker.setAttribute('visibility', point ? 'visible' : 'hidden');
            if (!point) {
                legend.textContent = names;
                return;
            }
            marker.setAttribute('x1', x(point.time));
            marker.setAttribute('x2', x(point.time));
            const entries = lines.filter(([key]) => Number.isFinite(point[key]))
                .map(([key,label]) => `${label} ${number.format(point[key])} ${unit}`);
            legend.textContent = [timeLabel.format(point.time * 1000), ...entries].join(' · ');
        }
        graphic.addEventListener('pointermove', event => {
            const box = graphic.getBoundingClientRect();
            const stamp = data.since + span * (event.clientX - box.left) / box.width;
            const nearest = visible.reduce((best, point, index) =>
                Math.abs(point.time - stamp) < Math.abs(visible[best].time - stamp) ? index : best, 0);
            select(Math.abs(visible[nearest].time - stamp) <= data.step ? nearest : -1);
        });
        graphic.addEventListener('pointerleave', () => select(-1));
        graphic.addEventListener('blur', () => select(-1));
        graphic.addEventListener('keydown', event => {
            if (!['ArrowLeft','ArrowRight'].includes(event.key)) return;
            event.preventDefault();
            select(Math.max(0, Math.min(visible.length - 1, selection + (event.key === 'ArrowRight' ? 1 : -1))));
        });
        chart.append(graphic, axes, legend);
        return chart;
    }));
};
