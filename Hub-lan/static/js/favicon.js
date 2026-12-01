(() => {
    const icon = document.querySelector('link[data-favicon-interval]');
    const frames = [icon.href, icon.dataset.faviconFrameTwo, icon.dataset.faviconFrameThree];
    const interval = Number(icon.dataset.faviconInterval);
    let frame = 0;

    window.setInterval(() => {
        frame = (frame + 1) % frames.length;
        icon.href = frames[frame];
    }, interval);
})();
