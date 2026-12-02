(() => {
    'use strict';
    const element = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const colorPattern = /^#[0-9a-f]{6}$/i;
    const kind = cap => cap.writable && !cap.event_only && !/^(?:brightness|color_temp)_(?:move|step|startup)(?:_|$)/.test(cap.property) && (cap.type === 'color' ? 'color' :
        cap.type === 'number' && /^brightness(?:_|$)/.test(cap.property) ? 'brightness' :
        cap.type === 'number' && /^color_temp(?:_|$)/.test(cap.property) ? 'temperature' : '');
    function controls(device) {
        const rows = device?.capabilities.filter(cap => kind(cap)) || [];
        const colors = rows.filter(cap => kind(cap) === 'color');
        return colors.length ? [...colors, ...rows.filter(cap => kind(cap) === 'brightness')] : rows;
    }
    const signature = device => JSON.stringify(controls(device).map(cap => [cap.id, cap.type, cap.min, cap.max, cap.step]));
    function hsv(hex) {
        const rgb = [1,3,5].map(index => parseInt(hex.slice(index,index+2),16) / 255);
        const max = Math.max(...rgb), delta = max - Math.min(...rgb);
        let hue = !delta ? 0 : max === rgb[0] ? (rgb[1]-rgb[2])/delta : max === rgb[1] ? (rgb[2]-rgb[0])/delta+2 : (rgb[0]-rgb[1])/delta+4;
        return {h:(hue*60+360)%360, s:max ? delta/max : 0};
    }
    function hex(h, s) {
        const value = n => {
            const k = (n+h/60)%6;
            return Math.round(255*(1-s*Math.max(0,Math.min(k,4-k,1)))).toString(16).padStart(2,'0');
        };
        return '#'+value(5)+value(3)+value(1);
    }
    function create({getDevice, canControl, send}) {
        const dialog = element('dialog','light-dialog');
        dialog.setAttribute('aria-labelledby','light-dialog-title');
        const heading = element('div','light-dialog-heading'), title = element('h2'); title.id = 'light-dialog-title';
        const close = element('button','light-dialog-close','×'); close.type = 'button'; close.title = 'Закрыть настройку света'; close.setAttribute('aria-label',close.title);
        const body = element('div','light-dialog-body'); heading.append(title,close); dialog.append(heading,body); document.body.append(dialog);
        let active = null, hold = null, held = null, closingTouch = null;
        const supports = device => controls(device).length > 0;
        const cancelHold = () => { if (hold) clearTimeout(hold.timer); hold = null; };
        const blockClick = gesture => { held = {root:gesture.root,pointer:gesture.pointer,released:false,until:Infinity}; };
        const dismiss = () => { if (dialog.open) dialog.close(); };
        close.onclick = dismiss;
        close.addEventListener('pointerdown', event => {
            if (event.isPrimary && event.button === 0 && ['touch','pen'].includes(event.pointerType)) { closingTouch = event.pointerId; event.preventDefault(); }
        });
        close.addEventListener('pointerup', event => {
            if (event.pointerId !== closingTouch) return;
            closingTouch = null;
            held = {root:close,pointer:event.pointerId,released:true,until:performance.now()+600};
            const box = close.getBoundingClientRect();
            if (event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom) dismiss();
        });
        close.addEventListener('pointercancel', () => { closingTouch = null; });
        dialog.addEventListener('close', () => { active = null; body.replaceChildren(); document.body.classList.remove('light-dialog-open'); });
        const allowed = (view, cap) => dialog.open && active === view && !view.sending.has(cap.id) && canControl(getDevice(view.id), cap);
        async function commit(view, row, value) {
            if (!allowed(view,row.cap)) { row.editing = false; refresh(); return; }
            view.sending.add(row.cap.id); refresh();
            try { await send(view.id,row.cap.id,value); }
            finally { row.editing = false; view.sending.delete(row.cap.id); if (active === view) refresh(); }
        }
        function level(view, cap) {
            const type = kind(cap), bounded = Number.isFinite(cap.min) && Number.isFinite(cap.max) && cap.max > cap.min;
            const label = type === 'brightness' ? 'Яркость' : 'Температура света';
            const root = element('section','light-control');
            root.dataset.lightCapability = cap.id;
            const output = view.rgb ? null : element('output');
            const meter = element('div', bounded ? 'light-level' : 'light-number');
            const input = element('input'); input.type = bounded ? 'range' : 'number'; input.setAttribute('aria-label',cap.name || label);
            input.min = cap.min ?? ''; input.max = cap.max ?? ''; input.step = cap.step ?? (bounded ? 1 : 'any');
            if (type === 'temperature') meter.classList.add('light-temperature');
            if (output) {
                const top = element('div','light-control-heading');
                top.append(element('span','',label),output); root.append(top);
            }
            meter.append(input); root.append(meter);
            const row = {root,cap,editing:false};
            let wheelTimer;
            function paint(value) {
                const ratio = bounded ? Math.max(0,Math.min(1,(value-cap.min)/(cap.max-cap.min))) : 0;
                meter.style.setProperty('--level',ratio);
                const readout = value == null ? '—' : type === 'brightness' && bounded ? Math.round(ratio*100)+'%' :
                    type === 'temperature' && cap.unit === 'mired' && value > 0 ? Math.round(1000000/value)+' К' : value+(cap.unit ? ' '+cap.unit : '');
                if (output) output.textContent = readout;
                input.setAttribute('aria-valuetext',readout);
            }
            function previewInput() { row.editing = true; paint(Number(input.value)); }
            function commitInput() {
                const value = Number(input.value);
                if (input.value === '' || !Number.isFinite(value) || !input.checkValidity()) { row.editing = false; refresh(); return; }
                commit(view,row,value);
            }
            input.oninput = () => { clearTimeout(wheelTimer); previewInput(); };
            input.onchange = () => { clearTimeout(wheelTimer); commitInput(); };
            if (type === 'brightness' && bounded) {
                const step = Number(input.step) || 1;
                const wheelChange = step * Math.max(1, Math.round((cap.max - cap.min) * 0.05 / step));
                input.addEventListener('wheel', event => {
                    if (event.ctrlKey || !event.deltaY || !allowed(view,cap)) return;
                    event.preventDefault();
                    const previous = input.valueAsNumber;
                    input.valueAsNumber = previous + (event.deltaY < 0 ? wheelChange : -wheelChange);
                    if (input.valueAsNumber === previous) return;
                    previewInput();
                    clearTimeout(wheelTimer);
                    wheelTimer = setTimeout(commitInput, 180);
                }, {passive:false});
            }
            row.update = device => {
                const value = device.state[cap.id];
                if (!row.editing && !view.sending.has(cap.id)) { input.value = value ?? cap.min ?? 0; paint(value); }
                input.disabled = !allowed(view,cap);
                output?.classList.toggle('cached-reading', value != null && !device.state_fresh?.[cap.id]);
            };
            return row;
        }
        function color(view, cap) {
            const root = element('section','light-control');
            root.dataset.lightCapability = cap.id;
            const wheel = element('div','light-color-wheel'), pointer = element('span','light-color-pointer');
            wheel.setAttribute('role','slider'); wheel.setAttribute('aria-label',cap.name || 'Цвет'); wheel.setAttribute('aria-valuemin','0'); wheel.setAttribute('aria-valuemax','359');
            wheel.append(pointer); root.append(wheel);
            const row = {root,cap,editing:false}; let h = 0, s = 0, draft = '#ffffff', drag = null;
            function paint(value) {
                draft = value; ({h,s} = hsv(value));
                pointer.style.left = (50+50*s*Math.sin(h*Math.PI/180))+'%'; pointer.style.top = (50-50*s*Math.cos(h*Math.PI/180))+'%';
                pointer.style.backgroundColor = value; wheel.setAttribute('aria-valuenow',Math.round(h)%360);
                wheel.setAttribute('aria-valuetext','Оттенок '+Math.round(h)+'°, насыщенность '+Math.round(s*100)+'%');
            }
            function point(event) {
                const box = wheel.getBoundingClientRect(), dx = event.clientX-box.left-box.width/2, dy = event.clientY-box.top-box.height/2;
                paint(hex((Math.atan2(dx,-dy)*180/Math.PI+360)%360,Math.min(1,Math.hypot(dx,dy)/(box.width/2))));
            }
            wheel.addEventListener('pointerdown', event => {
                if (event.button !== 0 || !event.isPrimary || !allowed(view,cap)) return;
                row.editing = true; drag = event.pointerId; wheel.setPointerCapture(drag); point(event); event.preventDefault();
            });
            wheel.addEventListener('pointermove', event => { if (event.pointerId === drag) point(event); });
            wheel.addEventListener('pointerup', event => { if (event.pointerId === drag) { point(event); drag = null; commit(view,row,draft); } });
            const cancel = () => { if (drag !== null) { drag = null; row.editing = false; refresh(); } };
            wheel.addEventListener('pointercancel',cancel); wheel.addEventListener('lostpointercapture',cancel);
            wheel.addEventListener('keydown', event => {
                if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key) || !allowed(view,cap)) return;
                event.preventDefault(); row.editing = true;
                const step = event.shiftKey ? 10 : 1;
                if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') h = (h+(event.key === 'ArrowRight' ? step : -step)+360)%360;
                else s = Math.max(0,Math.min(1,s+(event.key === 'ArrowUp' ? step : -step)/100));
                paint(hex(h,s));
            });
            wheel.addEventListener('keyup', event => { if (row.editing && ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)) commit(view,row,draft); });
            row.update = device => {
                const value = device.state[cap.id];
                if (!row.editing && !view.sending.has(cap.id)) paint(colorPattern.test(value) ? value.toLowerCase() : '#ffffff');
                const disabled = !allowed(view,cap);
                wheel.tabIndex = disabled ? -1 : 0; wheel.setAttribute('aria-disabled',String(disabled)); wheel.classList.toggle('is-disabled',disabled);
            };
            return row;
        }
        function show(id) {
            const device = getDevice(id); if (!supports(device)) return;
            const options = controls(device), rgb = options.some(cap => kind(cap) === 'color');
            cancelHold(); active = {id,signature:signature(device),rows:[],sending:new Set(),rgb}; title.textContent = device.name;
            dialog.classList.toggle('light-dialog-rgb', rgb);
            body.replaceChildren();
            for (const cap of options) { const row = kind(cap) === 'color' ? color(active,cap) : level(active,cap); active.rows.push(row); body.append(row.root); }
            if (!dialog.open) dialog.showModal();
            document.body.classList.add('light-dialog-open'); refresh();
        }
        function refresh() {
            if (!active || !dialog.open) return;
            const device = getDevice(active.id);
            if (!device || signature(device) !== active.signature) { dismiss(); return; }
            title.textContent = device.name; active.rows.forEach(row => row.update(device));
        }
        function attach(root, id) {
            if (!supports(getDevice(id))) return;
            root.dataset.lightControls = 'true';
            if (root.tagName === 'BUTTON') root.setAttribute('aria-haspopup','dialog');
            root.addEventListener('pointerdown', event => {
                if (event.button !== 0 || !event.isPrimary || dialog.open || !controls(getDevice(id)).some(cap => canControl(getDevice(id),cap))) return;
                cancelHold(); hold = {root,id,pointer:event.pointerId,x:event.clientX,y:event.clientY};
                hold.timer = setTimeout(() => {
                    const current = hold; cancelHold();
                    if (!current?.root.isConnected || !controls(getDevice(id)).some(cap => canControl(getDevice(id),cap))) return;
                    blockClick(current); show(id);
                },500);
            });
            root.addEventListener('contextmenu', event => { if (hold?.root === root || held?.root === root && performance.now() < held.until) event.preventDefault(); });
            root.addEventListener('keydown', event => {
                if (event.key === 'ContextMenu' || event.shiftKey && event.key === 'F10') { event.preventDefault(); show(id); }
            });
        }
        document.addEventListener('pointerdown', event => { if (hold && event.pointerId !== hold.pointer) { blockClick(hold); cancelHold(); } if (held?.released) held = null; },true);
        document.addEventListener('pointermove', event => { if (hold?.pointer === event.pointerId && Math.hypot(event.clientX-hold.x,event.clientY-hold.y) > 10) { blockClick(hold); cancelHold(); } },true);
        document.addEventListener('click', event => {
            // Браузер может перенести клик при отпускании на только что открытый диалог.
            if (held && event.detail && performance.now() < held.until && (event.pointerId === held.pointer || held.root.contains(event.target))) {
                held = null; event.preventDefault(); event.stopImmediatePropagation();
            }
        },true);
        for (const type of ['pointerup','pointercancel']) document.addEventListener(type,event => {
            if (hold?.pointer === event.pointerId) cancelHold();
            if (held?.pointer === event.pointerId) { held.released = true; held.until = performance.now()+600; }
        },true);
        window.addEventListener('pagehide', () => { cancelHold(); held = null; closingTouch = null; dismiss(); });
        document.addEventListener('visibilitychange', () => { if (document.hidden) cancelHold(); });
        return {supports,attach,refresh,close:dismiss};
    }
    window.HomeDashboardLights = {create};
})();
