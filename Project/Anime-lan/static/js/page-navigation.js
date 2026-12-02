/* Здесь настраиваются только адреса страниц. URL медиа и ключи localStorage сохраняются. */
(() => {
    "use strict";
    const key = "videoPage";
    let boot = null;
    try { boot = JSON.parse(document.body.dataset.mediaRoute || "null"); } catch {}

    function path(folder, file = "") {
        const parts = String(folder || "").split("/").filter(Boolean);
        if (file) parts.push(file);
        return "/" + parts.map(encodeURIComponent).join("/");
    }

    function relative() {
        return location.pathname.slice(1).split("/").map(decodeURIComponent).join("/");
    }

    function matches(state) {
        if (!state || typeof state.folder !== "string") return false;
        const target = state.mode === "watch" && state.file
            ? `${state.folder ? state.folder + "/" : ""}${state.file}` : state.folder;
        return (state.query ? "" : target) === relative() &&
            (state.query || "") === (new URLSearchParams(location.search).get("q") || "").trim();
    }

    function remember(state) {
        if (matches(state)) history.replaceState({...history.state, [key]: state}, "");
    }

    function go(state, replace = false) {
        const url = state.query ? "/?q=" + encodeURIComponent(state.query) :
            path(state.folder, state.mode === "watch" ? state.file : "");
        const method = replace || matches(state) ? "replaceState" : "pushState";
        history[method]({...history.state, [key]: state}, "", url);
    }

    async function resolve(saved, initial = false) {
        const name = relative();
        const entry = history.state?.[key];
        if (matches(entry)) return {...entry};
        const query = (new URLSearchParams(location.search).get("q") || "").trim().slice(0, 200);
        if (query) return {folder: "", file: "", mode: "list", query,
            scrollTop: saved?.query === query ? saved.scrollTop : 0};
        if (!name) return initial && saved ? saved : {folder: "", file: "", mode: "root"};
        let route = boot?.path === name && !boot.pending ? boot : null;
        if (!route) {
            const response = await fetch(`/api/media-page?path=${encodeURIComponent(name)}`);
            if (!response.ok) throw new Error("Раздел или видео не найдено");
            route = await response.json();
        }
        if (route.pending) throw new Error("Каталог ещё подготавливается");
        const sameFolder = saved?.folder === route.folder;
        const sameFile = sameFolder && saved?.file === route.file;
        return {...route, time: sameFile ? saved.time : 0,
            scrollTop: sameFolder ? saved.scrollTop : 0,
            queueScrollTop: sameFolder ? saved.queueScrollTop : 0};
    }

    window.VideoPageNavigation = {path, remember, go, resolve};
})();
