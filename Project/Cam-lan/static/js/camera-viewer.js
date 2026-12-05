(() => {
    const dialog = document.getElementById('cameraFullscreen');
    const root = document.getElementById('cameraFullscreenRoot');
    const slot = document.getElementById('cameraFullscreenSlot');
    const stage = document.getElementById('cameraFullscreenStage');
    const previous = document.getElementById('previousCamera'), next = document.getElementById('nextCamera');
    const navigation = window.CamLANNavigation;
    const canLive = document.body.dataset.cameraLive !== 'false';
    let ids = [], selected = null, callbacks, touch, nativeFullscreen = false;
    function caption() {
        document.getElementById('cameraFullscreenCounter').textContent = `${ids.indexOf(selected)+1} / ${ids.length}`;
        previous.disabled = next.disabled = ids.length < 2;
    }
    function select(id) {
        const card = callbacks.getCard(id);
        if (!card) return;
        if (selected && selected !== id) callbacks.restoreCard(selected);
        selected = id; slot.replaceChildren(card); caption(); callbacks.change(selected);
    }
    function cleanup() {
        if (!selected) return;
        callbacks.restoreCard(selected); selected = null; slot.replaceChildren(); callbacks.change(null);
    }
    function close() {
        if (dialog.open) dialog.close();
        cleanup();
        if (document.fullscreenElement === root) document.exitFullscreen().catch(() => {});
    }
    function open(id, native = true) {
        if (!canLive || !callbacks || !ids.includes(id)) return false;
        if (native) navigation.open('camera', {camera:id});
        select(id);
        if (!dialog.open) dialog.showModal();
        if (native && root.requestFullscreen && !document.fullscreenElement) root.requestFullscreen().catch(() => {});
        return true;
    }
    function move(delta) {
        if (selected && ids.length > 1) {
            const id = ids[(ids.indexOf(selected)+delta+ids.length)%ids.length];
            navigation.open('camera', {camera:id});
            select(id);
        }
    }
    document.getElementById('closeCameraFullscreen').onclick = close;
    previous.onclick = () => move(-1); next.onclick = () => move(1);
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    navigation.register('camera', params => open(params.get('camera'), false), close);
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        cleanup();
        navigation.closed('camera');
    });
    document.addEventListener('fullscreenchange', () => {
        if (document.fullscreenElement === root) nativeFullscreen = true;
        else if (nativeFullscreen) { nativeFullscreen = false; close(); }
    });
    dialog.addEventListener('keydown', event => {
        if (!dialog.open || event.target.closest('input,select,textarea,[contenteditable="true"]')) return;
        if (['ArrowLeft','ArrowRight'].includes(event.key)) {
            event.preventDefault(); event.stopPropagation(); move(event.key === 'ArrowLeft' ? -1 : 1);
        }
    });
    stage.addEventListener('touchstart', event => {
        if (event.touches.length !== 1 || event.target.closest('button,input,select')) { touch = null; return; }
        touch = {x:event.touches[0].clientX, y:event.touches[0].clientY};
    }, {passive:true});
    stage.addEventListener('touchend', event => {
        if (!touch) return;
        const end = event.changedTouches[0], dx = end.clientX-touch.x, dy = end.clientY-touch.y; touch = null;
        if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy)) move(dx < 0 ? 1 : -1);
    }, {passive:true});
    stage.addEventListener('touchcancel', () => { touch = null; });
    window.CamLANViewer = {
        init(options) { callbacks = options; }, open, close,
        get selected() { return selected; },
        update(order) {
            const index = ids.indexOf(selected); ids = order;
            navigation.ready('camera');
            if (!selected) return;
            if (!ids.length) close();
            else if (!ids.includes(selected)) {
                const id = ids[Math.max(0,Math.min(index,ids.length-1))];
                navigation.open('camera', {camera:id}, true);
                select(id);
            }
            else caption();
        }
    };
})();
