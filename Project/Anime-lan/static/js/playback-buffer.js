/* Native download ranges for the currently selected muxed media source. */
(() => {
    "use strict";
    window.createVideoBuffer = function({video, element}) {
        let expected = "", ready = false, painted = "";
        const address = value => value ? new URL(value, location.href).href : "";
        function clear() { element.replaceChildren(); painted = ""; }
        function reset(url = "") { expected = address(url); ready = false; clear(); }
        function matches() { return Boolean(expected) && address(video.currentSrc) === expected; }
        function update() {
            const duration = Number(video.duration);
            if (!ready || !matches() || video.readyState < 1 || !Number.isFinite(duration) || duration <= 0) { clear(); return; }
            const ranges = video.buffered, parts = [];
            for (let i = 0; i < ranges.length; i++) {
                let start, end;
                try { start = Math.max(0, Math.min(duration, ranges.start(i))); end = Math.max(0, Math.min(duration, ranges.end(i))); }
                catch { continue; }
                if (Number.isFinite(start) && Number.isFinite(end) && end > start)
                    parts.push([start / duration * 100, (end - start) / duration * 100]);
            }
            const signature = JSON.stringify(parts);
            if (painted === signature) return;
            painted = signature;
            element.replaceChildren(...parts.map(([start, width]) => {
                const span = document.createElement("span");
                span.style.left = start + "%"; span.style.width = width + "%";
                return span;
            }));
        }
        function available() { if (matches() && video.readyState >= 1) ready = true; update(); }
        video.addEventListener("emptied", () => { ready = false; clear(); });
        video.addEventListener("loadstart", () => { ready = false; clear(); });
        video.addEventListener("loadedmetadata", available);
        video.addEventListener("loadeddata", available);
        for (const event of ["progress", "durationchange", "seeking", "seeked", "timeupdate", "suspend", "canplay"])
            video.addEventListener(event, update);
        video.addEventListener("error", () => { ready = false; clear(); });
        return {reset, update};
    };
})();
