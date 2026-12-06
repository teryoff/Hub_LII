import { endpoint, fileUrl, requestJson } from "./drive-api.js";
import { normalizePath } from "./drive-utils.js";
import { mountAudioArtwork } from "./drive-audio-artwork.js?v=37.95";

const VOLUME_KEY = "drivelan.audioVolume.v1";

function readCachedVolume() {
    try {
        const value = Number(localStorage.getItem(VOLUME_KEY) ?? 1);
        return Number.isFinite(value) && value >= 0 && value <= 1 ? value : 1;
    } catch {
        return 1;
    }
}

function cacheVolume(value) {
    try {
        localStorage.setItem(VOLUME_KEY, String(value));
    } catch {
        // Воспроизведение доступно без хранилища браузера.
    }
}

function formatTime(value) {
    const seconds = Number.isFinite(value) ? Math.max(0, Math.floor(value)) : 0;
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function trackTitle(entry) {
    return entry.name.replace(/\.[^.]+$/, "") || entry.name;
}

async function readPlaylist(root, entry, folder, signal) {
    try {
        const data = await requestJson(endpoint("/api/list", root.id, folder), {signal});
        const tracks = (data.entries || []).filter(item => !item.is_dir && item.kind === "audio");
        if (!tracks.some(item => normalizePath(item.path) === normalizePath(entry.path))) tracks.unshift(entry);
        return tracks;
    } catch {
        return [entry];
    }
}

export async function createDriveAudioPlayer({ root, entry, content, onTrackChange, onStatus, signal }) {
    const folder = normalizePath(entry.path).split("/").slice(0, -1).join("/");
    const folderName = folder.split("/").pop() || root.label || root.name || root.id;
    const tracks = await readPlaylist(root, entry, folder, signal);
    if (signal.aborted) return;

    const player = document.getElementById("driveAudioPlayer").content.firstElementChild.cloneNode(true);
    const rowTemplate = document.getElementById("driveAudioTrack").content.firstElementChild;
    const control = name => player.querySelector('[data-audio="' + name + '"]');
    const audio = player.querySelector("audio");
    const bar = player.querySelector(".drive-audio-bar");
    const playButton = control("play");
    const elapsedLabel = control("elapsed");
    const durationLabel = control("duration");
    const seek = control("seek");
    const volume = control("volume");
    const mute = control("mute");
    const shuffle = control("shuffle");
    const repeat = control("repeat");
    const artwork = mountAudioArtwork(control("artwork"), control("cover"), root);

    let index = tracks.findIndex(item => normalizePath(item.path) === normalizePath(entry.path));
    let currentObjectUrl = "";
    let currentController = null;
    let preloaded = null;
    let loadSequence = 0;
    let playOnLoad = false;
    let randomOrder = false;
    let upcomingIndex = null;

    const trackList = control("tracks");
    const listEnd = document.createElement("div");
    listEnd.className = "drive-audio-list-end";
    listEnd.setAttribute("aria-hidden", "true");
    trackList.append(listEnd);
    let rowsShown = 0;
    let loadingRows = false;
    let listEndVisible = false;
    let destroyed = false;
    const rows = tracks.map((item, trackIndex) => {
        const row = document.importNode(rowTemplate, true);
        row.querySelector("strong").textContent = trackTitle(item);
        row.querySelector(".drive-audio-labels span").textContent = folderName;
        row.addEventListener("click", () => trackIndex === index ? togglePlayback() : loadTrack(trackIndex, true));
        return row;
    });
    const rowObserver = new IntersectionObserver(records => {
        listEndVisible = records.at(-1).isIntersecting;
        if (listEndVisible) void showTrackRows();
    }, {root: content, rootMargin: "160px 0px"});
    rowObserver.observe(listEnd);
    control("folder").textContent = folderName;
    audio.loop = true;
    audio.volume = readCachedVolume();
    shuffle.disabled = tracks.length < 2;
    control("previous").disabled = tracks.length < 2;
    control("next").disabled = tracks.length < 2;
    content.replaceChildren(player);
    content.classList.add("has-audio-player");

    async function showTrackRows() {
        if (loadingRows || destroyed || signal.aborted) return;
        loadingRows = true;
        while (listEndVisible && rowsShown < rows.length) {
            const row = rows[rowsShown];
            await artwork.prepareRow(row.querySelector("img"), tracks[rowsShown]);
            if (destroyed || signal.aborted) break;
            listEnd.before(row);
            rowsShown++;
            if (rowsShown < rows.length) await new Promise(resolve => requestAnimationFrame(resolve));
        }
        loadingRows = false;
        if (rowsShown === rows.length) {
            rowObserver.disconnect();
            listEnd.remove();
        }
    }

    function setButtonLabel(button, label) {
        button.title = label;
        button.setAttribute("aria-label", label);
    }

    function updatePlayback() {
        const playing = !audio.paused && !audio.ended;
        const showPause = playing || playOnLoad;
        playButton.classList.toggle("is-playing", showPause);
        rows[index].classList.toggle("is-playing", playing);
        setButtonLabel(playButton, showPause ? "Пауза" : "Воспроизвести");
    }

    function updateTime() {
        const duration = audio.duration;
        const ready = Boolean(currentObjectUrl) && Number.isFinite(duration) && duration > 0;
        const position = ready ? audio.currentTime / duration : 0;
        seek.disabled = !ready;
        seek.value = position;
        bar.style.setProperty("--drive-audio-progress", (100 * position) + "%");
        elapsedLabel.textContent = formatTime(ready ? audio.currentTime : 0);
        durationLabel.textContent = formatTime(ready ? duration : 0);
        if (ready) rows[index].querySelector(".drive-audio-track-duration").textContent = durationLabel.textContent;
    }

    function updateVolume() {
        const muted = audio.muted || audio.volume === 0;
        const level = audio.muted ? 0 : Math.round(audio.volume * 100);
        volume.value = level;
        volume.style.setProperty("--drive-audio-level", level + "%");
        mute.setAttribute("aria-pressed", String(muted));
        setButtonLabel(mute, muted ? "Включить звук" : "Выключить звук");
    }

    function clearPreload() {
        preloaded?.controller.abort();
        preloaded = null;
    }

    function nextTrack() {
        if (randomOrder && tracks.length > 1) {
            const offset = 1 + Math.floor(Math.random() * (tracks.length - 1));
            return (index + offset) % tracks.length;
        }
        return (index + 1) % tracks.length;
    }

    function planUpcomingTrack() {
        if (tracks.length < 2) return;
        upcomingIndex = nextTrack();
        artwork.preload(tracks[upcomingIndex]);
    }

    async function fetchBlob(item, controller) {
        const response = await fetch(fileUrl(root.id, item.path), {
            cache: "no-store",
            signal: controller.signal,
        });
        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            throw new Error(payload.error || "HTTP " + response.status);
        }
        return response.blob();
    }

    function preloadNext() {
        clearPreload();
        if (upcomingIndex === null) return;
        const nextIndex = upcomingIndex;
        const controller = new AbortController();
        const state = {index: nextIndex, controller, blob: null};
        preloaded = state;
        void fetchBlob(tracks[nextIndex], controller).then(blob => {
            if (preloaded === state) state.blob = blob;
        }).catch(() => {
            if (preloaded === state) preloaded = null;
        });
    }

    function reportError(error) {
        if (!signal.aborted && error?.name !== "AbortError") {
            onStatus(error instanceof Error ? error.message : "Не удалось воспроизвести аудио", true);
        }
    }

    function clearSource() {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
        if (currentObjectUrl) URL.revokeObjectURL(currentObjectUrl);
        currentObjectUrl = "";
    }

    async function loadTrack(nextIndex, autoplay, direction = Math.sign(nextIndex - index)) {
        const sequence = ++loadSequence;
        const cached = preloaded?.index === nextIndex ? preloaded.blob : null;
        clearPreload();
        currentController?.abort();
        const controller = new AbortController();
        currentController = controller;

        rows[index].classList.remove("active", "is-playing");
        rows[index].removeAttribute("aria-current");
        clearSource();
        index = nextIndex;
        playOnLoad = autoplay;
        const item = tracks[index];
        void artwork.show(item, direction);
        planUpcomingTrack();
        rows[index].classList.add("active");
        rows[index].setAttribute("aria-current", "true");
        control("title").textContent = trackTitle(item);
        onTrackChange(item);
        updatePlayback();
        updateTime();

        try {
            const blob = cached ?? await fetchBlob(item, controller);
            if (signal.aborted || sequence !== loadSequence) return;
            currentObjectUrl = URL.createObjectURL(blob);
            audio.src = currentObjectUrl;
            if (playOnLoad) {
                playOnLoad = false;
                await audio.play();
            }
            if (sequence === loadSequence) preloadNext();
        } catch (error) {
            if (sequence === loadSequence) reportError(error);
        } finally {
            if (sequence === loadSequence) {
                currentController = null;
                playOnLoad = false;
                updatePlayback();
            }
        }
    }

    async function togglePlayback() {
        if (currentController && !currentObjectUrl) {
            playOnLoad = !playOnLoad;
            updatePlayback();
        } else if (!currentObjectUrl) {
            await loadTrack(index, true);
        } else if (audio.paused) {
            await audio.play().catch(reportError);
        } else {
            audio.pause();
        }
    }

    for (const event of ["loadedmetadata", "durationchange", "timeupdate"]) audio.addEventListener(event, updateTime);
    for (const event of ["play", "pause", "ended"]) audio.addEventListener(event, updatePlayback);
    audio.addEventListener("ended", () => {
        if (upcomingIndex !== null) void loadTrack(upcomingIndex, true, 1);
    });
    audio.addEventListener("error", () => {
        if (currentObjectUrl) reportError(new Error("Не удалось воспроизвести аудио"));
    });
    audio.addEventListener("volumechange", () => {
        cacheVolume(audio.volume);
        updateVolume();
    });

    seek.addEventListener("input", () => {
        if (!seek.disabled) audio.currentTime = Number(seek.value) * audio.duration;
    });
    function setVolume(level) {
        audio.muted = false;
        audio.volume = Math.max(0, Math.min(1, level));
    }

    volume.addEventListener("input", () => setVolume(Number(volume.value) / 100));
    mute.closest(".drive-audio-volume").addEventListener("wheel", event => {
        if (!event.deltaY || event.ctrlKey) return;
        event.preventDefault();
        const step = event.deltaY < 0 ? 5 : -5;
        setVolume((Math.round(audio.volume * 100) + step) / 100);
    }, {passive: false});
    mute.addEventListener("click", () => {
        if (audio.volume === 0) audio.volume = 1;
        else audio.muted = !audio.muted;
    });
    playButton.addEventListener("click", togglePlayback);
    control("previous").addEventListener("click", () => loadTrack((index + tracks.length - 1) % tracks.length, true, -1));
    control("next").addEventListener("click", () => loadTrack(upcomingIndex, true, 1));
    repeat.addEventListener("click", () => {
        audio.loop = !audio.loop;
        repeat.setAttribute("aria-pressed", String(audio.loop));
    });
    shuffle.addEventListener("click", () => {
        randomOrder = !randomOrder;
        shuffle.setAttribute("aria-pressed", String(randomOrder));
        planUpcomingTrack();
        if (currentObjectUrl && !currentController) preloadNext();
    });

    updateVolume();
    void loadTrack(index, false);

    return {
        destroy() {
            destroyed = true;
            rowObserver.disconnect();
            loadSequence++;
            artwork.destroy();
            currentController?.abort();
            clearPreload();
            clearSource();
        },
    };
}
