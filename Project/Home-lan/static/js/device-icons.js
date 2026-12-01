(() => {
    const {element, button} = window.HomeControls;
    const $ = id => document.getElementById(id);
    const dialog = $('home-icon-dialog'), grid = $('home-icon-options');
    let defaultIcon = document.body.dataset.deviceIconDefault || '', state = null, generation = 0;
    const label = name => name ? name.replace(/\.[^.]+$/, '') : 'По умолчанию';
    const url = name => '/static/icons/icon/' + encodeURIComponent(name);
    function artwork(container, name, deviceName) {
        const fallback = () => container.replaceChildren(element('span','home-icon-fallback',String(deviceName || '?').slice(0,2).toUpperCase()));
        const selected = name || defaultIcon;
        if (!selected) { fallback(); return; }
        const image = element('img'); image.alt = ''; image.loading = 'lazy'; image.decoding = 'async';
        let retried = false;
        image.addEventListener('error', () => {
            if (!retried && defaultIcon && selected !== defaultIcon) {
                retried = true; image.src = url(defaultIcon);
            } else fallback();
        });
        image.src = url(selected); container.replaceChildren(image);
    }
    function card(device, editable, action) {
        const icon = element('button','home-device-icon'); icon.type = 'button'; icon.disabled = !editable;
        icon.setAttribute('aria-label','Изменить устройство ' + device.name); icon.setAttribute('aria-haspopup','dialog');
        icon.setAttribute('aria-controls','home-icon-dialog'); icon.title = 'Изменить устройство: ' + device.name;
        artwork(icon, device.icon, device.name);
        icon.onclick = event => { event.stopPropagation(); action(); };
        return icon;
    }
    function select(name) {
        if (!state || state.busy) return;
        state.selected = name;
        const choices = [...grid.querySelectorAll('.home-icon-choice')];
        const matched = choices.some(choice => choice.dataset.icon === name);
        choices.forEach((choice,index) => {
            const active = choice.dataset.icon === name;
            choice.classList.toggle('selected',active); choice.setAttribute('aria-checked',String(active));
            choice.tabIndex = active || (!matched && index === 0) ? 0 : -1;
        });
    }
    function render(icons) {
        grid.replaceChildren();
        for (const name of ['', ...icons]) {
            const choice = button('', () => select(name)); choice.className = 'home-icon-choice'; choice.dataset.icon = name;
            choice.setAttribute('role','radio'); choice.title = 'Выбрать иконку: ' + label(name); choice.setAttribute('aria-label',label(name));
            const preview = element('span','home-icon-preview'); artwork(preview,name,state.name);
            choice.append(preview,element('span','home-icon-label',label(name))); grid.append(choice);
        }
        select(state.selected);
    }
    function busy(value) {
        if (!state) return;
        state.busy = value;
        $('home-icon-save').disabled = value || state.loading;
        $('home-icon-close').disabled = value;
        $('home-icon-device-name').disabled = value;
        grid.querySelectorAll('button').forEach(choice => choice.disabled = value);
    }
    function close() { if (!state?.busy) dialog.close(); }
    $('home-icon-close').onclick = close;
    dialog.addEventListener('cancel', event => { if (state?.busy) event.preventDefault(); });
    dialog.addEventListener('close', () => { if (!dialog.open) { generation++; state = null; } });
    grid.addEventListener('keydown', event => {
        if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key) || state?.busy) return;
        const choices = [...grid.querySelectorAll('.home-icon-choice')];
        const index = choices.indexOf(event.target); if (index < 0) return;
        event.preventDefault();
        const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
        const offset = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-columns,ArrowDown:columns}[event.key];
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? choices.length-1 : (index+offset+choices.length)%choices.length;
        choices[next].click(); choices[next].focus();
    });
    async function open(device, api, refresh) {
        if (dialog.open) return;
        const token = ++generation;
        state = {id:device.id,name:device.name,selected:device.icon || '',api,refresh,busy:false,loading:true};
        $('home-icon-device-name').value = device.name;
        $('home-icon-feedback').textContent = 'Загрузка иконок…';
        render([]); busy(false); dialog.showModal();
        $('home-icon-device-name').focus();
        try {
            const data = await api('/api/device-icons');
            if (token !== generation || !dialog.open) return;
            defaultIcon = data.default || '';
            render(data.icons); state.loading = false; busy(false);
            $('home-icon-feedback').textContent = data.icons.length ? '' : 'Папка иконок пуста.';
        } catch (error) {
            if (token === generation && dialog.open) ProjectNotice.report($('home-icon-feedback'), error.message);
        }
    }
    $('home-icon-form').onsubmit = async event => {
        event.preventDefault();
        if (!state || state.busy || state.loading) return;
        const name = $('home-icon-device-name').value.trim();
        if (!name) {
            ProjectNotice.report($('home-icon-feedback'),'Укажите название устройства');
            $('home-icon-device-name').focus();
            return;
        }
        const current = state, selected = state.selected; busy(true); $('home-icon-feedback').textContent = 'Сохранение…';
        try {
            await current.api('/api/devices/' + encodeURIComponent(current.id),'PATCH',{name,icon:selected});
            dialog.close(); await current.refresh();
        } catch (error) {
            if (state === current && dialog.open) ProjectNotice.report($('home-icon-feedback'), error.message);
        } finally { if (state === current) busy(false); }
    };
    window.HomeDeviceIcons = {card, open};
})();
