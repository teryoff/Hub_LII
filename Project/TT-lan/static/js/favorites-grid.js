(function () {
    "use strict";

    const grid = document.getElementById("favoritesGrid");
    const count = document.getElementById("favoritesCount");
    const empty = document.getElementById("favoritesEmpty");
    const visible = new Set();
    let tiles = [];
    let observer = null;
    let active = null;

    function loadNext() {
        if (!observer || active) return;
        const tile = tiles.find(item => visible.has(item) && !item.dataset.loaded);
        if (!tile) return;

        const image = tile.querySelector("img");
        active = tile;
        function finish(success) {
            image.onload = null;
            image.onerror = null;
            tile.dataset.loaded = success ? "ready" : "error";
            tile.classList.toggle("is-ready", success);
            active = null;
            loadNext();
        }
        image.onload = () => finish(true);
        image.onerror = () => finish(false);
        image.src = `/api/preview?file=${encodeURIComponent(tile.dataset.file)}`;
    }

    function hide() {
        observer?.disconnect();
        observer = null;
        visible.clear();
    }

    function show(files, openFile) {
        hide();
        count.textContent = files.length;
        empty.hidden = files.length > 0;
        if (files.length !== tiles.length || files.some((file, index) => tiles[index].dataset.file !== file)) {
            tiles = files.map(file => {
                const tile = document.createElement("button");
                tile.type = "button";
                tile.className = "favorites-tile";
                tile.dataset.file = file;
                tile.title = file;
                tile.setAttribute("aria-label", file);
                tile.innerHTML = '<img alt="" decoding="async" draggable="false"><span class="favorites-play" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M7 4v16l13-8z"/></svg></span>';
                tile.addEventListener("click", () => openFile(file));
                return tile;
            });
            grid.replaceChildren(...tiles);
        }
        observer = new IntersectionObserver(entries => {
            for (const entry of entries) {
                if (entry.isIntersecting) visible.add(entry.target);
                else visible.delete(entry.target);
            }
            loadNext();
        }, {root: document.getElementById("content"), rootMargin: "100px"});
        for (const tile of tiles) {
            if (tile.dataset.loaded === "error") delete tile.dataset.loaded;
            if (!tile.dataset.loaded) observer.observe(tile);
        }
    }

    window.TTFavoritesGrid = {show, hide};
})();
