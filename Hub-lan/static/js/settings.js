let currentSettings = {};
let currentSitesData = {sites: []};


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


function getEnabledSites(){

    return currentSitesData.sites.filter(site => site.enabled !== false);

}


function renderAutostartGroups(){

    const container = getElement("autostart-groups");
    const sites = getEnabledSites();
    const groups = new Map();

    sites.forEach(site => {

        const category = getSiteCategory(site);

        if(!groups.has(category)){

            groups.set(category, []);

        }

        groups.get(category).push(site);

    });

    container.innerHTML = "";

    groups.forEach((groupSites, category) => {

        const group = document.createElement("section");
        const ids = groupSites.map(site => site.id);

        group.className = "autostart-group";
        group.innerHTML = `
            <div class="autostart-group-head">
                <div class="autostart-group-title"></div>
                <span class="autostart-group-line" aria-hidden="true"></span>
                <div class="autostart-group-actions">
                    <button title="Включить автозапуск всех сервисов" class="autostart-action" type="button">AUTO ALL ON</button>
                    <button title="Выключить автозапуск всех сервисов" class="autostart-action" type="button">AUTO ALL OFF</button>
                </div>
            </div>
            <div class="autostart-site-list"></div>
        `;

        group.querySelector(".autostart-group-title").textContent = category;
        const [enableButton, disableButton] =
            group.querySelectorAll(".autostart-group-actions button");

        enableButton.onclick = () => setAutostart(ids, true);
        disableButton.onclick = () => setAutostart(ids, false);

        const siteList = group.querySelector(".autostart-site-list");

        groupSites.forEach(site => {

            const row = document.createElement("div");
            const isEnabled = Boolean(site.autostart);
            const buttonText = isEnabled ? "AUTO ON" : "AUTO OFF";

            row.className = "autostart-site";
            row.innerHTML = `
                <div class="autostart-site-name"></div>
                <div class="autostart-site-actions">
                    <button title="Переключить автозапуск" class="autostart-action ${isEnabled ? "enabled" : ""}" type="button">
                        ${buttonText}
                    </button>
                </div>
            `;

            row.querySelector(".autostart-site-name").textContent = getSiteName(site);
            row.querySelector("button").onclick =
                () => setAutostart([site.id], !isEnabled);

            siteList.appendChild(row);

        });

        container.appendChild(group);

    });

}


async function setAutostart(ids, enabled){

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
        setFeedback(
            `AUTOSTART ${enabled ? "ENABLED" : "DISABLED"}`,
            "success",
            "startup-feedback"
        );



    }
    catch(error){

        setFeedback(error.message, "error", "startup-feedback");

    }

}


async function loadSitesData(){

    const result = await fetchJson("/api/sites/config");

    if(!result.response.ok || !Array.isArray(result.data.sites)){

        throw new Error("SITES CONFIG LOAD FAILED");

    }

    currentSitesData = result.data;
    renderAutostartGroups();
    getElement('startup-placeholder').dataset.state = getEnabledSites().length ? 'ready' : 'empty';

}


async function loadSettings(){

    const result = await fetchJson("/api/settings");

    if(!result.response.ok){

        throw new Error("SETTINGS LOAD FAILED");

    }

    currentSettings = result.data;
    getElement("refresh-ms").value = currentSettings.ui?.refresh_ms || 1000;
    getElement('general-content').hidden = false;
    getElement('general-placeholder').dataset.state = 'ready';
}


async function saveSettings(){

    const updated = structuredClone(currentSettings);

    updated.ui = {
        ...(updated.ui || {}),
        refresh_ms: Number(getElement("refresh-ms").value),
    };

    const result = await fetchJson(
        "/api/settings",
        {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ui: {refresh_ms: updated.ui.refresh_ms}}),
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
            setFeedback(error.message, 'error', 'startup-feedback');
        }),
    ]);

}


init();
