"use strict";

window.createAudioTrackControl = function ({video, button, optionsList, replaceSource}) {
    let generation = 0;
    let selection = 0;
    let controller = new AbortController();
    let source = null;
    let tracks = [];
    let selected = -1;
    let pendingSelection = null;
    let selectionTimer = null;
    let preparation = null;
    const selectionDelay = 2500;
    function showPreparation(message) {
        if (message && !video.closest("[hidden]")) {
            ProjectNotice.show(message, {key: "video-audio-progress", kind: "status", passive: true});
        } else {
            ProjectNotice.clear("video-audio-progress");
        }
    }
    function showError(message) {
        showPreparation("");
        window.VideoErrorNotice.show("audio", message);
    }
    let originalUrl = "";
    let preferOriginal = false;
    try { preferOriginal = localStorage.getItem("lan-video-audio-mode") === "off"; } catch {}
    let preferredLanguage = "";
    try { preferredLanguage = localStorage.getItem("lan-video-audio-language") || ""; } catch {}
    const languageNames = {rus: "Русский", ru: "Русский", eng: "English", en: "English", jpn: "日本語", ja: "日本語", und: "Без указания языка"};

    function languageName(track) {
        const language = String(track.language || "und").toLowerCase().split(/[-_]/)[0];
        return languageNames[language] || language;
    }

    function renderOptions() {
        optionsList.replaceChildren();
        if (button.disabled) return;
        const add = (index, label) => {
            const option = optionsList.ownerDocument.createElement("button");
            option.type = "button";
            option.className = "video-audio-option";
            option.dataset.trackIndex = String(index);
            option.textContent = label;
            option.setAttribute("aria-label", label);
            optionsList.append(option);
        };
        tracks.forEach((track, position) => {
            const name = languageName(track) + (track.title ? " · " + track.title : "");
            add(track.index, (position + 1) + ". " + name);
        });
        add(-2, "Исходное видео");
    }

    function render() {
        const displayed = pendingSelection ?? selected;
        const position = tracks.findIndex(track => track.index === displayed);
        const track = tracks[position];
        if (displayed === -2) {
            button.textContent = "Исходная";
            button.title = "Исходное видео без обработки звука";
        } else if (!track) {
            button.textContent = "--";
            button.title = "Аудиодорожки";
        } else {
            button.textContent = languageName(track);
            button.title = "Аудиодорожка " + (position + 1) + "/" + tracks.length + ": " +
                languageName(track) + (track.title ? " · " + track.title : "");
        }
        button.setAttribute("aria-label", button.title);
        for (const option of optionsList.children) {
            const index = Number(option.dataset.trackIndex);
            option.setAttribute("aria-pressed", String(index === selected));
            option.classList.toggle("is-pending", index === pendingSelection);
        }
    }
    async function api(endpoint, method = "GET", extra = {}) {
        const params = new URLSearchParams({...source, ...extra});
        const response = await fetch(endpoint + "?" + params, {method, signal: controller.signal});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Не удалось прочитать аудиодорожки");
        return data;
    }
    function releasePreparation() {
        const pending = preparation;
        preparation = null;
        if (!pending) return Promise.resolve();
        // Работает отдельно от отменённого запроса выбора, в том числе при событии pagehide.
        return fetch("/api/audio-rendition/cancel", {
            method: "POST", keepalive: true,
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({request_id: pending.id})
        }).then(response => {
            if (!response.ok) throw new Error("Не удалось остановить подготовку на сервере");
        });
    }
    function supported(track) {
        const codecs = {aac: "mp4a.40.2", mp3: "mp3", ac3: "ac-3", eac3: "ec-3", opus: "opus", vorbis: "vorbis", flac: "flac"};
        const codec = codecs[track.codec];
        if (!codec) return false;
        const container = ["opus", "vorbis"].includes(track.codec) ? "audio/webm" : "audio/mp4";
        return Boolean(video.canPlayType(container + '; codecs="' + codec + '"'));
    }
    async function choose(track) {
        window.VideoErrorNotice.clear("audio");
        const run = generation;
        const choice = ++selection;
        const active = () => run === generation && choice === selection;
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
            byte => byte.toString(16).padStart(2, "0")).join("");
        const pending = {id};
        preparation = pending;
        const params = {track: track.index, request_id: id};
        button.setAttribute("aria-busy", "true");
        showPreparation("Подготовка аудиодорожки…");
        try {
            let state = await api("/api/audio-rendition", "POST", params);
            const deadline = Date.now() + 31 * 60 * 1000;
            while (active() && !["ready", "error", "cancelled"].includes(state.state)) {
                if (Date.now() > deadline) throw new Error("Истекло время подготовки аудиодорожки");
                showPreparation(state.state === "busy" ? "Ожидание обработки другой дорожки…" : "Подготовка аудиодорожки…");
                await new Promise(resolve => setTimeout(resolve, 1000));
                if (!active()) return;
                state = await api("/api/audio-rendition", state.state === "busy" || state.state === "missing" ? "POST" : "GET", params);
            }
            if (!active()) return;
            if (state.state === "error") throw new Error(state.error);
            if (state.state === "cancelled") throw new Error("Подготовка аудиодорожки отменена");
            if (preparation === pending) preparation = null;
            selected = track.index;
            preferOriginal = false;
            try { localStorage.setItem("lan-video-audio-mode", "converted"); } catch {}
            preferredLanguage = track.language;
            try { localStorage.setItem("lan-video-audio-language", preferredLanguage); } catch {}
            replaceSource(state.url);
            showPreparation("");
            render();
        } catch (error) {
            if (active() && error.name !== "AbortError") showError(error.message);
        } finally {
            if (preparation === pending) releasePreparation().catch(() => {});
            if (active()) {
                showPreparation("");
                button.removeAttribute("aria-busy");
                button.disabled = false;
                pendingSelection = null;
                render();
            }
        }
    }
    function useOriginal() {
        window.VideoErrorNotice.clear("audio");
        clearTimeout(selectionTimer);
        selectionTimer = null;
        const stopped = releasePreparation();
        selection++;
        controller.abort();
        controller = new AbortController();
        selected = -2;
        pendingSelection = null;
        preferOriginal = true;
        try { localStorage.setItem("lan-video-audio-mode", "off"); } catch {}
        showPreparation("");
        button.removeAttribute("aria-busy");
        replaceSource(originalUrl);
        render();
        const run = generation, choice = selection;
        stopped.catch(error => {
            if (run === generation && choice === selection) showError(error.message);
        });
    }
    function scheduleSelection(track) {
        clearTimeout(selectionTimer);
        releasePreparation().catch(() => {});
        selection++;
        controller.abort();
        controller = new AbortController();
        pendingSelection = track.index;
        button.setAttribute("aria-busy", "true");
        showPreparation("Ожидание выбора аудиодорожки…");
        render();
        selectionTimer = setTimeout(() => {
            selectionTimer = null;
            choose(track);
        }, selectionDelay);
    }
    function reset() {
        window.VideoErrorNotice.clear("audio");
        releasePreparation().catch(() => {});
        clearTimeout(selectionTimer);
        selectionTimer = null;
        pendingSelection = null;
        generation++;
        selection++;
        controller.abort();
        controller = new AbortController();
        source = null;
        tracks = [];
        selected = -1;
        originalUrl = "";
        button.disabled = true;
        button.removeAttribute("aria-busy");
        button.title = "Аудиодорожки";
        button.setAttribute("aria-label", button.title);
        showPreparation("");
        renderOptions();
        render();
    }
    async function load(folder, episode, nativeUrl) {
        reset();
        originalUrl = nativeUrl;
        source = {folder, episode};
        if (preferOriginal) { selected = -2; render(); }
        const run = generation;
        try {
            const result = await api("/api/audio-tracks");
            if (run !== generation) return;
            tracks = result.tracks;
            button.disabled = tracks.length === 0 || !result.available;
            selected = preferOriginal ? -2 : (tracks.find(track => track.default)?.index ?? tracks[0]?.index ?? -1);
            renderOptions();
            render();
            if (!tracks.length) {
                button.title = "В файле нет аудиодорожек";
                return;
            }
            if (!result.available) {
                button.title = "Для переключения дорожек нужен FFmpeg на сервере";
                showError(button.title);
                return;
            }
            if (preferOriginal) return;
            const desired = tracks.find(track => preferredLanguage && track.language === preferredLanguage) || tracks.find(track => track.index === selected);
            if (result.available && desired && (desired.index !== selected || !supported(desired))) scheduleSelection(desired);
        } catch (error) {
            if (run === generation && error.name !== "AbortError") {
                showError(error.message);
                button.title = "Не удалось загрузить аудиодорожки";
            }
        }
    }
    optionsList.addEventListener("click", event => {
        const option = event.target.closest("[data-track-index]");
        if (!option || button.disabled) return;
        const index = Number(option.dataset.trackIndex);
        if (index === (pendingSelection ?? selected)) return;
        if (index === -2) {
            useOriginal();
            return;
        }
        const track = tracks.find(item => item.index === index);
        if (track) scheduleSelection(track);
    });
    window.addEventListener("pagehide", reset);
    return {load, reset};
};
