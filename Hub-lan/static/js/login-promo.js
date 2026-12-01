(() => {
    "use strict";
    const data = document.getElementById("login-promo-data");
    const panel = document.querySelector(".login-promo");
    if (!data || !panel) return;
    const layout = document.querySelector(".login-layout");
    const image = panel.querySelector("img");
    const sources = JSON.parse(data.textContent);
    const wide = window.matchMedia("(min-width: 1200px)");
    let index = 0;
    let generation = 0;
    let timer;

    function preload(url) {
        return new Promise(resolve => {
            const next = new Image();
            next.decoding = "async";
            next.onload = () => resolve(next);
            next.onerror = () => resolve(null);
            next.src = url;
        });
    }
    async function show(run) {
        while (sources.length && run === generation) {
            const url = sources[index];
            const next = await preload(url);
            if (run !== generation) return;
            if (!next) {
                sources.splice(index, 1);
                index %= sources.length || 1;
                continue;
            }
            image.src = next.src;
            if (sources.length > 1) {
                // Warm only the next image, rather than downloading the whole folder.
                preload(sources[(index + 1) % sources.length]);
                timer = setTimeout(() => {
                    index = (index + 1) % sources.length;
                    show(run);
                }, 2000);
            }
            return;
        }
        if (!sources.length) {
            panel.hidden = true;
            layout.classList.remove("has-promo");
        }
    }
    function refresh() {
        clearTimeout(timer);
        const run = ++generation;
        if (wide.matches && !document.hidden) show(run);
    }
    wide.addEventListener("change", refresh);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("pagehide", () => {
        clearTimeout(timer);
        generation++;
    });
    window.addEventListener("pageshow", refresh);
    refresh();
})();
