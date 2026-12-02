/* Один беззвучный плеер для превью. Читает прогресс, сохранением занимается основной плеер. */
(() => {
    'use strict';
    window.createEpisodePreviews = function({history, urlFor, enabled}) {
        let timer = null, active = null;
        const bindings = new Set(), hover = matchMedia('(hover: hover) and (pointer: fine)');
        function stop() {
            clearTimeout(timer); timer = null;
            const session = active; active = null;
            if (!session) return;
            session.button.classList.remove('is-previewing');
            session.video.pause(); session.video.removeAttribute('src'); session.video.load(); session.video.remove();
        }
        function updateProgress(binding) {
            const saved = history.get(binding.item.folder, binding.item.name);
            const duration = saved.duration || Number(binding.item.duration_seconds);
            const fraction = duration > 0 ? Math.min(1, saved.time / duration) : 0;
            binding.bar.hidden = fraction <= 0;
            binding.fill.style.width = (fraction * 100).toFixed(2) + '%';
        }
        history.subscribe(() => { for (const binding of bindings) updateProgress(binding); });
        function start(button, item) {
            if (!button.isConnected || document.hidden || !hover.matches || !enabled()) return;
            const wrap = button.querySelector('.episode-thumb-wrap');
            const preview = document.createElement('video');
            preview.className = 'episode-hover-video';
            preview.muted = preview.defaultMuted = true;
            preview.playsInline = true;
            preview.disablePictureInPicture = preview.disableRemotePlayback = true;
            preview.setAttribute('muted', ''); preview.setAttribute('playsinline', '');
            preview.setAttribute('disablepictureinpicture', ''); preview.setAttribute('disableremoteplayback', '');
            preview.setAttribute('aria-hidden', 'true'); preview.tabIndex = -1;
            const session = {button, video: preview}; active = session;
            const savedTime = history.get(item.folder, item.name).time;
            const current = () => active === session && button.isConnected && !document.hidden && enabled();
            const play = () => {
                if (!current()) return;
                preview.play().catch(() => { if (active === session) stop(); });
            };
            preview.addEventListener('loadedmetadata', () => {
                if (!current()) return;
                const maximum = Number.isFinite(preview.duration) ? Math.max(0, preview.duration - .1) : savedTime;
                const position = Math.min(savedTime, maximum);
                if (position > 0) {
                    preview.addEventListener('seeked', play, {once: true});
                    preview.currentTime = position;
                } else play();
            }, {once: true});
            preview.addEventListener('playing', () => { if (current()) button.classList.add('is-previewing'); });
            preview.addEventListener('ended', () => { if (active === session) stop(); });
            preview.addEventListener('error', () => { if (active === session) stop(); });
            wrap.append(preview); preview.src = urlFor(item); preview.load();
        }
        document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
        document.addEventListener('scroll', stop, true);
        window.addEventListener('pagehide', stop);
        window.addEventListener('resize', stop);
        return {
            bind(button, item) {
                const bar = document.createElement('span'), fill = document.createElement('i');
                bar.className = 'episode-history-progress'; bar.setAttribute('aria-hidden', 'true');
                bar.append(fill); button.querySelector('.episode-thumb-wrap').append(bar);
                const binding = {button, item, bar, fill}; bindings.add(binding); updateProgress(binding);
                button.addEventListener('pointerenter', event => {
                    if (event.pointerType === 'touch') return;
                    stop(); timer = setTimeout(() => { timer = null; start(button, item); }, 180);
                });
                button.addEventListener('pointerleave', stop);
                button.addEventListener('click', stop);
            },
            stop,
            reset() { stop(); bindings.clear(); }
        };
    };
})();
