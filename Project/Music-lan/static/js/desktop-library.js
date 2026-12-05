(function(){
    "use strict";

    const overlay = document.getElementById("musicLibraryOverlay");
    const panel = document.getElementById("musicLibraryPanel");
    const title = document.getElementById("musicLibraryTitle");
    const content = document.getElementById("musicLibraryContent");
    const sentinel = document.getElementById("musicLibrarySentinel");
    const likedShortcutsContainer = document.getElementById(
        "musicLibraryLikedShortcuts"
    );
    const navigation = [
        ...document.querySelectorAll("[data-library-section]")
    ];

    if([
        overlay,
        panel,
        title,
        content,
        sentinel
    ].some(element => !element)){
        return;
    }

    const PAGE_SIZE = 1;
    const TRACKS_PAGE_SIZE = 50;
    const FAVORITE_TRACKS_FOLDER = ':favorite-tracks:';
    const FAVORITE_TRACKS_LABEL = 'Лайкнутое';
    const FAVORITE_TRACKS_COVER = '/static/icons/icon/liked-tracks.png';
    const uploadFrames = ['⠙', '⠸', '⠴', '⠦', '⠇', '⠋'];
    const trackCountRules = new Intl.PluralRules('ru');
    const trackCountLabels = {one:'трек',few:'трека',many:'треков',other:'треков'};
    const desktopLayout = window.matchMedia("(min-width:769px)");
    const routes = window.MusicLibraryRoutes;
    let favoriteCoverUrl = routes.favorite_cover || FAVORITE_TRACKS_COVER;
    let initialNavigation = true;
    let restoringHistory = false;
    const fallbackImage = "/static/icons/icon/music-placeholder.png";
    let activeSection = "";
    let activeScope = null;
    let mixView = null;
    let offset = 0;
    let loading = false;
    let hasMore = false;
    let requestToken = 0;
    let catalogRetryTimer = 0;
    let rememberedState = readLocationState();
    const sectionCache = new Map();
    const folderPreviewCache = new Map();
    const likesApi = window.MusicLibraryLikes;
    const libraryLikes = likesApi
        ? new likesApi.LibraryLikesStore()
        : null;
    let folderPreviewOpen = false;
    let folderPreviewFolder = "";
    let favoriteTrackQuery = '';
    const searchInput = document.getElementById('musicSearch');
    let searchQuery = '';
    let searchTimer = 0;

    function readLocationState(){
        const url = new URL(location.href);
        let path;
        try { path = decodeURIComponent(url.pathname).replace(/\/+$/,'') || '/'; }
        catch { return {section:'tracks',previewFolder:'',previewTitle:''}; }
        if(path === '/') return {section:''};
        if(path === decodeURIComponent(routes.search)) {
            return {section:'search',query:url.searchParams.get('q') || ''};
        }
        if(path === decodeURIComponent(routes.favorite_tracks)) {
            return {section:'tracks',previewFolder:FAVORITE_TRACKS_FOLDER,previewTitle:FAVORITE_TRACKS_LABEL};
        }
        for(const link of navigation) {
            const section = link.dataset.librarySection;
            const base = decodeURIComponent(new URL(link.href).pathname);
            if(path !== base && !path.startsWith(base+'/')) continue;
            const root = normalizePath(routes.roots[section]);
            const suffix = path.slice(base.length+1);
            const folder = normalizePath(url.searchParams.get('folder') || (suffix && root ? root+'/'+suffix : ''));
            return {section,previewFolder:folder,previewTitle:routes.folder_labels?.[folder] || folder.split('/').pop() || ''};
        }
        return {section:'tracks',previewFolder:'',previewTitle:''};
    }

    function libraryUrl(section,folder='',query='') {
        if(!section) return '/';
        if(section === 'tracks' && folder === FAVORITE_TRACKS_FOLDER) return routes.favorite_tracks;
        const link = navigation.find(item => item.dataset.librarySection === section);
        const url = new URL(section === 'search' ? routes.search : link.href,location.origin);
        if(section === 'search') {
            url.searchParams.set('q',query);
        }else if(folder) {
            folder = normalizePath(folder);
            const root = normalizePath(routes.roots[section]);
            if(root && folder.toLocaleLowerCase().startsWith(root.toLocaleLowerCase()+'/')) {
                url.pathname += '/' + folder.slice(root.length+1).split('/').map(encodeURIComponent).join('/');
            }else{
                url.searchParams.set('folder',folder);
            }
        }
        return url.pathname + url.search;
    }

    function saveState(){
        window.MusicLibraryBreadcrumbs.render({
            section:rememberedState.section,
            label:rememberedState.section==='search'?'ПОИСК':sectionLabel(rememberedState.section),
            folder:normalizePath(rememberedState.previewFolder),
            folderLabel:rememberedState.previewFolder === FAVORITE_TRACKS_FOLDER ? FAVORITE_TRACKS_LABEL : routes.folder_labels?.[rememberedState.previewFolder] || '',
            root:normalizePath(routes.roots[rememberedState.section]),
            query:rememberedState.query,
            link:libraryUrl
        });
        if(restoringHistory) return;
        const url = libraryUrl(rememberedState.section,rememberedState.previewFolder,rememberedState.query);
        if(url === location.pathname+location.search) return;
        history[initialNavigation ? 'replaceState' : 'pushState'](null,'',url);
    }

    function nativeNavigation(event) {
        return event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
    }

    function normalizePath(value){
        return String(value || "")
            .replace(/\\/g,"/")
            .replace(/^\/+|\/+$/g,"");
    }

    function normalizeTrackIdentity(value){
        return normalizePath(value).toLocaleLowerCase();
    }

    function entityTypeForSection(section){
        return ({
            albums:"album",
            artists:"artist",
            playlists:"playlist"
        })[section] || "folder";
    }

    function sectionForEntityType(type){
        return ({
            album:"albums",
            artist:"artists",
            playlist:"playlists",
            folder:"playlists"
        })[String(type || "")] || "playlists";
    }

    function syncShortcutHeart(button){
        const liked = libraryLikes?.has(button.dataset.shortcutType,button.dataset.shortcutId) === true;
        const label = liked ? "Убрать из избранного" : "Добавить в избранное";
        button.classList.toggle("is-liked",liked);
        button.setAttribute("aria-pressed",String(liked));
        button.setAttribute("aria-label",label);
        button.title = label;
    }

    function syncShortcutHearts(){
        content.querySelectorAll("[data-library-shortcut-key]").forEach(syncShortcutHeart);
    }

    function createShortcutHeart(item,section,className){
        const shortcut = {type:item.shortcutType || entityTypeForSection(section),id:item.folder,name:item.name};
        const heart = document.createElement("button");
        heart.type = "button";
        heart.className = "ui-button " + className;
        heart.textContent = "♥";
        heart.dataset.libraryShortcutKey = likesApi?.shortcutKey(shortcut.type,shortcut.id) || "";
        heart.dataset.shortcutType = shortcut.type;
        heart.dataset.shortcutId = shortcut.id;
        syncShortcutHeart(heart);
        heart.addEventListener("click",event => toggleShortcut(event,heart,shortcut));
        return heart;
    }

    function renderLikedShortcuts(){
        if(!likedShortcutsContainer || !libraryLikes) return;
        const shortcuts = libraryLikes.list();
        const fragment = document.createDocumentFragment();
        shortcuts.forEach(shortcut => {
            const button = document.createElement("a");
            button.href = libraryUrl(sectionForEntityType(shortcut.type),shortcut.id);
            button.className = "music-library-nav-item music-library-nav-shortcut";
            button.innerHTML = "<span aria-hidden=\"true\">♥</span><strong></strong>";
            button.querySelector("strong").textContent = shortcut.name;
            button.title = "Открыть избранное: " + shortcut.name;
            button.addEventListener("click",event => {
                if(nativeNavigation(event)) return;
                event.preventDefault();
                const section = sectionForEntityType(shortcut.type);
                const sectionButton = navigation.find(
                    item => item.dataset.librarySection === section
                );
                if(!sectionButton) return;
                openSection(section,sectionButton);
                openFolderPreview({
                    folder:shortcut.id,
                    name:shortcut.name
                });
            });
            fragment.appendChild(button);
        });
        likedShortcutsContainer.replaceChildren(fragment);
        document.getElementById("musicLibraryShortcutsHeading").hidden = likedShortcutsContainer.hidden = !shortcuts.length;
        syncShortcutHearts();
        if(activeSection === 'tracks' && !folderPreviewOpen && activeScope?.mode === 'favorites'){
            renderFavoriteFolders();
        }
    }

    async function loadLikedShortcuts(){
        if(!libraryLikes) return;
        try{
            await libraryLikes.load();
            renderLikedShortcuts();
        }catch(error){
            console.log("MUSIC LIKES LOAD ERROR:",error);
            ProjectNotice.error('Не удалось загрузить избранные папки',{key:'music-shortcuts',passive:true});
        }
    }

    async function toggleShortcut(event,button,shortcut){
        likesApi?.stopControlEvent(event);
        if(!libraryLikes || button.disabled) return;
        button.disabled = true;
        try{
            await libraryLikes.load();
            const liked = !libraryLikes.has(shortcut.type,shortcut.id);
            await libraryLikes.setShortcut(shortcut,liked);
            renderLikedShortcuts();
        }catch(error){
            console.log("MUSIC SHORTCUT ERROR:",error);
            ProjectNotice.error('Не удалось изменить избранную папку',{key:'music-shortcut-action'});
        }finally{
            button.disabled = false;
            syncShortcutHearts();
        }
    }

    function currentPlayingFile(){
        const library = window.MusicPlayerLibrary;
        if(!library || typeof library.currentFile !== "function"){
            return "";
        }
        return normalizeTrackIdentity(library.currentFile());
    }

    function syncPlayingTrackRows(){
        const currentFile = currentPlayingFile();
        content.querySelectorAll("[data-library-track-file]").forEach(row => {
            row.classList.toggle(
                "is-playing",
                Boolean(currentFile) &&
                normalizeTrackIdentity(row.dataset.libraryTrackFile) === currentFile
            );
        });
    }

    function isInsideFolder(file,folder){
        const normalizedFile = normalizePath(file);
        const normalizedFolder = normalizePath(folder);
        return Boolean(
            normalizedFolder &&
            normalizedFile.startsWith(`${normalizedFolder}/`)
        );
    }

    function isTrackListSection(section){
        return ['podcasts_books','search'].includes(section) || (section === 'tracks' && isFavoriteTracksView());
    }

    function isFavoriteTracksView(){
        return activeSection === 'tracks' && folderPreviewFolder === FAVORITE_TRACKS_FOLDER;
    }

    function queueForScope(scope){
        if(scope?.mode === "favorites" || scope?.mode === "files"){
            const files = Array.isArray(scope.files) ? scope.files : [];
            return typeof window.MusicOrderTrackFiles === "function"
                ? window.MusicOrderTrackFiles(files) : [...files];
        }
        let files = (Array.isArray(allTracks) ? allTracks : [])
            .map(item => String(item && item.file || ""))
            .filter(Boolean);

        if(typeof window.MusicOrderTrackFiles === "function"){
            files = window.MusicOrderTrackFiles(files);
        }

        if(!scope || !scope.folder){
            return files;
        }

        if(scope.mode === "include"){
            return files.filter(file => isInsideFolder(file,scope.folder));
        }

        if(scope.mode === "exclude"){
            return files.filter(file => !isInsideFolder(file,scope.folder));
        }

        return files;
    }

    function restoreLibrary(){
        overlay.hidden = false;
        if(rememberedState.section === 'search') {
            searchInput.value = rememberedState.query || '';
            runSearch();
            return;
        }
        searchInput.value = '';
        searchQuery = '';
        const {previewFolder,previewTitle,section} = rememberedState;
        if(!section) {
            clearCatalogRetry();
            requestToken += 1;
            loading = hasMore = false;
            activeSection = '';
            activeScope = null;
            setFolderPreviewState(false,'');
            setPanelView();
            content.classList.remove('is-track-list');
            navigation.forEach(item => item.classList.remove('is-active'));
            title.textContent = 'МЕДИАТЕКА';
            saveState();
            showStatus('ВЫБЕРИТЕ РАЗДЕЛ','is-overview');
            return;
        }
        const button = navigation.find(item => item.dataset.librarySection === section);
        if(button){
            if(previewFolder && ['tracks','albums','artists','playlists'].includes(section)){
                requestToken += 1;
                loading = false;
                activeSection = section;
                activeScope = null;
                panel.hidden = false;
                panel.scrollTop = 0;
                navigation.forEach(item => item.classList.toggle("is-active",item === button));
                setPanelView();
                openFolderPreview({
                    folder:previewFolder,
                    name:previewTitle || previewFolder.split("/").filter(Boolean).pop()
                });
                return;
            }
            openSection(section,button);
            return;
        }
        openSection("tracks",navigation.find(button => button.dataset.librarySection === "tracks"));
    }

    function showStatus(message,className,target = content){
        if (className === 'is-error') {
            if(!target.childElementCount || target.querySelector('.music-library-status.is-loading')){
                target.replaceChildren(createLibraryStatus('', 'is-unavailable'));
            }
            ProjectNotice.error(message,{key:'music-library'}); return;
        }
        ProjectNotice.clear('music-library');
        target.replaceChildren(createLibraryStatus(message,className));
    }

    function createLibraryStatus(message,className){
        const status = document.createElement("div");
        status.className = `music-library-status ${className || ""}`.trim();
        const title = document.createElement('strong');

        const loading = className === 'is-loading';
        const noResults = className === 'is-no-results' || (activeSection === 'search' && !loading && className !== 'is-unavailable');
        status.classList.toggle('is-search-empty', noResults);
        const icon = noResults ? '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>'
            : '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 3v18M12 7h4"/>';
        status.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">' + icon + '</svg>';
        title.textContent = loading ? (message.includes('СКАНИРОВАНИЕ') ? 'Сканирование музыки' : 'Загрузка музыки')
            : className === 'is-unavailable' ? 'Музыка недоступна'
            : className === 'is-overview' ? message
            : noResults ? 'НЕЧЕГО НЕ НАЙДЕНО' : 'Музыки пока нет';
        status.append(title);
        return status;
    }

    function clearCatalogRetry(){
        if(!catalogRetryTimer){
            return;
        }
        window.clearTimeout(catalogRetryTimer);
        catalogRetryTimer = 0;
    }

    function scheduleCatalogRetry(section,token){
        clearCatalogRetry();
        catalogRetryTimer = window.setTimeout(() => {
            catalogRetryTimer = 0;
            if(
                token !== requestToken ||
                activeSection !== section ||
                panel.hidden
            ){
                return;
            }
            loading = false;
            loadPage(true);
        },1000);
    }

    function saveSectionCache(section){
        if(!section || section === "search" || section === "tracks" || folderPreviewOpen){
            return;
        }

        sectionCache.set(section,{
            nodes:Array.from(content.childNodes),
            title:title.textContent,
            offset,
            hasMore,
            scope:activeScope,
            scrollTop:panel.scrollTop,
            trackList:content.classList.contains("is-track-list")
        });
    }

    function storeActiveSection(){
        if(
            !activeSection ||
            activeSection === "search" ||
            (loading && isTrackListSection(activeSection)) ||
            panel.hidden ||
            !sectionCache.has(activeSection)
        ){
            return;
        }

        saveSectionCache(activeSection);
    }

    function restoreSectionCache(section){
        const cached = sectionCache.get(section);
        if(!cached){
            return false;
        }

        content.replaceChildren(...cached.nodes);
        syncPlayingTrackRows();
        syncTrackRowLikes();
        syncShortcutHearts();
        content.classList.toggle("is-track-list",cached.trackList);
        title.textContent = cached.title;
        offset = cached.offset;
        hasMore = cached.hasMore;
        activeScope = cached.scope;
        panel.scrollTop = cached.scrollTop;
        if(hasMore && !isTrackListSection(section)) queueMicrotask(() => loadPage(false));
        return true;
    }

    function setFolderPreviewState(open,folder){
        folderPreviewOpen = open;
        folderPreviewFolder = open ? String(folder || "") : "";
        favoriteTrackQuery = '';
        panel.classList.toggle("is-album-preview",open);
        content.classList.toggle("is-album-preview",open);
        if(open) content.classList.remove("is-track-list");
    }

    function setPanelView(){
        panel.hidden = false;
        content.hidden = false;
        sentinel.hidden = true;
        const showingMix = activeSection === 'mix';
        panel.classList.toggle('is-mix',showingMix);
        content.classList.toggle('is-mix',showingMix);
        if(!showingMix && mixView) {
            mixView.destroy();
            mixView = null;
        }
    }

    function playlistIconUrl(folder){
        const url = new URL("/api/playlist-icon",window.location.origin);
        url.searchParams.set("folder",folder);
        return url.pathname + url.search;
    }

    function trackArtworkUrl(track){
        return window.MusicArtwork.trackUrl(track);
    }

    function protectLibraryImage(image){
        image.draggable = false;
        image.setAttribute("draggable","false");
        image.addEventListener("dragstart",event => event.preventDefault());
    }

    function darkenRgb(color,factor){
        return `rgb(${color.map(value => Math.round(value * factor)).join(",")})`;
    }

    function applyFolderCoverGradient(hero,image){
        if(!desktopLayout.matches){
            return;
        }

        const update = () => {
            if(!image.naturalWidth || !image.naturalHeight){
                return;
            }

            try{
                const canvas = document.createElement("canvas");
                const context = canvas.getContext("2d",{willReadFrequently:true});
                if(!context){
                    return;
                }

                canvas.width = 32;
                canvas.height = 32;
                context.drawImage(image,0,0,canvas.width,canvas.height);
                const pixels = context.getImageData(0,0,canvas.width,canvas.height).data;
                const buckets = new Map();

                for(let index = 0; index < pixels.length; index += 4){
                    if(pixels[index + 3] < 160){
                        continue;
                    }

                    const red = pixels[index];
                    const green = pixels[index + 1];
                    const blue = pixels[index + 2];
                    const maximum = Math.max(red,green,blue);
                    const minimum = Math.min(red,green,blue);
                    const saturation = maximum - minimum;
                    const key = `${red >> 5}:${green >> 5}:${blue >> 5}`;
                    const bucket = buckets.get(key) || {
                        count:0,
                        score:0,
                        red:0,
                        green:0,
                        blue:0
                    };

                    bucket.count += 1;
                    bucket.score += 1 + saturation / 255;
                    bucket.red += red;
                    bucket.green += green;
                    bucket.blue += blue;
                    buckets.set(key,bucket);
                }

                const colors = [...buckets.values()]
                    .sort((left,right) => right.score - left.score)
                    .map(bucket => [
                        bucket.red / bucket.count,
                        bucket.green / bucket.count,
                        bucket.blue / bucket.count
                    ]);
                if(!colors.length){
                    return;
                }

                const primary = colors[0];
                const secondary = colors.find(color => {
                    const distance = Math.hypot(
                        color[0] - primary[0],
                        color[1] - primary[1],
                        color[2] - primary[2]
                    );
                    return distance >= 72;
                }) || colors[1] || primary;

                hero.style.setProperty("--folder-art-primary",darkenRgb(primary,.56));
                hero.style.setProperty("--folder-art-secondary",darkenRgb(secondary,.34));
            }catch(error){
                console.log("MUSIC FOLDER GRADIENT ERROR:",error);
            }
        };

        image.addEventListener("load",update);
        if(image.complete && image.naturalWidth){
            update();
        }
    }

    function formatDuration(value){
        const totalSeconds = Math.max(0,Math.round(Number(value) || 0));
        if(!totalSeconds){
            return "--:--";
        }

        const hours = Math.floor(totalSeconds / 3600);
        const minutes = Math.floor((totalSeconds % 3600) / 60);
        const seconds = String(totalSeconds % 60).padStart(2,"0");
        return hours
            ? `${hours}:${String(minutes).padStart(2,"0")}:${seconds}`
            : `${minutes}:${seconds}`;
    }

    function startFolder(item,folderTracks = []){
        const library = window.MusicPlayerLibrary;
        if(!library){
            return;
        }

        const visibleFiles = folderTracks
            .map(track => String(track && track.file || ""))
            .filter(Boolean);
        const started = visibleFiles.length &&
            typeof library.playSelection === "function"
            ? library.playSelection(
                visibleFiles,
                "",
                item.folder
            )
            : typeof library.playPath === "function" &&
                library.playPath(item.folder);

        if(started) syncPlayingTrackRows();
    }

    function startTrack(item){
        const library = window.MusicPlayerLibrary;
        if(!library || typeof library.playSelection !== "function"){
            return;
        }

        const files = queueForScope(activeScope);
        if(library.playSelection(files,item.file,item.folder)){
            syncPlayingTrackRows();
        }
    }

    function startAlbumTrack(item,albumItems){
        const library = window.MusicPlayerLibrary;
        if(!library || typeof library.playSelection !== "function"){
            return;
        }

        let files = albumItems
            .map(track => String(track && track.file || ""))
            .filter(Boolean);
        if(library.playSelection(files,item.file,item.folder)){
            syncPlayingTrackRows();
        }
    }

    function splitAlbumName(value){
        const label = String(value || "MUSICLAN").trim();
        const separator = label.indexOf(" - ");
        if(separator <= 0){
            return {artist:"MUSICLAN",album:label};
        }

        return {
            artist:label.slice(0,separator).trim() || "MUSICLAN",
            album:label.slice(separator + 3).trim() || label
        };
    }

    function sectionLabel(section){
        return ({
            tracks:"Любимое",
            mix:"Джем",
            albums:"Альбомы",
            artists:"Исполнители",
            playlists:"Плейлисты",
            podcasts_books:"Подкасты и книги"
        })[section] || "Медиатека";
    }

    function sectionKicker(section){
        return ({
            albums:"АЛЬБОМ",
            artists:"ИСПОЛНИТЕЛЬ",
            playlists:"ПЛЕЙЛИСТ"
        })[section] || "МЕДИАТЕКА";
    }

    function returnToSection(event,section){
        event?.preventDefault?.();
        const button = navigation.find(
            item => item.dataset.librarySection === section
        );
        if(button){
            openSection(section,button);
        }
    }

    function formatTrackCount(count){
        return `${count} ${trackCountLabels[trackCountRules.select(count)]}`;
    }

    function createFolderSearch(onQuery){
        const form = document.getElementById('musicFolderSearchTemplate').content.firstElementChild.cloneNode(true);
        const input = form.querySelector('input');
        const clear = form.querySelector('button');
        let timer;
        let lastQuery = '';
        const apply = () => {
            clearTimeout(timer);
            clear.hidden = !input.value;
            const query = input.value.trim();
            if(!form.isConnected || query === lastQuery) return;
            lastQuery = query;
            onQuery(query);
        };
        const reset = () => {
            input.value = '';
            apply();
            input.focus();
        };
        input.addEventListener('input',() => {
            clear.hidden = !input.value;
            clearTimeout(timer);
            timer = setTimeout(apply,150);
        });
        input.addEventListener('keydown',event => {
            if(event.key === 'Escape' && input.value){
                event.preventDefault();
                reset();
            }
        });
        clear.addEventListener('click',reset);
        form.addEventListener('submit',event => {
            event.preventDefault();
            apply();
        });
        return form;
    }

    function trackArtist(item){
        return item.metadata?.artist || item.context?.profile?.name || item.metadata?.album_artist ||
            item.context?.folder_name || item.folder?.split('/').pop() || 'MUSICLAN';
    }

    function setAlbumCover(image, favorites, folder){
        image.addEventListener('error', () => {
            image.src = favorites ? FAVORITE_TRACKS_COVER : fallbackImage;
        }, {once:true});
        if(favorites) image.dataset.favoriteCover = '';
        image.src = favorites ? favoriteCoverUrl : playlistIconUrl(folder);
    }

    function addFavoriteCoverPicker(shell){
        const input = document.createElement('input');
        input.type = 'file';
        input.accept = 'image/jpeg,image/png,image/webp';
        input.hidden = true;

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'ui-button music-favorite-cover-button';
        button.title = 'Сменить обложку';
        button.setAttribute('aria-label', button.title);
        button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M5 15v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4"/></svg>';
        const spinner = document.createElement('span');
        spinner.className = 'music-favorite-cover-spinner';
        spinner.setAttribute('aria-hidden', 'true');
        button.append(spinner);
        button.addEventListener('click', () => input.click());
        input.addEventListener('change', async () => {
            const file = input.files[0];
            input.value = '';
            if(!file || button.disabled) return;
            button.disabled = true;
            button.setAttribute('aria-busy', 'true');
            let frame = 0;
            spinner.textContent = uploadFrames[frame];
            const timer = setInterval(() => {
                frame = (frame + 1) % uploadFrames.length;
                spinner.textContent = uploadFrames[frame];
            }, 130);
            try {
                const response = await fetch(routes.favorite_cover, {method:'PUT',body:file});
                const data = await response.json().catch(() => ({}));
                if(!response.ok || !data.ok) throw new Error(data.error || 'Не удалось сохранить обложку');
                favoriteCoverUrl = `${routes.favorite_cover}?v=${Date.now()}`;
                content.querySelectorAll('img[data-favorite-cover]').forEach(image => { image.src = favoriteCoverUrl; });
                ProjectNotice.show('Обложка обновлена', {key:'music-favorite-cover'});
            } catch(error) {
                ProjectNotice.error(error.message || 'Не удалось сохранить обложку', {key:'music-favorite-cover'});
            } finally {
                clearInterval(timer);
                spinner.textContent = '';
                button.removeAttribute('aria-busy');
                button.disabled = false;
            }
        });
        shell.append(button,input);
    }

    function renderFolderPreview(item,payload,section){
        const favorites = section === 'tracks' && item.folder === FAVORITE_TRACKS_FOLDER;
        if(section === 'tracks' && !favorites && !item.shortcutType){
            const shortcut = libraryLikes?.list().find(entry => normalizeTrackIdentity(entry.id) === normalizeTrackIdentity(item.folder));
            if(shortcut) item = {...item,shortcutType:shortcut.type};
        }
        const folderSection = item.shortcutType ? sectionForEntityType(item.shortcutType) : section;
        const rawTitle = favorites ? FAVORITE_TRACKS_LABEL : String(payload.title || item.name || 'MUSICLAN');
        const details = folderSection === "albums"
            ? splitAlbumName(rawTitle)
            : {artist:"MUSICLAN",album:rawTitle};
        const tracks = Array.isArray(payload.items) ? payload.items : [];
        const fragment = document.createDocumentFragment();
        const hero = document.createElement("section");
        const coverShell = document.createElement("div");
        const cover = document.createElement("img");
        const copy = document.createElement("div");
        const kicker = document.createElement("span");
        const heading = document.createElement("h2");
        const meta = document.createElement("p");
        const play = document.createElement("button");
        const trackList = document.createElement("section");

        hero.className = "music-library-album-hero";
        coverShell.className = "music-library-image-shell music-library-album-cover-shell";
        cover.className = "music-library-album-cover";
        cover.fetchPriority = "low";
        cover.alt = "";
        protectLibraryImage(cover);
        setAlbumCover(cover,favorites,item.folder);
        applyFolderCoverGradient(hero,cover);

        copy.className = "music-library-album-copy";
        kicker.className = "music-library-album-kicker";
        kicker.textContent = favorites ? 'МЕДИАТЕКА' : sectionKicker(folderSection);
        heading.textContent = details.album;
        heading.title = details.album;
        meta.textContent = folderSection === "albums"
            ? `${details.artist} \u00b7 ${formatTrackCount(tracks.length)}`
            : formatTrackCount(payload.total ?? tracks.length);

        play.type = "button";
        play.className = "ui-button music-library-album-play";
        play.title = "Слушать альбом";
        play.textContent = "\u25b6 Слушать";
        play.disabled = !tracks.length;
        play.addEventListener("click",() => favorites
            ? startTrack({file:activeScope?.files?.[0],folder:""}) : startFolder(item,tracks));

        const actions = document.createElement("div");
        actions.className = "music-library-album-actions";
        actions.append(play);
        if(!favorites && item.folder && (section !== 'tracks' || item.shortcutType)){
            actions.append(createShortcutHeart({...item,name:rawTitle},folderSection,'music-library-album-heart'));
        }
        copy.append(kicker,heading,meta,actions);
        coverShell.append(cover);
        if(favorites) addFavoriteCoverPicker(coverShell);
        hero.append(coverShell,copy);

        trackList.className = "music-library-album-tracks";
        if(!tracks.length)trackList.append(createLibraryStatus('', 'is-empty'));
        let filterVersion = 0;
        const search = createFolderSearch(query => {
            if(favorites){
                favoriteTrackQuery = query;
                refreshFavoriteTracks();
                return;
            }
            const version = ++filterVersion;
            const terms = query.toLocaleLowerCase().split(/\s+/);
            const matches = query ? tracks.filter(track => {
                const text = [track.name,trackArtist(track),track.metadata?.title,track.metadata?.album_artist]
                    .join(' ').toLocaleLowerCase();
                return terms.every(term => text.includes(term));
            }) : tracks;
            trackList.replaceChildren();
            if(!matches.length) trackList.append(createLibraryStatus('',query ? 'is-no-results' : 'is-empty'));
            appendAlbumRows(trackList,matches,false,tracks,() => version === filterVersion);
        });

        fragment.append(hero,search,trackList);
        content.replaceChildren(fragment);
        title.textContent = favorites ? FAVORITE_TRACKS_LABEL : sectionLabel(section);
        activeScope = payload.scope || {mode:"include",folder:item.folder};
        panel.scrollTop = 0;
        return appendAlbumRows(trackList,tracks,favorites,tracks,() => filterVersion === 0);
    }

    function appendAlbumRows(trackList,tracks,favorites,queue = tracks,isCurrent = () => true){
        const token = requestToken;
        return window.MusicAppendTrackRows(tracks,track => {
            const row = createTrackRow(track,() => favorites ? startTrack(track) : startAlbumTrack(track,queue));
            row.classList.add("music-library-album-track");
            trackList.appendChild(row);
        },() => token === requestToken && trackList.isConnected && isCurrent());
    }

    async function openFolderPreview(item){
        clearCatalogRetry();
        requestToken += 1;
        loading = false;
        activeScope = null;
        const token = requestToken;
        const section = activeSection;
        title.textContent = sectionLabel(section);
        const cacheKey = `${section}:${item.folder}`;
        setFolderPreviewState(true,item.folder);
        rememberedState = {
            section,
            previewFolder:String(item.folder || ""),
            previewTitle:String(item.name || "")
        };
        saveState();
        if(isFavoriteTracksView()){
            content.replaceChildren();
            loadPage(true);
            return;
        }
        showStatus("ЗАГРУЗКА...","is-loading");

        const cached = folderPreviewCache.get(cacheKey);
        if(cached){
            await renderFolderPreview(item,cached,section);
            return;
        }

        const url = new URL("/api/library-folder",window.location.origin);
        url.searchParams.set("folder",item.folder);

        try{
            if(section === 'tracks' && !item.shortcutType){
                await libraryLikes?.load().catch(() => []);
                if(token !== requestToken) return;
            }
            const response = await fetch(url.pathname + url.search);
            if(!response.ok){
                throw new Error(`HTTP ${response.status}`);
            }

            const payload = await response.json();
            if(
                token !== requestToken ||
                !folderPreviewOpen ||
                folderPreviewFolder !== item.folder ||
                activeSection !== section
            ){
                return;
            }

            folderPreviewCache.set(cacheKey,payload);
            await renderFolderPreview(item,payload,section);
        }catch(error){
            if(token === requestToken){
                showStatus("НЕ УДАЛОСЬ ЗАГРУЗИТЬ ПАПКУ","is-error");
                console.log("MUSIC FOLDER PREVIEW ERROR:",error);
            }
        }
    }

    function createFolderCard(item){
        const favorites = activeSection === 'tracks' && item.folder === FAVORITE_TRACKS_FOLDER;
        const card = document.createElement("article");
        const coverShell = document.createElement("span");
        const cover = document.createElement("img");
        const play = document.createElement("button");
        const name = document.createElement("strong");
        const count = document.createElement("span");
        const link = document.createElement('a');
        link.className = 'music-library-card-name';
        link.href = libraryUrl(activeSection,item.folder);

        card.className = "music-library-card";
        card.dataset.folder = item.folder;
        card.tabIndex = 0;
        card.setAttribute("role","button");

        coverShell.className = "music-library-image-shell music-library-card-cover-shell";
        cover.loading = "lazy";
        cover.fetchPriority = "low";
        cover.decoding = "async";
        cover.alt = "";
        protectLibraryImage(cover);
        setAlbumCover(cover,favorites,item.folder);

        play.type = "button";
        play.className = "ui-button music-library-card-play";
        play.textContent = "▶";
        play.setAttribute("aria-label",`Play ${item.name}`);
        play.title = "Слушать: " + item.name;
        play.disabled = favorites && !item.track_count;
        play.addEventListener("click",event => {
            likesApi?.stopControlEvent(event);
            if(favorites){
                const file = activeScope?.files?.[0];
                if(file) startTrack({file,folder:''});
                return;
            }
            const library = window.MusicPlayerLibrary;
            const files = library?.tracksForFolder?.(item.folder) || [];
            if(files.length){
                startFolder(item,files.map(file => ({file})));
            }
        });

        name.textContent = item.name;
        name.title = item.name;
        count.textContent = formatTrackCount(Number(item.track_count) || 0);

        coverShell.append(cover,play);
        if(!favorites) coverShell.append(createShortcutHeart(item,activeSection,'music-library-card-heart'));
        link.append(name);
        card.append(coverShell,link,count);
        card.addEventListener("click",event => {
            if(nativeNavigation(event)) return;
            event.preventDefault();
            openFolderPreview(item);
        });
        card.addEventListener("keydown",event => {
            if(event.target !== card || !["Enter"," "].includes(event.key)){
                return;
            }
            event.preventDefault();
            openFolderPreview(item);
        });
        return card;
    }

    function updateTrackRowLike(button,file){
        const liked = window.MusicTrackLikes.has(file);
        button.setAttribute("aria-pressed",String(liked));
        button.title = liked ? "Убрать из избранного" : "Добавить в избранное";
        button.setAttribute("aria-label",button.title);
    }

    function syncTrackRowLikes(){
        for(const row of content.querySelectorAll("[data-library-track-file]")){
            updateTrackRowLike(row.querySelector(".music-library-track-like"),row.dataset.libraryTrackFile);
        }
    }

    function createTrackRow(item,play = () => startTrack(item)){
        const row = document.createElement("div");
        const button = document.createElement("button");
        const coverShell = document.createElement("span");
        const cover = document.createElement("img");
        const playIcon = document.createElement("span");
        const copy = document.createElement("span");
        const name = document.createElement("strong");
        const artist = document.createElement("span");
        const like = document.createElement("button");
        const duration = document.createElement("time");

        row.className = "music-library-track";
        row.dataset.libraryTrackFile = item.file;
        const currentFile = currentPlayingFile();
        row.classList.toggle("is-playing",Boolean(currentFile) && normalizeTrackIdentity(item.file) === currentFile);
        button.type = "button";
        button.className = "music-library-track-play";
        button.title = "Воспроизвести: " + item.name;
        button.setAttribute("aria-label",button.title);

        coverShell.className = "music-library-image-shell music-library-track-cover-shell";
        cover.className = "music-library-track-cover";
        cover.loading = "lazy";
        cover.fetchPriority = "low";
        cover.decoding = "async";
        cover.src = trackArtworkUrl(item.file);
        cover.alt = "";
        protectLibraryImage(cover);
        cover.addEventListener("error",() => {
            cover.src = fallbackImage;
        },{once:true});

        playIcon.className = "music-library-track-play-icon";
        playIcon.setAttribute("aria-hidden","true");
        playIcon.innerHTML = '<svg viewBox="0 0 24 24"><path fill="currentColor" stroke="none" d="M8 5v14l11-7Z"/></svg>';
        copy.className = "music-library-track-copy";
        name.textContent = item.name;
        name.title = item.name;
        artist.textContent = trackArtist(item);
        artist.title = artist.textContent;

        like.type = "button";
        like.className = "music-library-track-like";
        like.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 4.7a5.2 5.2 0 0 0-7.4 0L12 6.1l-1.4-1.4a5.2 5.2 0 0 0-7.4 7.4L12 21l8.8-8.9a5.2 5.2 0 0 0 0-7.4Z"/></svg>';
        updateTrackRowLike(like,item.file);
        like.addEventListener("click",async () => {
            like.disabled = true;
            try { await window.MusicPlayerLibrary.toggleTrackLike(item.file); }
            finally { like.disabled = false; }
        });

        duration.className = "music-library-track-duration";
        duration.textContent = formatDuration(item.duration);

        coverShell.append(cover,playIcon);
        copy.append(name,artist);
        button.append(coverShell,copy);
        button.addEventListener("click",play);
        row.append(button,like,duration);
        return row;
    }

    function appendFolderCards(items){
        const fragment = document.createDocumentFragment();
        items.forEach(item => fragment.appendChild(createFolderCard(item)));
        content.appendChild(fragment);
        syncShortcutHearts();
    }

    function renderFavoriteFolders(){
        const likedCount = activeScope?.files?.length || 0;
        const items = [{kind:'folder',folder:FAVORITE_TRACKS_FOLDER,name:FAVORITE_TRACKS_LABEL,track_count:likedCount}];
        const library = window.MusicPlayerLibrary;
        for(const shortcut of libraryLikes?.list() || []){
            const files = library?.tracksForFolder?.(shortcut.id) || [];
            items.push({kind:'folder',folder:shortcut.id,name:shortcut.name,track_count:files.length,shortcutType:shortcut.type});
        }
        content.replaceChildren();
        appendFolderCards(items);
    }

    async function loadPage(reset){
        if(loading || (!reset && !hasMore) || !activeSection || (folderPreviewOpen && !isFavoriteTracksView())){
            return;
        }

        loading = true;
        let continueFolders = false;
        const token = requestToken;
        const section = activeSection;
        const favoritesRoot = section === 'tracks' && !folderPreviewOpen;
        const favoriteList = isFavoriteTracksView() ? content.querySelector('.music-library-album-tracks') : null;
        const statusTarget = favoriteList || content;
        const searching = section === 'search' || Boolean(favoriteList && favoriteTrackQuery);
        if(reset){
            offset = 0;
            hasMore = true;
            if(!searching) showStatus("ЗАГРУЗКА...","is-loading",statusTarget);
        }

        const url = new URL(section === 'search' ? '/api/library-search' : `/api/library/${section}`,window.location.origin);
        if(section === 'search') url.searchParams.set('q',searchQuery);
        if(favoriteList && favoriteTrackQuery) url.searchParams.set('q',favoriteTrackQuery);
        url.searchParams.set("offset",String(offset));
        url.searchParams.set("limit",String(isTrackListSection(section) ? TRACKS_PAGE_SIZE : PAGE_SIZE));

        try{
            const response = await fetch(url.pathname + url.search,{cache:"no-store"});
            if(!response.ok){
                throw new Error(`HTTP ${response.status}`);
            }

            const payload = await response.json();
            if(token !== requestToken || payload.section !== section || activeSection !== section){
                return;
            }

            const scanState = payload.catalog_scan || {};
            if(scanState.status === "running"){
                hasMore = false;
                if(!searching) showStatus("СКАНИРОВАНИЕ МУЗЫКИ...","is-loading",statusTarget);
                scheduleCatalogRetry(section,token);
                return;
            }

            clearCatalogRetry();
            if(scanState.status === "error"){
                hasMore = false;
                showStatus("НЕ УДАЛОСЬ СОБРАТЬ МЕДИАТЕКУ","is-error",statusTarget);
                return;
            }

            if(reset){
                statusTarget.replaceChildren();
            }

            title.textContent = section === 'search' ? 'ПОИСК' : String(payload.title || "MUSICLAN");
            activeScope = payload.scope || null;
            const items = Array.isArray(payload.items) ? payload.items : [];
            content.classList.toggle("is-track-list",!folderPreviewOpen && isTrackListSection(section));
            if(favoritesRoot){
                renderFavoriteFolders();
            }else if(isFavoriteTracksView()){
                if(favoriteList){
                    const count = activeScope?.files?.length || 0;
                    content.querySelector('.music-library-album-copy p').textContent = formatTrackCount(count);
                    content.querySelector('.music-library-album-play').disabled = count === 0;
                    if(reset && !items.length) favoriteList.append(createLibraryStatus('',favoriteTrackQuery ? 'is-no-results' : 'is-empty'));
                    await appendAlbumRows(favoriteList,items,true);
                }else{
                    await renderFolderPreview({folder:FAVORITE_TRACKS_FOLDER,name:FAVORITE_TRACKS_LABEL},payload,section);
                }
            }else if(isTrackListSection(section)){
                await window.MusicAppendTrackRows(items,track => content.appendChild(createTrackRow(track)),() => token === requestToken);
            }else{
                appendFolderCards(items);
            }
            if(token !== requestToken) return;
            offset += items.length;
            hasMore = !favoritesRoot && payload.has_more === true;
            continueFolders = hasMore && items.length > 0 && !isTrackListSection(section);

            if(reset && !items.length && section !== 'tracks'){
                showStatus("ЗДЕСЬ ПОКА НИЧЕГО НЕТ","is-empty");
            }

            saveSectionCache(section);
        }catch(error){
            if(token === requestToken){
                showStatus("НЕ УДАЛОСЬ ЗАГРУЗИТЬ МЕДИАТЕКУ","is-error",statusTarget);
                console.log("MUSIC LIBRARY ERROR:",error);
            }
        }finally{
            if(token === requestToken){
                loading = false;
                if(continueFolders && !folderPreviewOpen && activeSection === section) {
                    queueMicrotask(() => loadPage(false));
                }
            }
        }
    }

    function openSection(section,button){
        clearTimeout(searchTimer);
        searchQuery = '';
        searchInput.value = '';
        storeActiveSection();
        clearCatalogRetry();
        requestToken += 1;
        loading = false;
        setFolderPreviewState(false,"");
        activeSection = section;
        activeScope = null;
        panel.hidden = false;
        panel.scrollTop = 0;
        navigation.forEach(item => item.classList.toggle("is-active",item === button));
        title.textContent = section === 'mix' ? sectionLabel(section) : button?.textContent.trim() || 'Медиатека';
        rememberedState = {
            section,
            previewFolder:"",
            previewTitle:""
        };
        saveState();

        setPanelView();
        if(section === 'mix'){
            hasMore = false;
            content.classList.remove("is-track-list");
            mixView?.destroy();
            mixView = window.MusicMix.mount(content);
            return;
        }
        if(restoreSectionCache(section)){
            return;
        }

        loadPage(true);
    }

    navigation.forEach(button => {
        button.addEventListener("click",event => {
            if(nativeNavigation(event)) return;
            event.preventDefault();
            clearTimeout(searchTimer);
            searchQuery = '';
            searchInput.value = '';
            const section = button.dataset.librarySection;
            const sectionVisible = !panel.hidden;
            if(
                activeSection === section &&
                sectionVisible &&
                folderPreviewOpen
            ){
                returnToSection(null,section);
                return;
            }
            if(
                activeSection === section &&
                sectionVisible
            ){
                return;
            }
            openSection(section,button);
        });
    });

    panel.addEventListener("scroll",() => {
        if(folderPreviewOpen && !isFavoriteTracksView()){
            return;
        }
        if(panel.scrollHeight - panel.scrollTop - panel.clientHeight < 500){
            loadPage(false);
        }
    },{passive:true});

    panel.addEventListener("wheel",event => {
        if(
            isTrackListSection(activeSection) &&
            event.deltaY > 0 &&
            panel.scrollHeight - panel.scrollTop - panel.clientHeight < 500
        ){
            loadPage(false);
        }
    },{passive:true});

    window.addEventListener(
        "musiclan:playing-track-change",
        syncPlayingTrackRows
    );

    function refreshFavoriteTracks(){
        if(activeSection === 'tracks' && !panel.hidden && (!folderPreviewOpen || isFavoriteTracksView())){
            requestToken += 1;
            loading = false;
            clearCatalogRetry();
            loadPage(true);
        }
    }
    window.addEventListener("musiclan:track-like-change",refreshFavoriteTracks);
    window.addEventListener("musiclan:track-like-change",syncTrackRowLikes);
    window.addEventListener("musiclan:track-likes-ready",event => {
        syncTrackRowLikes();
        if(event.detail?.changed) refreshFavoriteTracks();
    });

    function runSearch(){
        searchQuery = searchInput.value.trim();
        if(!searchQuery){
            openSection('tracks',navigation.find(button => button.dataset.librarySection === 'tracks'));
            return;
        }
        requestToken += 1;
        loading = false;
        clearCatalogRetry();
        activeSection = 'search';
        setFolderPreviewState(false,'');
        rememberedState = {section:'search',query:searchQuery};
        saveState();
        setPanelView();
        title.textContent = 'ПОИСК';
        panel.scrollTop = 0;
        navigation.forEach(button => button.classList.remove('is-active'));
        loadPage(true);
    }
    searchInput.addEventListener('input',() => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(runSearch,250);
    });
    document.getElementById('musicSearchClear').addEventListener('click',() => {
        clearTimeout(searchTimer);
        searchInput.value = '';
        runSearch();
        searchInput.focus();
    });
    document.getElementById('musicSearchForm').addEventListener('submit',event => {
        event.preventDefault();
        clearTimeout(searchTimer);
        runSearch();
    });
    loadLikedShortcuts();
    sentinel.hidden = true;
    window.addEventListener('popstate',() => {
        clearTimeout(searchTimer);
        rememberedState = readLocationState();
        restoringHistory = true;
        restoreLibrary();
        restoringHistory = false;
    });
    restoreLibrary();
    initialNavigation = false;
})();
