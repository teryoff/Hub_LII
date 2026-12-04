const SEEK_STEP = 5;
const VOLUME_STEP = 5;
const FRAMES = ["⠙", "⠸", "⠴", "⠦", "⠇", "⠋"];

function formatTime(seconds) {
    const total = Math.floor(seconds || 0);
    const minutes = Math.floor(total / 60);
    const remainder = String(total % 60).padStart(2, "0");
    if (minutes < 60) return `${minutes}:${remainder}`;
    return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}:${remainder}`;
}

export function mountDriveVideo({content, src, signal, onStatus}) {
    const player = document.getElementById("driveVideoPlayer").content.firstElementChild.cloneNode(true);
    const find = name => player.querySelector(`[data-video="${name}"]`);
    const video = find("media");
    const play = find("play");
    const fullscreen = find("fullscreen");
    const mute = find("mute");
    const seek = find("seek");
    const volume = find("volume");
    const time = find("time");
    const spinner = find("spinner");
    let hideTimer = 0, loadingDelay = 0, loadingTimer = 0;
    let volumePopupTimer = 0;
    const listen = (element, name, handler) => element.addEventListener(name, handler, {signal});

    function label(button, value) {
        button.title = value;
        button.setAttribute("aria-label", value);
    }

    function updatePlayback() {
        const playing = !video.paused && !video.ended;
        play.classList.toggle("is-playing", playing);
        label(play, playing ? "Пауза" : "Воспроизвести");
        revealControls();
    }

    function duration() {
        return Number.isFinite(video.duration) ? video.duration : 0;
    }

    function updateTime() {
        const length = duration();
        seek.disabled = !length;
        seek.max = length || 1;
        if (!seek.matches(":active")) seek.value = video.currentTime;
        paintSeekTime(seek.matches(":active") ? Number(seek.value) : video.currentTime);
    }

    function paintSeekTime(position) {
        const length = duration();
        const progress = length ? 100 * Number(seek.value) / length : 0;
        seek.style.setProperty("--drive-video-fill", progress + "%");
        seek.setAttribute("aria-valuetext", `${formatTime(position)} из ${formatTime(length)}`);
        time.textContent = `${formatTime(position)} / ${formatTime(length)}`;
    }

    function setTime(position) {
        if (duration()) video.currentTime = Math.min(duration(), Math.max(0, position));
        updateTime();
    }

    function updateVolume() {
        volume.value = video.muted ? 0 : Math.round(video.volume * 100);
        volume.style.setProperty("--drive-video-fill", `${volume.value}%`);
        const silent = video.muted || video.volume === 0;
        mute.setAttribute("aria-pressed", String(silent));
        label(mute, silent ? "Включить звук" : "Выключить звук");
    }

    function setVolume(percent) {
        video.volume = Math.min(100, Math.max(0, percent)) / 100;
        video.muted = false;
        updateVolume();
    }

    function revealControls() {
        player.classList.add("show-controls");
        clearTimeout(hideTimer);
        if (!video.paused && !video.ended) {
            hideTimer = setTimeout(() => player.classList.remove("show-controls"), 2300);
        }
    }

    function stopLoading() {
        clearTimeout(loadingDelay);
        clearInterval(loadingTimer);
        loadingDelay = loadingTimer = 0;
        play.removeAttribute("aria-busy");
        spinner.hidden = true;
    }

    function startLoading() {
        if (loadingDelay || loadingTimer) return;
        loadingDelay = setTimeout(() => {
            loadingDelay = 0;
            if (video.readyState >= 3 && !video.seeking) return;
            if (video.paused && !video.seeking) return;
            let frame = 0;
            spinner.textContent = FRAMES[frame];
            play.setAttribute("aria-busy", "true");
            spinner.hidden = false;
            loadingTimer = setInterval(() => {
                frame = (frame + 1) % FRAMES.length;
                spinner.textContent = FRAMES[frame];
            }, 130);
        }, 400);
    }

    async function togglePlay() {
        if (!video.paused && !video.ended) {
            video.pause();
            return;
        }
        try {
            await video.play();
        } catch (error) {
            if (!signal.aborted && error.name !== "AbortError") {
                onStatus("Не удалось воспроизвести видео", true);
            }
        }
    }

    function inFullscreen() {
        return document.fullscreenElement === player || video.webkitDisplayingFullscreen === true;
    }

    function updateFullscreen() {
        fullscreen.setAttribute("aria-pressed", String(inFullscreen()));
        label(fullscreen, inFullscreen() ? "Выйти из полного экрана" : "Полный экран");
    }

    async function toggleFullscreen() {
        try {
            if (document.fullscreenElement === player) await document.exitFullscreen();
            else if (video.webkitDisplayingFullscreen) video.webkitExitFullscreen();
            else if (document.fullscreenEnabled && player.requestFullscreen) await player.requestFullscreen();
            else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
            else onStatus("Полноэкранный режим недоступен", true);
        } catch {
            onStatus("Не удалось переключить полноэкранный режим", true);
        }
    }

    listen(play, "click", togglePlay);
    listen(find("back"), "click", () => setTime(video.currentTime - SEEK_STEP));
    listen(find("forward"), "click", () => setTime(video.currentTime + SEEK_STEP));
    listen(mute, "click", () => {
        if (video.volume === 0) setVolume(100);
        else video.muted = !video.muted;
    });
    listen(fullscreen, "click", toggleFullscreen);
    listen(seek, "change", () => setTime(Number(seek.value)));
    listen(seek, "input", () => paintSeekTime(Number(seek.value)));
    listen(volume, "input", () => setVolume(Number(volume.value)));
    listen(video, "click", togglePlay);
    listen(player, "pointermove", revealControls);
    for (const event of ["play", "pause", "ended"]) listen(video, event, updatePlayback);
    for (const event of ["loadedmetadata", "durationchange", "timeupdate", "seeked"]) {
        listen(video, event, updateTime);
    }
    listen(video, "loadedmetadata", () => {
        if (video.videoWidth && video.videoHeight) {
            player.style.setProperty("--drive-video-ratio", video.videoWidth / video.videoHeight);
        }
    });
    for (const event of ["waiting", "seeking"]) listen(video, event, startLoading);
    for (const event of ["playing", "canplay", "seeked", "pause", "ended", "error"]) {
        listen(video, event, stopLoading);
    }
    listen(video, "error", () => onStatus("Браузер не смог открыть видео", true));
    listen(video, "volumechange", updateVolume);
    listen(document, "fullscreenchange", updateFullscreen);
    listen(video, "webkitbeginfullscreen", updateFullscreen);
    listen(video, "webkitendfullscreen", updateFullscreen);

    listen(document, "keydown", event => {
        if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.altKey || event.metaKey ||
            event.shiftKey || document.querySelector("dialog[open], :popover-open") ||
            event.target.isContentEditable || event.target.closest?.("input, textarea, select, [role='textbox']")) return;
        const key = event.key;
        if (key === "Escape" && inFullscreen()) {
            event.preventDefault();
            toggleFullscreen();
        } else if (key === "ArrowLeft" || key === "ArrowRight") {
            event.preventDefault();
            setTime(video.currentTime + (key === "ArrowLeft" ? -SEEK_STEP : SEEK_STEP));
        } else if (key === "ArrowUp" || key === "ArrowDown") {
            event.preventDefault();
            setVolume(Math.round(video.volume * 100) + (key === "ArrowUp" ? VOLUME_STEP : -VOLUME_STEP));
            player.classList.add("volume-keyboard-open");
            clearTimeout(volumePopupTimer);
            volumePopupTimer = setTimeout(() => player.classList.remove("volume-keyboard-open"), 1500);
        } else if (event.code === "KeyF" || key.toLowerCase() === "f") {
            event.preventDefault();
            if (!event.repeat) toggleFullscreen();
        } else if ((event.code === "Space" || key === " ") && !event.target.closest?.("button, a")) {
            event.preventDefault();
            if (!event.repeat) togglePlay();
        } else return;
        revealControls();
    });

    signal.addEventListener("abort", () => {
        clearTimeout(hideTimer);
        clearTimeout(volumePopupTimer);
        stopLoading();
        if (inFullscreen()) toggleFullscreen();
        video.pause();
        video.removeAttribute("src");
        video.load();
    }, {once:true});
    content.classList.add("has-video-player");
    content.append(player);
    video.src = src;
    updatePlayback();
    updateTime();
    updateVolume();
    updateFullscreen();
}
