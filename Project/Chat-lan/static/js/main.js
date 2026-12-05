(() => {
    const get = id => document.getElementById(id);
    const list = get('chatList');
    const model = get('modelSelect');
    const input = get('prompt');
    const scroll = get('dialogScroll');
    const messages = get('messages');
    const older = get('olderMessages');
    const empty = get('emptyState');
    const status = get('chatStatus');
    const stopButton = get('stop');
    const sendButton = get('send');
    const deleteButton = get('deleteChat');
    const picker = get('textFiles');
    const pending = get('pendingFiles');
    let files = [];
    let savedChats = [];
    let defaultModel = '';
    let chat = null;
    let turn = null;
    let opening = false;
    let restorePending = false;

    const busy = () => !!turn || opening;

    function updateControls() {
        const blocked = busy();
        sendButton.disabled = blocked || !(input.value.trim() || files.length) || !model.value;
        sendButton.hidden = !!turn;
        stopButton.hidden = !turn;
        model.disabled = blocked || !model.value;
        get('newChat').disabled = blocked;
        deleteButton.disabled = blocked;
        deleteButton.hidden = !chat;
        older.disabled = blocked;
        get('attach').disabled = blocked;
        for (const button of pending.querySelectorAll('button')) button.disabled = blocked;
        for (const button of list.children) button.disabled = blocked;
    }

    function notice(message) {
        window.ProjectNotice.show(message, {duration: 3000});
    }

    async function request(path, options) {
        const response = await fetch(path, options);
        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.error || 'Запрос не выполнен.');
        }
        return response;
    }

    function markChat(id, title, mode = 'push') {
        chat = id;
        get('chatTitle').textContent = title || 'НОВЫЙ ДИАЛОГ';
        const url = id ? '/?' + new URLSearchParams({chat:id}) : '/';
        if (mode && !restorePending && url !== location.pathname + location.search) history[mode + 'State'](null, '', url);
        for (const item of list.children) item.setAttribute('aria-current', String(item.dataset.chat === id));
    }

    function drawList() {
        list.replaceChildren();
        for (const item of savedChats) {
            const button = document.createElement('button');
            button.className = 'chat-item';
            button.type = 'button';
            button.dataset.chat = item.id;
            button.setAttribute('aria-current', String(item.id === chat));
            button.textContent = item.title;
            button.title = item.title;
            button.addEventListener('click', () => openChat(item.id));
            list.append(button);
        }
        updateControls();
    }

    async function refreshList() {
        const data = await (await request('/api/chats')).json();
        savedChats = data.chats;
        defaultModel = data.default_model;
        const selected = model.value;
        model.replaceChildren(...(data.models.length ? data.models.map(name => new Option(name, name)) : [new Option('Нет моделей', '')]));
        model.value = data.models.includes(selected) ? selected : defaultModel;
        drawList();
    }

    function jumpToEnd() { scroll.scrollTop = scroll.scrollHeight; }

    function drawPendingFiles() {
        pending.replaceChildren();
        for (const file of files) {
            const chip = document.createElement('div');
            chip.className = 'attachment-chip';
            const name = document.createElement('span');
            name.textContent = name.title = file.name;
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'ui-button';
            remove.textContent = '×';
            remove.setAttribute('aria-label', `Убрать файл ${file.name}`);
            remove.addEventListener('click', () => {
                files = files.filter(item => item !== file);
                drawPendingFiles();
            });
            chip.append(name, remove);
            pending.append(chip);
        }
        pending.hidden = !files.length;
        updateControls();
    }

    function addMessage(item, container = messages) {
        const article = document.createElement('article');
        article.className = 'message';
        article.dataset.role = item.role;
        if (item.id) article.dataset.id = item.id;
        const text = document.createElement('div');
        text.className = 'message-text';
        window.renderChatMarkdown(text, item.content);
        const state = document.createElement('div');
        state.className = 'message-state';
        const descriptions = {stopped: 'Остановлено', error: 'Ответ прервался', streaming: 'Отвечает…'};
        state.textContent = descriptions[item.state] || '';
        state.hidden = !state.textContent;
        article.append(text, state);
        container.append(article);
        return text;
    }

    function sidebar(open) {
        get('chatSidebar').toggleAttribute('data-open', open);
        get('sidebarBackdrop').hidden = !open;
        get('sidebarToggle').setAttribute('aria-expanded', String(open));
    }

    function resetChat(mode = 'push') {
        if (busy()) return;
        markChat(null, '', mode);
        input.value = '';
        files = [];
        drawPendingFiles();
        status.textContent = '';
        messages.replaceChildren();
        older.hidden = true;
        empty.hidden = false;
        sidebar(false);
        updateControls();
    }

    async function openChat(id, preserveDraft = false, mode = 'push') {
        if (busy()) return;
        opening = true;
        updateControls();
        try {
            const data = await (await request(`/api/chats/${encodeURIComponent(id)}`)).json();
            markChat(id, data.title, mode);
            if ([...model.options].some(option => option.value === data.model)) model.value = data.model;
            if (!preserveDraft) {
                input.value = '';
                files = [];
                drawPendingFiles();
            }
            status.textContent = '';
            messages.replaceChildren();
            for (const item of data.messages) addMessage(item);
            older.hidden = !data.has_older;
            empty.hidden = !!data.messages.length;
            sidebar(false);
            jumpToEnd();
        } catch (error) {
            notice(error.message);
        } finally {
            opening = false;
            updateControls();
            if (restorePending) void restoreChat();
        }
    }

    async function restoreChat() {
        restorePending = busy();
        if (restorePending) return;
        const id = new URLSearchParams(location.search).get('chat');
        if (id === chat) return;
        if (savedChats.some(item => item.id === id)) await openChat(id, false, null);
        else resetChat(null);
    }

    async function readStream(response, consume) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffered = '';
        try {
            while (true) {
                const {done, value} = await reader.read();
                if (done) break;
                buffered += decoder.decode(value, {stream: true});
                let newline;
                while ((newline = buffered.indexOf('\n')) >= 0) {
                    const line = buffered.slice(0, newline);
                    buffered = buffered.slice(newline + 1);
                    if (line) consume(JSON.parse(line));
                }
            }
        } finally {
            reader.releaseLock();
        }
    }

    get('composer').addEventListener('submit', async event => {
        event.preventDefault();
        const text = input.value;
        if (!(text.trim() || files.length) || busy() || !model.value) return;
        turn = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
        status.textContent = 'Готовлю ответ…';
        stopButton.disabled = true;
        updateControls();
        let answer;
        let answerText = '';
        let renderPending = false;
        let accepted = false;
        let finished = false;
        try {
            const search = get('chatWebSearch');
            const payload = {chat, turn, model: model.value, message: text, web_search: Boolean(search?.checked)};
            if (search) search.checked = false;
            let options = {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)};
            if (files.length) {
                const form = new FormData();
                for (const [key, value] of Object.entries(payload)) form.append(key, value ?? '');
                for (const file of files) form.append('files', file);
                options = {method: 'POST', body: form};
            }
            const response = await request('/api/chats/generate', options);
            await readStream(response, packet => {
                if (packet.event === 'started') {
                    if (!chat) markChat(packet.chat, packet.text.trim().split('\n')[0].slice(0, 70));
                    accepted = true;
                    stopButton.disabled = false;
                    if (input.value === text) input.value = '';
                    files = [];
                    drawPendingFiles();
                    empty.hidden = true;
                    addMessage({role: 'user', content: packet.text});
                    answer = addMessage({role: 'assistant', content: ''});
                    jumpToEnd();
                } else if (packet.event === 'searching') {
                    status.textContent = 'Ищу в интернете…';
                } else if (packet.event === 'delta' && answer) {
                    status.textContent = 'Отвечает…';
                    answerText += packet.text;
                    if (!renderPending) {
                        renderPending = true;
                        requestAnimationFrame(() => {
                            renderPending = false;
                            const follow = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
                            window.renderChatMarkdown(answer, answerText);
                            if (follow) jumpToEnd();
                        });
                    }
                } else if (packet.event === 'error') {
                    finished = true;
                    notice(packet.message);
                } else if (packet.event === 'done') {
                    finished = true;
                }
            });
            if (!finished) notice('Ответ оборвался. Сохранённую часть можно открыть в истории.');
        } catch (error) {
            notice(error.message);
        } finally {
            turn = null;
            status.textContent = '';
            if (restorePending) await restoreChat();
            else if (accepted) await openChat(chat, true, null);
            await refreshList().catch(() => {});
            updateControls();
        }
    });

    stopButton.addEventListener('click', async () => {
        if (!turn) return;
        stopButton.disabled = true;
        status.textContent = 'Остановка…';
        try {
            await request(`/api/chats/stop/${turn}`, {method: 'POST'});
        } catch (error) {
            notice(error.message);
            if (turn) stopButton.disabled = false;
        }
    });

    get('newChat').addEventListener('click', () => resetChat());
    get('attach').addEventListener('click', () => picker.click());
    picker.addEventListener('change', () => {
        const selected = [...files, ...picker.files];
        picker.value = '';
        if (selected.length > 4 || selected.reduce((size, file) => size + file.size, 0) > 24 * 1024) {
            notice('Можно прикрепить до четырёх текстовых файлов общим объёмом до 24 КБ.');
            return;
        }
        files = selected;
        drawPendingFiles();
    });
    get('sidebarToggle').addEventListener('click', () => sidebar(!get('chatSidebar').hasAttribute('data-open')));
    get('sidebarBackdrop').addEventListener('click', () => sidebar(false));
    document.addEventListener('keydown', event => { if (event.key === 'Escape') sidebar(false); });
    input.addEventListener('input', updateControls);
    input.addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && matchMedia('(pointer: fine)').matches) {
            event.preventDefault();
            if (!sendButton.disabled) get('composer').requestSubmit();
        }
    });

    older.addEventListener('click', async () => {
        const before = messages.firstElementChild?.dataset.id;
        if (!before || busy()) return;
        opening = true;
        updateControls();
        try {
            const data = await (await request(`/api/chats/${chat}?before=${before}`)).json();
            const previousHeight = scroll.scrollHeight;
            const page = document.createDocumentFragment();
            for (const item of data.messages) addMessage(item, page);
            messages.prepend(page);
            older.hidden = !data.has_older;
            scroll.scrollTop += scroll.scrollHeight - previousHeight;
        } catch (error) {
            notice(error.message);
        } finally {
            opening = false;
            updateControls();
            if (restorePending) void restoreChat();
        }
    });

    const confirm = get('deleteDialog');
    deleteButton.addEventListener('click', () => { if (chat && !busy()) confirm.showModal(); });
    confirm.addEventListener('close', async () => {
        if (confirm.returnValue !== 'delete' || !chat || busy()) return;
        const removed = chat;
        try {
            await request(`/api/chats/${removed}`, {method: 'DELETE'});
            if (chat === removed) resetChat('replace');
            await refreshList();
        } catch (error) {
            notice(error.message);
        }
    });

    (async () => {
        try {
            await refreshList();
            window.addEventListener('popstate', restoreChat);
            await restoreChat();
            if (!model.value) notice('В папке моделей нет файлов GGUF.');
        } catch (error) {
            notice(error.message);
        }
    })();
})();
