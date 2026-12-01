(() => {
    function element(tag, className, text) {
        const item = document.createElement(tag);
        if (className) item.className = className;
        if (text !== undefined) item.textContent = text;
        return item;
    }
    function button(text, action) {
        const item = element('button', 'ui-button', text);
        item.type = 'button'; item.onclick = action; item.title = text ? 'Действие: ' + text.toLocaleLowerCase('ru-RU') : 'Выбрать'; return item;
    }
    const format = value => value == null ? '—' : typeof value === 'boolean' ? (value ? 'Вкл' : 'Выкл') : typeof value === 'object' ? JSON.stringify(value) : String(value);
    const capValue = (cap, value) => value == null ? '—' :
        cap.boolean_labels && typeof value === 'boolean' ? cap.boolean_labels[Number(value)] :
        cap.value_labels ? cap.value_labels[cap.values.findIndex(v => v === value)] ?? format(value) : format(value);
    function capability(cap, send, cancel) {
        const root = element('div', 'capability'); root.dataset.capability = cap.id;
        const title = element('div', 'capability-title'), output = element('span', 'capability-value');
        title.append(element('span', '', cap.name || cap.id), output); root.append(title);
        const message = element('p', 'capability-message'); message.setAttribute('role', 'status');
        const warning = element('p', 'home-hint'); warning.setAttribute('role', 'status');
        const controls = element('div', 'capability-controls');
        let input, slider, action, unit, dirty = false, busy = false, observed, allowed = false, queued, tracked;
        const editable = cap.writable && !cap.event_only;
        const factor = () => cap.time_base_seconds ? cap.time_base_seconds / Number(unit?.value || cap.time_base_seconds) : 1;
        async function submit(value) {
            busy = true; updateDisabled(); message.textContent = '';
            try {
                message.textContent = await send(cap, value, {wait_for_device:false});
                dirty = false;
            } catch (error) { ProjectNotice.report(message, error.message); }
            finally { busy = false; updateDisabled(); }
        }
        function bounds() {
            const scale = factor();
            for (const control of [input, slider].filter(Boolean)) {
                for (const key of ['min','max','step']) {
                    if (cap[key] !== undefined) control[key] = cap[key] * scale;
                    else if (key === 'step') control.step = 'any';
                }
            }
        }
        if (editable) {
            if (cap.type === 'boolean') {
                action = button('ВКЛЮЧИТЬ', () => submit(!observed));
            } else if (cap.type === 'color') {
                input = element('input'); input.type = 'color'; input.value = '#ffffff';
                input.setAttribute('aria-label', (cap.name || cap.id) + ' — палитра');
                input.oninput = () => { dirty = true; }; controls.append(input);
                const presets = element('div','color-presets');
                for (const [hex,label] of [['#ff0000','Красный'],['#ff8c00','Оранжевый'],['#ffff00','Жёлтый'],['#00ff00','Зелёный'],['#00bfff','Голубой'],['#0000ff','Синий'],['#a020f0','Фиолетовый'],['#ffffff','Белый']]) {
                    const preset = button('', () => { input.value = hex; dirty = true; submit(hex); });
                    preset.classList.add('color-preset'); preset.style.setProperty('--preset-color',hex);
                    preset.setAttribute('aria-label',label); preset.title = label; presets.append(preset);
                }
                action = button('ПРИМЕНИТЬ', () => submit(input.value)); controls.append(presets);
            } else {
                input = element(cap.type === 'enum' ? 'select' : 'input');
                input.setAttribute('aria-label', cap.name || cap.id);
                if (cap.type === 'enum') {
                    cap.values.forEach((value, index) => {
                        const option = element('option', '', capValue(cap, value)); option.value = String(index); input.append(option);
                    });
                } else {
                    input.type = cap.type === 'number' ? 'number' : 'text'; input.maxLength = 1024;
                    if (cap.type === 'number') {
                        if (cap.time_base_seconds) {
                            unit = element('select'); unit.setAttribute('aria-label', (cap.name || cap.id) + ' — единицы');
                            for (const [key,label] of [[1,'Секунды'],[60,'Минуты']]) {
                                const option = element('option','',label); option.value = key; unit.append(option);
                            }
                            unit.value = cap.time_base_seconds;
                            unit.onchange = () => {
                                const old = Number(unit.dataset.previous || cap.time_base_seconds);
                                if (input.value !== '') input.value = Number(input.value) * old / Number(unit.value);
                                unit.dataset.previous = unit.value; bounds();
                                if (slider && input.value !== '') slider.value = input.value;
                            };
                        }
                        if (cap.min !== undefined && cap.max !== undefined) {
                            slider = element('input'); slider.type = 'range';
                            slider.setAttribute('aria-label', (cap.name || cap.id) + ' — ползунок');
                            slider.oninput = () => { dirty = true; input.value = slider.value; };
                            controls.append(slider);
                        }
                        bounds();
                    }
                }
                input.oninput = () => { dirty = true; if (slider) slider.value = input.value; };
                controls.append(input); if (unit) controls.append(unit);
                action = button('ПРИМЕНИТЬ', () => {
                    let value = cap.type === 'enum' ? cap.values[Number(input.value)] : cap.type === 'number' ? Number(input.value)/factor() : input.value;
                    if (cap.type === 'number') value = Number(value.toPrecision(14));
                    const steps = cap.step ? (value-(cap.min ?? 0))/cap.step : 0;
                    if (input.value === '' || (cap.type === 'number' && (!Number.isFinite(value) ||
                        value < (cap.min ?? -Infinity) || value > (cap.max ?? Infinity) ||
                        (cap.step && Math.abs(steps-Math.round(steps)) > 1e-7)))) {
                        ProjectNotice.report(message,'Проверьте значение, диапазон и шаг устройства'); return;
                    }
                    submit(value);
                });
            }
            controls.append(action); root.append(controls);
        }
        root.append(warning, message);
        const cancelButton = button('ОТМЕНИТЬ ОЖИДАНИЕ', async () => {
            if (!queued || !cancel)return;
            busy = true;updateDisabled();
            try { await cancel(queued.id); message.textContent = 'Ожидание отменено'; }
            catch (error) { ProjectNotice.report(message, error.message); }
            finally { busy = false;updateDisabled(); }
        });
        cancelButton.hidden = true;root.append(cancelButton);
        function updateDisabled() {
            controls.querySelectorAll('input,select,button').forEach(item => item.disabled = busy || !allowed);
            cancelButton.disabled = busy || !allowed;
        }
        function update(device, rights) {
            observed = device.state[cap.id]; queued = device.queued?.find(c => c.capability_id === cap.id);
            const cached = observed != null && !device.state_fresh?.[cap.id];
            output.classList.toggle('cached-reading',cached);
            output.title = cached ? 'Последнее известное показание'+(device.field_times?.[cap.id]?' · '+new Date(device.field_times[cap.id]*1000).toLocaleString():'') : '';
            if (queued) tracked = queued.id;
            const final = tracked && device.commands?.find(c => c.id === tracked);
            if (final && !['queued','sent'].includes(final.status)) {
                ProjectNotice.report(message, ['confirmed','reported'].includes(final.status) ? '' : final.error || 'Ожидание завершено');
                tracked = null;
            }
            output.textContent = cap.readable ? capValue(cap, observed) + (observed != null && cap.unit ? ' ' + (cap.display_unit ?? cap.unit) : '') : 'Без показаний';
            if (cap.type === 'color') {
                output.classList.add('color-value'); output.style.backgroundColor = /^#[0-9a-f]{6}$/i.test(observed || '') ? observed : 'transparent';
                output.textContent = observed == null ? '—' : ''; output.title = observed || 'Нет показаний цвета';
                output.setAttribute('aria-label', 'Цвет: '+(observed || 'нет показаний'));
            }
            if (cap.type === 'boolean') output.dataset.boolean = observed == null ? 'unknown' : observed ? 'on' : 'off';
            allowed = rights.control && device.enabled && !device.pending.includes(cap.id);
            const unreliable = device.availability !== 'online';
            cancelButton.hidden = !queued || !rights.control;
            warning.textContent = queued ? 'Ожидает устройство: ' + capValue(cap, queued.value) + ' · до ' + new Date(queued.expires_at*1000).toLocaleTimeString() :
                editable && unreliable ? 'Нет свежих данных. Команду можно отправить; результат нужно подтвердить.' : '';
            if (!dirty && !busy && input && document.activeElement !== input && document.activeElement !== slider) {
                const value = queued?.value ?? observed;
                input.value = cap.type === 'enum' ? String(cap.values.findIndex(v => v === value)) : value == null ? '' : cap.type === 'number' ? value*factor() : value;
                if (slider && value != null) slider.value = value*factor();
            }
            if (action && cap.type === 'boolean') { action.textContent = observed ? 'ВЫКЛЮЧИТЬ' : 'ВКЛЮЧИТЬ'; action.title = observed ? 'Выключить' : 'Включить'; }
            updateDisabled();
        }
        return {root, update};
    }
    window.HomeControls = {element, button, capability, formatValue:capValue};
})();
