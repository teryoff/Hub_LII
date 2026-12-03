import { downloadUrl, endpoint, fileUrl, requestJson } from "./drive-api.js";
import { createDriveAudioPlayer } from "./drive-audio-player.js?v=20261201-explorer";
import { createTextEditor } from "./drive-text-editor.js?v=20261203-save-label";
import { createElement, formatBytes, formatDate, typeLabel } from "./drive-utils.js";

const SUPPORTED = new Set(["image", "video", "audio", "pdf", "html", "text"]);

function frameFor(data) {
    const frame = document.createElement("iframe");
    frame.src = data.file_url;
    frame.title = data.entry.name;
    frame.sandbox = "allow-scripts allow-forms allow-popups";
    return frame;
}

function assetButton(label, action) {
    const button = createElement("button", "ui-button", label);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
}

export function createPreview({panel, folderTitle, title, subtitle, content, footer, statusTemplate, canDownload}) {
    const workspace = panel.parentElement;
    let request = null, player = null;
    let returnFocus = null, folderScroll = 0;
    function clear() {
        request?.abort();
        request = null;
        player?.destroy();
        player = null;
        content.className = "preview-content";
        content.replaceChildren();
        footer.replaceChildren();
        footer.hidden = false;
    }
    function onStatus(message, error) {
        if (error) ProjectNotice.error(message, {key:"drive-preview"});
    }

    function showPlaceholder(message) {
        const status = statusTemplate.content.firstElementChild.cloneNode(true);
        status.querySelector("strong").textContent = message;
        content.replaceChildren(status);
    }

    function close(restoreFocus = true) {
        if (panel.hidden) return false;
        panel.hidden = true;
        clear();
        if (restoreFocus) {
            workspace.scrollTop = folderScroll;
            const target = returnFocus?.isConnected && returnFocus !== document.body &&
                !returnFocus.closest("[inert]") && returnFocus.getClientRects().length
                ? returnFocus : folderTitle;
            target.focus({preventScroll:true});
        }
        returnFocus = null;
        return true;
    }

    async function open(root, entry) {
        if (panel.hidden) {
            returnFocus = document.activeElement;
            folderScroll = workspace.scrollTop;
        }
        clear();
        const controller = new AbortController();
        request = controller;
        const {signal} = controller;
        const updateMeta = info => {
            title.textContent = info.name;
            subtitle.textContent = [typeLabel(info), Number.isFinite(info.size) ? formatBytes(info.size) : "",
                info.modified ? formatDate(info.modified) : ""].filter(Boolean).join(" · ");
        };
        updateMeta(entry);
        if (canDownload) footer.append(assetButton("СКАЧАТЬ", () => location.assign(downloadUrl(root.id, entry.path))));
        footer.hidden = !footer.childElementCount;
        const supported = SUPPORTED.has(entry.kind);
        showPlaceholder(supported ? "ЗАГРУЗКА ПРЕДПРОСМОТРА" : "ПРЕДПРОСМОТР НЕДОСТУПЕН");
        panel.hidden = false;
        workspace.scrollTop = 0;
        title.focus({preventScroll:true});
        if (!supported) return;
        try {
            const data = await requestJson(endpoint("/api/preview", root.id, entry.path), {signal});
            if (signal.aborted) return;
            updateMeta(data.entry);
            content.replaceChildren();
            if (data.kind !== "audio") {
                footer.prepend(assetButton("ОТКРЫТЬ ОРИГИНАЛ", () => window.open(fileUrl(root.id, entry.path), "_blank", "noopener")));
                footer.hidden = false;
            }
            if (data.kind === "image" || data.kind === "video") {
                const media = document.createElement(data.kind === "image" ? "img" : "video");
                if (data.kind === "image") media.alt = data.entry.name;
                else {
                    media.controls = true;
                    media.playsInline = true;
                    media.preload = "metadata";
                }
                media.src = data.file_url;
                content.append(media);
            } else if (data.kind === "audio") {
                footer.hidden = true;
                const current = await createDriveAudioPlayer({
                    root, entry:data.entry, content, heading:title, subtitle, onStatus, signal,
                });
                if (signal.aborted) current?.destroy();
                else player = current;
            } else if (data.kind === "pdf") {
                content.append(frameFor(data));
            } else if (data.kind === "text" || data.kind === "html") {
                const frame = data.kind === "html" ? frameFor(data) : null;
                const editor = createTextEditor({
                    root, data, onStatus,
                    onSaved(result) {
                        Object.assign(entry, result.entry);
                        if (signal.aborted) return;
                        updateMeta(entry);
                        if (frame) frame.src = data.file_url + "&_=" + Date.now();
                    },
                });
                editor.saveButton.classList.add("ui-button");
                if (frame) {
                    const mode = assetButton("КОД", () => {
                        const showCode = !frame.hidden;
                        frame.hidden = showCode;
                        editor.setVisible(showCode);
                        content.classList.toggle("has-text-editor", showCode);
                        mode.textContent = showCode ? "СТРАНИЦА" : "КОД";
                    });
                    editor.setVisible(false);
                    content.append(frame);
                    footer.prepend(mode);
                } else content.classList.add("has-text-editor");
                content.append(editor.element);
                footer.prepend(editor.bracketBar, editor.saveButton);
            }
        } catch (error) {
            if (signal.aborted) return;
            showPlaceholder(error.message);
            onStatus(error.message, true);
        }
    }
    return {open,close};
}
