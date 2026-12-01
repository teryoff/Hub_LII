"use strict";

window.createVideoTouchGestures = ({wrapper, enabled, identity, onSingleTap, onDoubleTap}) => {
    const delay = 320;
    let pointer = null, tap = null, timer = 0, ignoreClickUntil = 0;
    const surface = target => target instanceof Element && wrapper.contains(target) &&
        !target.closest("#videoProgressUi, button, input, a, select, textarea");
    function reset() {
        clearTimeout(timer);
        timer = 0;
        pointer = tap = null;
    }
    function single(previous) {
        if (enabled() && previous.key === identity()) onSingleTap();
    }
    function zone(x) {
        const rect = wrapper.getBoundingClientRect();
        const part = (x - rect.left) / rect.width;
        return part < .3 ? -1 : part > .7 ? 1 : 0;
    }
    wrapper.addEventListener("pointerdown", event => {
        if (event.pointerType !== "touch") return;
        if (!event.isPrimary) { reset(); return; }
        if (!enabled() || event.button !== 0 || !surface(event.target)) return;
        ignoreClickUntil = performance.now() + 800;
        pointer = {id:event.pointerId, x:event.clientX, y:event.clientY,
            time:performance.now(), key:identity()};
    });
    window.addEventListener("pointermove", event => {
        if (pointer?.id === event.pointerId &&
            Math.hypot(event.clientX - pointer.x, event.clientY - pointer.y) > 16) reset();
    }, {passive:true});
    window.addEventListener("pointercancel", event => {
        if (pointer?.id === event.pointerId) reset();
    });
    window.addEventListener("pointerup", event => {
        const start = pointer;
        if (!start || start.id !== event.pointerId) return;
        pointer = null;
        const now = performance.now();
        ignoreClickUntil = now + 800;
        if (!enabled() || start.key !== identity() || !surface(event.target) ||
            now - start.time > 600 ||
            Math.hypot(event.clientX - start.x, event.clientY - start.y) > 16) {
            reset();
            return;
        }
        const side = zone(event.clientX);
        if (tap && tap.key === start.key && tap.side === side && now - tap.time <= delay &&
            Math.hypot(event.clientX - tap.x, event.clientY - tap.y) < 48) {
            clearTimeout(timer);
            timer = 0;
            tap = null;
            onDoubleTap(side);
            return;
        }
        if (tap) {
            clearTimeout(timer);
            single(tap);
        }
        const next = {key:start.key, side, x:event.clientX, y:event.clientY, time:now};
        tap = next;
        timer = setTimeout(() => {
            timer = 0;
            tap = null;
            single(next);
        }, delay);
    });
    function ignoreCompatibilityClick(event) {
        if (!surface(event.target)) return;
        const fromTouch = event.pointerType === "touch" || event.sourceCapabilities?.firesTouchEvents ||
            (!event.pointerType && event.detail > 0 && performance.now() < ignoreClickUntil);
        if (fromTouch) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }
    wrapper.addEventListener("click", ignoreCompatibilityClick, true);
    wrapper.addEventListener("dblclick", ignoreCompatibilityClick, true);
    window.addEventListener("pagehide", reset);
    window.addEventListener("blur", reset);
    return {reset};
};
