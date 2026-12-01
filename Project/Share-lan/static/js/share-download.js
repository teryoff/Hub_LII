(() => {
    'use strict';
    const frames = ['⠙', '⠸', '⠴', '⠦', '⠇', '⠋'];
    const frameDuration = 130;
    const active = new Map();

    function attach(state, button) {
        if (state.buttons.has(button)) return;
        const spinner = document.createElement('span');
        spinner.className = 'download-spinner';
        spinner.setAttribute('aria-hidden', 'true');
        spinner.textContent = frames[state.frame];
        state.buttons.set(button, {spinner, title:button.title});
        button.classList.add('is-downloading');
        button.setAttribute('aria-busy', 'true');
        button.setAttribute('aria-disabled', 'true');
        button.title = 'Скачивание файла';
        button.append(spinner);
    }

    function finish(state) {
        if (active.get(state.key) !== state) return;
        clearInterval(state.animation);
        clearTimeout(state.timeout);
        active.delete(state.key);
        for (const [button, {spinner, title}] of state.buttons) {
            spinner.remove();
            button.classList.remove('is-downloading');
            button.removeAttribute('aria-busy');
            button.removeAttribute('aria-disabled');
            button.title = title;
        }
    }

    function saveFile(blob, filename) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    async function start(button, key, filename) {
        const state = {
            key, buttons:new Map(), frame:0, controller:new AbortController(),
            visibleUntil:performance.now() + frames.length * frameDuration
        };
        active.set(key, state);
        attach(state, button);
        state.animation = setInterval(() => {
            state.frame = (state.frame + 1) % frames.length;
            for (const [node, {spinner}] of state.buttons) {
                if (node.isConnected) spinner.textContent = frames[state.frame];
            }
        }, frameDuration);
        state.timeout = setTimeout(() => state.controller.abort(), 600000);
        try {
            const response = await fetch(key, {signal:state.controller.signal});
            clearTimeout(state.timeout);
            if (!response.ok || !/^attachment\b/i.test(response.headers.get('Content-Disposition') || '')) {
                throw new Error('Download response was not an attachment');
            }
            const file = await response.blob();
            const remaining = state.visibleUntil - performance.now();
            if (remaining > 0) await new Promise(resolve => setTimeout(resolve, remaining));
            if (active.get(key) === state) saveFile(file, filename);
        } catch {
            if (active.get(key) === state) {
                const message = state.controller.signal.aborted
                    ? 'Скачивание долго не начинается. Повторите попытку.'
                    : 'Не удалось скачать файл';
                window.ShareNotice.show(message, true);
            }
        } finally {
            finish(state);
        }
    }

    window.ShareDownloads = {
        bind(button, filename) {
            const key = button.href;
            if (active.has(key)) attach(active.get(key), button);
            button.addEventListener('click', event => {
                if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                if (active.has(key)) {
                    event.preventDefault();
                    return;
                }
                event.preventDefault();
                start(button, key, filename);
            });
        }
    };
    window.addEventListener('pagehide', () => {
        for (const state of active.values()) {
            state.controller.abort();
            finish(state);
        }
    });
})();
