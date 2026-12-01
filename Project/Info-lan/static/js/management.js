(() => {
    'use strict';
    const dialog = document.getElementById('managementDialog');
    if (!dialog) return;
    const form = document.getElementById('managementForm'), fields = document.getElementById('wakeDeviceFields');
    const title = document.getElementById('managementTitle'), text = document.getElementById('managementText');
    const error = document.getElementById('managementError'), save = document.getElementById('managementSave');
    let target = null, mode = 'add', busy = false, previousFocus;
    function close() {
        if (busy) return;
        dialog.hidden = true;
        if (previousFocus?.isConnected) previousFocus.focus();
    }
    function open(button, action = 'add', value = null) {
        mode = action; target = value; previousFocus = button; form.reset(); error.textContent = '';
        fields.hidden = mode !== 'add';
        text.hidden = mode === 'add';
        title.textContent = mode === 'add' ? 'ДОБАВИТЬ WAKELAN' : mode === 'wake' ? 'УДАЛИТЬ WAKELAN' : 'УДАЛИТЬ КЛИЕНТА';
        text.textContent = mode === 'add' ? '' :
            mode === 'wake' ? `Удалить ${button.dataset.name || value} из WAKELAN?` :
            `Удалить ${button.dataset.name || value}? Ключ агента будет отозван. Для повторного подключения скачайте клиент заново.`;
        save.textContent = mode === 'add' ? 'ДОБАВИТЬ' : 'УДАЛИТЬ';
        save.title = mode === 'add' ? 'Добавить устройство WAKELAN' : mode === 'wake' ? 'Удалить устройство WAKELAN' : 'Удалить клиент';
        save.classList.toggle('danger-button', mode !== 'add');
        dialog.hidden = false;
        (mode === 'add' ? form.elements.name : save).focus();
    }
    document.getElementById('addWakeDevice')?.addEventListener('click', event => open(event.currentTarget));
    document.addEventListener('click', event => {
        const button = event.target.closest('[data-delete-client]');
        if (button) open(button, 'client', button.dataset.deleteClient);
        const wakeButton = event.target.closest('[data-delete-wake]');
        if (wakeButton) open(wakeButton, 'wake', wakeButton.dataset.deleteWake);
        if (event.target.closest('[data-management-close]')) close();
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !dialog.hidden) close();
        if (event.key === 'Tab' && !dialog.hidden) {
            const nodes = Array.from(form.querySelectorAll('button,input')).filter(node => !node.disabled && node.getClientRects().length);
            const first = nodes[0], last = nodes.at(-1);
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        }
    });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy) return;
        busy = true; save.disabled = true; error.textContent = '';
        try {
            const remove = mode !== 'add';
            const response = await fetch(remove ? `/api/${mode === 'wake' ? 'devices' : 'clients'}/${encodeURIComponent(target)}` : '/api/devices', {
                method: remove ? 'DELETE' : 'POST',
                headers: {'Content-Type': 'application/json'},
                ...(remove ? {} : {body: JSON.stringify(Object.fromEntries(new FormData(form)))})
            });
            const result = await response.json();
            if (!response.ok || !result.ok) throw new Error(result.error || `HTTP ${response.status}`);
            busy = false; close();
            window.dispatchEvent(new Event(mode === 'client' ? 'info:clients-changed' : 'info:wake-changed'));
        } catch (failure) {
            ProjectNotice.report(error, failure.message || 'Не удалось выполнить запрос');
        } finally { busy = false; save.disabled = false; }
    });
})();
