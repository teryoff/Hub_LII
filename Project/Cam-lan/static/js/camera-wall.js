(() => {
    'use strict';
    const button = document.getElementById('openCameraWall');
    const dialog = document.getElementById('cameraWall');
    const root = document.getElementById('cameraWallRoot');
    const grid = document.getElementById('cameraWallGrid');
    const gallery = document.getElementById('cameraGallery');
    let callbacks, ids = [], nativeFullscreen = false, scrollTop = 0, active = false;

    function layout() {
        const side = Math.max(1, Math.ceil(Math.sqrt(ids.length)));
        grid.style.gridTemplateColumns = `repeat(${side},minmax(0,1fr))`;
        grid.style.gridTemplateRows = `repeat(${side},minmax(0,1fr))`;
    }
    function cleanup() {
        if (!active) return;
        active = false;
        for (const card of [...grid.children]) callbacks.restoreCard(card.dataset.cameraId);
        document.body.classList.remove('camera-wall-open');
        gallery.scrollTop = scrollTop;
    }
    function close() {
        if (dialog.open) dialog.close();
        cleanup();
        if (document.fullscreenElement === root) document.exitFullscreen().catch(() => {});
    }
    function update(order) {
        ids = order;
        button.disabled = !ids.length;
        if (!dialog.open) return;
        if (!ids.length) { close(); return; }
        for (const id of ids) {
            const card = callbacks.getCard(id);
            if (card) grid.append(card);
        }
        layout();
    }
    function open() {
        if (!callbacks || !ids.length || dialog.open) return;
        callbacks.closeSingle();
        scrollTop = gallery.scrollTop;
        active = true;
        document.body.classList.add('camera-wall-open');
        dialog.showModal();
        update(ids);
        if (root.requestFullscreen && !document.fullscreenElement) {
            root.requestFullscreen().then(() => {
                if (!dialog.open && document.fullscreenElement === root) document.exitFullscreen().catch(() => {});
            }).catch(() => {});
        }
    }
    button.onclick = open;
    document.getElementById('closeCameraWall').onclick = close;
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('close', () => { if (!dialog.open) cleanup(); });
    document.addEventListener('fullscreenchange', () => {
        if (document.fullscreenElement === root) nativeFullscreen = true;
        else if (nativeFullscreen) { nativeFullscreen = false; close(); }
        if (dialog.open) layout();
    });
    window.addEventListener('resize', () => { if (dialog.open) layout(); });
    window.CamLANWall = {init(options) { callbacks = options; }, update, close};
})();
