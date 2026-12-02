"use strict";

window.createVideoOrientationFullscreen = ({wrapper, isWatching, setPseudoFullscreen}) => {
    const landscapeTouch = window.matchMedia("(orientation: landscape) and (hover: none) and (pointer: coarse)");
    let owner = "", pending = false, suppressed = false, wasNative = false;
    const nativeElement = () => document.fullscreenElement || document.webkitFullscreenElement;
    function exitNative() {
        if (nativeElement() !== wrapper) return;
        const exit = document.exitFullscreen || document.webkitExitFullscreen;
        try { const result = exit?.call(document); result?.catch?.(() => {}); } catch {}
    }
    function close() {
        owner = "";
        setPseudoFullscreen(false);
        exitNative();
    }
    function enter() {
        // Браузер может запретить поворот. Сразу подготавливаем полноразмерный режим страницы.
        setPseudoFullscreen(true);
        const request = wrapper.requestFullscreen || wrapper.webkitRequestFullscreen;
        if (!request) return;
        pending = true;
        const settled = () => {
            pending = false;
            if (!owner || !isWatching()) {
                setPseudoFullscreen(false);
                exitNative();
            } else if (!nativeElement()) {
                setPseudoFullscreen(true);
            } else if (nativeElement() === wrapper) {
                setPseudoFullscreen(false);
            } else {
                close();
                suppressed = landscapeTouch.matches;
            }
        };
        try {
            const result = request.call(wrapper);
            if (result?.then) result.then(settled, settled);
            else settled();
        } catch { settled(); }
    }
    function sync() {
        if (!landscapeTouch.matches || !isWatching()) {
            suppressed = false;
            if (owner === "auto") close();
            return;
        }
        if (suppressed || owner || pending || nativeElement() || wrapper.classList.contains("is-pseudo-fullscreen")) return;
        owner = "auto";
        enter();
    }
    function toggle() {
        if (!isWatching()) return;
        if (owner || pending || nativeElement() === wrapper || wrapper.classList.contains("is-pseudo-fullscreen")) {
            suppressed = landscapeTouch.matches;
            close();
        } else if (!nativeElement()) {
            owner = "manual";
            enter();
        }
    }
    function changed() {
        const current = nativeElement();
        if (current === wrapper) {
            wasNative = true;
            if (!owner || !isWatching()) close();
            else setPseudoFullscreen(false);
        } else if (wasNative) {
            wasNative = false;
            if (owner) {
                owner = "";
                setPseudoFullscreen(false);
                suppressed = landscapeTouch.matches;
            }
        } else if (current && owner) {
            close();
            suppressed = landscapeTouch.matches;
        }
    }
    landscapeTouch.addEventListener("change", sync);
    document.addEventListener("fullscreenchange", changed);
    document.addEventListener("webkitfullscreenchange", changed);
    return {
        sync, toggle,
        dismiss() { suppressed = landscapeTouch.matches; close(); },
        reset() { suppressed = false; close(); }
    };
};
