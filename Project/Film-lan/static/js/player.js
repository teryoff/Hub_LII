"use strict";
let manualPlayRevision = 0;

const video = document.getElementById("videoPlayer");
const placeholder = document.getElementById("placeholderImage");
const title = document.getElementById("currentTitle");
const episodes = document.getElementById("episodes");
const previousButton = document.getElementById("previousEpisode");
const playbackButton = document.getElementById("togglePlayback");
const nextButton = document.getElementById("nextEpisode");
const sidebarFolders = document.getElementById("sidebarFolders");
const playerArea = document.getElementById("playerArea");
const libraryView = document.getElementById("libraryView");
const watchView = document.getElementById("watchView");
const backToListButton = document.getElementById("backToList");
const sidebarToggle = document.getElementById("sidebarToggle");
const sidebarBackdrop = document.getElementById("sidebarBackdrop");
const emptyState = document.getElementById("emptyState");
const watchTitle = document.getElementById("watchTitle");
const watchMeta = document.getElementById("watchMeta");
const watchQueue = document.getElementById("watchQueue");
const watchNext = document.getElementById("watchNext");
const playerWrapper = document.getElementById("playerWrapper");
const playerPresentation = window.createVideoPresentation({
    wrapper: playerWrapper, video, watchView, showControls: showVideoProgressUi,
    moveMedia: movePlayerMedia, onKeyDown: handlePlayerKeyDown,
    resetFullscreen: () => orientationFullscreen.dismiss()
});
const fullscreenButton = document.getElementById("videoFullscreen");
const detachButton = document.getElementById("videoDetach");
const muteButton = document.getElementById("videoMute");
const orientationFullscreen = window.createVideoOrientationFullscreen({
    wrapper: playerWrapper,
    isWatching: () => watchView.classList.contains("is-open") && !playerPresentation.detached,
    setPseudoFullscreen
});
const touchGestures = window.createVideoTouchGestures({
    wrapper: playerWrapper,
    enabled: () => watchView.classList.contains("is-open") && Boolean(currentVideoUrl),
    identity: () => currentVideoUrl,
    onSingleTap: () => video.paused ? togglePlayback() : showVideoProgressUi(),
    onDoubleTap: side => side ? seekBySeconds(side * 10) : togglePlayerFullscreen()
});
const videoProgressUi = document.getElementById("videoProgressUi");
const videoSeek = document.getElementById("videoSeek");
const videoSeekFill = document.getElementById("videoSeekFill");
const videoBuffer = window.createVideoBuffer({video, element: document.getElementById("videoBuffered")});
const videoElapsed = document.getElementById("videoElapsed");
const videoDuration = document.getElementById("videoDuration");
const videoTiming = document.getElementById("videoTiming");
const desktopVolumeSlider = document.getElementById("desktopVolumeSlider");
const desktopVolumeControl = desktopVolumeSlider.closest(".desktop-volume-control");
const playbackSpeedButton = document.getElementById("playbackSpeed");
const autoContinueButton = document.getElementById("videoAutoContinue");
const breadcrumbNav = document.getElementById("breadcrumbNav");
const serviceBreadcrumb = document.getElementById("serviceBreadcrumb");
const watchHistory = window.createVideoWatchHistory(document.body.dataset.playbackScope);
const episodePreviews = window.createEpisodePreviews({
    history: watchHistory,
    urlFor: item => createVideoUrl(item.folder, item.name),
    enabled: () => !episodes.hidden && !libraryView.classList.contains('is-covered')
});
const playbackStorageKey = "lan-media-playback-v1";
const desktopVolumeStateKey = "videolan.desktopVolume";
const autoContinueKey = "videolan.autoContinue";
const {
    buildCurrentFolderEpisodes,
    folderLocalSeriesNumber
} = window.VideoEpisodeState;

video.playsInline = true;
video.controls = false;
video.disablePictureInPicture = false;
video.disableRemotePlayback = true;
video.setAttribute("playsinline", "");
video.setAttribute("webkit-playsinline", "");

let currentVideoUrl = "";
let currentVideoName = "";
let currentFolder = "";
let currentFolderEpisodes = [];
let currentEpisodeIndex = -1;
let browseRequestId = 0;
let pageRequestId = 0;
let catalogTimer = null;
let searchQuery = "";
let searchOrigin = "";
let searchOffset = 0;
let searchHasMore = false;
let searchLoading = false;
const catalogSearch = window.createVideoCatalogSearch({
    onSearch: query => loadSearch(query).catch(showCatalogError),
    onClear: clearCatalogSearch
});
window.addEventListener('pagehide', () => clearTimeout(catalogTimer));
let pendingSeek = null;
const restartWithinSeconds = 20;
let lastStateSaveAt = 0;
let savedEpisodeScrollTop = 0;
let desktopVolume = 1;
let autoContinue = true;
const playbackRates = [1, 2, 3, 5];
let playbackRateIndex = 0;
let progressHideTimer = null;
let volumePopupTimer = 0;
let playerClickTimer = null;
let isSeeking = false;
const playerClickDelay = 250;

try {
    const savedVolume = localStorage.getItem(desktopVolumeStateKey);
    if (savedVolume !== null && Number.isFinite(Number(savedVolume))) {
        desktopVolume = Math.max(0, Math.min(1, Number(savedVolume)));
    }
} catch {
    desktopVolume = 1;
}
try { autoContinue = localStorage.getItem(autoContinueKey) !== "off"; } catch {}

function readPlaybackState() {
    try {
        const state = JSON.parse(localStorage.getItem(playbackStorageKey) || "null");
        if (!state || typeof state.folder !== "string") {
            return null;
        }
        if (typeof state.file !== "string") state.file = "";
        if (typeof state.mode !== "string") state.mode = state.file ? "watch" : "list";
        if (typeof state.query !== "string") state.query = "";
        if (!Number.isFinite(Number(state.scrollTop))) state.scrollTop = 0;
        if (!Number.isFinite(Number(state.queueScrollTop))) state.queueScrollTop = 0;
        return state;
    } catch {
        return null;
    }
}

function playbackState() {
    return {
        folder: currentFolder,
        file: currentVideoName || "",
        time: currentVideoName ? Math.max(0, Number(pendingSeek?.time ?? video.currentTime) || 0) : 0,
        mode: watchView.classList.contains("is-open") ? "watch" : "list",
        query: searchQuery,
        scrollTop: watchView.classList.contains("is-open") ? savedEpisodeScrollTop : playerArea.scrollTop,
        queueScrollTop: watchQueue?.scrollTop || 0
    };
}

function savePlaybackState(force = false) {
    if (!currentFolder && !searchQuery) return;

    const now = Date.now();
    if (!force && now - lastStateSaveAt < 1500) return;
    lastStateSaveAt = now;

    if (currentVideoName && pendingSeek === null && video.readyState >= 1) {
        watchHistory.save(currentFolder, currentVideoName, video.currentTime, video.duration);
    }

    try {
        const state = playbackState();
        localStorage.setItem(playbackStorageKey, JSON.stringify(state));
        window.VideoPageNavigation.remember(state);
    } catch {
        // Воспроизведение работает и без доступа к хранилищу браузера.
    }
}

function reloadServiceRoot() {
    showServiceRoot();
}

function showServiceRoot(replace = false) {
    window.VideoErrorNotice.clear("catalog");
    savePlaybackState(true);
    leaveCatalogSearch();
    episodePreviews.reset();
    ++pageRequestId;
    ++browseRequestId;
    video.pause();
    audioTrackControl.reset();
    videoBuffer.reset();
    video.removeAttribute("src");
    currentFolder = "";
    currentVideoName = "";
    currentVideoUrl = "";
    currentFolderEpisodes = [];
    currentEpisodeIndex = -1;
    pendingSeek = null;
    clearCardPreviews(watchQueue);
    watchQueue.replaceChildren();
    clearCardPreviews(episodes);
    episodes.replaceChildren();
    closeWatchView({pause: false, navigate: false});
    video.style.display = "none";
    placeholder.style.display = "block";
    hidePlayerNotice();
    document.querySelectorAll(".folder.active").forEach(item => item.classList.remove("active"));
    setCurrentTitle("СЕРИИ");
    renderBreadcrumb();
    setEmptyState("Выберите раздел");
    syncControls();
    window.VideoPageNavigation.go({folder: "", file: "", mode: "root"}, replace);
}

async function restorePage(initial = false) {
    const requestId = ++pageRequestId;
    const target = await window.VideoPageNavigation.resolve(readPlaybackState(), initial);
    if (requestId !== pageRequestId) return;
    if (target.query) {
        await loadSearch(target.query, target, true);
        return;
    }
    if (target.mode === "root") {
        showServiceRoot(true);
        return;
    }
    await loadEpisodes(target.folder, target, true);
}

function scrollBreadcrumbToCurrent() {
    if (!breadcrumbNav) return;
    requestAnimationFrame(() => {
        breadcrumbNav.scrollLeft = breadcrumbNav.scrollWidth - breadcrumbNav.clientWidth;
    });
}

function renderBreadcrumb(folder = "") {
    if (!breadcrumbNav || !serviceBreadcrumb) return;

    breadcrumbNav.querySelectorAll("[data-folder-breadcrumb]").forEach(item => item.remove());

    const segments = String(folder || "").split("/").filter(Boolean);
    const isServiceRoot = segments.length === 0;
    serviceBreadcrumb.classList.toggle("breadcrumb-current", isServiceRoot);
    if (isServiceRoot) {
        serviceBreadcrumb.setAttribute("aria-current", "page");
    } else {
        serviceBreadcrumb.removeAttribute("aria-current");
    }

    let path = "";
    segments.forEach((segment, index) => {
        path = path ? `${path}/${segment}` : segment;
        const targetFolder = path;
        const isCurrent = index === segments.length - 1;

        const separator = document.createElement("span");
        separator.className = "breadcrumb-separator";
        separator.dataset.folderBreadcrumb = "true";
        separator.setAttribute("aria-hidden", "true");
        separator.textContent = "›";

        const link = document.createElement("a");
        link.className = `breadcrumb-link${isCurrent ? " breadcrumb-current" : ""}`;
        link.dataset.folderBreadcrumb = "true";
        link.href = window.VideoPageNavigation.path(targetFolder);
        link.textContent = segment;
        if (isCurrent) link.setAttribute("aria-current", "page");
        link.addEventListener("click", event => {
            event.preventDefault();
            if (isCurrent) {
                window.location.reload();
                return;
            }
            loadEpisodes(targetFolder).catch(showCatalogError);
        });

        breadcrumbNav.append(separator, link);
    });

    scrollBreadcrumbToCurrent();
}

serviceBreadcrumb?.addEventListener("click", event => {
    event.preventDefault();
    reloadServiceRoot();
});

function hidePlayerNotice() {
    manualPlayRevision++;
    window.VideoErrorNotice.clear('manual-play');
    window.VideoErrorNotice.clear("playback");
}

function showPlayerNotice(url) {
    window.VideoErrorNotice.show("playback", "Формат видео не поддерживается", {
        href: url, label: "Скачать", download: true
    });
}

function setCurrentTitle(text) {
    title.textContent = text || "СЕРИИ";
}

function showCatalogError(error) {
    window.VideoErrorNotice.show("catalog", error.message || String(error));
}

function cleanName(name) {
    return String(name || "")
        .replace(/\.[^.]+$/, "")
        .replace(/[_]+/g, " ")
        .trim() || String(name || "");
}

function fileExtension(fileName) {
    const match = String(fileName).match(/\.([^.]+)$/);
    return match ? match[1].toUpperCase() : "VIDEO";
}

function encodeMediaPath(path) {
    return String(path || "")
        .split("/")
        .filter(Boolean)
        .map(encodeURIComponent)
        .join("/");
}



function closeSidebar() {
    document.body.classList.remove("sidebar-open");
    sidebarToggle?.setAttribute("aria-expanded", "false");
}

function openSidebar() {
    document.body.classList.add("sidebar-open");
    sidebarToggle?.setAttribute("aria-expanded", "true");
}

function renderSidebarChrome() {
    const header = document.createElement("div");
    header.className = "sidebar-header";

    const heading = document.createElement("h2");
    heading.className = "sidebar-title";
    heading.textContent = "РАЗДЕЛЫ";
    header.append(heading);
    return header;
}

function setEmptyState(text, search = false) {
    if (!emptyState) return;
    emptyState.classList.toggle("is-search", search);
    const icon = search ? '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>'
        : '<path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>';
    emptyState.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + icon + '</svg><strong></strong>';
    emptyState.querySelector("strong").textContent = text;
    emptyState.hidden = false;
    episodes.hidden = true;
}

function showEpisodeFeed() {
    if (emptyState) emptyState.hidden = true;
    episodes.hidden = false;
}

function showMediaIcon(wrap, folder = false) {
    wrap.classList.add("media-placeholder");
    if (folder) wrap.classList.add("folder-placeholder");
    const shape = folder
        ? '<path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>'
        : '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m10 8 6 4-6 4Z"/>';
    wrap.insertAdjacentHTML("afterbegin", '<svg viewBox="0 0 24 24" aria-hidden="true">' + shape + '</svg>');
}

const cardPreviews = new Map();
let activeCardPreview = null;
const cardPreviewObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
        const job = cardPreviews.get(entry.target);
        if (job) job.visible = entry.isIntersecting;
    }
    loadNextCardPreview();
});

function loadNextCardPreview() {
    if (activeCardPreview) return;

    const job = Array.from(cardPreviews.values()).find(entry => entry.ready || (entry.visible && entry.card.isConnected));
    if (!job) return;
    activeCardPreview = job;
    const {card, wrap, image, url, folder} = job;

    function finish(loaded) {
        if (activeCardPreview !== job) return;
        cardPreviewObserver.unobserve(card);
        cardPreviews.delete(card);
        if (loaded) wrap.prepend(image);
        else showMediaIcon(wrap, folder);
        card.classList.remove("is-loading-preview");
        activeCardPreview = null;
        job.ready?.();
        loadNextCardPreview();
    }

    image.onload = () => image.decode().then(() => finish(true), () => finish(false));
    image.onerror = () => finish(false);
    image.src = url;
}

function clearCardPreviews(container) {
    for (const [card, job] of cardPreviews) {
        if (!container.contains(card) && !(container === episodes && job.ready)) continue;
        cardPreviewObserver.unobserve(card);
        cardPreviews.delete(card);
        if (activeCardPreview === job) {
            job.image.onload = job.image.onerror = null;
            job.image.removeAttribute("src");
            activeCardPreview = null;
        }
        job.ready?.();
    }
}

function appendPreview(card, wrap, url, className, folder = false) {
    if (!url) { showMediaIcon(wrap, folder); return; }
    const image = document.createElement("img");
    image.className = className;
    image.alt = "";
    image.decoding = "async";
    card.classList.add("is-loading-preview");
    cardPreviews.set(card, {card, wrap, image, url, folder, visible: false});
    cardPreviewObserver.observe(card);
}

function createThumb(card, badgeText = "", previewUrl = "", showBadge = false, folder = false) {
    const wrap = document.createElement("span");
    wrap.className = "episode-thumb-wrap";

    appendPreview(card, wrap, previewUrl, "episode-thumb", folder);

    if (showBadge || badgeText) {
        const badge = document.createElement("span");
        badge.className = "episode-badge";
        badge.textContent = badgeText;
        wrap.append(badge);
    }

    return wrap;
}

function createEpisodeCard({titleText, metaText, detailText, badgeText = "", previewUrl = "", showBadge = false, className = "", folder = false}) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `episode-card ${className}`.trim();
    button.title = (folder ? "Открыть папку: " : "Открыть видео: ") + titleText;

    const thumb = createThumb(button, badgeText, previewUrl, showBadge, folder);

    const copy = document.createElement("span");
    copy.className = "episode-copy";

    const name = document.createElement("span");
    name.className = "episode-title";
    name.textContent = titleText;

    const meta = document.createElement("span");
    meta.className = "episode-meta";
    meta.textContent = metaText;

    const detail = document.createElement("span");
    detail.className = "episode-detail";
    detail.textContent = detailText;

    copy.append(name, meta, detail);
    button.append(thumb, copy);
    return button;
}

function createQueueItem(item) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "queue-item";
    button.dataset.episodeIndex = String(item.localIndex);
    button.title = "Воспроизвести: " + (item.title || item.name || "видео");

    const thumbWrap = document.createElement("span");
    thumbWrap.className = "queue-thumb-wrap";

    appendPreview(button, thumbWrap, item.preview_data_url || item.preview_url || "", "queue-thumb");

    const duration = document.createElement("span");
    duration.className = "queue-duration";
    duration.textContent = item.duration_label || "";
    thumbWrap.append(duration);

    const copy = document.createElement("span");
    copy.className = "queue-copy";

    const name = document.createElement("span");
    name.className = "queue-title";
    name.textContent = item.title || cleanName(item.name);

    const position = document.createElement("span");
    position.className = "queue-position";
    position.textContent = [`Серия ${item.seriesNumber}`, item.extension].filter(Boolean).join(" • ");
    copy.append(name, position);
    button.append(thumbWrap, copy);
    button.addEventListener("click", () => playEpisode(item.localIndex));
    return button;
}

function renderWatchQueue(scrollTop = 0) {
    if (!watchQueue) return;

    clearCardPreviews(watchQueue);
    const fragment = document.createDocumentFragment();
    currentFolderEpisodes.forEach(item => {
        item.queueButton = createQueueItem(item);
        fragment.appendChild(item.queueButton);
    });
    watchQueue.replaceChildren(fragment);
    requestAnimationFrame(() => {
        watchQueue.scrollTop = Math.max(0, Number(scrollTop) || 0);
        syncQueueState({ensureVisible: false});
    });
}

function syncQueueState({ensureVisible = true} = {}) {
    if (!watchQueue) return;

    currentFolderEpisodes.forEach((item, index) => {
        const isCurrent = index === currentEpisodeIndex;
        item.queueButton?.classList.toggle("is-current", isCurrent);
        if (isCurrent) {
            item.queueButton?.setAttribute("aria-current", "true");
        } else {
            item.queueButton?.removeAttribute("aria-current");
        }
    });

    if (!ensureVisible || currentEpisodeIndex < 0) return;
    const active = currentFolderEpisodes[currentEpisodeIndex]?.queueButton;
    if (!active) return;

    const itemTop = active.offsetTop;
    const itemBottom = itemTop + active.offsetHeight;
    const viewportTop = watchQueue.scrollTop;
    const viewportBottom = viewportTop + watchQueue.clientHeight;
    if (itemTop < viewportTop) {
        watchQueue.scrollTop = itemTop;
    } else if (itemBottom > viewportBottom) {
        watchQueue.scrollTop = itemBottom - watchQueue.clientHeight;
    }
}

function normalizeFolderItems(data, parentFolder) {
    if (Array.isArray(data.folder_items)) {
        return data.folder_items;
    }

    return [...(data.folders || [])].map(name => ({
        type: "folder",
        name,
        title: cleanName(name),
        path: parentFolder ? `${parentFolder}/${name}` : name,
        preview_url: ""
    }));
}

function normalizeEpisodeItems(data, folder) {
    if (Array.isArray(data.episode_items)) {
        return data.episode_items;
    }

    return [...(data.episodes || [])].map(name => ({
        type: "video",
        name,
        title: cleanName(name),
        folder,
        extension: fileExtension(name),
        size_label: "",
        duration_label: "",
        preview_url: ""
    }));
}


function writeWatchMeta(selected, index) {
    if (!watchMeta || !selected) return;

    const parts = [
        `Раздел: ${selected.folder}`,
        `Серия ${folderLocalSeriesNumber(index)}`,
        selected.extension || fileExtension(selected.name),
        selected.size_label,
        selected.duration_label
    ].filter(Boolean);
    watchMeta.textContent = parts.join(" • ");
}



function formatPlaybackTime(seconds) {
    const safeSeconds = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0;
    const hours = Math.floor(safeSeconds / 3600);
    const minutes = Math.floor((safeSeconds % 3600) / 60);
    const remainingSeconds = safeSeconds % 60;

    if (hours > 0) {
        return `${hours}:${String(minutes).padStart(2, "0")}:${String(remainingSeconds).padStart(2, "0")}`;
    }
    return `${minutes}:${String(remainingSeconds).padStart(2, "0")}`;
}

function updateVideoProgressUi() {
    const duration = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
    const currentTime = duration
        ? Math.min(Math.max(0, video.currentTime || 0), duration)
        : Math.max(0, video.currentTime || 0);
    const progress = duration ? (isSeeking ? Number(videoSeek.value) / 1000 : currentTime / duration) : 0;

    if (!isSeeking) videoSeek.value = String(Math.round(progress * 1000));
    videoSeekFill.style.width = `${progress * 100}%`;
    const elapsedText = formatPlaybackTime(isSeeking && duration ? duration * progress : currentTime);
    const durationText = formatPlaybackTime(duration);
    if (videoElapsed.textContent !== elapsedText) videoElapsed.textContent = elapsedText;
    if (videoDuration.textContent !== durationText) videoDuration.textContent = durationText;
    const timingText = `${elapsedText} / ${durationText}`;
    if (videoTiming.textContent !== timingText) videoTiming.textContent = timingText;
    videoSeek.setAttribute("aria-valuetext", `${elapsedText} из ${durationText}`);
    const width = videoSeek.clientWidth;
    const halfLabel = videoElapsed.offsetWidth / 2;
    const thumb = 6 + Math.max(0, width - 12) * progress;
    const labelPosition = Math.max(halfLabel, Math.min(width - halfLabel, thumb - 22));
    videoElapsed.style.setProperty("--video-time-position", labelPosition + "px");
    videoDuration.classList.toggle("is-overlapped", Math.max(labelPosition + halfLabel, thumb + 6) + 8 > width - videoDuration.offsetWidth);
}

new ResizeObserver(updateVideoProgressUi).observe(videoSeek);

function setVideoProgressVisible(visible) {
    videoProgressUi.classList.toggle("is-visible", visible);
}

function clearProgressHideTimer() {
    if (progressHideTimer !== null) {
        clearTimeout(progressHideTimer);
        progressHideTimer = null;
    }
}

function scheduleVideoProgressHide() {
    clearProgressHideTimer();
    const hoveringTimeline = videoSeek.matches(":hover") &&
        videoSeek.ownerDocument.defaultView?.matchMedia("(min-width: 761px) and (hover: hover) and (pointer: fine)").matches;
    if (video.paused || isSeeking || hoveringTimeline || videoProgressUi.querySelector(":focus-visible, .video-settings:not([hidden]), .desktop-volume-control:hover")) {
        setVideoProgressVisible(true);
        return;
    }

    progressHideTimer = window.setTimeout(() => {
        setVideoProgressVisible(false);
        progressHideTimer = null;
    }, 1500);
}

function showVideoProgressUi() {
    setVideoProgressVisible(true);
    scheduleVideoProgressHide();
}

function seekFromControl() {
    const duration = Number(video.duration);
    if (!Number.isFinite(duration) || duration <= 0) return;

    video.currentTime = duration * (Number(videoSeek.value) / 1000);
    updateVideoProgressUi();
}

function seekBySeconds(deltaSeconds) {
    const currentTime = Number(video.currentTime);
    if (!Number.isFinite(currentTime)) return;

    const duration = Number(video.duration);
    const maximum = Number.isFinite(duration) && duration > 0 ? duration : Infinity;
    video.currentTime = Math.min(maximum, Math.max(0, currentTime + deltaSeconds));
    updateVideoProgressUi();
    showVideoProgressUi();
    savePlaybackState(true);
}

function finishSeeking() {
    isSeeking = false;
    videoSeek.classList.remove("is-seeking");
    seekFromControl();
    savePlaybackState(true);
    scheduleVideoProgressHide();
}

function applyNativeVolume() {
    video.defaultMuted = false;
    video.muted = false;
    video.removeAttribute("muted");
    video.volume = desktopVolume;

    const percent = Math.round(desktopVolume * 100);
    const muted = percent === 0;
    muteButton.setAttribute("aria-pressed", String(muted));
    muteButton.title = muted ? "Включить звук" : "Выключить звук";
    muteButton.setAttribute("aria-label", muteButton.title);
    desktopVolumeSlider.value = String(percent);
    desktopVolumeSlider.style.setProperty("--desktop-volume-fill", `${percent}%`);
}

function setDesktopVolume(value) {
    desktopVolume = Math.max(0, Math.min(1, Number(value) || 0));

    try {
        localStorage.setItem(desktopVolumeStateKey, String(desktopVolume));
    } catch {
        // Воспроизведение работает и без доступа к хранилищу браузера.
    }

    applyNativeVolume();
}

function changeVolumeFromWheel(event) {
    event.preventDefault();
    setDesktopVolume(desktopVolume + (event.deltaY < 0 ? 0.05 : -0.05));
}

function cyclePlaybackSpeed() {
    playbackRateIndex = (playbackRateIndex + 1) % playbackRates.length;
    const rate = playbackRates[playbackRateIndex];
    video.defaultPlaybackRate = rate;
    video.playbackRate = rate;
    playbackSpeedButton.textContent = `${rate}x`;
    playbackSpeedButton.setAttribute("aria-label", `Скорость воспроизведения: ${rate}x`);
}

function syncControls() {
    const hasEpisode = currentEpisodeIndex >= 0 && currentEpisodeIndex < currentFolderEpisodes.length;
    previousButton.disabled = !hasEpisode || currentEpisodeIndex === 0;
    nextButton.disabled = !hasEpisode || currentEpisodeIndex >= currentFolderEpisodes.length - 1;
    playbackButton.disabled = !hasEpisode;
    playbackSpeedButton.disabled = !hasEpisode;
    desktopVolumeSlider.disabled = !hasEpisode;
    muteButton.disabled = !hasEpisode;
    detachButton.disabled = !hasEpisode;
    videoSeek.disabled = !hasEpisode;
    playbackButton.classList.toggle("is-playing", !video.paused);
    playbackButton.title = video.paused ? "Воспроизвести" : "Пауза";
    playbackButton.setAttribute("aria-label", playbackButton.title);

    if (!hasEpisode || !watchNext) {
        if (watchNext) watchNext.textContent = "";
        return;
    }

    const next = currentFolderEpisodes[currentEpisodeIndex + 1];
    watchNext.textContent = next ? `Следующая: ${cleanName(next.name)}` : "";
}

function createVideoUrl(folder, fileName) {
    return `/video/${encodeMediaPath(folder)}/${encodeURIComponent(fileName)}`;
}

function openWatchView() {
    episodePreviews.stop();
    const wasOpen = watchView.classList.contains("is-open");
    if (!wasOpen) savedEpisodeScrollTop = playerArea.scrollTop;
    closeSidebar();
    document.body.classList.add("video-watching");
    playerArea.classList.add("is-watching");
    libraryView.classList.add("is-covered");
    watchView.hidden = false;
    watchView.classList.add("is-open");
    orientationFullscreen.sync();
    if (!wasOpen) requestAnimationFrame(() => { playerArea.scrollTop = 0; });
    savePlaybackState(true);
}

function movePlayerMedia(move, {native, resume, startPlayback = false}) {
    const source = video.getAttribute("src");
    const shouldPlay = startPlayback || (!video.paused && !video.ended);
    if (!native && source && resume) {
        pendingSeek ??= {time: video.ended && startPlayback ? 0 : Number(video.currentTime) || 0, fromHistory: false};
    }
    move();
    if (!source || !resume) return;
    if (!native) {
        video.load();
        video.playbackRate = playbackRates[playbackRateIndex];
        applyNativeVolume();
    }
    if (!shouldPlay || (native && !video.paused && !video.ended)) return;
    const owner = video.ownerDocument;
    video.play().catch(error => {
        if (video.ownerDocument !== owner || video.getAttribute("src") !== source) return;
        syncControls();
        if (error.name === "NotAllowedError" && watchView.classList.contains("is-open")) {
            ProjectNotice.show("Нажмите Play, чтобы продолжить", {key:"video-resume-window", kind:"status"});
        }
    });
}

function closeWatchView({pause = true, navigate = true} = {}) {
    playerPresentation.close();
    ProjectNotice.clear("video-resume-window");
    ProjectNotice.clear("video-audio-progress");
    touchGestures.reset();
    clearPlayerClickTimer();
    hidePlayerNotice();
    window.VideoErrorNotice.clear("audio");
    if (navigate) savePlaybackState(true);
    orientationFullscreen.reset();
    document.body.classList.remove("video-watching");
    playerArea.classList.remove("is-watching");
    watchView.classList.remove("is-open");
    watchView.hidden = true;
    libraryView.classList.remove("is-covered");
    if (pause) video.pause();
    if (navigate) window.VideoPageNavigation.go(playbackState());
    requestAnimationFrame(() => {
        playerArea.scrollTop = savedEpisodeScrollTop;
        savePlaybackState(true);
    });
}

const audioTrackControl = window.createAudioTrackControl({
    video,
    button: document.getElementById("audioTracks"),
    optionsList: document.getElementById("videoAudioOptions"),
    replaceSource(url) {
        if (!video.error && video.readyState >= 1 && video.getAttribute("src") && new URL(video.getAttribute("src"), location.href).href === new URL(url, location.href).href) return;
        const resume = !video.paused;
        const rate = video.playbackRate;
        pendingSeek ??= {time: Number.isFinite(video.currentTime) ? video.currentTime : 0, fromHistory: false};
        videoBuffer.reset(url);
        video.src = url;
        video.load();
        video.playbackRate = rate;
        applyNativeVolume();
        if (resume) video.play().catch(() => syncControls());
    }
});

function playEpisode(index, options = {}) {
    if (index < 0 || index >= currentFolderEpisodes.length) return;
    touchGestures.reset();
    clearPlayerClickTimer();

    const autoplay = options.autoplay !== false;
    const selected = currentFolderEpisodes[index];

    ++pageRequestId;
    savePlaybackState(true);
    episodePreviews.stop();
    const position = options.position === undefined
        ? watchHistory.get(selected.folder, selected.name).time : Number(options.position) || 0;
    video.pause();
    video.removeAttribute("src");

    currentEpisodeIndex = index;
    currentVideoName = selected.name;
    currentVideoUrl = createVideoUrl(selected.folder, selected.name);
    currentFolder = selected.folder;
    pendingSeek = position > 0 ? {time: position, fromHistory: true} : null;

    hidePlayerNotice();
    videoBuffer.reset(currentVideoUrl);
    video.src = currentVideoUrl;
    video.load();
    audioTrackControl.load(selected.folder, selected.name, currentVideoUrl);
    video.playbackRate = playbackRates[playbackRateIndex];
    updateVideoProgressUi();
    setVideoProgressVisible(true);
    placeholder.style.display = "none";
    video.style.display = "block";
    openWatchView();
    window.VideoPageNavigation.go(playbackState(), options.replaceHistory === true);

    document.querySelectorAll("#episodes .episode-button.active").forEach(
        button => button.classList.remove("active")
    );
    selected.button?.classList.add("active");
    syncQueueState();

    if (watchTitle) watchTitle.textContent = selected.title || cleanName(selected.name);
    writeWatchMeta(selected, index);

    syncControls();
    if (autoplay) {
        video.play().catch(() => syncControls());
    }
}

function playRelative(offset) {
    playEpisode(currentEpisodeIndex + offset);
}

video.addEventListener('playing', () => window.VideoErrorNotice.clear('manual-play'));
function togglePlayback() {
    if (!watchView.classList.contains("is-open") || !currentVideoUrl) return;
    const request = ++manualPlayRevision;
    window.VideoErrorNotice.clear('manual-play');

    if (video.paused) {
        const source = video.currentSrc || video.src;
        video.play().catch(error => {
            syncControls();
            if (error?.name !== 'AbortError' && request === manualPlayRevision &&
                watchView.classList.contains('is-open') && video.paused && !video.error &&
                (video.currentSrc || video.src) === source) {
                window.VideoErrorNotice.show('manual-play','Не удалось начать воспроизведение видео');
            }
        });
    } else {
        video.pause();
    }
}

function clearPlayerClickTimer() {
    if (playerClickTimer === null) return;

    clearTimeout(playerClickTimer);
    playerClickTimer = null;
}

function isPlayerSurfaceClick(event) {
    return event.button === 0 && !event.target.closest("#videoProgressUi");
}

function handlePlayerClick(event) {
    if (!isPlayerSurfaceClick(event)) return;

    if (event.detail > 1) {
        clearPlayerClickTimer();
        return;
    }

    clearPlayerClickTimer();
    playerClickTimer = setTimeout(() => {
        playerClickTimer = null;
        togglePlayback();
    }, playerClickDelay);
}

function handlePlayerDoubleClick(event) {
    if (!isPlayerSurfaceClick(event)) return;

    event.preventDefault();
    clearPlayerClickTimer();
    togglePlayerFullscreen();
}

function isEditableTarget(target) {
    return Boolean(target?.closest?.("input, textarea, select, [contenteditable='true']"));
}

function setPseudoFullscreen(active) {
    playerWrapper.classList.toggle("is-pseudo-fullscreen", active);
    document.body.classList.toggle("player-pseudo-fullscreen", active);
    syncFullscreenButton();
}

function syncFullscreenButton() {
    const active = document.fullscreenElement === playerWrapper ||
        document.webkitFullscreenElement === playerWrapper ||
        playerWrapper.classList.contains("is-pseudo-fullscreen");
    fullscreenButton.setAttribute("aria-pressed", String(active));
    fullscreenButton.title = active ? "Выйти из полного экрана" : "Полный экран";
    fullscreenButton.setAttribute("aria-label", fullscreenButton.title);
}

function togglePlayerFullscreen() {
    if (!playerPresentation.detached) orientationFullscreen.toggle();
}

async function loadFolders() {
    const response = await fetch("/api/folders");
    if (!response.ok) throw new Error("Не удалось загрузить разделы");
    const data = await response.json();
    window.VideoErrorNotice.clear("catalog");
    if (data.catalog?.status === 'running' && !data.folders.length) {
        if (!new URLSearchParams(location.search).get("q")?.trim()) setEmptyState('Подготовка библиотеки');
        clearTimeout(catalogTimer);
        catalogTimer = setTimeout(() => loadFolders().catch(showCatalogError), 1500);
        return;
    }
    if (data.catalog?.status === 'error' && !data.folders.length) {
        showCatalogError('Ошибка подготовки каталога. Повторите сканирование в настройках Hub.');
        return;
    }
    sidebarFolders.replaceChildren(renderSidebarChrome());

    const folders = normalizeFolderItems(data, "");
    folders.forEach(folder => {
        const button = document.createElement("button");
        button.type = "button";
        const name = document.createElement("span");
        name.className = "folder-name";
        name.textContent = folder.title || folder.name;
        button.title = "Открыть раздел: " + name.textContent;
        button.append(name);
        button.className = "folder";
        button.dataset.folder = folder.name;
        button.addEventListener("click", () => {
            document.querySelectorAll(".folder.active").forEach(
                item => item.classList.remove("active")
            );
            button.classList.add("active");
            closeSidebar();
            loadEpisodes(folder.path || folder.name).catch(showCatalogError);
        });
        sidebarFolders.appendChild(button);
    });

    if (folders.length === 0 && !new URLSearchParams(location.search).get("q")?.trim()) {
        setEmptyState("Разделы не найдены");
        return;
    }

    await restorePage(true);
}

function leaveCatalogSearch() {
    searchQuery = "";
    searchOrigin = "";
    searchOffset = 0;
    searchHasMore = false;
    searchLoading = false;
    catalogSearch.reset();
}

function clearCatalogSearch() {
    if (!searchQuery) return;
    const origin = searchOrigin;
    if (origin) loadEpisodes(origin).catch(showCatalogError);
    else showServiceRoot();
}

function loadMoreSearch() {
    if (searchQuery && searchHasMore && !searchLoading &&
        playerArea.scrollHeight - playerArea.scrollTop - playerArea.clientHeight < 300) {
        loadSearch(searchQuery, null, true, true).catch(showCatalogError);
    }
}

async function loadSearch(query, restoreState = null, replaceHistory = false, append = false) {
    query = String(query || "").trim();
    if (!query) { clearCatalogSearch(); return; }
    if (append && (searchLoading || !searchHasMore || query !== searchQuery)) return;
    const previousQuery = searchQuery;
    if (!append) {
        savePlaybackState(true);
        if (!previousQuery) searchOrigin = currentFolder;
        clearCardPreviews(episodes);
        episodePreviews.stop();
        video.pause();
        video.removeAttribute("src");
        audioTrackControl.reset();
        videoBuffer.reset();
        currentFolder = "";
        currentVideoName = "";
        currentVideoUrl = "";
        currentFolderEpisodes = [];
        currentEpisodeIndex = -1;
        pendingSeek = null;
        searchQuery = query;
        searchOffset = 0;
        searchHasMore = false;
        catalogSearch.setQuery(query);
        clearCardPreviews(watchQueue);
        watchQueue.replaceChildren();
        closeWatchView({pause: false, navigate: false});
        hidePlayerNotice();
        syncControls();
        setCurrentTitle("ПОИСК");
        renderBreadcrumb();
        const separator = document.createElement("span");
        separator.className = "breadcrumb-separator";
        separator.dataset.folderBreadcrumb = "true";
        separator.textContent = "›";
        const crumb = document.createElement("a");
        crumb.className = "breadcrumb-link breadcrumb-current";
        crumb.dataset.folderBreadcrumb = "true";
        crumb.href = "/?q=" + encodeURIComponent(query);
        crumb.textContent = "ПОИСК";
        crumb.setAttribute("aria-current", "page");
        breadcrumbNav.append(separator, crumb);
        scrollBreadcrumbToCurrent();
        document.querySelectorAll("#sidebar .folder.active").forEach(button => button.classList.remove("active"));
        window.VideoPageNavigation.go(playbackState(), replaceHistory || Boolean(previousQuery));
        savePlaybackState(true);
    }
    const offset = append ? searchOffset : 0;
    const requestId = ++browseRequestId;
    const pageId = ++pageRequestId;
    searchLoading = true;
    try {
        const response = await fetch("/api/search?" + new URLSearchParams({q: query, offset, limit: 120}));
        if (!response.ok) throw new Error("Не удалось выполнить поиск");
        const data = await response.json();
        if (requestId !== browseRequestId || pageId !== pageRequestId || query !== searchQuery) return;
        window.VideoErrorNotice.clear("catalog");
        const items = data.episode_items || [];
        const cards = document.createDocumentFragment();
        for (const item of items) {
            const button = createEpisodeCard({
                titleText: item.title || cleanName(item.name),
                metaText: item.folder,
                detailText: item.name,
                badgeText: item.duration_label || "",
                previewUrl: item.preview_url || "",
                showBadge: true,
                className: "episode-button search-result"
            });
            button.addEventListener("click", () => {
                loadEpisodes(item.folder, {folder: item.folder, file: item.name, mode: "watch", autoplay: true}).catch(showCatalogError);
            });
            cards.append(button);
        }
        if (!append) {
            const first = cardPreviews.get(cards.firstElementChild);
            if (first) {
                await new Promise(resolve => {
                    first.ready = resolve;
                    loadNextCardPreview();
                });
                if (requestId !== browseRequestId || pageId !== pageRequestId || query !== searchQuery) {
                    clearCardPreviews(cards);
                    return;
                }
            }
            episodePreviews.reset();
        }
        [...cards.children].forEach((button, index) => episodePreviews.bind(button, items[index]));
        if (append) episodes.append(cards);
        else episodes.replaceChildren(cards);
        searchOffset = offset + items.length;
        searchHasMore = Boolean(data.has_more) && searchOffset > offset;
        if (episodes.children.length) showEpisodeFeed();
        else setEmptyState("НЕЧЕГО НЕ НАЙДЕНО", true);
        if (!append) requestAnimationFrame(() => { playerArea.scrollTop = Number(restoreState?.scrollTop) || 0; });
    } catch (error) {
        if (requestId !== browseRequestId || pageId !== pageRequestId || query !== searchQuery) return;
        searchHasMore = false;
        throw error;
    } finally {
        if (requestId === browseRequestId) searchLoading = false;
    }
    requestAnimationFrame(loadMoreSearch);
}

playerArea.addEventListener("scroll", loadMoreSearch, {passive: true});
window.addEventListener("resize", loadMoreSearch);

async function appendFolderCards(folder, subfolders, items) {
    const count = subfolders.length + items.length;
    for (let index = 0; index < count; index += 1) {
        if (index) await new Promise(resolve => requestAnimationFrame(resolve));
        if (currentFolderEpisodes !== items) return;

        if (index < subfolders.length) {
            const subfolder = subfolders[index];
            const path = subfolder.path || `${folder}/${subfolder.name}`;
            const button = createEpisodeCard({
                titleText: subfolder.title || subfolder.name,
                metaText: "Папка",
                detailText: path,
                previewUrl: subfolder.preview_url || "",
                className: "collection-card",
                folder: true
            });
            button.addEventListener("click", () => loadEpisodes(path).catch(showCatalogError));
            episodes.appendChild(button);
            continue;
        }

        const item = items[index - subfolders.length];
        const button = createEpisodeCard({
            titleText: item.title,
            metaText: [`Серия ${item.seriesNumber}`, item.extension, item.size_label]
                .filter(Boolean).join(" • "),
            detailText: item.name,
            badgeText: item.duration_label || "",
            previewUrl: item.preview_url || "",
            showBadge: true,
            className: "episode-button"
        });
        episodePreviews.bind(button, item);
        button.addEventListener("click", () => playEpisode(item.localIndex));
        button.classList.toggle("active", item.localIndex === currentEpisodeIndex);
        item.button = button;
        episodes.appendChild(button);
    }
}

async function loadEpisodes(folder, restoreState = null, replaceHistory = false) {
    savePlaybackState(true);
    episodePreviews.stop();

    const pageId = ++pageRequestId;
    const requestId = ++browseRequestId;
    const response = await fetch(`/api/browse/${encodeURIComponent(folder)}`);
    if (!response.ok) throw new Error("Раздел или видео не найдено");
    const data = await response.json();
    if (requestId !== browseRequestId || pageId !== pageRequestId) return;

    episodePreviews.reset();
    window.VideoErrorNotice.clear("catalog");
    leaveCatalogSearch();


    currentFolder = folder;
    currentVideoName = "";
    currentVideoUrl = "";
    audioTrackControl.reset();
    currentFolderEpisodes = [];
    currentEpisodeIndex = -1;
    savedEpisodeScrollTop = Number(restoreState?.scrollTop) || 0;
    pendingSeek = null;
    video.pause();
    video.removeAttribute("src");
    video.style.display = "none";
    placeholder.style.display = "block";
    clearCardPreviews(episodes);
    episodes.replaceChildren();
    hidePlayerNotice();
    closeWatchView({pause: false, navigate: false});
    syncControls();
    setCurrentTitle(String(folder).split("/").filter(Boolean).pop());
    renderBreadcrumb(folder);
    document.querySelectorAll("#sidebar .folder").forEach(button => {
        button.classList.toggle("active", button.dataset.folder === folder.split("/")[0]);
    });
    savePlaybackState(true);


    const subfolders = normalizeFolderItems(data, folder);
    const items = buildCurrentFolderEpisodes(normalizeEpisodeItems(data, folder), folder);
    for (const item of items) {
        item.title = item.title || cleanName(item.name);
        item.extension = item.extension || fileExtension(item.name);
        item.size_label = item.size_label || "";
        item.duration_label = item.duration_label || "";
    }
    currentFolderEpisodes = items;
    renderWatchQueue(restoreState?.queueScrollTop);

    if (subfolders.length || items.length) showEpisodeFeed();
    else setEmptyState("В разделе нет видео");
    const rendering = appendFolderCards(folder, subfolders, items);

    if (restoreState && restoreState.folder === currentFolder && restoreState.mode !== "list") {
        const restoredIndex = currentFolderEpisodes.findIndex(item => item.name === restoreState.file);
        if (restoredIndex >= 0) {
            playEpisode(restoredIndex, {
                autoplay: restoreState.autoplay === true,
                position: Number(restoreState.time) || watchHistory.get(currentFolder, restoreState.file).time,
                replaceHistory
            });
            await rendering;
            return;
        }
    }

    syncControls();
    window.VideoPageNavigation.go(playbackState(), replaceHistory);
    await rendering;
    if (restoreState?.folder === folder && requestId === browseRequestId && pageId === pageRequestId) {
        playerArea.scrollTop = Number(restoreState.scrollTop) || 0;
    }
}

previousButton.addEventListener("click", () => playRelative(-1));
nextButton.addEventListener("click", () => playRelative(1));
playbackButton.addEventListener("click", togglePlayback);
playbackSpeedButton.addEventListener("click", cyclePlaybackSpeed);
function renderAutoContinue() {
    autoContinueButton.setAttribute("aria-pressed", String(autoContinue));
    autoContinueButton.textContent = autoContinue ? "Вкл" : "Выкл";
    autoContinueButton.setAttribute("aria-label", "Автопродолжение: " + autoContinueButton.textContent);
}
autoContinueButton.addEventListener("click", () => {
    autoContinue = !autoContinue;
    try { localStorage.setItem(autoContinueKey, autoContinue ? "on" : "off"); } catch {}
    renderAutoContinue();
});
renderAutoContinue();
fullscreenButton.addEventListener("click", togglePlayerFullscreen);
document.addEventListener("fullscreenchange", syncFullscreenButton);
document.addEventListener("webkitfullscreenchange", syncFullscreenButton);
let volumeBeforeMute = 1;
muteButton.addEventListener("click", () => {
    if (desktopVolume > 0) {
        volumeBeforeMute = desktopVolume;
        setDesktopVolume(0);
    } else {
        setDesktopVolume(volumeBeforeMute);
    }
});
desktopVolumeSlider.addEventListener("input", () => {
    setDesktopVolume(Number(desktopVolumeSlider.value) / 100);
});
desktopVolumeControl?.addEventListener(
    "wheel",
    changeVolumeFromWheel,
    {passive: false}
);
videoSeek.addEventListener("pointerdown", () => {
    isSeeking = true;
    videoSeek.classList.add("is-seeking");
    clearProgressHideTimer();
    setVideoProgressVisible(true);
});
videoSeek.addEventListener("input", seekFromControl);
videoSeek.addEventListener("change", finishSeeking);
videoSeek.addEventListener("pointerup", finishSeeking);
videoSeek.addEventListener("pointercancel", finishSeeking);
videoSeek.addEventListener("pointerleave", scheduleVideoProgressHide);
videoProgressUi.addEventListener("focusin", showVideoProgressUi);
videoProgressUi.addEventListener("focusout", () => {
    setTimeout(scheduleVideoProgressHide, 0);
});

backToListButton.addEventListener("click", () => closeWatchView({pause: true}));
sidebarToggle?.addEventListener("click", () => {
    if (document.body.classList.contains("sidebar-open")) {
        closeSidebar();
    } else {
        openSidebar();
    }
});
sidebarBackdrop?.addEventListener("click", closeSidebar);
playerWrapper.addEventListener("click", handlePlayerClick);
playerWrapper.addEventListener("dblclick", handlePlayerDoubleClick);
playerWrapper.addEventListener("pointerenter", showVideoProgressUi);
playerWrapper.addEventListener("pointermove", showVideoProgressUi, {passive: true});
playerWrapper.addEventListener("pointerleave", scheduleVideoProgressHide);
playerArea.addEventListener("scroll", () => savePlaybackState(false), {passive: true});
watchQueue?.addEventListener("scroll", () => savePlaybackState(false), {passive: true});

function handlePlayerKeyDown(event) {
    if (event.key === "Escape" && playerPresentation.dismissSettings()) {
        event.preventDefault();
        return;
    }
    if (
        (event.key === "ArrowUp" || event.key === "ArrowDown") &&
        watchView.classList.contains("is-open") &&
        currentVideoName &&
        !event.defaultPrevented &&
        !event.isComposing &&
        !event.ctrlKey &&
        !event.altKey &&
        !event.metaKey &&
        !event.shiftKey &&
        !event.target?.isContentEditable &&
        !isEditableTarget(event.target)
    ) {
        event.preventDefault();
        const step = event.key === "ArrowUp" ? 5 : -5;
        setDesktopVolume((Math.round(desktopVolume * 100) + step) / 100);
        desktopVolumeControl.classList.add("volume-keyboard-open");
        clearTimeout(volumePopupTimer);
        volumePopupTimer = setTimeout(() => desktopVolumeControl.classList.remove("volume-keyboard-open"), 1500);
        showVideoProgressUi();
        return;
    }

    const isPlaybackShortcut = event.code === "Space" || event.key === " ";
    const isFullscreenShortcut = event.code === "KeyF" || event.key.toLowerCase() === "f";
    const seekDirection = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;

    if (
        isPlaybackShortcut && watchView.classList.contains("is-open") &&
        !isEditableTarget(event.target) && !event.target.closest?.("button, a") &&
        !event.ctrlKey &&
        !event.altKey &&
        !event.metaKey
    ) {
        event.preventDefault();
        if (!event.repeat) togglePlayback();
        return;
    }

    if (
        seekDirection !== 0 &&
        currentVideoName &&
        !event.ctrlKey &&
        !event.altKey &&
        !event.metaKey &&
        !isEditableTarget(event.target)
    ) {
        event.preventDefault();
        seekBySeconds(seekDirection * 5);
        return;
    }

    if (event.key === "Escape" && playerWrapper.classList.contains("is-pseudo-fullscreen")) {
        event.preventDefault();
        orientationFullscreen.dismiss();
        return;
    }

    if (
        !isFullscreenShortcut ||
        event.ctrlKey ||
        event.altKey ||
        event.metaKey ||
        isEditableTarget(event.target)
    ) {
        return;
    }

    event.preventDefault();
    togglePlayerFullscreen();
}
document.addEventListener("keydown", handlePlayerKeyDown);

video.addEventListener("play", () => {
    ProjectNotice.clear("video-resume-window");
    syncControls();
    showVideoProgressUi();
});
video.addEventListener("pause", () => {
    syncControls();
    clearProgressHideTimer();
    setVideoProgressVisible(true);
    savePlaybackState(true);
});
video.addEventListener("timeupdate", () => {
    updateVideoProgressUi();
    savePlaybackState(false);
});
video.addEventListener("seeked", () => {
    updateVideoProgressUi();
    savePlaybackState(true);
});
video.addEventListener("durationchange", updateVideoProgressUi);
video.addEventListener("ended", () => {
    if (autoContinue && currentEpisodeIndex < currentFolderEpisodes.length - 1) {
        playRelative(1);
        return;
    }
    syncControls();
    showVideoProgressUi();
});
video.addEventListener("loadedmetadata", () => {
    if (pendingSeek !== null) {
        const {time, fromHistory} = pendingSeek;
        const duration = video.duration;
        const hasDuration = Number.isFinite(duration) && duration > 0;
        const restart = fromHistory && hasDuration && duration - time <= restartWithinSeconds;
        const maximum = hasDuration ? Math.max(0, duration - 0.25) : time;
        const position = restart ? 0 : Math.min(time, maximum);
        pendingSeek = null;
        if (video.currentTime !== position) video.currentTime = position;
    }
    updateVideoProgressUi();
});
video.addEventListener("loadeddata", () => {
    hidePlayerNotice();
    video.style.display = "block";
    placeholder.style.display = "none";
    syncControls();
    savePlaybackState(true);
});
video.addEventListener("error", () => {
    if (currentVideoUrl) showPlayerNotice(currentVideoUrl);
    syncControls();
});

document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") savePlaybackState(true);
});
window.addEventListener("pagehide", () => savePlaybackState(true));
window.addEventListener("resize", scrollBreadcrumbToCurrent);
window.addEventListener("popstate", () => {
    restorePage().catch(showCatalogError);
});

setCurrentTitle("СЕРИИ");
renderBreadcrumb();
if (new URLSearchParams(location.search).get("q")?.trim()) showEpisodeFeed();
else setEmptyState("Выберите раздел");
applyNativeVolume();
updateVideoProgressUi();
loadFolders().catch(showCatalogError);
