import { downloadUrl, endpoint, requestJson } from "./drive-api.js";
import { createDriveDialogs } from "./drive-dialogs.js?v=20261201-explorer";
import { fileIcon } from "./drive-icons.js?v=20261201-explorer";
import { createPreview } from "./drive-preview-window.js?v=37.95";
import { saveDriveDownload } from "./drive-download.js";
import { searchDrive } from "./drive-search.js";
import { createElement, formatBytes, formatDate, normalizePath, typeLabel } from "./drive-utils.js?v=20261201-file-details";

const $ = id => document.getElementById(id);
const dialogs = createDriveDialogs($("driveDialog"));
const canDownload = document.body.dataset.canDownload === "true";
const preview = createPreview({
    panel: $("drivePreview"), folderTitle: $("driveFolderTitle"), title: $("previewTitle"), subtitle: $("previewMeta"),
    downloadButton: $("downloadPreview"), openOriginal: $("openPreviewOriginal"),
    content: $("previewContent"), footer: $("previewFooter"), statusTemplate: $("drivePreviewStatus"), canDownload,
    onDownload: (root, entry) => run(() => downloadPreviewFile(root, entry)),
});
const sidebar = $("driveSidebar");
const main = document.querySelector(".drive-main");
const diskBadges = new Map();
const countsFormat = new Intl.NumberFormat("ru");
const countsPlural = new Intl.PluralRules("ru");
const spaceFormat = new Intl.NumberFormat("ru", {maximumFractionDigits: 1});
const spaceUnits = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
const mobile = matchMedia("(max-width: 700px)");
const spinnerFrames = ["⠙", "⠸", "⠴", "⠦", "⠇", "⠋"];
const menu = $("fileActions");
const menuButtons = [...menu.querySelectorAll("button")];
let roots = [], pins = [], folder = null, entries = [];
let readOnly = false, savingPins = false, loading = false;
let folderReady = false;
let spaceRoot = null, spaceRequest = null;
let listRenderRevision = 0;
let searchRequest = null, searchTimer = 0;
let listRequest = null, menuEntry = null, menuTrigger = null, uploadTarget = null;

const can = (root, action) => !readOnly && root?.permissions?.[action] === true;
const sameFolder = (a, b) => a && b && a.root.id === b.root.id && a.path === b.path;
const samePin = (a, b) => a.rootId === b.rootId && a.path === b.path;

function button(className, label, action) {
    const item = createElement("button", className, label);
    item.type = "button";
    item.addEventListener("click", action);
    return item;
}

function report(error) {
    ProjectNotice.error(error.message || String(error), {key:"drive-action"});
}

function run(action) {
    return Promise.resolve().then(action).catch(report);
}

function post(url, body, method = "POST") {
    return requestJson(url, {method, headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
}

function setSidebar(open, returnFocus = false) {
    const drawerOpen = mobile.matches && open;
    sidebar.classList.toggle("open", drawerOpen);
    sidebar.inert = mobile.matches && !drawerOpen;
    $("sidebarBackdrop").hidden = !drawerOpen;
    $("sidebarToggle").setAttribute("aria-expanded", String(drawerOpen));
    if (drawerOpen) sidebar.querySelector("button")?.focus();
    else if (returnFocus && mobile.matches) $("sidebarToggle").focus();
}

function navigationEntry(label, icon, action) {
    const item = button("sidebar-entry", "", action);
    item.append(fileIcon(icon), createElement("span", "", label));
    item.title = label;
    return item;
}

function renderSidebar() {
    const rootList = $("driveRoots"), pinList = $("drivePins");
    diskBadges.clear();
    rootList.replaceChildren(...roots.map(root => {
        const item = navigationEntry(root.label, {isRoot:true}, () => run(() => navigate(root, "")));
        if (root.id === folder?.root.id) item.setAttribute("aria-current", "true");
        const badge = createElement("span", "sidebar-count");
        diskBadges.set(root.id, badge);
        item.append(badge);
        renderDiskCount(root);
        return item;
    }));
    pinList.replaceChildren(...pins.map(pin => {
        const row = createElement("div", "sidebar-pin");
        const item = navigationEntry(pin.name, {kind:pin.kind, is_dir:pin.isDir}, () => run(async () => {
            const root = roots.find(root => root.id === pin.rootId);
            if (!root) return;
            if (pin.isDir) await navigate(root, pin.path);
            else {
                setSidebar(false);
                await openPreview(root, {name:pin.name, path:pin.path, kind:pin.kind, extension:pin.extension});
            }
        }));
        const remove = button("pin-remove", "×", () => run(() => togglePin(pin)));
        remove.title = "Открепить " + pin.name;
        remove.setAttribute("aria-label", remove.title);
        row.append(item, remove);
        return row;
    }));
    $("drivePinsHeading").hidden = pinList.hidden = pins.length === 0;
}

function renderDiskCount(root) {
    const badge = diskBadges.get(root.id);
    if (!badge) return;
    const count = root.entryCount;
    badge.textContent = count == null ? "—" : countsFormat.format(count);
    badge.title = count == null ? "Количество объектов недоступно" : `Файлов и папок в корне диска: ${badge.textContent}`;
}

async function loadDiskCount(root) {
    root.countRequest?.abort();
    const request = new AbortController();
    root.countRequest = request;
    let count = null;
    try {
        const data = await requestJson(endpoint("/api/list", root.id, "", {count:1}), {
            signal:request.signal, cache:"no-store",
        });
        if (Number.isSafeInteger(data.count) && data.count >= 0) count = data.count;
    } catch {
        // Недоступный диск не должен блокировать остальную боковую панель.
    }
    if (request.signal.aborted || !roots.includes(root)) return;
    root.countRequest = null;
    root.entryCount = count;
    renderDiskCount(root);
}

function countLabel(count, forms) {
    return `${countsFormat.format(count)} ${forms[countsPlural.select(count)] ?? forms.many}`;
}

function renderFolderSummary(visible = folderReady) {
    const summary = $("driveFolderSummary");
    summary.hidden = !visible;
    if (!visible) return;
    const folders = entries.filter(entry => entry.is_dir).length;
    const filesLabel = countLabel(entries.length - folders, {one:"файл", few:"файла", many:"файлов"});
    const foldersLabel = countLabel(folders, {one:"папка", few:"папки", many:"папок"});
    summary.textContent = `${filesLabel} · ${foldersLabel}`;
}

function formatDiskSpace(bytes) {
    let amount = bytes, unit = 0;
    while (amount >= 1024 && unit < spaceUnits.length - 1) {
        amount /= 1024;
        unit++;
    }
    return `${spaceFormat.format(amount)} ${spaceUnits[unit]}`;
}

function renderDiskSpace(root) {
    const usage = root?.diskUsage;
    $("driveDiskSpace").hidden = !usage;
    if (!usage) return;
    const usedPercent = Math.min(100, 100 * usage.used / usage.total);
    const meter = $("driveDiskMeter");
    const label = `Занято ${formatDiskSpace(usage.used)} · Свободно ${formatDiskSpace(usage.free)}`;
    meter.setAttribute("aria-label", `Заполненность диска ${root.label}`);
    meter.setAttribute("aria-valuenow", String(Math.round(usedPercent)));
    meter.setAttribute("aria-valuetext", label);
    meter.firstElementChild.style.width = `${usedPercent}%`;
    $("driveDiskUsage").textContent = label;
}

async function showDiskSpace(root = null, refresh = false) {
    if (spaceRoot === root && !refresh) return;
    spaceRequest?.abort();
    spaceRoot = root;
    spaceRequest = null;
    renderDiskSpace(root);
    if (!root) return;

    const request = new AbortController();
    spaceRequest = request;
    let usage = null;
    try {
        const data = await requestJson(endpoint("/api/disk-usage", root.id), {
            signal:AbortSignal.any([request.signal, AbortSignal.timeout(6000)]), cache:"no-store",
        });
        if ([data.total, data.used, data.free].every(value => Number.isSafeInteger(value) && value >= 0) && data.total > 0) {
            usage = data;
        }
    } catch {
        // Состояние диска может быть недоступно отдельно от списка файлов.
    }
    if (spaceRequest !== request) return;
    spaceRequest = null;
    root.diskUsage = usage;
    renderDiskSpace(root);
}

function renderPath() {
    const path = $("drivePath");
    const home = $("driveHome");
    const heading = $("driveFolderTitle");
    while (home.nextElementSibling) home.nextElementSibling.remove();
    home.classList.toggle("breadcrumb-current", !folder);
    if (!folder) {
        heading.textContent = "ДИСКИ";
        heading.removeAttribute("title");
        home.setAttribute("aria-current", "page");
        path.scrollLeft = 0;
        return;
    }
    home.removeAttribute("aria-current");
    const {root, path: location} = folder;
    const segments = location ? location.split("/") : [];
    heading.textContent = heading.title = segments.at(-1) ?? root.label;
    const crumbs = document.createDocumentFragment();
    for (const [index, label] of [root.label, ...segments].entries()) {
        const arrow = createElement("span", "breadcrumb-separator", "›");
        arrow.setAttribute("aria-hidden", "true");
        const current = index === segments.length;
        const crumb = current ? createElement("span", "breadcrumb-current") : createElement("a", "breadcrumb-link");
        crumb.title = label;
        if (current) crumb.setAttribute("aria-current", "page");
        else {
            const parent = segments.slice(0, index).join("/");
            crumb.href = folderUrl(root, parent);
            crumb.addEventListener("click", event => {
                if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                event.preventDefault();
                run(() => navigate(root, parent));
            });
        }
        crumb.append(createElement("span", "drive-crumb-label", label));
        crumbs.append(arrow, crumb);
    }
    path.append(crumbs);
    path.scrollLeft = path.scrollWidth;
}

function renderTools() {
    const uploadButton = $("uploadFiles");
    const refreshButton = $("refreshFolder");
    refreshButton.disabled = loading || refreshButton.getAttribute("aria-busy") === "true";
    const search = $("driveSearch");
    const searchLabel = !folder ? "Поиск по всем дискам" : folder.path ? "Поиск в папке" : "Поиск по диску";
    search.placeholder = searchLabel;
    search.setAttribute("aria-label", searchLabel);
    $("driveSearchForm").setAttribute("aria-label", searchLabel);
    search.disabled = $("driveSearchClear").disabled = folder ? !folderReady : !roots.length;
    $("folderActions").hidden = !can(folder?.root, "modify");
    $("folderActions").disabled = !folderReady;
    uploadButton.hidden = !can(folder?.root, "upload");
    uploadButton.disabled = !folderReady || uploadButton.getAttribute("aria-busy") === "true";
}

async function withToolSpinner(control, action) {
    const spinner = control.querySelector(".drive-tool-spinner");
    let frame = 0;
    spinner.textContent = spinnerFrames[frame];
    control.setAttribute("aria-busy", "true");
    const timer = setInterval(() => {
        frame = (frame + 1) % spinnerFrames.length;
        spinner.textContent = spinnerFrames[frame];
    }, 130);
    try {
        renderTools();
        await action();
    } finally {
        clearInterval(timer);
        spinner.textContent = "";
        control.removeAttribute("aria-busy");
        renderTools();
    }
}

async function downloadPreviewFile(root, entry) {
    const control = $("downloadPreview");
    if (control.disabled) return;
    control.disabled = true;
    try {
        await withToolSpinner(control, () => saveDriveDownload(downloadUrl(root.id, entry.path), entry.name));
    } finally {
        control.disabled = false;
    }
}

function showEmpty(text, search = false) {
    $("driveEmptyText").textContent = text;
    $("driveEmpty").classList.toggle("is-search", search);
    $("driveEmpty").hidden = !text;
    $("driveFilePanel").hidden = Boolean(text);
}

function pinFor(root, entry) {
    return {rootId:root.id, name:entry.name, path:entry.path, kind:entry.kind,
        extension:entry.extension, isDir:entry.is_dir};
}

function createFileRow(root, entry, showLocation) {
    const row = createElement("div", "file-row");
    const open = button("file-name", "", () => run(() => openEntry(root, entry)));
    open.title = entry.name;
    const label = createElement("span", "file-label", entry.name);
    const icon = fileIcon(entry);
    open.append(icon);
    if (showLocation) {
        const path = [root.label, ...entry.path.split("/").slice(0, -1)].join(" / ");
        const copy = createElement("span", "file-name-copy");
        copy.append(label, createElement("span", "file-search-place", path));
        open.setAttribute("aria-label", entry.name);
        open.setAttribute("aria-description", path);
        open.title = `${path} / ${entry.name}`;
        open.append(copy);
    } else open.append(label);
    const type = createElement("span", "file-type", entry.is_dir ? "Папка с файлами" : typeLabel(entry));
    const modified = createElement("span", "file-date", formatDate(entry.modified));
    const size = createElement("span", "file-size", entry.is_dir ? "" : formatBytes(entry.size));
    const created = createElement("span", "file-created", formatDate(entry.created));
    const more = button("ui-button ui-button-icon file-more", "⋯", event => {
        event.preventDefault();
        openMenu(root, entry, more);
    });
    more.popoverTargetElement = menu;
    more.title = "Действия · " + entry.name;
    more.setAttribute("aria-label", more.title);
    more.setAttribute("aria-haspopup", "true");
    more.setAttribute("aria-expanded", "false");
    row.addEventListener("contextmenu", event => {
        event.preventDefault();
        openMenu(root, entry, more, event);
    });
    row.append(open, modified, type, size, created, more);
    return {row, icon};
}

async function appendRows(list, revision, items, rootFor, showLocation = false, beforeFirstRow) {
    for (const [index, entry] of items.entries()) {
        if (revision !== listRenderRevision) return;
        const root = rootFor(entry);
        if (!root) continue;
        const {row, icon} = createFileRow(root, entry, showLocation);
        await icon.decode().catch(() => icon.remove());
        if (revision !== listRenderRevision) return;
        beforeFirstRow?.();
        beforeFirstRow = null;
        list.append(row);
        if (index + 1 < items.length) await new Promise(resolve => requestAnimationFrame(resolve));
    }
}

function renderEntries() {
    closeMenu();
    const query = $("driveSearch").value.trim().toLocaleLowerCase("ru");
    const list = query ? $("driveFiles") : resetFileRows();
    const revision = query ? ++listRenderRevision : listRenderRevision;
    const root = folder.root;
    const matches = query ? entries.filter(entry => entry.name.toLocaleLowerCase("ru").includes(query)) : entries;
    if (!matches.length) {
        if (query) resetFileRows();
        showEmpty(query ? "НЕЧЕГО НЕ НАЙДЕНО" : "ПАПКА ПУСТА", Boolean(query));
        return;
    }
    const showEntries = () => {
        list.replaceChildren();
        $("driveSearchStatus").hidden = true;
        showEmpty("");
    };
    if (!query) showEntries();
    list.setAttribute("aria-busy", "true");
    void appendRows(list, revision, matches, () => root, false, query ? showEntries : undefined).finally(() => {
        if (revision === listRenderRevision) list.removeAttribute("aria-busy");
    });
}

function resetFileRows() {
    const list = $("driveFiles");
    listRenderRevision++;
    list.replaceChildren();
    list.removeAttribute("aria-busy");
    $("driveSearchStatus").hidden = true;
    return list;
}

function stopSearch() {
    clearTimeout(searchTimer);
    searchTimer = 0;
    searchRequest?.abort();
    searchRequest = null;
}

async function renderSearch(term) {
    const list = $("driveFiles");
    const revision = listRenderRevision;
    const controller = new AbortController();
    const {signal} = controller;
    searchRequest = controller;
    const rootById = new Map(roots.map(root => [root.id, root]));
    let showingResults = false;
    const showResults = () => {
        if (showingResults) return;
        showingResults = true;
        list.replaceChildren();
        $("driveSearchStatus").hidden = true;
        showEmpty("");
    };
    let done = false;
    let reason = "";
    try {
        for await (const batch of searchDrive(term, folder?.root, signal)) {
            if (signal.aborted || revision !== listRenderRevision) return;
            if (batch.error) throw new Error(batch.error);
            if (batch.entries?.length) {
                await appendRows(list, revision, batch.entries, entry => rootById.get(entry.root_id), true, showResults);
            }
            if (batch.done) {
                done = true;
                reason = batch.reason;
                break;
            }
        }
        if (signal.aborted || revision !== listRenderRevision) return;
        if (!done) throw new Error("Поиск прервался");
        const notice = reason === "limit" ? "Показаны первые 200 совпадений. Уточните запрос." :
            reason === "timeout" ? "Поиск остановлен по времени. Результаты могут быть неполными." : "";
        if (!showingResults) {
            list.replaceChildren();
            showEmpty(notice || "НЕЧЕГО НЕ НАЙДЕНО", !notice);
        }
        else if (notice) {
            $("driveSearchStatus").textContent = notice;
            $("driveSearchStatus").hidden = false;
        }
    } catch (error) {
        if (signal.aborted || revision !== listRenderRevision) return;
        if (!list.childElementCount) showEmpty("НЕ УДАЛОСЬ ВЫПОЛНИТЬ ПОИСК");
        report(error);
    } finally {
        if (searchRequest === controller) searchRequest = null;
        if (revision === listRenderRevision) list.removeAttribute("aria-busy");
    }
}

function filterFiles(immediate = false) {
    stopSearch();
    const term = $("driveSearch").value.trim();
    if (folder && (folder.path || !term)) return renderEntries();
    closeMenu();
    if (!term) {
        resetFileRows();
        return showEmpty(roots.length ? "ВЫБЕРИТЕ ДИСК" : "НЕТ ДОСТУПНЫХ ДИСКОВ");
    }
    listRenderRevision++;
    const list = $("driveFiles");
    list.setAttribute("aria-busy", "true");
    if (immediate) return renderSearch(term);
    searchTimer = setTimeout(() => {
        searchTimer = 0;
        void renderSearch(term);
    }, 300);
}

function folderUrl(root, path, file = "") {
    const url = new URL("/", location.origin);
    url.searchParams.set("root", root.id);
    if (path || file) url.searchParams.set("path", path);
    if (file) url.searchParams.set("file", file);
    return url;
}

function writeLocation(root, path, mode) {
    if (!mode) return;
    const url = folderUrl(root, path);
    if (url.href !== location.href) history[mode + "State"](null, "", url);
}

async function navigate(root, path, mode = "push", keepSearch = false) {
    setSidebar(false);
    closeMenu();
    if (!keepSearch) preview.close(false);
    stopSearch();
    listRequest?.abort();
    const request = new AbortController();
    listRequest = request;
    folder = {root, path};
    folderReady = false;
    entries = [];
    renderFolderSummary();
    void showDiskSpace(root);
    loading = true;
    if (!keepSearch) $("driveSearch").value = "";
    if ($("driveSearch").value.trim()) listRenderRevision++;
    else resetFileRows();
    if (!keepSearch) document.querySelector(".drive-main").scrollTop = 0;
    if (!$("driveSearch").value.trim()) showEmpty("ЗАГРУЗКА ПАПКИ");
    renderSidebar();
    renderPath();
    renderTools();
    try {
        const response = await requestJson(endpoint("/api/list", root.id, path), {signal:request.signal, cache:"no-store"});
        if (listRequest !== request) return;
        folder.path = normalizePath(response.path);
        entries = response.entries;
        folderReady = true;
        if (!folder.path) {
            root.countRequest?.abort();
            root.countRequest = null;
            root.entryCount = entries.length;
            renderDiskCount(root);
        }
        renderFolderSummary();
        writeLocation(root, folder.path, mode);
        renderPath();
        void filterFiles(true);
    } catch (error) {
        if (!request.signal.aborted && listRequest === request) {
            showEmpty("НЕ УДАЛОСЬ ОТКРЫТЬ ПАПКУ");
            report(error);
        }
    } finally {
        if (listRequest === request) {
            loading = false;
            renderTools();
        }
    }
}

async function loadRoots() {
    const data = await requestJson("/api/roots", {cache:"no-store"});
    roots.forEach(root => root.countRequest?.abort());
    roots = data.roots;
    readOnly = data.read_only;
    const locationRoot = roots.find(root => root.id === folder?.root.id);
    if (locationRoot) {
        folder.root = locationRoot;
        void showDiskSpace(locationRoot);
        renderSidebar();
        renderTools();
        roots.forEach(loadDiskCount);
    } else {
        const opening = navigateFromUrl();
        roots.forEach(loadDiskCount);
        await opening;
    }
}

async function navigateFromUrl() {
    const address = location.href;
    const query = new URLSearchParams(location.search);
    const root = roots.find(root => root.id === query.get("root"));
    const search = query.get("q") || "";
    if (!root) {
        showDiskOverview(search);
        return;
    }
    const path = normalizePath(query.get("path"));
    const file = query.get("file");
    preview.close(false);
    $("driveSearch").value = search;
    await navigate(root, path, null, true);
    if (!file || address !== location.href || !folderReady || !sameFolder(folder, {root, path})) return;
    const entry = entries.find(item => !item.is_dir && item.name === file);
    if (entry) await preview.open(root, entry);
    else report(new Error("Файл не найден"));
}

function showDiskOverview(search = "") {
    setSidebar(false);
    closeMenu();
    preview.close(false);
    stopSearch();
    listRequest?.abort();
    listRequest = null;
    loading = folderReady = false;
    folder = null;
    entries = [];
    renderFolderSummary();
    void showDiskSpace();
    $("driveSearch").value = search;
    if (search) listRenderRevision++;
    else resetFileRows();
    main.scrollTop = 0;
    if (!search) showEmpty(roots.length ? "ВЫБЕРИТЕ ДИСК" : "НЕТ ДОСТУПНЫХ ДИСКОВ");
    renderSidebar();
    renderPath();
    renderTools();
    if (search) void filterFiles(true);
}

function openPreview(root, entry) {
    const parts = entry.path.split("/");
    parts.pop();
    const path = parts.join("/");
    renderFolderSummary(folderReady && sameFolder(folder, {root, path}));
    void showDiskSpace(root);
    const url = folderUrl(root, path, entry.name);
    const search = $("driveSearch").value.trim();
    if (search && sameFolder(folder, {root, path})) url.searchParams.set("q", search);
    if (location.href !== url.href) {
        if ($("drivePreview").hidden) history.pushState({drivePreview:true}, "", url);
        else history.replaceState(history.state, "", url);
    }
    return preview.open(root, entry);
}

function closePreview() {
    if (!preview.close()) return false;
    renderFolderSummary();
    void showDiskSpace(folder?.root);
    if (history.state?.drivePreview) history.back();
    else {
        const url = new URL(location.href);
        url.searchParams.delete("file");
        if (!url.searchParams.get("path")) url.searchParams.delete("path");
        history.replaceState(null, "", url);
    }
    return true;
}

function openEntry(root, entry) {
    return entry.is_dir ? navigate(root, entry.path) : openPreview(root, entry);
}

function closeMenu() {
    if (menu.matches(":popover-open")) menu.hidePopover();
}

function openMenu(root, entry, trigger, point) {
    if (!point && menu.matches(":popover-open") && menuTrigger === trigger) {
        closeMenu();
        return;
    }
    menuTrigger?.setAttribute("aria-expanded", "false");
    menuTrigger = trigger;
    menuEntry = {root, entry};
    menu.setAttribute("aria-label", entry ? "Действия с файлом" : "Действия в папке");
    for (const control of menuButtons) {
        const action = control.dataset.action;
        const creation = action === "new-folder" || action === "new-file";
        control.parentElement.hidden = creation ? Boolean(entry) || !folderReady || !can(folder?.root, "modify") :
            !entry || (action === "download" && !canDownload) ||
            (action === "rename" && !can(root, "modify")) || (action === "delete" && !can(root, "delete"));
        if (action === "pin" && entry) control.textContent = pins.some(pin => samePin(pin, pinFor(root, entry))) ? "ОТКРЕПИТЬ" : "ЗАКРЕПИТЬ";
    }
    if (!menu.matches(":popover-open")) menu.showPopover({source:trigger});
    trigger.setAttribute("aria-expanded", "true");
    const anchor = trigger.getBoundingClientRect();
    const maxTop = innerHeight - menu.offsetHeight - 8;
    const top = anchor.bottom + 5 > maxTop && anchor.top - 5 > innerHeight - anchor.bottom
        ? anchor.top - menu.offsetHeight - 5 : anchor.bottom + 5;
    menu.style.left = Math.max(8, Math.min(point?.clientX ?? anchor.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(point?.clientY ?? top, maxTop)) + "px";
    menu.querySelector("li:not([hidden]) > button")?.focus({preventScroll:true});
}

function refreshIfCurrent(target, changedRoot = target?.root, changedPath = target?.path) {
    const current = sameFolder(folder, target);
    if (changedRoot && changedRoot === spaceRoot) void showDiskSpace(changedRoot, true);
    if (changedRoot && changedPath === "" && (!current || target.root !== changedRoot || target.path !== "")) {
        void loadDiskCount(changedRoot);
    }
    if (!folder && !target && $("driveSearch").value.trim()) return filterFiles(true);
    if (current) return navigate(folder.root, folder.path, null, true);
}

async function createItem(directory) {
    const target = folder;
    if (!folderReady || !target || !can(target.root, "modify")) return;
    const name = await dialogs.prompt({title:directory ? "НОВАЯ ПАПКА" : "НОВЫЙ ФАЙЛ",
        value:directory ? "" : "new_file.txt", acceptLabel:"СОЗДАТЬ"});
    if (!name) return;
    await post(directory ? "/api/mkdir" : "/api/create-file", {root:target.root.id, path:target.path, name:name.trim()});
    await refreshIfCurrent(target);
}

async function upload(files, target) {
    const control = $("uploadFiles");
    if (!files.length || !can(target?.root, "upload") || control.getAttribute("aria-busy") === "true") return;
    const data = new FormData();
    data.append("root", target.root.id);
    data.append("path", target.path);
    for (const file of files) data.append("files", file, file.name);
    await withToolSpinner(control, async () => {
        await requestJson("/api/upload", {method:"POST", body:data});
        await refreshIfCurrent(target);
    });
}

async function rename({root, entry}) {
    if (!can(root, "modify")) return;
    const target = folder;
    const name = (await dialogs.prompt({title:"ПЕРЕИМЕНОВАТЬ", value:entry.name}))?.trim();
    if (!name || name === entry.name) return;
    await post("/api/rename", {root:root.id, path:entry.path, name});
    await refreshIfCurrent(target);
}

async function remove({root, entry}) {
    if (!can(root, "delete")) return;
    const target = folder;
    const {skip_trash: skipTrash} = await requestJson("/api/delete-policy", {cache:"no-store"});
    if (typeof skipTrash !== "boolean") throw new Error("Не удалось узнать режим удаления.");
    const subject = entry.is_dir ? "папку «" + entry.name + "» вместе с её содержимым" : "файл «" + entry.name + "»";
    const confirmed = await dialogs.confirm({
        title:skipTrash ? "УДАЛЕНИЕ" : "КОРЗИНА",
        message:skipTrash ? "Удалить " + subject + " без возможности восстановления?" : "Переместить " + subject + " в корзину?",
        acceptLabel:skipTrash ? "УДАЛИТЬ НАВСЕГДА" : "ПЕРЕМЕСТИТЬ", danger:true,
    });
    if (!confirmed) return;
    await post("/api/delete", {root:root.id, path:entry.path, skip_trash:skipTrash});
    await refreshIfCurrent(target, root, entry.path.split("/").slice(0, -1).join("/"));
}

async function togglePin(pin) {
    if (savingPins) return;
    savingPins = true;
    try {
        const existing = pins.some(item => samePin(item, pin));
        const updated = existing ? pins.filter(item => !samePin(item, pin)) : [...pins, pin];
        const data = await post("/api/taskbar-pins", {pins:updated}, "PUT");
        pins = data.pins;
        renderSidebar();
    } finally {
        savingPins = false;
    }
}

async function loadPins() {
    const data = await requestJson("/api/taskbar-pins");
    pins = data.pins;
    renderSidebar();
}

menu.addEventListener("beforetoggle", event => {
    if (event.newState === "closed") menuTrigger?.setAttribute("aria-expanded", "false");
});
menu.addEventListener("click", event => {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (!action || !menuEntry) return;
    const target = menuEntry;
    closeMenu();
    run(() => {
        if (!target.entry) {
            if (action === "new-folder" || action === "new-file") return createItem(action === "new-folder");
            return;
        }
        if (action === "open") return openEntry(target.root, target.entry);
        if (action === "download" && canDownload) return location.assign(downloadUrl(target.root.id, target.entry.path));
        if (action === "pin") return togglePin(pinFor(target.root, target.entry));
        if (action === "rename") return rename(target);
        if (action === "delete") return remove(target);
    });
});
const refreshButton = $("refreshFolder");
refreshButton.onclick = () => run(() => withToolSpinner(refreshButton, () => {
    if (!folder && $("driveSearch").value.trim()) return filterFiles(true);
    if (!folder) return loadRoots().then(loadPins);
    const opening = navigate(folder.root, folder.path, null, true);
    roots.forEach(loadDiskCount);
    return Promise.all([opening, showDiskSpace(folder.root, true)]);
}));
$("driveHome").addEventListener("click", event => {
    if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const url = event.currentTarget.href;
    if (location.href !== url) history.pushState(null, "", url);
    showDiskOverview();
});
function searchFromInput(immediate = false) {
    const url = new URL(location.href);
    const previous = url.searchParams.get("q") || "";
    const search = $("driveSearch").value.trim();
    if (search !== previous) {
        if (search) url.searchParams.set("q", search);
        else url.searchParams.delete("q");
        const replace = url.searchParams.has("file") || Boolean(previous && search);
        history[replace ? "replaceState" : "pushState"](history.state, "", url);
    }
    return filterFiles(immediate);
}
$("driveSearch").oninput = () => searchFromInput();
$("driveSearchForm").onsubmit = event => {
    event.preventDefault();
    if (!folder?.path && searchTimer) void filterFiles(true);
    if (mobile.matches) setSidebar(false, true);
};
$("driveSearchClear").onclick = () => {
    const search = $("driveSearch");
    search.value = "";
    void searchFromInput(true);
    search.focus();
};
const folderActions = $("folderActions");
folderActions.onclick = event => {
    event.preventDefault();
    openMenu(folder.root, null, folderActions);
};
main.addEventListener("contextmenu", event => {
    if (event.defaultPrevented || !$("drivePreview").hidden || folderActions.disabled || folderActions.hidden) return;
    event.preventDefault();
    openMenu(folder.root, null, folderActions, event);
});
$("uploadFiles").onclick = () => {
    uploadTarget = folder;
    $("uploadInput").click();
};
$("uploadInput").onchange = () => {
    const files = [...$("uploadInput").files], target = uploadTarget;
    $("uploadInput").value = "";
    uploadTarget = null;
    run(() => upload(files, target));
};
$("uploadInput").oncancel = () => { uploadTarget = null; };
$("sidebarToggle").onclick = () => setSidebar(!sidebar.classList.contains("open"), true);
$("sidebarBackdrop").onclick = () => setSidebar(false, true);
$("closePreview").onclick = closePreview;
main.addEventListener("scroll", closeMenu);
mobile.addEventListener("change", () => setSidebar(false));
window.addEventListener("resize", closeMenu);
window.addEventListener("popstate", () => run(navigateFromUrl));
document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.defaultPrevented || document.fullscreenElement ||
        $("drivePreview").querySelector("video")?.webkitDisplayingFullscreen ||
        $("driveDialog").open || menu.matches(":popover-open")) return;
    if (sidebar.classList.contains("open")) {
        setSidebar(false, true);
        event.preventDefault();
    } else if (closePreview()) event.preventDefault();
});

setSidebar(false);
loadRoots().then(loadPins).catch(error => {
    if (!folder) {
        showEmpty("НЕ УДАЛОСЬ ЗАГРУЗИТЬ ДИСКИ");
        renderTools();
    }
    report(error);
});
