(() => {
    'use strict';
    const views = new Map();
    let active = '', pending = null;

    function select(view) {
        const previous = active;
        active = view;
        if (previous && previous !== view) views.get(previous)?.close();
    }

    function write(view, params = {}, replace = false) {
        select(view);
        pending = null;
        let url = '/';
        if (view === 'settings') url = '/settings';
        else if (view === 'camera') url += '?' + new URLSearchParams(params);
        else if (view) url += '?' + new URLSearchParams({view:view === 'recording' ? 'archive' : view, ...params});
        if (url !== location.pathname + location.search) {
            history[replace ? 'replaceState' : 'pushState'](null, '', url);
        }
    }

    function ready(view) {
        if (view === active && pending && views.get(view)?.open(pending)) pending = null;
    }

    function restore() {
        const params = new URLSearchParams(location.search);
        let view = '';
        if (location.pathname === '/settings') view = 'settings';
        else if (params.get('view') === 'archive') view = params.has('record') ? 'recording' : 'archive';
        else if (params.get('view') === 'wall') view = 'wall';
        else if (params.has('camera')) view = 'camera';
        select(view);
        pending = params;
        ready(view);
    }

    window.CamLANNavigation = {
        register(view, open, close) { views.set(view, {open, close}); },
        open: write,
        closed(...names) { if (names.includes(active) && !pending) write('', {}, true); },
        ready,
    };
    window.addEventListener('popstate', restore);
    document.addEventListener('DOMContentLoaded', restore);
})();
