import { endpoint, fileUrl, requestJson } from "./drive-api.js";
import { createElement, formatBytes, formatDate, normalizePath } from "./drive-utils.js";

const VOLUME_KEY = "drivelan.audioVolume.v1";

function readCachedVolume() {
    try {
        const cached = localStorage.getItem(VOLUME_KEY);
        if (cached === null) {
            return 1;
        }
        const value = Number(cached);
        return Number.isFinite(value) && value >= 0 && value <= 1 ? value : 1;
    } catch {
        return 1;
    }
}

function cacheVolume(value) {
    try {
        localStorage.setItem(VOLUME_KEY, String(value));
    } catch {
        // Воспроизведение доступно и при отключённом хранилище браузера.
    }
}

function formatTime(value) {
    if (!Number.isFinite(value) || value < 0) {
        return "0:00";
    }
    const minutes = Math.floor(value / 60);
    const seconds = Math.floor(value % 60);
    return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function trackTitle(entry) {
    return String(entry?.name || "NO TRACK").replace(/\.[^.]+$/, "");
}

function parentPath(path) {
    const parts = normalizePath(path).split("/").filter(Boolean);
    parts.pop();
    return parts.join("/");
}

async function readPlaylist(root, initialEntry, signal) {
    try {
        const data = await requestJson(endpoint("/api/list", root.id, parentPath(initialEntry.path)), {signal});
        const entries = (data.entries || []).filter((entry) => !entry.is_dir && entry.kind === "audio");
        return entries.length ? entries : [initialEntry];
    } catch {
        return [initialEntry];
    }
}

function createRoundButton(label, title) {
    const button = createElement("button", "drive-player-button", label);
    button.type = "button";
    button.title = title;
    return button;
}

export async function createDriveAudioPlayer({ root, entry, content, heading, subtitle, onStatus, signal }) {
    const playlist = await readPlaylist(root, entry, signal);
    if (signal.aborted) return;
    let index = Math.max(0, playlist.findIndex((item) => normalizePath(item.path) === normalizePath(entry.path)));
    let currentObjectUrl = "";
    let currentController = null;
    let preloadController = null;
    let preloaded = null;
    let loadSequence = 0;
    let audioContext = null;
    let analyser = null;
    let animationFrame = 0;

    const shell = createElement("section", "drive-audio-player");
    const coverRing = createElement("div", "drive-player-cover-ring");
    const volumeKnob = createElement("span", "drive-player-volume-knob");
    const cover = document.createElement("img");
    const title = createElement("div", "drive-player-title");
    const time = createElement("div", "drive-player-time", "0:00 / 0:00");
    const progress = createElement("button", "drive-player-progress");
    const progressFill = createElement("span", "drive-player-progress-fill");
    const controls = createElement("div", "drive-player-controls");
    const previousButton = createRoundButton("⏮️", "Предыдущий трек");
    const playButton = createRoundButton("😶", "Воспроизвести или поставить на паузу");
    const nextButton = createRoundButton("⏭️", "Следующий трек");
    const visualizer = document.createElement("canvas");
    const queue = createElement("div", "drive-player-queue");
    const audio = document.createElement("audio");

    cover.src = "/static/icons/icon.png";
    cover.alt = "DRIVELAN MUSIC";
    cover.className = "drive-player-cover";
    audio.preload = "auto";
    audio.loop = true;
    audio.volume = readCachedVolume();
    visualizer.className = "drive-player-visualizer";
    visualizer.width = 760;
    visualizer.height = 90;
    progress.type = "button";
    progress.title = "Перемотать аудио";
    progress.append(progressFill);
    coverRing.append(volumeKnob, cover);
    controls.append(previousButton, playButton, nextButton);
    shell.append(coverRing, title, time, progress, controls, visualizer, queue, audio);
    content.replaceChildren(shell);
    content.classList.add("has-audio-player");

    function updatePreviewMeta(item) {
        heading.textContent = item.name;
        subtitle.textContent = `АУДИО · ${formatBytes(item.size)} · ${formatDate(item.modified)}`;
    }

    function updatePlaybackUi() {
        const playing = !audio.paused && !audio.ended;
        playButton.textContent = playing ? "🤐" : "😶";
        cover.classList.toggle("playing", playing);
    }

    function updateVolumeKnob() {
        const angle = (135 - audio.volume * 90) * Math.PI / 180;
        const radius = coverRing.clientWidth * .48;
        const center = coverRing.clientWidth / 2;
        volumeKnob.style.left = `${center + Math.cos(angle) * radius - 7}px`;
        volumeKnob.style.top = `${center + Math.sin(angle) * radius - 7}px`;
    }

    function renderQueue() {
        queue.replaceChildren();
        playlist.forEach((item, itemIndex) => {
            const row = createElement("button", "drive-player-queue-track");
            const number = createElement("span", "drive-player-queue-number", String(itemIndex + 1));
            const name = createElement("span", "drive-player-queue-title", trackTitle(item));
            row.type = "button";
            row.title = "Воспроизвести: " + trackTitle(item);
            row.classList.toggle("active", itemIndex === index);
            row.append(number, name);
            row.addEventListener("click", () => loadTrack(itemIndex, true));
            queue.append(row);
        });
    }

    function clearPreloaded() {
        preloadController?.abort();
        preloadController = null;
        preloaded = null;
    }

    async function preloadNext() {
        clearPreloaded();
        if (playlist.length < 2) {
            return;
        }
        const nextIndex = (index + 1) % playlist.length;
        const item = playlist[nextIndex];
        const controller = new AbortController();
        preloadController = controller;
        try {
            const response = await fetch(fileUrl(root.id, item.path), {
                cache: "no-store",
                signal: controller.signal,
            });
            if (!response.ok) {
                return;
            }
            const blob = await response.blob();
            if (!controller.signal.aborted && preloadController === controller) {
                preloaded = { path: normalizePath(item.path), blob };
            }
        } catch (error) {
            if (error?.name !== "AbortError") {
                console.warn("DRIVELAN AUDIO PRELOAD:", error);
            }
        }
    }

    async function fetchTrack(item, sequence) {
        const normalized = normalizePath(item.path);
        if (preloaded?.path === normalized) {
            const blob = preloaded.blob;
            preloaded = null;
            return blob;
        }
        currentController?.abort();
        const controller = new AbortController();
        currentController = controller;
        const response = await fetch(fileUrl(root.id, item.path), {
            cache: "no-store",
            signal: controller.signal,
        });
        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            throw new Error(payload.error || `HTTP ${response.status}`);
        }
        const blob = await response.blob();
        if (sequence !== loadSequence) {
            throw new DOMException("Superseded", "AbortError");
        }
        return blob;
    }

    async function loadTrack(nextIndex, autoplay) {
        if (!playlist.length) {
            return;
        }
        index = (nextIndex + playlist.length) % playlist.length;
        const item = playlist[index];
        const sequence = ++loadSequence;
        title.textContent = trackTitle(item);
        time.textContent = "0:00 / 0:00";
        progressFill.style.width = "0%";
        updatePreviewMeta(item);
        renderQueue();
        onStatus("AUDIO LOADING...");

        try {
            const blob = await fetchTrack(item, sequence);
            if (sequence !== loadSequence) {
                return;
            }
            if (currentObjectUrl) {
                URL.revokeObjectURL(currentObjectUrl);
            }
            currentObjectUrl = URL.createObjectURL(blob);
            audio.src = currentObjectUrl;
            audio.load();
            if (autoplay) {
                await ensureAudioGraph();
                await audio.play();
            }
            onStatus("");
            preloadNext();
        } catch (error) {
            if (error?.name !== "AbortError") {
                onStatus(error instanceof Error ? error.message : "AUDIO LOAD ERROR", true);
            }
        }
    }

    async function ensureAudioGraph() {
        if (audioContext || !(window.AudioContext || window.webkitAudioContext)) {
            await audioContext?.resume();
            return;
        }
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
        const source = audioContext.createMediaElementSource(audio);
        analyser = audioContext.createAnalyser();
        analyser.fftSize = 128;
        source.connect(analyser);
        analyser.connect(audioContext.destination);
        drawVisualizer();
    }

    function drawVisualizer() {
        if (!analyser) {
            return;
        }
        const context = visualizer.getContext("2d");
        const values = new Uint8Array(analyser.frequencyBinCount);
        const draw = () => {
            animationFrame = requestAnimationFrame(draw);
            analyser.getByteFrequencyData(values);
            context.clearRect(0, 0, visualizer.width, visualizer.height);
            const width = visualizer.width / values.length;
            values.forEach((value, valueIndex) => {
                const height = value * .34;
                context.fillStyle = "#ffcc00";
                context.fillRect(valueIndex * width, visualizer.height - height, Math.max(1, width - 2), height);
            });
        };
        draw();
    }

    audio.addEventListener("loadedmetadata", () => {
        time.textContent = `${formatTime(audio.currentTime)} / ${formatTime(audio.duration)}`;
    });
    audio.addEventListener("timeupdate", () => {
        const percent = audio.duration ? audio.currentTime / audio.duration * 100 : 0;
        progressFill.style.width = `${percent}%`;
        time.textContent = `${formatTime(audio.currentTime)} / ${formatTime(audio.duration)}`;
    });
    audio.addEventListener("play", updatePlaybackUi);
    audio.addEventListener("pause", updatePlaybackUi);
    audio.addEventListener("volumechange", () => {
        cacheVolume(audio.volume);
        updateVolumeKnob();
    });
    progress.addEventListener("click", (event) => {
        if (!audio.duration) {
            return;
        }
        const rect = progress.getBoundingClientRect();
        audio.currentTime = audio.duration * Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    });
    coverRing.addEventListener("wheel", (event) => {
        event.preventDefault();
        audio.volume = Math.max(0, Math.min(1, audio.volume + (event.deltaY < 0 ? .05 : -.05)));
    }, { passive: false });
    previousButton.addEventListener("click", () => loadTrack(index - 1, true));
    playButton.addEventListener("click", async () => {
        if (!audio.currentSrc) {
            await loadTrack(index, true);
        } else if (audio.paused) {
            await ensureAudioGraph();
            await audio.play().catch((error) => onStatus(error.message, true));
        } else {
            audio.pause();
        }
    });
    nextButton.addEventListener("click", () => loadTrack(index + 1, true));

    updateVolumeKnob();
    renderQueue();
    void loadTrack(index, false);

    return {
        destroy() {
            loadSequence++;
            currentController?.abort();
            clearPreloaded();
            cancelAnimationFrame(animationFrame);
            audio.pause();
            audio.removeAttribute("src");
            audio.load();
            if (currentObjectUrl) {
                URL.revokeObjectURL(currentObjectUrl);
            }
            audioContext?.close();
        },
    };
}
