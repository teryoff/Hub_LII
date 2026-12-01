(function () {
    "use strict";

    const button = document.getElementById("likeBtn");
    if (!button) return;

    let likedFiles = new Set();
    let loading = null;
    let pendingChanges = null;
    let refreshAgain = false;
    let ready = false;

    function render() {
        const file = window.MusicPlayerLibrary?.currentFile() || "";
        const liked = Boolean(file) && likedFiles.has(file);
        button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="' + (liked ? 'currentColor' : 'none') + '" d="M20.8 4.7a5.2 5.2 0 0 0-7.4 0L12 6.1l-1.4-1.4a5.2 5.2 0 0 0-7.4 7.4L12 21l8.8-8.9a5.2 5.2 0 0 0 0-7.4Z"/></svg>';
        button.setAttribute("aria-pressed", String(liked));
        button.setAttribute("aria-label", liked ? "В избранном" : "Нравится");
    }

    async function loadLikes() {
        const changes = new Map();
        pendingChanges = changes;
        try {
            const response = await fetch("/api/likes", {cache: "no-store"});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const payload = await response.json();
            if (!Array.isArray(payload.tracks)) throw new Error("Некорректный список лайков");
            const files = new Set(payload.tracks.map(track => track?.file)
                .filter(file => typeof file === "string" && file));
            for (const [file, liked] of changes) {
                if (liked) files.add(file);
                else files.delete(file);
            }
            const changed = !ready || files.size !== likedFiles.size || [...files].some(file => !likedFiles.has(file));
            likedFiles = files;
            ready = true;
            render();
            window.dispatchEvent(new CustomEvent("musiclan:track-likes-ready",{detail:{changed}}));
        } catch (error) {
            console.error("MusicLAN: не удалось обновить значок избранного", error);
        } finally {
            pendingChanges = null;
        }
    }

    function refresh() {
        if (loading) return loading;
        loading = (async () => {
            do {
                refreshAgain = false;
                await loadLikes();
            } while (refreshAgain);
        })().finally(() => { loading = null; });
        return loading;
    }

    function resync() {
        if (loading) refreshAgain = true;
        return refresh();
    }

    window.MusicTrackLikes = {
        has:file => likedFiles.has(file),
        resync,
        async isLiked(file) {
            if (!ready) await refresh();
            if (!ready) throw new Error("MusicLAN likes unavailable");
            return likedFiles.has(file);
        }
    };

    window.addEventListener("musiclan:playing-track-change", render);
    window.addEventListener("musiclan:track-like-change", event => {
        const {file, liked} = event.detail || {};
        if (typeof file !== "string" || !file || typeof liked !== "boolean") return;
        if (liked) likedFiles.add(file);
        else likedFiles.delete(file);
        pendingChanges?.set(file, liked);
        render();
        resync();
    });
    window.addEventListener("pageshow", refresh);
    render();
    refresh();
})();
