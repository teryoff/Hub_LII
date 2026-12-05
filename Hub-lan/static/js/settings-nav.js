(() => {
    const nav = document.getElementById('settingsSidebar');
    const main = document.getElementById('settingsMain');
    const toggle = document.getElementById('settingsMenuToggle');
    const backdrop = document.querySelector('.hub-sidebar-backdrop');
    const mobile = matchMedia('(max-width: 700px)');
    const links = [...nav.querySelectorAll('a[data-settings-view]')];
    let activeLink;

    function setMenuOpen(open, restoreFocus = true) {
        const wasOpen = toggle.getAttribute('aria-expanded') === 'true';
        document.body.classList.toggle('hub-sidebar-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
        main.inert = open;
        if (open) activeLink.focus();
        else if (wasOpen && restoreFocus && mobile.matches) toggle.focus();
    }

    function showTab({focus = false} = {}) {
        const view = new URLSearchParams(location.search).get('view');
        const target = links.find(link => link.dataset.settingsView === view) || links[0];
        if (target === activeLink && !focus) return;
        const changed = target !== activeLink;
        activeLink = target;
        let activePanel;
        for (const link of links) {
            const panel = document.getElementById(link.dataset.settingsView);
            panel.hidden = link !== target;
            if (panel.hidden) link.removeAttribute('aria-current');
            else {
                link.setAttribute('aria-current', 'page');
                activePanel = panel;
            }
        }
        setMenuOpen(false, !focus);
        if (focus) (activePanel.querySelector('h1') ?? activePanel).focus({preventScroll:true});
        if (changed) {
            window.scrollTo(0, 0);
            main.dispatchEvent(new Event('settings:tab-change'));
        }
    }

    nav.addEventListener('click', event => {
        const link = event.target.closest('a[data-settings-view]');
        if (!link || event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        if (location.href !== link.href) history.pushState(null, '', link.href);
        showTab({focus:true});
    });
    toggle.addEventListener('click', () => setMenuOpen(toggle.getAttribute('aria-expanded') !== 'true'));
    backdrop.addEventListener('click', () => setMenuOpen(false));
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && main.inert) setMenuOpen(false);
    });
    mobile.addEventListener('change', () => setMenuOpen(false));
    window.addEventListener('popstate', () => showTab());
    showTab();
})();
