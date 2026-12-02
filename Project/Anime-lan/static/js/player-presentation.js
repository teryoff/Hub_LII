"use strict";

window.createVideoPresentation = ({wrapper, video, watchView, showControls, moveMedia, onKeyDown, resetFullscreen}) => {
    const slot = wrapper.parentElement;
    const videoNext = video.nextSibling;
    const placeholder = slot.querySelector(".player-detached-placeholder");
    const settings = wrapper.querySelector("#videoSettings");
    const settingsButton = wrapper.querySelector("#videoSettingsToggle");
    const settingsMain = wrapper.querySelector("#videoSettingsMain");
    const audioButton = wrapper.querySelector("#audioTracks");
    const audioMenu = wrapper.querySelector("#videoAudioMenu");
    const audioBack = wrapper.querySelector("#videoAudioBack");
    const wideButton = wrapper.querySelector("#videoWide");
    const detachButton = wrapper.querySelector("#videoDetach");
    let detached = null;
    let pending = false;
    let generation = 0;

    function setAudioMenu(open) {
        audioMenu.hidden = !open;
        settingsMain.hidden = open;
        audioButton.setAttribute("aria-expanded", String(open));
    }

    function setSettings(open) {
        setAudioMenu(false);
        settings.hidden = !open;
        settingsButton.setAttribute("aria-expanded", String(open));
        showControls();
    }

    settingsButton.addEventListener("click", () => {
        const open = settings.hidden;
        setSettings(open);
        if (open && settingsButton.matches(":focus-visible")) settings.querySelector("button:enabled")?.focus();
    });
    audioButton.addEventListener("click", () => {
        setAudioMenu(true);
        audioBack.focus();
    });
    audioBack.addEventListener("click", () => {
        setAudioMenu(false);
        audioButton.focus();
    });

    function dismissSettings(event) {
        if (!settings.hidden && !settings.contains(event.target) && !settingsButton.contains(event.target)) {
            setSettings(false);
        }
    }

    document.addEventListener("pointerdown", dismissSettings);
    wideButton.addEventListener("click", () => {
        const active = watchView.classList.toggle("is-wide");
        wideButton.setAttribute("aria-pressed", String(active));
        wideButton.title = active ? "Обычный режим" : "Широкий режим";
        showControls();
    });

    function setDetached(active) {
        placeholder.hidden = !active;
        detachButton.setAttribute("aria-pressed", String(active));
        const label = active ? "Вернуть плеер" : "Открепить окно";
        detachButton.title = label;
        detachButton.setAttribute("aria-label", label);
        document.dispatchEvent(new CustomEvent("video-presentation-change", {detail: active ? wrapper : null}));
    }

    function attach(state, resume) {
        if (detached !== state) return;
        detached = null;
        moveMedia(() => {
            slot.insertBefore(wrapper, placeholder);
            if (state.surface) {
                wrapper.insertBefore(video, videoNext);
                video.classList.remove("video-popup-source");
                state.surface.srcObject.getTracks().forEach(track => track.stop());
                state.surface.srcObject = null;
                state.surface.remove();
            }
        }, {native:state.native || Boolean(state.surface), resume});
        setDetached(false);
        setSettings(false);
    }

    function close({resume = false} = {}) {
        ++generation;
        if (!detached) return;
        const state = detached;
        attach(state, resume);
        state.popup.close();
    }

    function mirrorVideo(doc, state) {
        const stream = video.captureStream();
        const surface = doc.createElement("video");
        surface.className = "video-popup-surface";
        surface.autoplay = true;
        surface.muted = true;
        surface.playsInline = true;
        surface.setAttribute("aria-hidden", "true");
        surface.srcObject = stream;
        state.surface = surface;
        // Исходное окно сохраняет декодирование, звук и отсчёт позиции воспроизведения.
        video.classList.add("video-popup-source");
        document.body.append(video);
        wrapper.insertBefore(surface, videoNext);
    }

    async function detach() {
        if (detached) {
            close({resume:true});
            return;
        }
        if (pending) return;
        pending = true;
        const request = ++generation;
        const native = typeof window.documentPictureInPicture?.requestWindow === "function";
        const ratio = video.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : 16 / 9;
        const width = Math.max(280, Math.min(640, Math.round(480 * ratio)));
        const height = Math.max(200, Math.min(540, Math.round(width / ratio)));
        let popup;
        try {
            popup = native
                ? await window.documentPictureInPicture.requestWindow({width, height})
                : window.open("about:blank", "_blank", `popup,width=${width},height=${height}`);
            if (!popup) throw new Error("Window blocked");
            if (request !== generation || !watchView.classList.contains("is-open")) {
                popup.close();
                return;
            }
            const state = {popup, native};
            const doc = popup.document;
            doc.title = "Видеоплеер";
            doc.documentElement.lang = "ru";
            const base = doc.createElement("base");
            base.href = document.baseURI;
            doc.head.append(base);
            for (const style of document.querySelectorAll('link[rel="stylesheet"]')) {
                const copy = doc.createElement("link");
                copy.rel = "stylesheet";
                copy.href = style.href;
                doc.head.append(copy);
            }
            doc.body.classList.add("video-detached-window");
            const viewport = doc.createElement("meta");
            viewport.name = "viewport";
            viewport.content = "width=device-width, initial-scale=1";
            doc.head.append(viewport);
            popup.addEventListener("pagehide", () => attach(state, true), {once:true});
            doc.addEventListener("pointerdown", dismissSettings);
            doc.addEventListener("keydown", onKeyDown);
            resetFullscreen();
            setSettings(false);
            detached = state;
            const mirror = !native && typeof video.captureStream === "function";
            if (native && video.paused) video.play().catch(() => {});
            moveMedia(() => {
                if (mirror) mirrorVideo(doc, state);
                doc.body.append(wrapper);
            }, {native:native || mirror, resume:true, startPlayback:true});
            setDetached(true);
            showControls();
        } catch {
            if (detached && detached.popup === popup) close({resume:true});
            else popup?.close();
            ProjectNotice.error("Не удалось открепить плеер", {key:"video-detach"});
        } finally {
            pending = false;
        }
    }

    detachButton.addEventListener("click", detach);
    window.addEventListener("pagehide", () => close());

    return {
        close,
        get detached() { return Boolean(detached); },
        dismissSettings() {
            if (settings.hidden) return false;
            if (!audioMenu.hidden) {
                audioBack.click();
                return true;
            }
            setSettings(false);
            settingsButton.focus();
            return true;
        }
    };
};
