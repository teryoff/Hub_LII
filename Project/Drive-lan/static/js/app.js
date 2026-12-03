import { downloadUrl, endpoint, requestJson } from "./drive-api.js";
import { createDriveDialogs } from "./drive-dialogs.js?v=20261201-explorer";
import { fileIcon } from "./drive-icons.js?v=20261201-explorer";
import { createPreview } from "./drive-preview-window.js?v=20261203-track-card";
import { createElement, formatBytes, formatDate, normalizePath, typeLabel } from "./drive-utils.js?v=20261201-file-details";

const $ = id => document.getElementById(id);
const dialogs = createDriveDialogs($("driveDialog"));
const canDownload = document.body.dataset.canDownload === "true";
const preview = createPreview({
    panel: $("drivePreview"), folderTitle: $("driveFolderTitle"), title: $("previewTitle"), subtitle: $("previewMeta"),
    downloadButton: $("downloadPreview"), openOriginal: $("openPreviewOriginal"),
    content: $("previewContent"), footer: $("previewFooter"), statusTemplate: $("drivePreviewStatus"), canDownload,
});
const sidebar = $("driveSidebar");
const main = document.querySelector(".drive-main");
const diskBadges = new Map();
const mobile = matchMedia("(max-width: 700px)");
const spinnerFrames = ["⠙", "⠸", "⠴", "⠦", "⠇", "⠋"];
const menu = $("fileActions");
const menuButtons = [...menu.querySelectorAll("button")];
let roots = [], pins = [], defaultRoot = "", folder = null, entries = [];
let readOnly = false, savingPins = false, loading = false;
let folderReady = false, matchingCount = 0;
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
                await preview.open(root, {name:pin.name, path:pin.path, kind:pin.kind, extension:pin.extension});
            }
        }));
        const remove = button("pin-remove", "×", () => run(() => togglePin(pin)));
        remove.title = "Открепить " + pin.name;
        remove.setAttribute("aria-label", remove.title);
        row.append(item, remove);
        return row;
    }));
    if (!pins.length) pinList.append(createElement("p", "sidebar-empty", "Пока нет закреплений"));
}

function renderDiskCount(root) {
    const badge = diskBadges.get(root.id);
    if (!badge) return;
    const current = folderReady && folder?.root.id === root.id;
    const count = current ? entries.length : root.entryCount;
    const filtered = current && $("driveSearch").value.trim();
    badge.textContent = filtered ? `${matchingCount}/${count}` : String(count ?? "—");
    badge.title = filtered ? `Найдено: ${matchingCount} из ${count}` :
        count == null ? "Количество объектов недоступно" :
        current ? `Объектов в папке: ${count}` : `Объектов в корне диска: ${count}`;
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
    $("driveSearch").disabled = $("driveSearchClear").disabled = !folderReady;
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

function showEmpty(text) {
    $("driveEmptyText").textContent = text;
    $("driveEmpty").hidden = !text;
    $("driveFilePanel").hidden = Boolean(text);
}

function pinFor(root, entry) {
    return {rootId:root.id, name:entry.name, path:entry.path, kind:entry.kind,
        extension:entry.extension, isDir:entry.is_dir};
}

function renderEntries() {
    closeMenu();
    const list = $("driveFiles");
    const query = $("driveSearch").value.trim().toLocaleLowerCase("ru");
    const root = folder.root;
    const matches = query ? entries.filter(entry => entry.name.toLocaleLowerCase("ru").includes(query)) : entries;
    const rows = document.createDocumentFragment();
    for (const entry of matches) {
        const row = createElement("div", "file-row");
        const open = button("file-name", "", () => run(() => openEntry(root, entry)));
        open.title = entry.name;
        const label = createElement("span", "file-label", entry.name);
        open.append(fileIcon(entry), label);
        const type = createElement("span", "file-type", entry.is_dir ? "Папка с файлами" : typeLabel(entry));
        const modified = createElement("span", "file-date", formatDate(entry.modified));
        const size = createElement("span", "file-size", entry.is_dir ? "" : formatBytes(entry.size));
        const created = createElement("span", "file-created", formatDate(entry.created));
        const more = button("ui-button ui-button-icon file-more", "⋯", () => openMenu(root, entry, more));
        more.title = "Действия · " + entry.name;
        more.setAttribute("aria-label", more.title);
        more.setAttribute("aria-haspopup", "true");
        more.setAttribute("aria-expanded", "false");
        row.addEventListener("contextmenu", event => {
            event.preventDefault();
            openMenu(root, entry, more, event);
        });
        row.append(open, modified, type, size, created, more);
        rows.append(row);
    }
    list.replaceChildren(rows);
    showEmpty(matches.length ? "" : query ? "НИЧЕГО НЕ НАЙДЕНО" : "ПАПКА ПУСТА");
    matchingCount = matches.length;
    renderDiskCount(root);
}

function folderUrl(root, path) {
    const url = new URL(location.href);
    url.searchParams.delete("view");
    url.searchParams.set("root", root.id);
    if (path) url.searchParams.set("path", path);
    else url.searchParams.delete("path");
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
    listRequest?.abort();
    const request = new AbortController();
    listRequest = request;
    folder = {root, path};
    folderReady = false;
    entries = [];
    loading = true;
    if (!keepSearch) $("driveSearch").value = "";
    $("driveFiles").replaceChildren();
    if (!keepSearch) document.querySelector(".drive-main").scrollTop = 0;
    showEmpty("ЗАГРУЗКА ПАПКИ");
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
        }
        writeLocation(root, folder.path, mode);
        renderPath();
        renderEntries();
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
    defaultRoot = data.default_root;
    const locationRoot = roots.find(root => root.id === folder?.root.id);
    if (locationRoot) {
        folder.root = locationRoot;
        renderSidebar();
        renderTools();
        roots.forEach(loadDiskCount);
    } else {
        const opening = navigateFromUrl("replace");
        roots.forEach(loadDiskCount);
        await opening;
    }
}

async function navigateFromUrl(mode) {
    const query = new URLSearchParams(location.search);
    if (query.get("view") === "disks") {
        showDiskOverview();
        return;
    }
    const requested = roots.find(root => root.id === query.get("root"));
    const root = requested || roots.find(root => root.id === defaultRoot) || roots[0];
    if (root) await navigate(root, requested ? normalizePath(query.get("path")) : "", mode);
    else showDiskOverview();
}

function showDiskOverview() {
    setSidebar(false);
    closeMenu();
    preview.close(false);
    listRequest?.abort();
    listRequest = null;
    loading = folderReady = false;
    folder = null;
    entries = [];
    $("driveSearch").value = "";
    $("driveFiles").replaceChildren();
    main.scrollTop = 0;
    showEmpty(roots.length ? "ВЫБЕРИТЕ ДИСК" : "НЕТ ДОСТУПНЫХ ДИСКОВ");
    renderSidebar();
    renderPath();
    renderTools();
}

function openEntry(root, entry) {
    return entry.is_dir ? navigate(root, entry.path) : preview.open(root, entry);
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
    if (!menu.matches(":popover-open")) menu.showPopover();
    trigger.setAttribute("aria-expanded", "true");
    const anchor = trigger.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(point?.clientX ?? anchor.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(point?.clientY ?? anchor.bottom + 5, innerHeight - menu.offsetHeight - 8)) + "px";
    menu.querySelector("li:not([hidden]) > button")?.focus({preventScroll:true});
}

function refreshIfCurrent(target) {
    if (sameFolder(folder, target)) return navigate(folder.root, folder.path, null, true);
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
    await refreshIfCurrent(target);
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

menu.addEventListener("toggle", () => {
    if (!menu.matches(":popover-open")) menuTrigger?.setAttribute("aria-expanded", "false");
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
    if (!folder) return loadRoots().then(loadPins);
    const opening = navigate(folder.root, folder.path, null, true);
    roots.forEach(loadDiskCount);
    return opening;
}));
$("driveHome").addEventListener("click", event => {
    if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const url = event.currentTarget.href;
    if (location.href !== url) history.pushState(null, "", url);
    showDiskOverview();
});
$("driveSearch").oninput = renderEntries;
$("driveSearchForm").onsubmit = event => {
    event.preventDefault();
    if (mobile.matches) setSidebar(false, true);
};
$("driveSearchClear").onclick = () => {
    const search = $("driveSearch");
    search.value = "";
    renderEntries();
    search.focus();
};
const folderActions = $("folderActions");
folderActions.onclick = () => openMenu(folder.root, null, folderActions);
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
$("closePreview").onclick = () => preview.close();
main.addEventListener("scroll", closeMenu);
mobile.addEventListener("change", () => setSidebar(false));
window.addEventListener("resize", closeMenu);
window.addEventListener("popstate", () => run(() => navigateFromUrl(null)));
document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.defaultPrevented || document.fullscreenElement ||
        $("drivePreview").querySelector("video")?.webkitDisplayingFullscreen ||
        $("driveDialog").open || menu.matches(":popover-open")) return;
    if (sidebar.classList.contains("open")) {
        setSidebar(false, true);
        event.preventDefault();
    } else if (preview.close()) event.preventDefault();
});

setSidebar(false);
loadRoots().then(loadPins).catch(error => {
    if (!folder) {
        showEmpty("НЕ УДАЛОСЬ ЗАГРУЗИТЬ ДИСКИ");
        renderTools();
    }
    report(error);
});
