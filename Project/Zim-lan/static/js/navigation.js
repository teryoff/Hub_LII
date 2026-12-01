/* Keep the reader shell and its location in sync with archive navigation. */
(() => {
    'use strict';
    const toggle = document.getElementById('zimSidebarToggle');
    const sidebar = document.getElementById('zimSidebar');
    const backdrop = document.getElementById('zimSidebarBackdrop');
    const mobile = window.matchMedia('(max-width: 700px)');
    function setLibraryOpen(open) {
        const visible = open && mobile.matches;
        document.body.classList.toggle('library-is-open', visible);
        toggle.setAttribute('aria-expanded', String(visible));
        backdrop.hidden = !visible;
        sidebar.inert = mobile.matches && !visible;
        if (visible) (sidebar.querySelector('[aria-current], a, button') || toggle).focus();
    }
    toggle.addEventListener('click', () => setLibraryOpen(toggle.getAttribute('aria-expanded') !== 'true'));
    const dismiss = () => { setLibraryOpen(false); toggle.focus(); };
    backdrop.addEventListener('click', dismiss);
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') dismiss();
        if (event.key === 'Tab' && toggle.getAttribute('aria-expanded') === 'true') {
            const controls = [...sidebar.querySelectorAll('a[href],button:not([disabled]),input:not([type="hidden"]):not([disabled])')].filter(element=>element.getClientRects().length);
            const first = controls[0], last = controls.at(-1);
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        }
    });
    mobile.addEventListener('change', () => setLibraryOpen(false));
    setLibraryOpen(false);
    const searchInput = document.getElementById('zimSearchInput');
    const searchClear = document.getElementById('zimSearchClear');
    if (searchInput && searchClear) {
        searchInput.addEventListener('input', () => { searchClear.hidden = !searchInput.value; });
        searchClear.addEventListener('click', () => { searchInput.value = ''; searchClear.hidden = true; searchInput.focus(); });
    }
    const breadcrumbs = document.querySelector('.breadcrumb-nav');
    function revealCurrentCrumb() {
        requestAnimationFrame(() => { if (breadcrumbs) breadcrumbs.scrollLeft = breadcrumbs.scrollWidth; });
    }
    revealCurrentCrumb();

    const frame = document.getElementById('zimArticle');
    const layout = document.querySelector('.reader-layout');
    const crumb = document.getElementById('zimArticleBreadcrumb');
    const expand = document.getElementById('zimExpand');
    if (expand && location.hash) expand.hash = location.hash;
    if (!frame || !layout || !crumb) return;
    const prefix = new URL(layout.dataset.contentPrefix, location.origin);
    const reader = new URL(layout.dataset.readerUrl, location.origin);
    let observer = null;
    let dispose = () => {};
    function syncLocation() {
        try {
            const win = frame.contentWindow;
            const current = new URL(win.location.href);
            if (current.origin !== prefix.origin || !current.pathname.startsWith(prefix.pathname)) return;
            const path = decodeURIComponent(current.pathname.slice(prefix.pathname.length));
            const doc = win.document;
            const failure = doc.querySelector('meta[name="zim-reader-error"]');
            if (failure) { window.ZimNotice.show('article', failure.content); return; }
            window.ZimNotice.clear('article');
            const heading = doc.querySelector('h1');
            const title = (doc.title || (heading && heading.textContent) || path.split('/').at(-1) || layout.dataset.bookTitle).trim();
            crumb.textContent = title || layout.dataset.bookTitle;
            revealCurrentCrumb();
            frame.title = crumb.textContent;
            document.title = `${crumb.textContent} · ${layout.dataset.bookTitle}`;
            const target = new URL(reader);
            target.searchParams.set('path', path);
            if (current.search) target.searchParams.set('query', current.search.slice(1));
            // The frame owns its back/forward entries; do not add a second one.
            target.hash = current.hash;
            if (expand) {
                const expanded = new URL(expand.href);
                expanded.search = target.search;
                expanded.hash = target.hash;
                expand.href = expanded.href;
            }
            const address = target.pathname + target.search + target.hash;
            if (address !== location.pathname + location.search + location.hash) history.replaceState(history.state, '', address);
        } catch (_) {
            // Authentication/error pages and foreign frames cannot describe a ZIM entry.
        }
    }
    function bindArticle() {
        if (observer) observer.disconnect();
        try { dispose(); } catch (_) { /* The previous frame may have left this origin. */ }
        syncLocation();
        try {
            const win = frame.contentWindow;
            if (win.location.origin !== location.origin || !win.location.pathname.startsWith(prefix.pathname)) return;
            win.addEventListener('hashchange', syncLocation);
            win.addEventListener('popstate', syncLocation);
            const historyObject = win.history;
            const push = historyObject.pushState, replace = historyObject.replaceState;
            const wrap = original => function(...args) { const result = original.apply(this, args); syncLocation(); return result; };
            historyObject.pushState = wrap(push);
            historyObject.replaceState = wrap(replace);
            observer = new MutationObserver(syncLocation);
            if (win.document.head) observer.observe(win.document.head, {childList:true, subtree:true, characterData:true});
            dispose = () => {
                win.removeEventListener('hashchange', syncLocation);
                win.removeEventListener('popstate', syncLocation);
                historyObject.pushState = push;
                historyObject.replaceState = replace;
            };
        } catch (_) { dispose = () => {}; }
    }
    frame.addEventListener('load', bindArticle);
    frame.addEventListener('error', () => window.ZimNotice.show('article', 'Не удалось загрузить страницу сайта'));
    if (location.hash && !new URL(frame.src).hash) {
        const initial = new URL(frame.src);
        initial.hash = location.hash;
        frame.src = initial.href;
    }
    if (frame.contentDocument && frame.contentDocument.readyState === 'complete') bindArticle();
    window.addEventListener('pageshow', syncLocation);
})();
