(() => {
    'use strict';
    let active = null;
    let anchor = null;
    function position() {
        if(!active || !anchor) return;
        const target = anchor.getBoundingClientRect();
        const dock = document.getElementById('musicPlayerDock').getBoundingClientRect();
        active.style.setProperty('--music-popover-space',Math.max(0,dock.top-26) + 'px');
        active.style.left = Math.max(12,Math.min(innerWidth-active.offsetWidth-12,target.right-active.offsetWidth)) + 'px';
        const topQueue = anchor.id === 'musicQueueButton' && matchMedia('(max-width:768px)').matches;
        active.style.top = (topQueue ? Math.max(12,Math.min(innerHeight-active.offsetHeight-12,target.bottom+10)) : Math.max(12,dock.top-active.offsetHeight-14)) + 'px';
    }
    function close() {
        if(!active) return;
        if(typeof active.hidePopover === 'function' && active.matches(':popover-open')) active.hidePopover();
        active.hidden = true;
        anchor?.setAttribute('aria-expanded','false');
        active = anchor = null;
    }
    function toggle(panel,button) {
        if(active === panel) { close(); return; }
        close();
        active = panel; anchor = button;
        panel.hidden = false;
        button.setAttribute('aria-expanded','true');
        if(typeof panel.showPopover === 'function') panel.showPopover();
        position();
    }
    for(const panel of document.querySelectorAll('.music-popover')) {
        panel.querySelector('[data-close]')?.addEventListener('click',close);
        panel.addEventListener('keydown',event => event.stopPropagation());
    }
    document.addEventListener('pointerdown',event => {
        if(!active || active.contains(event.target) || anchor.contains(event.target)) return;
        if(active.id === 'musicQueue' && event.target.closest('#prevBtn,#nextBtn')) return;
        close();
    },true);
    document.addEventListener('keydown',event => {
        if(active && event.key === 'Escape') {
            event.preventDefault(); event.stopPropagation();
            const button = anchor;
            close(); button.focus({preventScroll:true});
        }
    },true);
    window.addEventListener('resize',position);
    window.addEventListener('musiclan:player-view-change',close);
    window.MusicPlayerPopovers = {toggle,close,position};
})();
