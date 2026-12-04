(function () {
    "use strict";
    const permissions = {
        download: document.body.dataset.canDownload === "true",
        upload: document.body.dataset.canUpload === "true",
        delete: document.body.dataset.canDelete === "true"
    };

    const filesPanel = document.getElementById("filesPanel");
    const fileInput = document.getElementById("fileInput");
    const uploadButton = document.getElementById("uploadBtn");
    const uploadPanel = document.getElementById("uploadPanel");
    const uploadColumn = document.getElementById("uploadColumn");
    const uploadStatus = document.getElementById("uploadStatus");
    const deleteDialog = document.getElementById("deleteDialog");
    const deleteDialogMessage = document.getElementById("deleteDialogMessage");
    const recentWindowMs = 60 * 60 * 1000;
    const naturalCollator = new Intl.Collator("ru", {numeric: true, sensitivity: "base"});
    let uploadPositionFrame = 0;
    let uploadAnimationFrame = 0;
    let uploadCurrentShift = 0;
    let uploadTargetShift = 0;
    let recentExpiryTimer = 0;
    let listRequestRevision = 0;
    let listRenderRevision = 0;
    let loadedFiles = [];
    let deletionPending = false;
    let uploadPending = false;
    const uploadSpinner = uploadButton.querySelector('.upload-spinner');
    const uploadFrames = ['⠙', '⠸', '⠴', '⠦', '⠇', '⠋'];
    const uploadFrameDuration = 130;
    const actionIcons = {
        download: '<path d="M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4"/>',
        trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>'
    };
    const iconMarkup = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${actionIcons[name]}</svg>`;

    function requestFailure(result, fallback) {
        const message = typeof result?.error === 'string' && /[А-Яа-яЁё]/.test(result.error) ? result.error : fallback;
        const error = new Error(message);
        error.sessionNotice = result?.code === 'csrf_failed';
        return error;
    }

    function setUploadStatus(message, state = "") {
        if (state === 'error' || state === 'success') {
            uploadStatus.textContent = 'Перетащите файл в эту область';
            window.ShareNotice.show(message, state === 'error');
            return;
        }
        uploadStatus.textContent = message;
    }

    function formatSize(bytes) {
        const safe = Math.max(0, Number(bytes) || 0);
        if (safe < 1024) return `${safe} B`;
        const units = ["KB", "MB", "GB", "TB"];
        let value = safe;
        let unit = "B";
        for (const nextUnit of units) {
            value /= 1024;
            unit = nextUnit;
            if (value < 1024) break;
        }
        const precision = value >= 100 ? 0 : value >= 10 ? 1 : 2;
        return `${value.toFixed(precision)} ${unit}`;
    }

    function fileIcon(file) {
        return window.ShareFileTypes.describe(file).icon;
    }

    function fileType(file) {
        return window.ShareFileTypes.describe(file).type;
    }

    function fileCategory(file) {
        return window.ShareFileTypes.describe(file).category;
    }

    function isRecentFile(file, now = Date.now()) {
        if (file.is_dir) return false;
        const uploadedAt = Number(file.uploaded_at) * 1000;
        const recentUntil = Number(file.recent_until || 0) * 1000
            || uploadedAt + recentWindowMs;
        return file.is_recent !== false
            && uploadedAt > 0
            && uploadedAt <= now
            && now < recentUntil;
    }

    function sortFileGroups(files) {
        const now = Date.now();
        const recent = [];
        const remaining = [];

        files.forEach(file => {
            (isRecentFile(file, now) ? recent : remaining).push(file);
        });

        recent.sort((left, right) => {
            const timeDifference = Number(right.uploaded_at) - Number(left.uploaded_at);
            return timeDifference || naturalCollator.compare(left.name, right.name);
        });

        remaining.sort((left, right) => {
            const categoryDifference = fileCategory(left) - fileCategory(right);
            return categoryDifference || naturalCollator.compare(left.name, right.name);
        });

        return {recent, remaining};
    }

    function makeIconButton(className, label, icon) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `ui-button ${className}`.trim();
        button.setAttribute("aria-label", label);
        button.title = label;
        button.innerHTML = iconMarkup(icon);
        return button;
    }

    function createFileRow(file, isRecent = false) {
        const row = document.createElement("article");
        row.className = `file-row${isRecent ? " is-recent" : ""}`;

        const icon = document.createElement("span");
        icon.className = "file-icon";
        icon.setAttribute("aria-hidden", "true");
        const iconImage = document.createElement("img");
        iconImage.src = `/static/icons/windows/${fileIcon(file)}`;
        iconImage.alt = "";
        iconImage.draggable = false;
        icon.appendChild(iconImage);

        const copy = document.createElement("div");
        copy.className = "file-copy";

        const name = document.createElement("div");
        name.className = "file-name";
        name.textContent = file.name;

        const meta = document.createElement("div");
        meta.className = "file-meta";
        meta.textContent = `${fileType(file)} · ${formatSize(file.size)}`;

        const actions = document.createElement("div");
        actions.className = "file-actions";

        const download = document.createElement("a");
        download.className = "ui-button";
        download.href = `/download/${encodeURIComponent(file.name)}`;
        download.setAttribute("aria-label", `Скачать ${file.name}`);
        download.title = `Скачать ${file.name}`;
        download.innerHTML = iconMarkup('download');
        window.ShareDownloads.bind(download, file.is_dir ? `${file.name}.zip` : file.name);

        const remove = makeIconButton("delete-button", `Удалить ${file.name}`, 'trash');
        remove.addEventListener("click", () => deleteFile(file.name));

        copy.append(name, meta);
        if (permissions.download) actions.append(download);
        if (permissions.delete) actions.append(remove);
        row.append(icon, copy, actions);
        return row;
    }

    function createGroupHeading(label, isRecent = false) {
        const heading = document.createElement("div");
        heading.className = `file-group-heading${isRecent ? " is-recent" : ""}`;

        const title = document.createElement("span");
        title.textContent = label;

        heading.append(title);
        return heading;
    }

    function scheduleRecentExpiry(files) {
        window.clearTimeout(recentExpiryTimer);
        const now = Date.now();
        const delays = files
            .filter(file => isRecentFile(file, now))
            .map(file => {
                const uploadedAt = Number(file.uploaded_at) * 1000;
                const recentUntil = Number(file.recent_until || 0) * 1000
                    || uploadedAt + recentWindowMs;
                return recentUntil - now;
            })
            .filter(delay => delay > 0);

        if (!delays.length) return;
        recentExpiryTimer = window.setTimeout(
            () => renderFileList(loadedFiles),
            Math.min(...delays) + 50
        );
    }

    function renderFileList(files) {
        const {recent, remaining} = sortFileGroups(files);
        const revision = ++listRenderRevision;
        const total = recent.length + remaining.length;
        let index = 0;
        filesPanel.setAttribute('aria-busy', 'true');
        filesPanel.replaceChildren();
        scheduleRecentExpiry(files);

        async function renderNextFile() {
            if (revision !== listRenderRevision) return;
            const isRecent = index < recent.length;
            const file = isRecent ? recent[index] : remaining[index - recent.length];
            const row = createFileRow(file, isRecent);
            const image = row.querySelector('.file-icon img');
            await image.decode().catch(() => image.remove());
            if (revision !== listRenderRevision) return;

            if (recent.length && index === 0) {
                filesPanel.append(createGroupHeading("ЗАГРУЖЕНО ЗА ПОСЛЕДНИЙ ЧАС", true));
            } else if (recent.length && index === recent.length) {
                filesPanel.append(createGroupHeading("ОСТАЛЬНОЕ"));
            }
            filesPanel.append(row);
            scheduleUploadPanelPosition();
            index++;
            if (index < total) window.requestAnimationFrame(renderNextFile);
            else filesPanel.removeAttribute('aria-busy');
        }

        void renderNextFile();
    }

    function renderMessage(message) {
        ++listRenderRevision;
        filesPanel.removeAttribute('aria-busy');
        const state = document.createElement("div");
        state.className = 'empty-state';
        state.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/></svg><strong></strong>';
        state.querySelector('strong').textContent = message;
        filesPanel.replaceChildren(state);
    }

    function renderUploadPanelShift(value) {
        uploadCurrentShift = Math.max(0, value);
        uploadPanel.style.setProperty("--upload-panel-shift", `${uploadCurrentShift}px`);
    }

    function animateUploadPanelShift() {
        uploadAnimationFrame = 0;
        const distance = uploadTargetShift - uploadCurrentShift;
        if (Math.abs(distance) < .25) {
            renderUploadPanelShift(uploadTargetShift);
            return;
        }

        renderUploadPanelShift(uploadCurrentShift + distance * .22);
        uploadAnimationFrame = window.requestAnimationFrame(animateUploadPanelShift);
    }

    function setUploadPanelShift(target, hardLimit) {
        uploadTargetShift = Math.min(Math.max(0, target), hardLimit);
        if (uploadCurrentShift > hardLimit) {
            renderUploadPanelShift(hardLimit);
        }
        if (!uploadAnimationFrame) {
            uploadAnimationFrame = window.requestAnimationFrame(animateUploadPanelShift);
        }
    }

    function resetUploadPanelShift() {
        if (uploadAnimationFrame) {
            window.cancelAnimationFrame(uploadAnimationFrame);
            uploadAnimationFrame = 0;
        }
        uploadTargetShift = 0;
        renderUploadPanelShift(0);
    }

    function updateUploadPanelPosition() {
        uploadPositionFrame = 0;
        if (!permissions.upload) return;
        if (window.matchMedia("(max-width: 800px)").matches) {
            resetUploadPanelShift();
            return;
        }

        const firstRow = filesPanel.querySelector(".file-row");
        const lastRow = filesPanel.querySelector(".file-row:last-child");
        if (!firstRow || !lastRow) {
            resetUploadPanelShift();
            return;
        }

        const rootStyle = getComputedStyle(document.documentElement);
        const headerHeight = parseFloat(rootStyle.getPropertyValue("--project-header-height")) || 48;
        const topGap = 28;
        const bottomGap = 28;
        const scroll = window.scrollY;
        // Заголовок остаётся в потоке документа. Только область загрузки следует за окном,
        // поэтому учитываем прокрутку перед добавлением плавного смещения.
        const naturalPanelTop = uploadPanel.getBoundingClientRect().top + scroll - uploadCurrentShift;
        const columnTop = uploadColumn.getBoundingClientRect().top + scroll;
        const panelTop = headerHeight + topGap + naturalPanelTop - columnTop;
        const firstRowBottom = firstRow.getBoundingClientRect().bottom + window.scrollY;
        const startScroll = firstRowBottom - headerHeight;
        const maxViewportShift = Math.max(
            0,
            window.innerHeight - bottomGap - uploadPanel.offsetHeight - panelTop
        );
        const maxDocumentShift = Math.max(
            0,
            lastRow.getBoundingClientRect().bottom + scroll - naturalPanelTop - uploadPanel.offsetHeight
        );
        const drift = Math.min(maxViewportShift, Math.max(0, scroll - startScroll));
        const shift = scroll + panelTop - naturalPanelTop + drift;
        setUploadPanelShift(shift, maxDocumentShift);
    }

    function scheduleUploadPanelPosition() {
        if (uploadPositionFrame) return;
        uploadPositionFrame = window.requestAnimationFrame(updateUploadPanelPosition);
    }

    function confirmDelete(name, skipTrash) {
        const previousFocus = document.activeElement;
        deleteDialogMessage.textContent = skipTrash
            ? `Удалить «${name}» безвозвратно? Корзина отключена.`
            : `Переместить «${name}» в корзину ShareLAN?`;
        deleteDialog.returnValue = "cancel";
        deleteDialog.showModal();
        return new Promise(resolve => {
            deleteDialog.addEventListener(
                "close",
                () => {
                    if (previousFocus?.isConnected) previousFocus.focus();
                    resolve(deleteDialog.returnValue === "confirm");
                },
                {once: true}
            );
        });
    }

    async function loadFiles(retry = false) {
        const revision = ++listRequestRevision;
        if (retry) window.ShareNotice.clear();
        try {
            const response = await fetch('/api/files', {cache: "no-store"});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const files = await response.json();
            if (!Array.isArray(files)) throw new Error("Invalid file list");
            if (revision !== listRequestRevision) return;

            if (!files.length) {
                loadedFiles = [];
                window.clearTimeout(recentExpiryTimer);
                renderMessage("Хранилище пусто");
                return;
            }

            loadedFiles = files.map(file => ({...file}));
            renderFileList(loadedFiles);
        } catch (error) {
            if (revision !== listRequestRevision) return;
            console.error("ShareLAN file list error", error);
            if (!loadedFiles.length) renderMessage("Список файлов недоступен");
            window.ShareNotice.show('Не удалось загрузить список файлов. Нажмите, чтобы повторить.', true, () => loadFiles(true));
        } finally {
            scheduleUploadPanelPosition();
        }
    }

    async function deleteFile(name) {
        if (!permissions.delete || deletionPending) return;
        deletionPending = true;
        try {
            const policyResponse = await fetch('/api/delete-policy', {cache: 'no-store'});
            const policy = await policyResponse.json().catch(() => ({}));
            if (!policyResponse.ok || typeof policy.skip_trash !== 'boolean') {
                throw requestFailure(policy, 'Не удалось проверить режим удаления. Повторите действие.');
            }
            if (!await confirmDelete(name, policy.skip_trash)) return;
            const response = await fetch("/api/delete", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({name, skip_trash: policy.skip_trash})
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || !result.success) throw requestFailure(result, "Не удалось удалить файл");
            setUploadStatus(policy.skip_trash ? 'Удалено без корзины' : 'Перемещено в корзину', "success");
            await loadFiles();
        } catch (error) {
            console.error("ShareLAN delete error", error);
            if (!error.sessionNotice) setUploadStatus(error instanceof TypeError ? 'Не удалось связаться с сервером. Повторите действие.' : error.message || 'Не удалось удалить файл', 'error');
        } finally {
            deletionPending = false;
        }
    }

    async function uploadFiles(files, {clipboardText = false} = {}) {
        files = Array.from(files || []);
        if (!permissions.upload || !files.length) return;
        if (uploadPending) {
            window.ShareNotice.show('Дождитесь завершения загрузки');
            return;
        }
        uploadPending = true;
        uploadButton.disabled = true;
        uploadButton.setAttribute('aria-busy', 'true');
        let frame = 0;
        let uploaded = 0;
        uploadSpinner.textContent = uploadFrames[frame];
        uploadSpinner.hidden = false;
        const spinnerTimer = window.setInterval(() => {
            frame = (frame + 1) % uploadFrames.length;
            uploadSpinner.textContent = uploadFrames[frame];
        }, uploadFrameDuration);
        const minimumAnimation = new Promise(resolve => {
            window.setTimeout(resolve, uploadFrames.length * uploadFrameDuration);
        });
        window.ShareNotice.clear();
        try {
            for (const file of files) {
                const form = new FormData();
                form.append('file', file);
                if (clipboardText) form.append('clipboard_text', '1');
                setUploadStatus(`Загрузка: ${file.name}`);
                const response = await fetch('/api/upload', {method: 'POST', body: form});
                const result = await response.json().catch(() => ({}));
                if (!response.ok || !result.success) throw requestFailure(result, 'Не удалось загрузить файл');
                uploaded += 1;
            }
            setUploadStatus(files.length === 1 ? 'Файл загружен' : 'Файлы загружены', 'success');
        } catch (error) {
            console.error("ShareLAN upload error", error);
            uploadStatus.textContent = 'Перетащите файл в эту область';
            if (!error.sessionNotice) setUploadStatus(error instanceof TypeError ? 'Не удалось связаться с сервером. Повторите загрузку.' : error.message || 'Не удалось загрузить файл', 'error');
        } finally {
            if (uploaded) await loadFiles();
            await minimumAnimation;
            window.clearInterval(spinnerTimer);
            uploadSpinner.hidden = true;
            uploadSpinner.textContent = '';
            uploadButton.removeAttribute('aria-busy');
            uploadButton.disabled = false;
            uploadPending = false;
            fileInput.value = "";
        }
    }

    uploadButton.addEventListener("click", () => { if (permissions.upload) fileInput.click(); });
    fileInput.addEventListener("change", event => uploadFiles(event.target.files));
    window.addEventListener("scroll", updateUploadPanelPosition, {passive: true});
    window.addEventListener("resize", scheduleUploadPanelPosition);

    uploadPanel.addEventListener("dragover", event => {
        event.preventDefault();
        if (!permissions.upload) return;
        uploadPanel.classList.add("drag-over");
    });
    uploadPanel.addEventListener("dragleave", event => {
        if (!uploadPanel.contains(event.relatedTarget)) {
            uploadPanel.classList.remove("drag-over");
        }
    });
    uploadPanel.addEventListener("drop", event => {
        event.preventDefault();
        uploadPanel.classList.remove("drag-over");
        uploadFiles(event.dataTransfer.files);
    });

    document.getElementById('deleteDialogClose').addEventListener('click', () => deleteDialog.close('cancel'));

    window.ShareClipboard.init({
        canUpload: permissions.upload,
        blocked: () => Boolean(document.querySelector('dialog[open], #csrf-notice')),
        upload: uploadFiles
    });
    window.addEventListener('pageshow', event => {
        if (event.persisted) loadFiles(true);
    });
    loadFiles();
})();
