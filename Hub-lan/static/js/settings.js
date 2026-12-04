let currentSettings = {};
let currentSitesData = {sites: [], categories: []};
let draggedSite = null;
let editingCategorySite = null;
let startupSaving = false;


function getElement(id){

    return document.getElementById(id);

}


async function fetchJson(url, options = {}){

    const response = await fetch(
        url,
        {
            cache: "no-store",
            signal: options.method ? undefined : AbortSignal.timeout(8000),
            ...options,
        }
    );
    const data = await response.json();

    return {response, data};

}


function setFeedback(text, type = "", id = "settings-feedback"){

    const element = getElement(id);

    if (type === "error") { ProjectNotice.report(element,text); return; }
    ProjectNotice.clear(id);
    element.textContent = text;
    element.className = `settings-feedback ${type}`;

}


function getSiteName(site){

    return site.name || site.title || site.id || "SITE";

}


function getSiteCategory(site){

    return String(site.category || "SERVICES").trim() || "SERVICES";

}


function getStartupGroups(){
    const groups = new Map();
    currentSitesData.sites.forEach(site => {
        const category = getSiteCategory(site);
        if(!groups.has(category)) groups.set(category, []);
        if(site.enabled !== false) groups.get(category).push(site);
    });
    (currentSitesData.categories || []).forEach(category => {
        if(!groups.has(category)) groups.set(category, []);
    });
    return groups;
}


function renderAutostartGroups(){

    const container = getElement("autostart-groups");
    const groups = getStartupGroups();
    container.innerHTML = "";
    getElement("startup-placeholder").dataset.state = groups.size ? "ready" : "empty";

    groups.forEach((groupSites, category) => {

        const group = document.createElement("section");

        group.className = "settings-block autostart-group";
        group.innerHTML = `
            <div class="autostart-group-head">
                <div class="autostart-group-title"></div>
                <span class="autostart-group-line" aria-hidden="true"></span>
            </div>
            <div class="autostart-site-list"></div>
        `;

        group.querySelector(".autostart-group-title").textContent = category;

        group.addEventListener("dragover", event => {
            if(!draggedSite || startupSaving || getSiteCategory(draggedSite) === category) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = "move";
            group.classList.add("is-drop-target");
        });
        group.addEventListener("dragleave", event => {
            if(!group.contains(event.relatedTarget)) group.classList.remove("is-drop-target");
        });
        group.addEventListener("drop", event => {
            if(!draggedSite || getSiteCategory(draggedSite) === category) return;
            event.preventDefault();
            const site = draggedSite;
            clearStartupDrag();
            saveStartupCategory(category, site).catch(error =>
                ProjectNotice.error(error.message, {key:"startup"})
            );
        });

        const siteList = group.querySelector(".autostart-site-list");

        groupSites.forEach(site => {

            const row = document.createElement("div");
            const isEnabled = Boolean(site.autostart);
            const buttonText = isEnabled ? "AUTO ON" : "AUTO OFF";

            row.className = "autostart-site";
            row.innerHTML = `
                <div class="autostart-site-name"></div>
                <div class="autostart-site-actions">
                    <button class="ui-button startup-icon-button autostart-move" type="button" draggable="true">
                        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 5h12m-3-3 3 3-3 3m3 3H2m3-3-3 3 3 3"/></svg>
                    </button>
                    <button title="Переключить автозапуск" class="autostart-action ${isEnabled ? "enabled" : ""}" type="button">
                        ${buttonText}
                    </button>
                </div>
            `;

            row.querySelector(".autostart-site-name").textContent = getSiteName(site);
            row.querySelector(".autostart-action").onclick =
                () => setAutostart([site.id], !isEnabled);
            const moveButton = row.querySelector(".autostart-move");
            moveButton.title = "Переместить " + getSiteName(site);
            moveButton.setAttribute("aria-label", moveButton.title);
            moveButton.disabled = groups.size < 2;
            moveButton.onclick = () => openStartupCategoryDialog(site);
            moveButton.addEventListener("dragstart", event => {
                if(startupSaving || moveButton.disabled){
                    event.preventDefault();
                    return;
                }
                draggedSite = site;
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", getSiteName(site));
                const handle = moveButton.getBoundingClientRect();
                const bounds = row.getBoundingClientRect();
                event.dataTransfer.setDragImage(row, handle.left - bounds.left, handle.top - bounds.top);
                row.classList.add("is-dragging");
            });
            moveButton.addEventListener("dragend", clearStartupDrag);

            siteList.appendChild(row);

        });

        container.appendChild(group);

    });

}


function clearStartupDrag(){
    draggedSite = null;
    document.querySelectorAll("#autostart-groups .is-drop-target, #autostart-groups .is-dragging")
        .forEach(element => element.classList.remove("is-drop-target", "is-dragging"));
}


function openStartupCategoryDialog(site = null){
    if(startupSaving) return;
    editingCategorySite = site;
    const dialog = getElement("startup-category-dialog");
    const name = getElement("startup-category-name");
    const target = getElement("startup-category-target");
    getElement("startup-category-title").textContent = site ? "ПЕРЕМЕСТИТЬ СЕРВИС" : "НОВАЯ КАТЕГОРИЯ";
    getElement("startup-category-name-field").hidden = Boolean(site);
    getElement("startup-category-target-field").hidden = !site;
    name.value = "";
    target.replaceChildren();
    if(site){
        for(const category of getStartupGroups().keys()){
            if(category !== getSiteCategory(site)) target.add(new Option(category, category));
        }
    }
    dialog.showModal();
    (site ? target : name).focus();
}


async function saveStartupCategory(category, site){
    if(startupSaving) return;
    if(!category) throw new Error("Введите название категории");
    startupSaving = true;
    try{
        const url = site ? `/api/sites/${encodeURIComponent(site.id)}/category` : "/api/sites/categories";
        const {response, data} = await fetchJson(url, {
            method: site ? "PATCH" : "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({category}),
        });
        if(!response.ok) throw new Error(data.error || "Не удалось сохранить категорию");
        currentSitesData = data;
        renderAutostartGroups();
        ProjectNotice.show(site ? "Сервис перемещён" : "Категория добавлена", {key:"startup", kind:"status"});
    }
    finally{
        startupSaving = false;
    }
}


function bindStartupCategoryDialog(){
    const dialog = getElement("startup-category-dialog");
    const form = dialog.querySelector("form");
    const submit = form.querySelector("[type=submit]");
    dialog.querySelector(".settings-dialog-close").onclick = () => dialog.close();
    getElement("startup-category-add").onclick = () => openStartupCategoryDialog();
    form.onsubmit = async event => {
        event.preventDefault();
        if(startupSaving) return;
        const category = getElement(editingCategorySite ? "startup-category-target" : "startup-category-name").value.trim();
        submit.disabled = true;
        try{
            await saveStartupCategory(category, editingCategorySite);
            dialog.close();
        }
        catch(error){
            ProjectNotice.error(error.message, {key:"startup"});
        }
        finally{
            submit.disabled = false;
        }
    };
}


async function setAutostart(ids, enabled){

    if(startupSaving) return;
    startupSaving = true;
    try{

        const result = await fetchJson(
            "/api/autostart",
            {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({ids, enabled}),
            }
        );

        if(!result.response.ok || !result.data.success){

            throw new Error(result.data.message || "AUTOSTART UPDATE FAILED");

        }

        const updatedIds = new Set(result.data.updated);

        currentSitesData.sites.forEach(site => {

            if(updatedIds.has(site.id)){

                site.autostart = enabled;

            }

        });

        renderAutostartGroups();
        ProjectNotice.show(enabled ? "Автозапуск включён" : "Автозапуск выключен", {key:"startup", kind:"status"});
    }
    catch(error){

        ProjectNotice.error(error.message, {key:"startup"});

    }
    finally{
        startupSaving = false;
    }

}


async function loadSitesData(){

    const result = await fetchJson("/api/sites/config");

    if(!result.response.ok || !Array.isArray(result.data.sites)){

        throw new Error("SITES CONFIG LOAD FAILED");

    }

    currentSitesData = result.data;
    renderAutostartGroups();
    getElement("startup-category-add").disabled = false;

}


async function loadSettings(){

    const result = await fetchJson("/api/settings");

    if(!result.response.ok){

        throw new Error("SETTINGS LOAD FAILED");

    }

    currentSettings = result.data;
    getElement("refresh-ms").value = currentSettings.ui?.refresh_ms || 1000;
    getElement("backup-limit").value = currentSettings.backup_limit;
    getElement('general-content').hidden = false;
    getElement('general-placeholder').dataset.state = 'ready';
}


async function saveSettings(){

    const backupLimit = getElement("backup-limit");
    if (!Number.isSafeInteger(backupLimit.valueAsNumber) || backupLimit.valueAsNumber < 1) {
        backupLimit.focus();
        throw new Error('Укажите целое число копий от 1');
    }
    const updated = structuredClone(currentSettings);
    updated.backup_limit = backupLimit.valueAsNumber;

    updated.ui = {
        ...(updated.ui || {}),
        refresh_ms: Number(getElement("refresh-ms").value),
    };

    const result = await fetchJson(
        "/api/settings",
        {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ui: {refresh_ms: updated.ui.refresh_ms}, backup_limit: updated.backup_limit}),
        }
    );

    if(!result.response.ok || !result.data.success){

        throw new Error(result.data.message || "SETTINGS SAVE FAILED");

    }

    currentSettings = updated;
    setFeedback("SETTINGS SAVED", "success");



}


async function createBackup(){

    const result = await fetchJson(
        "/api/backups/create",
        {method: "POST"}
    );

    if(!result.response.ok || !result.data.success){

        throw new Error(result.data.message || "BACKUP FAILED");

    }

    setFeedback(`BACKUP: ${result.data.name}`, "success");

}


async function restartHub(){

    const result = await fetchJson(
        "/restart-hub",
        {method: "POST"}
    );

    if(!result.response.ok || !result.data.success){

        throw new Error(result.data.message || "HUB RESTART FAILED");

    }

    setFeedback("HUB RESTARTING...", "success");

}


async function resetSessions(){
    const result = await fetchJson('/api/sessions/reset', {method: 'POST'});
    if(!result.response.ok || !result.data.success){
        throw new Error(result.data.error || 'Не удалось сбросить сессии');
    }
    location.replace('/login');
}

function bindButton(id, handler, feedbackId){

    getElement(id).onclick = async () => {

        const button = getElement(id);

        button.disabled = true;

        try{

            await handler();

        }
        catch(error){

            setFeedback(error.message, "error", feedbackId);

        }
        finally{

            button.disabled = false;

        }

    };

}

async function resetBoard(){
    const result = await fetchJson('/api/board/reset', {method: 'POST'});
    if(!result.response.ok || !result.data.success){
        throw new Error(result.data.error || 'Не удалось сбросить доску');
    }
    setFeedback('Доска сброшена', 'success');
}

async function resetShare(){
    const result = await fetchJson('/api/share/reset', {method: 'POST'});
    if(!result.response.ok || !result.data.success){
        throw new Error(result.data.error || 'Не удалось очистить ShareLAN');
    }
    setFeedback(`ShareLAN очищен. Удалено объектов: ${result.data.removed}`, 'success');
}

async function init(){

    bindStartupCategoryDialog();
    bindButton("save-settings", saveSettings);
    bindButton("backup-config", createBackup);
    bindButton("restart-hub", restartHub);
    bindButton("reset-sessions", resetSessions);
    bindButton("reset-board", resetBoard);
    bindButton("reset-share", resetShare);
    await Promise.all([
        loadSettings().catch(error => {
            getElement('general-placeholder').dataset.state = 'error';
            setFeedback(error.message, 'error');
        }),
        loadSitesData().catch(error => {
            getElement('startup-placeholder').dataset.state = 'error';
            ProjectNotice.error(error.message, {key:"startup"});
        }),
    ]);

}


init();
