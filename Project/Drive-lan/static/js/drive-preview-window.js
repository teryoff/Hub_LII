import { downloadUrl, endpoint, fileUrl, requestJson } from "./drive-api.js";
import { createDriveAudioPlayer } from "./drive-audio-player.js?v=20261203-track-card";
import { createTextEditor } from "./drive-text-editor.js?v=20261203-save-label";
import { mountDriveVideo } from "./drive-video-player.js";
import { createElement, formatBytes, formatDate, typeLabel } from "./drive-utils.js";

const SUPPORTED = new Set(["image", "video", "audio", "pdf", "html", "text"]);

function frameFor(data) {
    const frame = document.createElement("iframe");
    frame.src = data.file_url;
    frame.title = data.entry.name;
    if (data.kind === "html") frame.sandbox = "allow-scripts allow-forms allow-popups";
    return frame;
}

function assetButton(label, action) {
    const button = createElement("button", "ui-button", label);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
}

export function createPreview({panel, folderTitle, title, subtitle, content, footer, statusTemplate, downloadButton, openOriginal, canDownload}) {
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
        footer.hidden = true;
        downloadButton.hidden = true;
        downloadButton.onclick = null;
        openOriginal.hidden = true;
        openOriginal.onclick = null;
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
            if (canDownload) {
                downloadButton.hidden = false;
                downloadButton.onclick = () => location.assign(downloadUrl(root.id, info.path));
            }
        };
        updateMeta(entry);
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
                openOriginal.hidden = false;
                openOriginal.onclick = () => window.open(fileUrl(root.id, entry.path), "_blank", "noopener");
            }
            if (data.kind === "image") {
                const image = document.createElement("img");
                image.alt = data.entry.name;
                image.src = data.file_url;
                content.append(image);
            } else if (data.kind === "video") {
                mountDriveVideo({content, src:data.file_url, signal, onStatus});
            } else if (data.kind === "audio") {
                const current = await createDriveAudioPlayer({
                    root, entry:data.entry, content, onTrackChange:updateMeta, onStatus, signal,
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
                footer.hidden = ![...footer.children].some(child => !child.hidden);
            }
        } catch (error) {
            if (signal.aborted) return;
            showPlaceholder(error.message);
            onStatus(error.message, true);
        }
    }
    return {open,close};
}
