(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const sidebar = $('settings-sidebar'), main = $('settings-main'), toggle = $('settings-menu-button');
    const shade = $('settings-sidebar-shade'), search = $('settings-search-input'), clear = $('settings-search-clear');
    const links = [...document.querySelectorAll('[data-settings-section]')];
    const panels = [...main.querySelectorAll('[data-settings-panel]')];
    let active = 'settings-overview';
    const paths = {
        alerts:'<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
        all:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
        unassigned:'<path d="M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
        connections:'<path d="M8 2v5m8-5v5M6 7h12v4a6 6 0 0 1-12 0zm6 10v5"/>',
        scenarios:'<path d="m13 2-9 12h7l-1 8 10-13h-7z"/>',
        components:'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.01M7 17.5h.01M11 6.5h6M11 17.5h6"/>',
        updates:'<path d="M20 7v5h-5M4 17v-5h5M5 7a8 8 0 0 1 13-2l2 3M4 16l2 3a8 8 0 0 0 13-2"/>',
        search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
        sources:'<path d="m8 5-7 7 7 7m8-14 7 7-7 7m-5 2 2-18"/>',
        history:'<path d="M3 4v5h5M3 9a9 9 0 1 1 0 6m9-8v5l3 2"/>'
    };
    function icon(name) {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
        svg.innerHTML = paths[name] || paths.all; return svg;
    }
    document.querySelectorAll('[data-settings-icon]').forEach(el => el.append(icon(el.dataset.settingsIcon)));
    function empty(container, title, name = 'all') {
        const label = document.createElement('strong'); label.textContent = title;
        container.replaceChildren(icon(name), label);
    }
    document.querySelectorAll('[data-settings-empty]').forEach(el => empty(el,el.dataset.emptyTitle,el.dataset.settingsEmpty));
    function close() {
        sidebar.classList.remove('is-open'); shade.hidden = true; toggle.setAttribute('aria-expanded','false');
        toggle.title = 'Открыть боковую панель'; toggle.setAttribute('aria-label',toggle.title);
    }
    toggle.onclick = () => {
        const open = !sidebar.classList.contains('is-open');
        sidebar.classList.toggle('is-open',open); shade.hidden = !open; toggle.setAttribute('aria-expanded',String(open));
        toggle.title = open ? 'Закрыть боковую панель' : 'Открыть боковую панель'; toggle.setAttribute('aria-label',toggle.title);
    };
    shade.onclick = close;
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && sidebar.classList.contains('is-open')) { close(); toggle.focus(); }
    });
    matchMedia('(max-width:700px)').addEventListener('change', close);
    function syncSelection() {
        document.querySelectorAll('.settings-room-select').forEach(el => el.setAttribute('aria-pressed',String(active === 'settings-devices' && el.dataset.selected === 'true')));
    }
    function showSection(id, options = {}) {
        const section = $(id), link = links.find(el => el.dataset.settingsSection === id);
        if (!section || !panels.includes(section) || (!['settings-devices', 'settings-overview'].includes(id) && (!link || link.hidden))) return false;
        const changed = active !== id;
        active = id;
        panels.forEach(el => {
            const selected = el === section;
            el.classList.toggle('is-active',selected);
            el.toggleAttribute('inert',!selected);
        });
        links.forEach(el => {
            if (el === link) el.setAttribute('aria-current','location');
            else el.removeAttribute('aria-current');
        });
        syncSelection();
        if (changed) {
            main.scrollTo({top:0, behavior:'auto'});
            document.dispatchEvent(new CustomEvent('homelan:settings-section', {detail:id}));
        }
        const url = link?.href || new URL(id === 'settings-overview' ? '/settings' : '?view=devices', location.href).href;
        if (options.history !== false && location.href !== url) history.pushState(null,'',url);
        if (options.close !== false) close();
        return true;
    }
    function showDevices(options = {}) { showSection('settings-devices', options); }
    function fromLocation() {
        const view = new URLSearchParams(location.search).get('view') || 'overview';
        const id = 'settings-' + view;
        if (!showSection(id,{history:false,close:false})) showSection('settings-overview',{history:false,close:false});
    }
    links.forEach(link => {
        link.addEventListener('click', event => {
            if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            showSection(link.dataset.settingsSection);
        });
    });
    function changed() {
        clear.hidden = !search.value;
        document.dispatchEvent(new CustomEvent('homelan:search',{detail:search.value}));
    }
    search.addEventListener('input', changed);
    clear.onclick = () => { search.value = ''; changed(); search.focus(); };
    $('settings-search').onsubmit = event => { event.preventDefault(); showDevices(); };
    function clearSearch() { search.value = ''; clear.hidden = true; }
    window.addEventListener('popstate',fromLocation);
    window.HomeSettingsNavigation = {icon, empty, close, showSection, showDevices, clearSearch, syncSelection};
    fromLocation();
})();
