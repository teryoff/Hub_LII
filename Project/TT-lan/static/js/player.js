(function () {
    "use strict";

    const video = document.getElementById("videoPlayer");
    const image = document.getElementById("imagePlayer");
    const mediaFrame = document.getElementById("mediaFrame");
    const feedShell = document.getElementById("videoContainer");
    const feedSidebar = document.querySelector(".feed-sidebar");
    const mediaStatus = document.getElementById("mediaStatus");
    const previousBtn = document.getElementById("previousBtn");
    const playPauseBtn = document.getElementById("playPauseBtn");
    const nextBtn = document.getElementById("nextBtn");
    const likeBtn = document.getElementById("likeBtn");
    const likedOnlyBtn = document.getElementById("likedOnlyBtn");
    const dislikeBtn = document.getElementById("dislikeBtn");
    const volumeBtn = document.getElementById("volumeBtn");
    const volumeSlider = document.getElementById("volumeSlider");
    const volumeTools = document.querySelector(".volume-tools");
    const content = document.getElementById("content");
    const stage = document.querySelector(".tiktok-stage");
    const favoritesView = document.getElementById("favoritesView");
    const favoritesCrumb = document.getElementById("favoritesCrumb");
    const favoritesSeparator = document.getElementById("favoritesSeparator");
    const feedCrumb = document.getElementById("feedCrumb");

    const IMAGE_FORMATS = new Set(["jpg", "jpeg", "png", "webp", "gif"]);
    const storagePrefix = document.querySelector('meta[name="ttlan-storage-prefix"]').content;
    const VOLUME_KEY = `${storagePrefix}-volume`;
    const MUTED_KEY = `${storagePrefix}-muted`;
    const LAST_VIDEO_KEY = `${storagePrefix}-last-video`;
    const NAVIGATION_MS = 220;
    const CLICK_DELAY_MS = 220;
    const feedHistory = window.TTFeedSelection.createHistory(150);

    let allVideos = [];
    let videos = [];
    let likes = new Set();
    let dislikes = new Set();
    let marksBusy = false;
    let selectionRevision = 0;
    let likedOnly = false;
    let gridOpen = false;
    let favoritesScroll = 0;
    let currentIndex = 0;
    let navigationLocked = false;
    let wheelLocked = false;
    let touchStartY = 0;
    let singleClickTimer = null;
    let navigationTimer = null;
    let navigationUnlockTimer = null;

    function pageFile() {
        return decodeURIComponent(window.location.pathname.slice(1));
    }

    function updateFeedList() {
        const available = new Set(allVideos);
        videos = likedOnly ? [...likes].reverse().filter(file => available.has(file)) : allVideos.slice();
    }

    function feedFromUrl() {
        likedOnly = new URLSearchParams(location.search).get("view") === "favorites";
        updateFeedList();
    }

    function writePage(file, replace = false) {
        const url = "/" + encodeURIComponent(file) + (likedOnly ? "?view=favorites" : "");
        const entryId = likedOnly || !file ? null : feedHistory.current()?.id ?? null;
        const samePage = url === location.pathname + location.search;
        if (samePage && history.state?.ttFeedEntry === entryId) return;
        const method = replace ? "replaceState" : "pushState";
        history[method]({...history.state, ttPage: file, ttFeedEntry: entryId}, "", url);
    }

    function cancelNavigation() {
        selectionRevision += 1;
        clearTimeout(navigationTimer);
        clearTimeout(navigationUnlockTimer);
        clearTimeout(singleClickTimer);
        navigationLocked = false;
        feedShell.classList.remove("is-moving-next", "is-moving-previous");
    }

    function updateBreadcrumbs() {
        favoritesCrumb.hidden = !likedOnly;
        favoritesSeparator.hidden = !likedOnly;
        feedCrumb.classList.toggle("breadcrumb-current", !likedOnly);
    }

    function showPlayer() {
        if (gridOpen) favoritesScroll = content.scrollTop;
        gridOpen = false;
        window.TTFavoritesGrid.hide();
        favoritesView.hidden = true;
        content.classList.remove("is-favorites-grid");
        content.scrollTop = 0;
        stage.hidden = false;
        updateBreadcrumbs();
    }

    function showFavoritesGrid(replaceHistory = false) {
        if (gridOpen) favoritesScroll = content.scrollTop;
        cancelNavigation();
        likedOnly = true;
        updateFeedList();
        stopCurrentMedia();
        setStatus("");
        gridOpen = true;
        stage.hidden = true;
        favoritesView.hidden = false;
        content.classList.add("is-favorites-grid");
        updateBreadcrumbs();
        window.TTFavoritesGrid.show(videos, openFavorite);
        content.scrollTop = favoritesScroll;
        writePage("", replaceHistory);
    }

    function openFavorite(file) {
        const index = videos.indexOf(file);
        if (!gridOpen || index < 0) return;
        cancelNavigation();
        currentIndex = index;
        showPlayer();
        playCurrent();
    }

    async function returnToFeed() {
        cancelNavigation();
        likedOnly = false;
        updateFeedList();
        showPlayer();
        const lastFile = feedHistory.current()?.file || window.localStorage.getItem(LAST_VIDEO_KEY);
        const savedIndex = videos.indexOf(lastFile);
        const revision = selectionRevision;
        const index = savedIndex >= 0 ? savedIndex : await window.TTFeedSelection.select(videos, dislikes, {
            cancelled: () => revision !== selectionRevision
        });
        if (revision !== selectionRevision) return;
        currentIndex = Math.max(0, index);
        playCurrent();
    }

    function restorePage() {
        cancelNavigation();
        feedFromUrl();
        const requestedFile = pageFile();
        if (likedOnly && !videos.includes(requestedFile)) {
            showFavoritesGrid(true);
            return;
        }
        showPlayer();
        const file = requestedFile || window.localStorage.getItem(LAST_VIDEO_KEY);
        const index = videos.indexOf(file);
        if (requestedFile && index < 0 && !likedOnly) {
            stopCurrentMedia();
            setStatus("TIKTOK NOT FOUND");
            updateLikeButtons();
            return;
        }
        currentIndex = Math.max(0, index);
        if (!likedOnly && videos.length) feedHistory.restore(videos[currentIndex], history.state?.ttFeedEntry);
        playCurrent({replaceHistory: true});
    }

    function extension(filename) {
        return String(filename).split(".").pop().toLowerCase();
    }

    function resetMediaFrameSize() {
        mediaFrame.style.removeProperty("width");
        mediaFrame.style.removeProperty("height");
    }

    function fitMediaFrame(sourceWidth, sourceHeight) {
        const width = Number(sourceWidth);
        const height = Number(sourceHeight);
        if (!(width > 0 && height > 0)) return;

        const mobile = window.matchMedia("(max-width: 768px)").matches;
        if (mobile) {
            mediaFrame.style.width = "100%";
            mediaFrame.style.height = "100%";
            feedShell.style.setProperty("--media-frame-width", "100%");
            return;
        }

        const viewportHeight = window.visualViewport
            ? window.visualViewport.height
            : window.innerHeight;
        const header = document.querySelector(".project-header");
        const headerHeight = header ? header.getBoundingClientRect().height : 48;
        const pageWidth = document.documentElement.clientWidth;
        const sidebarWidth = !feedSidebar
            ? 0
            : feedSidebar.getBoundingClientRect().width + 12;
        const maxWidth = Math.max(
            240,
            pageWidth - 56 - (sidebarWidth * 2)
        );
        const maxHeight = Math.max(
            240,
            Math.min(viewportHeight - headerHeight - 8, 920)
        );
        const scale = Math.min(maxWidth / width, maxHeight / height);

        const fittedWidth = Math.round(width * scale);
        mediaFrame.style.width = `${fittedWidth}px`;
        mediaFrame.style.height = `${Math.round(height * scale)}px`;
        feedShell.style.setProperty("--media-frame-width", `${fittedWidth}px`);
    }

    const loadingFrames = ["⠙", "⠸", "⠴", "⠦", "⠇", "⠋"];
    let loadingTimer = 0;
    function setStatus(message) {
        clearInterval(loadingTimer);
        loadingTimer = 0;
        mediaStatus.removeAttribute("aria-label");
        feedSidebar.hidden = allVideos.length === 0;
        mediaFrame.classList.toggle("is-loading", message === "LOADING");
        const emptyTitles = {"NO TIKTOKS":"Видео пока нет", "NO LIKED TIKTOKS":"Нет понравившихся видео", "TIKTOK NOT FOUND":"Видео не найдено"};
        const emptyTitle = emptyTitles[message];
        mediaStatus.classList.toggle('is-empty', Boolean(emptyTitle));
        mediaFrame.classList.toggle('is-empty', Boolean(emptyTitle));
        const errors={"HIDE FAILED":"Не удалось поставить дизлайк","LIKE FAILED":"Не удалось изменить лайк","FAILED TO LOAD TIKTOKS":"Не удалось загрузить видео","TIKTOK FOLDER IS UNAVAILABLE":"Папка видео недоступна","IMAGE CANNOT BE LOADED":"Не удалось загрузить изображение","BROWSER CANNOT PLAY THIS FILE":"Браузер не может воспроизвести этот файл"};
        if (errors[message]) { ProjectNotice.report(mediaStatus,errors[message]); mediaStatus.classList.add("is-hidden"); return; }
        ProjectNotice.clear("mediaStatus");
        if (emptyTitle) {
            const shape = message === 'NO LIKED TIKTOKS'
                ? '<path d="M20.5 4.8a5.2 5.2 0 0 0-7.3 0L12 6l-1.2-1.2a5.2 5.2 0 0 0-7.3 7.4L12 21l8.5-8.8a5.2 5.2 0 0 0 0-7.4Z"/>'
                : '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m10 9 5 3-5 3Z"/>';
            mediaStatus.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + shape + '</svg><strong></strong>';
            mediaStatus.querySelector('strong').textContent = emptyTitle;
            mediaStatus.classList.remove('is-hidden');
            return;
        }
        if (message === "LOADING") {
            const glyph = document.createElement("span");
            glyph.className = "media-loading-glyph";
            glyph.setAttribute("aria-hidden", "true");
            glyph.textContent = loadingFrames[0];
            mediaStatus.setAttribute("aria-label", "Загрузка");
            mediaStatus.replaceChildren(glyph);
            mediaStatus.classList.remove("is-hidden");
            let frame = 0;
            loadingTimer = setInterval(() => {
                frame = (frame + 1) % loadingFrames.length;
                glyph.textContent = loadingFrames[frame];
            }, 130);
            return;
        }
        mediaStatus.textContent = message;
        mediaStatus.classList.toggle("is-hidden", !message);
    }

    function updatePlayButton() {
        const isImage = image.style.display === "block";
        const isPlaying = !isImage && !video.paused && !video.ended;
        playPauseBtn.classList.toggle("is-playing", isPlaying);
        playPauseBtn.title = isPlaying ? "Пауза" : "Воспроизвести";
        playPauseBtn.setAttribute("aria-label", playPauseBtn.title);
    }

    function updateLikeButtons() {
        const file = videos[currentIndex] || "";
        const liked = Boolean(file) && likes.has(file);

        likeBtn.classList.toggle("is-active", liked);
        likeBtn.setAttribute("aria-pressed", String(liked));
        likedOnlyBtn.classList.toggle("is-active", likedOnly);
        likedOnlyBtn.setAttribute("aria-pressed", String(likedOnly));
        dislikeBtn.setAttribute("aria-pressed", String(dislikes.has(file)));
        previousBtn.disabled = !videos.length || (!likedOnly && !feedHistory.canMove(-1));
    }

    function updateVolumeUI() {
        const percent = Math.round(video.volume * 100);
        const muted = video.muted || percent === 0;
        volumeSlider.value = String(percent);
        volumeSlider.style.setProperty("--volume-fill", `${percent}%`);
        volumeBtn.classList.toggle("is-muted", muted);
        volumeBtn.title = muted ? "Включить звук" : "Выключить звук";
        volumeBtn.setAttribute("aria-label", volumeBtn.title);
    }

    function restoreVolume() {
        if (window.matchMedia("(max-width: 768px)").matches) {
            video.volume = 1;
            video.muted = false;
            updateVolumeUI();
            return;
        }

        const stored = window.localStorage.getItem(VOLUME_KEY);
        const storedMuted = window.localStorage.getItem(MUTED_KEY);
        const saved = stored === null ? 1 : Number(stored);
        video.volume = Number.isFinite(saved)
            ? Math.min(1, Math.max(0, saved))
            : 1;
        video.muted = storedMuted === null
            ? true
            : storedMuted === "true";
        updateVolumeUI();
    }

    function changeVolumeFromWheel(event) {
        event.preventDefault();
        event.stopPropagation();
        const direction = event.deltaY < 0 ? 1 : -1;
        const value = Math.min(1, Math.max(0, video.volume + (direction * 0.05)));
        video.volume = Math.round(value * 20) / 20;
        video.muted = video.volume === 0;
        window.localStorage.setItem(VOLUME_KEY, String(video.volume));
        window.localStorage.setItem(MUTED_KEY, String(video.muted));
        updateVolumeUI();
    }

    let manualPlayRevision = 0;
    function stopCurrentMedia() {
        manualPlayRevision++;
        ProjectNotice.clear('tt-manual-play');
        video.pause();
        video.removeAttribute("src");
        video.load();
        image.removeAttribute("src");
    }

    video.addEventListener('playing', () => ProjectNotice.clear('tt-manual-play'));
    async function startVideo(manual = false) {
        const request = ++manualPlayRevision;
        const source = video.currentSrc || video.src;
        ProjectNotice.clear('tt-manual-play');
        try {
            await video.play();
            if (request === manualPlayRevision) setStatus("");
        } catch (error) {
            if (request !== manualPlayRevision || (video.currentSrc || video.src) !== source) return;
            if (manual && error?.name !== 'AbortError' && video.paused && !video.error) {
                ProjectNotice.error('Не удалось начать воспроизведение видео',{key:'tt-manual-play'});
            }
            if (!video.error) setStatus("");
        }
        updatePlayButton();
    }

    function playCurrent({replaceHistory = false} = {}) {
        if (!videos.length) {
            stopCurrentMedia();
            setStatus(likedOnly ? "NO LIKED TIKTOKS" : "NO TIKTOKS");
            updateLikeButtons();
            writePage("", replaceHistory);
            return;
        }

        const file = videos[currentIndex];
        const isImage = IMAGE_FORMATS.has(extension(file));

        if (!likedOnly) feedHistory.restore(file);
        stopCurrentMedia();
        resetMediaFrameSize();
        updateLikeButtons();
        setStatus("LOADING");
        window.localStorage.setItem(LAST_VIDEO_KEY, file);
        writePage(file, replaceHistory);

        if (isImage) {
            video.style.display = "none";
            image.style.display = "block";
            image.src = `/video/${encodeURIComponent(file)}`;
            updatePlayButton();
            return;
        }

        image.style.display = "none";
        video.style.display = "block";
        video.src = `/video/${encodeURIComponent(file)}`;
        video.load();
        startVideo();
    }

    function move(direction) {
        if (gridOpen || !videos.length || navigationLocked) return;
        if (!likedOnly && direction < 0 && !feedHistory.canMove(-1)) return;

        navigationLocked = true;
        const className = direction > 0 ? "is-moving-next" : "is-moving-previous";
        feedShell.classList.remove("is-moving-next", "is-moving-previous");
        void feedShell.offsetWidth;
        feedShell.classList.add(className);

        const revision = ++selectionRevision;
        navigationTimer = window.setTimeout(async () => {
            let index;
            if (likedOnly) {
                index = (currentIndex + direction + videos.length) % videos.length;
            } else if (feedHistory.canMove(direction)) {
                index = videos.indexOf(feedHistory.move(direction).file);
            } else {
                index = await window.TTFeedSelection.select(videos, dislikes, {
                    cancelled: () => revision !== selectionRevision
                });
                if (revision !== selectionRevision || index < 0) return;
                feedHistory.append(videos[index]);
            }
            if (revision !== selectionRevision || index < 0) return;
            currentIndex = index;
            playCurrent();
        }, Math.floor(NAVIGATION_MS * 0.46));

        navigationUnlockTimer = window.setTimeout(() => {
            feedShell.classList.remove(className);
            navigationLocked = false;
        }, NAVIGATION_MS);
    }

    function togglePlayback() {
        if (image.style.display === "block" || !video.currentSrc) return;
        if (video.paused || video.ended) {
            startVideo(true);
        } else {
            manualPlayRevision++;
            ProjectNotice.clear('tt-manual-play');
            video.pause();
        }
    }

    async function toggleFullscreen() {
        try {
            if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                await mediaFrame.requestFullscreen();
            }
        } catch (error) {
            console.error("TikTokLAN fullscreen error", error);
            ProjectNotice.error('Не удалось включить полноэкранный режим',{key:'fullscreen'});
        }
    }

    async function blacklistCurrent() {
        if (!videos.length || marksBusy) return;

        const file = videos[currentIndex];
        setMarksBusy(true);
        try {
            const response = await fetch("/api/blacklist", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ file })
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
        } catch (error) {
            setStatus("HIDE FAILED");
            console.error("TikTokLAN blacklist error", error);
            return;
        } finally {
            setMarksBusy(false);
        }

        likes.delete(file);
        dislikes.add(file);
        rebuildFeed();
        if (videos[currentIndex] === file) move(1);
    }

    function setMarksBusy(value) {
        marksBusy = value;
        likeBtn.disabled = value;
        dislikeBtn.disabled = value;
    }

    function rebuildFeed() {
        const activeFile = videos[currentIndex];
        cancelNavigation();
        updateFeedList();
        if (gridOpen || (likedOnly && !videos.length)) {
            showFavoritesGrid(true);
            return;
        }
        const index = videos.indexOf(activeFile);
        currentIndex = index >= 0 ? index : Math.min(currentIndex, videos.length - 1);
        if (index < 0) playCurrent();
        else {
            if (!likedOnly) feedHistory.restore(activeFile);
            updateLikeButtons();
            writePage(activeFile);
        }
    }

    async function toggleLikeCurrent() {
        if (!videos.length || marksBusy) return;

        const file = videos[currentIndex];
        const liked = !likes.has(file);
        setMarksBusy(true);

        try {
            const response = await fetch("/api/likes", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ file, liked })
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
        } catch (error) {
            setStatus("LIKE FAILED");
            console.error("TikTokLAN like error", error);
            return;
        } finally {
            setMarksBusy(false);
        }

        if (liked) {
            likes.add(file);
            dislikes.delete(file);
        } else {
            likes.delete(file);
        }

        rebuildFeed();
    }

    async function loadVideos() {
        setStatus("LOADING");
        try {
            const [videosResponse, likesResponse] = await Promise.all([
                fetch("/api/videos", { cache: "no-store" }),
                fetch("/api/likes", { cache: "no-store" })
            ]);
            if (!videosResponse.ok) throw new Error(`Videos HTTP ${videosResponse.status}`);
            if (!likesResponse.ok) throw new Error(`Likes HTTP ${likesResponse.status}`);

            const data = await videosResponse.json();
            const likesData = await likesResponse.json();

            if (!data.folder_available) {
                setStatus("TIKTOK FOLDER IS UNAVAILABLE");
                return;
            }

            allVideos = Array.isArray(data.videos) ? data.videos.slice() : [];
            likes = new Set(Array.isArray(likesData.likes) ? likesData.likes : []);
            dislikes = new Set(Array.isArray(likesData.blacklist) ? likesData.blacklist : []);
            feedFromUrl();
            const requestedFile = pageFile();
            if (likedOnly && !videos.includes(requestedFile)) {
                showFavoritesGrid(true);
                return;
            }
            updateBreadcrumbs();
            const lastVideo = requestedFile || window.localStorage.getItem(LAST_VIDEO_KEY);
            const savedIndex = lastVideo ? videos.indexOf(lastVideo) : -1;
            if (requestedFile && savedIndex < 0 && !likedOnly) {
                setStatus("TIKTOK NOT FOUND");
                return;
            }
            const revision = ++selectionRevision;
            const index = savedIndex >= 0 ? savedIndex : likedOnly ? 0
                : await window.TTFeedSelection.select(videos, dislikes, {
                    cancelled: () => revision !== selectionRevision
                });
            if (revision !== selectionRevision || index < 0) {
                if (!videos.length) playCurrent({replaceHistory: true});
                return;
            }
            currentIndex = index;
            playCurrent({replaceHistory: true});
        } catch (error) {
            setStatus("FAILED TO LOAD TIKTOKS");
            console.error("TikTokLAN video list error", error);
        }
    }

    previousBtn.addEventListener("click", () => move(-1));
    nextBtn.addEventListener("click", () => move(1));
    playPauseBtn.addEventListener("click", togglePlayback);
    likeBtn.addEventListener("click", toggleLikeCurrent);
    likedOnlyBtn.addEventListener("click", () => showFavoritesGrid());
    document.getElementById("returnToFeed").addEventListener("click", returnToFeed);
    favoritesCrumb.addEventListener("click", event => {
        event.preventDefault();
        if (!gridOpen) showFavoritesGrid();
    });
    feedCrumb.addEventListener("click", event => {
        if (!likedOnly) return;
        event.preventDefault();
        returnToFeed();
    });
    dislikeBtn.addEventListener("click", blacklistCurrent);

    mediaFrame.addEventListener("click", (event) => {
        window.clearTimeout(singleClickTimer);
        singleClickTimer = window.setTimeout(togglePlayback, CLICK_DELAY_MS);
    });

    mediaFrame.addEventListener("dblclick", (event) => {
        event.preventDefault();
        window.clearTimeout(singleClickTimer);
        toggleFullscreen();
    });

    mediaFrame.addEventListener("wheel", (event) => {
        event.preventDefault();
        if (wheelLocked || Math.abs(event.deltaY) < 8) return;
        wheelLocked = true;
        move(event.deltaY > 0 ? 1 : -1);
        window.setTimeout(() => {
            wheelLocked = false;
        }, 360);
    }, { passive: false });

    mediaFrame.addEventListener("touchstart", (event) => {
        touchStartY = event.touches[0].clientY;
    }, { passive: true });

    mediaFrame.addEventListener("touchend", (event) => {
        const delta = touchStartY - event.changedTouches[0].clientY;
        if (Math.abs(delta) >= 50) move(delta > 0 ? 1 : -1);
    }, { passive: true });

    document.addEventListener("keydown", (event) => {
        if (gridOpen || event.target instanceof HTMLInputElement) return;

        if (event.code === "Space") {
            event.preventDefault();
            togglePlayback();
        } else if (event.code === "ArrowUp") {
            event.preventDefault();
            move(-1);
        } else if (event.code === "ArrowDown") {
            event.preventDefault();
            move(1);
        } else if (event.code === "ArrowLeft" && video.currentSrc) {
            event.preventDefault();
            video.currentTime = Math.max(0, video.currentTime - 5);
        } else if (event.code === "ArrowRight" && video.currentSrc) {
            event.preventDefault();
            video.currentTime = Math.min(video.duration || Infinity, video.currentTime + 5);
        } else if (event.code === "KeyF") {
            event.preventDefault();
            toggleFullscreen();
        }
    });

    volumeSlider.addEventListener("input", () => {
        const value = Number(volumeSlider.value) / 100;
        video.volume = value;
        video.muted = value === 0;
        window.localStorage.setItem(VOLUME_KEY, String(value));
        window.localStorage.setItem(MUTED_KEY, String(video.muted));
        updateVolumeUI();
    });

    volumeTools.addEventListener("wheel", changeVolumeFromWheel, { passive: false });

    volumeBtn.addEventListener("click", () => {
        video.muted = !video.muted;
        if (!video.muted && video.volume === 0) {
            video.volume = 1;
            window.localStorage.setItem(VOLUME_KEY, "1");
        }
        window.localStorage.setItem(MUTED_KEY, String(video.muted));
        updateVolumeUI();
    });

    image.addEventListener("load", () => {
        fitMediaFrame(image.naturalWidth, image.naturalHeight);
        setStatus("");
    });
    image.addEventListener("error", () => setStatus("IMAGE CANNOT BE LOADED"));
    video.addEventListener("loadedmetadata", () => {
        fitMediaFrame(video.videoWidth, video.videoHeight);
    });
    video.addEventListener("loadeddata", () => setStatus(""));
    video.addEventListener("playing", updatePlayButton);
    video.addEventListener("pause", updatePlayButton);
    video.addEventListener("volumechange", updateVolumeUI);
    video.addEventListener("error", () => {
        setStatus("BROWSER CANNOT PLAY THIS FILE");
        updatePlayButton();
    });
    window.addEventListener("resize", () => {
        if (image.style.display === "block") {
            fitMediaFrame(image.naturalWidth, image.naturalHeight);
        } else {
            fitMediaFrame(video.videoWidth, video.videoHeight);
        }
    });
    window.addEventListener("popstate", restorePage);
    window.addEventListener("pagehide", () => clearInterval(loadingTimer));
    window.addEventListener("pageshow", event => {
        if (event.persisted && mediaStatus.querySelector(".media-loading-glyph")) setStatus("LOADING");
    });

    restoreVolume();
    video.controls = false;
    video.loop = true;
    video.disablePictureInPicture = true;
    video.disableRemotePlayback = true;
    updatePlayButton();
    loadVideos();
})();
