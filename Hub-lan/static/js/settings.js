let currentSettings = {};
let currentSitesData = {sites: [], categories: []};
let draggedSite = null;
let startupCategoryEdit = {};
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

    return String(site.category || "").trim();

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
                <div class="autostart-category-actions">
                    <button class="ui-button startup-icon-button" data-category-action="rename" type="button" title="Переименовать категорию" aria-label="Переименовать категорию" aria-haspopup="dialog">
                        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 5 5 5M4 20l5-1L20 8a2 2 0 0 0 0-3l-1-1a2 2 0 0 0-3 0L5 15Z"/></svg>
                    </button>
                    <button class="ui-button startup-icon-button" data-category-action="delete" type="button" title="Удалить категорию" aria-label="Удалить категорию" aria-haspopup="dialog">
                        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/></svg>
                    </button>
                </div>
            </div>
            <div class="autostart-site-list"></div>
        `;

        group.querySelector(".autostart-group-title").textContent = category || "Без категории";
        group.querySelector(".autostart-category-actions").hidden = !category;
        group.querySelector('[data-category-action="rename"]').onclick = () => openStartupCategoryDialog({category});
        group.querySelector('[data-category-action="delete"]').onclick = () => openStartupCategoryDialog({category, remove:true});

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
            saveStartupCategory(category, {site}).catch(error =>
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
            moveButton.onclick = () => openStartupCategoryDialog({site});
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


function openStartupCategoryDialog({site, category, remove = false} = {}){
    if(startupSaving) return;
    startupCategoryEdit = {site, category, remove};
    const dialog = getElement("startup-category-dialog");
    const name = getElement("startup-category-name");
    const target = getElement("startup-category-target");
    const message = getElement("startup-category-delete-message");
    const submit = dialog.querySelector("[type=submit]");
    getElement("startup-category-title").textContent = remove ? "УДАЛИТЬ КАТЕГОРИЮ" :
        site ? "ПЕРЕМЕСТИТЬ СЕРВИС" : category ? "ПЕРЕИМЕНОВАТЬ КАТЕГОРИЮ" : "НОВАЯ КАТЕГОРИЯ";
    getElement("startup-category-name-field").hidden = Boolean(site) || remove;
    getElement("startup-category-target-field").hidden = !site;
    message.hidden = !remove;
    if(remove){
        const hasMembers = currentSitesData.sites.some(item => getSiteCategory(item) === category);
        message.textContent = `Удалить категорию «${category}»?` +
            (hasMembers ? " Сервисы останутся в разделе «Без категории»." : "");
    }
    submit.textContent = remove ? "УДАЛИТЬ" : "СОХРАНИТЬ";
    name.value = category || "";
    target.replaceChildren();
    if(site){
        for(const destination of getStartupGroups().keys()){
            if(destination !== getSiteCategory(site)) target.add(new Option(destination || "Без категории", destination));
        }
    }
    dialog.showModal();
    if(remove) dialog.querySelector(".settings-dialog-close").focus();
    else if(site) target.focus();
    else { name.focus(); name.select(); }
}


async function saveStartupCategory(name, {site, category, remove} = {}){
    if(startupSaving) return;
    if(!remove && !site && !name) throw new Error("Введите название категории");
    startupSaving = true;
    try{
        const url = site ? `/api/sites/${encodeURIComponent(site.id)}/category` : "/api/sites/categories";
        const body = remove ? {category} : category ? {category, name} : {category:name};
        const {response, data} = await fetchJson(url, {
            method: remove ? "DELETE" : site || category ? "PATCH" : "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(body),
        });
        if(!response.ok) throw new Error(data.error || "Не удалось сохранить категорию");
        currentSitesData = data;
        renderAutostartGroups();
        const notice = remove ? "Категория удалена" : site ? "Сервис перемещён" :
            category ? "Категория переименована" : "Категория добавлена";
        ProjectNotice.show(notice, {key:"startup", kind:"status"});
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
        const name = getElement(startupCategoryEdit.site ? "startup-category-target" : "startup-category-name").value.trim();
        submit.disabled = true;
        try{
            await saveStartupCategory(name, startupCategoryEdit);
            dialog.close();
            if(startupCategoryEdit.remove) getElement("startup-category-add").focus();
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
    ProjectNotice.show("Настройки сохранены", {key:"settings-feedback", kind:"status"});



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
