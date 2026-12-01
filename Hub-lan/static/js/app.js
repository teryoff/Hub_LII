let allSites = [];

let currentFilter = "all";

let siteStatus = {};
let startingSites = {};
let restartingSites = {};
let failedSites = {};
let lastStatusSignature = "";
let statusRefreshTimer = null;
let statusRefreshRunning = false;
let sitesLoaded = false;
let sitesLoading = false;
const sitesPlaceholder = document.getElementById('hubEmpty');

const API_TIMEOUT_MS = 8000;
const STATUS_TIMEOUT_MS = 5000;
const START_TIMEOUT_MS = 45000;

function fetchWithTimeout(url, options = {}, timeoutMs = API_TIMEOUT_MS){

    const controller =
        new AbortController();

    const timer =
        setTimeout(
            () => controller.abort(),
            timeoutMs
        );

    return fetch(
        url,
        {
            cache: "no-store",
            ...options,
            signal: controller.signal
        }
    ).finally(
        () => clearTimeout(
            timer
        )
    );

}

async function fetchJson(url, options = {}, timeoutMs = API_TIMEOUT_MS){

    const response =
        await fetchWithTimeout(
            url,
            options,
            timeoutMs
        );

    let data = {};

    try{

        data =
            await response.json();

    }

    catch(error){

        data = {};

    }

    return {
        response,
        data
    };

}

function expireStartingSites(){

    const now =
        Date.now();

    let changed =
        false;

    Object.keys(
        startingSites
    ).forEach(siteId => {

        if(
            now - startingSites[siteId] >
            START_TIMEOUT_MS
        ){

            delete startingSites[siteId];

            if(!siteStatus[siteId]){

                failedSites[siteId] =
                    "START TIMEOUT";

            }

            changed = true;

        }

    });

    return changed;

}

function statusSignature(status){

    return JSON.stringify(
        Object.keys(status)
            .sort()
            .map(key => [
                key,
                status[key]
            ])
    );

}

function getSiteUrl(site){

    if(site.url){

        return site.url;

    }

    return `http://${site.host}:${site.port}`;

}

function getSiteAddressMarkup(site){

    const meta = document.createElement('div');
    let fields = ['PYTHON'];
    if(site.port){
        const address = new URL(getSiteUrl(site));
        fields = [address.port ? `PORT ${address.port}` : '', `HOST ${address.hostname}`].filter(Boolean);
    }
    for(const field of fields){
        const span = document.createElement('span');
        span.textContent = field;
        meta.appendChild(span);
    }
    return meta.innerHTML;

}

function getSiteTitle(site){

    return site.name || site.title || site.id || "SERVICE";

}

function getSiteDescription(site){

    return site.description || "";

}

function getCardIconLabel(site){

    return String(getSiteTitle(site))
        .trim()
        .slice(0, 2)
        .toUpperCase();

}

function getCardIconMarkup(site){

    const siteId =
        String(site.id || "")
            .trim()
            .toLowerCase();

    const iconFile =
        CARD_ICON_FILES[siteId] || (
            getSiteCategory(site).toUpperCase() === "BOTS"
                ? "bots.png"
                : ""
        );

    if(!iconFile){

        return "";

    }

    return `<img
        src="/static/img/${encodeURIComponent(iconFile)}"
        alt=""
        loading="lazy"
        decoding="async"
    >`;

}

function getSiteCategory(site){

    return String(
        site.category || ""
    ).trim();

}

function getCategoryFilter(category){

    return `category:${category}`;

}

function renderHubNavigation(filter){
    const nav = document.getElementById("hubNav");
    if (!nav) return;

    const categories = [...new Set(allSites.map(getSiteCategory).filter(Boolean))];
    const filters = categories.map(getCategoryFilter);
    const buttons = [...nav.querySelectorAll("button[data-filter]")];
    if (buttons.length !== filters.length + 1 || filters.some((key, index) => key !== buttons[index + 1].dataset.filter)) {
        buttons.slice(1).forEach(button => button.remove());
        categories.forEach((category, index) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "hub-nav-item";
            button.dataset.filter = filters[index];
            button.textContent = category;
            nav.append(button);
        });
    }

    nav.querySelectorAll("button[data-filter]").forEach(button => {
        const active = button.dataset.filter === filter;
        button.setAttribute("aria-pressed", String(active));
        if (active) document.getElementById("hubViewTitle").textContent = button.textContent;
    });
}

function setupHubNavigation(){
    const toggle = document.getElementById("hubMenuToggle");
    if (!toggle) return;

    const nav = document.getElementById("hubNav");
    const main = document.getElementById("hubMain");
    const mobile = matchMedia("(max-width: 700px)");

    function setMenuOpen(open){
        const wasOpen = toggle.getAttribute("aria-expanded") === "true";
        document.body.classList.toggle("hub-sidebar-open", open);
        toggle.setAttribute("aria-expanded", String(open));
        toggle.setAttribute("aria-label", open ? "Закрыть меню" : "Открыть меню");
        main.inert = open;
        if (open) nav.querySelector('[aria-pressed="true"]')?.focus();
        else if (wasOpen && mobile.matches) toggle.focus();
    }

    toggle.addEventListener("click", () => setMenuOpen(toggle.getAttribute("aria-expanded") === "false"));
    document.querySelector(".hub-sidebar-backdrop").addEventListener("click", () => setMenuOpen(false));
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && main.inert) setMenuOpen(false);
    });
    mobile.addEventListener("change", () => setMenuOpen(false));
    nav.addEventListener("click", event => {
        const button = event.target.closest("button[data-filter]");
        if (!button) return;
        if (button.dataset.filter !== currentFilter) {
            renderCards(button.dataset.filter);
            window.scrollTo(0, 0);
        }
        setMenuOpen(false);
    });
}

function openSite(site){
    if(!site.port)return;

    window.open(
        getSiteUrl(site),
        "_blank",
        "noopener"
    );

}

async function loadStatus() {

    let changed = false;

    try {

        const result =
            await fetchJson(
                "/api/status",
                {},
                STATUS_TIMEOUT_MS
            );

        siteStatus =
            result.data;
        ProjectNotice.clear('hub-status');

        changed =
            expireStartingSites();

        const signature =
            statusSignature(
                siteStatus
            );

        changed =
            changed ||
            signature !== lastStatusSignature;

        lastStatusSignature =
            signature;

    }

    catch(error){

        changed =
            expireStartingSites();

        console.error(
        error
        );
        ProjectNotice.error('Не удалось получить состояние сервисов',{key:'hub-status',passive:true});

    }

    const total =
        Object.keys(
            siteStatus
        ).length;

    const online =
        Object.values(
            siteStatus
        ).filter(
            status => status
        ).length;

    document.dispatchEvent(
        new CustomEvent(
            "hub:status",
            {
                detail: {
                    online,
                    offline: Math.max(0, total - online),
                    total
                }
            }
        )
    );

    Object.keys(
        failedSites
    ).forEach(siteId => {

        if(siteStatus[siteId]){

            delete failedSites[siteId];

        }

    });

    return changed;

}

function renderCards(filter = "all") {

    currentFilter = filter;

    const cards =
        document.getElementById(
            "cards"
        );

    cards.innerHTML = "";

    let sites = allSites;

    if (filter.startsWith("category:")) {

        const category =
            filter.slice("category:".length);

        sites = allSites.filter(
            site => getSiteCategory(site) === category
        );

    }

    else if (filter !== "all") {

        sites = allSites.filter(
            site =>
                site.id === filter
        );

    }

    if (filter === "all") {

        const withoutCategory = [];
        const categoryOrder = [];
        const categorySites = new Map();

        sites.forEach(site => {

            const category =
                getSiteCategory(site);

            if (!category) {

                withoutCategory.push(site);
                return;

            }

            if (!categorySites.has(category)) {

                categoryOrder.push(category);
                categorySites.set(category, []);

            }

            categorySites.get(category).push(site);

        });

        sites = [
            ...withoutCategory,
            ...categoryOrder.flatMap(
                category => categorySites.get(category)
            )
        ];

    }

    renderHubNavigation(filter);
    if (sitesLoaded) sitesPlaceholder.dataset.state = sites.length ? 'ready' : 'empty';

    let lastCategory = null;
    let currentCategoryGrid = null;

    sites.forEach(site => {

        const category =
            getSiteCategory(site);

        if (!currentCategoryGrid || category !== lastCategory) {

            const group =
                document.createElement("section");

            group.className = "card-category-group";

            if (category && filter === "all") {

                const heading =
                    document.createElement("div");

                heading.className = "card-category";
                const title =
                    document.createElement("h2");

                title.textContent = category;
                heading.appendChild(title);
                group.appendChild(heading);

            }

            currentCategoryGrid =
                document.createElement("div");

            currentCategoryGrid.className = "card-category-grid";
            group.appendChild(currentCategoryGrid);
            cards.appendChild(group);

        }

        lastCategory = category;

        const online =
            siteStatus[
                site.id
            ] || false;

        const failed =
            Boolean(
                failedSites[site.id]
            );

        const starting =
            Boolean(
                startingSites[site.id]
            );

        const restarting =
            Boolean(
                restartingSites[site.id]
            );

        const transitioning =
            starting || restarting;

        const visualState =
            failed
                ? "error"
                : transitioning
                    ? "restart"
                    : online
                        ? "online"
                        : "offline";

        const statusText =
            failed
                ? "ERROR"
                : restarting
                    ? "RESTARTING"
                    : starting
                        ? "STARTING"
                        : online
                            ? "ONLINE"
                            : "OFFLINE";

        const card =
            document.createElement(
                "div"
            );

        card.className = `card ${visualState}-card`;
        card.setAttribute('role', 'group');
        card.setAttribute('aria-label', getSiteTitle(site) + ' — ' + statusText);

        card.innerHTML = `
            <div class="card-head">
                <div class="card-icon" aria-hidden="true">
                    ${getCardIconMarkup(site)}
                </div>
                <div class="card-title"></div>
            </div>

            <div class="card-description"></div>

            <div class="card-divider"></div>

            <div class="card-meta">
                ${getSiteAddressMarkup(site)}
            </div>

            <div class="card-controls">
            ${IS_ADMIN || HUB_PERMISSIONS.autostart ? `<button title="Включить или выключить автозапуск сервиса" type="button" class="ui-button card-autostart ${site.autostart ? "auto-on" : "auto-off"}">
                AUTO ${site.autostart ? "ON" : "OFF"}
            </button>` : ''}

            ${
                online
                ? (site.port ? `
                    <button title="Открыть сервис" type="button" class="ui-button card-open">OPEN →</button>
                ` : '')
                : `
                    <button title="Запустить сервис" type="button" class="ui-button card-open">
                        ${
                            failed
                                ? "ERROR..."
                                : startingSites[site.id]
                                    ? "STARTING..."
                                    : "START →"
                        }
                    </button>
                `
            }

            ${online && (IS_ADMIN || HUB_PERMISSIONS.restart) ? `
            <button title="Перезапустить сервис" type="button" class="ui-button card-restart">
                RESTART ↻
            </button>
            ` : ""}
            ${online && (IS_ADMIN || HUB_PERMISSIONS.stop) ? `
            <button title="Остановить сервис" type="button" class="ui-button card-stop">
                STOP ■
            </button>
            ` : ""}
            </div>
        `;
        card.querySelector('.card-title').textContent = getSiteTitle(site);
        card.querySelector('.card-description').textContent = getSiteDescription(site);
        const icon = card.querySelector('.card-icon');
        if (!icon.firstElementChild) icon.textContent = getCardIconLabel(site);
        const restartButton =
            card.querySelector(
                ".card-restart"
            );
        const stopButton =
            card.querySelector(
                ".card-stop"
            );

        const autostartButton =
            card.querySelector(
                ".card-autostart"
            );

        const openButton =
            card.querySelector(
                ".card-open"
            );
        if (openButton && !online && !IS_ADMIN && !HUB_PERMISSIONS.start) openButton.remove();

        if(autostartButton){

            autostartButton.onclick =
                async (event) => {

                    event.stopPropagation();

                    await fetchWithTimeout(
                        `/api/autostart/${site.id}`,
                        {
                            method:"POST"
                        }
                    );

                    const result =
                        await fetchJson(
                            "/api/sites"
                        );

                    allSites =
                        result.data;

                    renderCards(
                        currentFilter
                    );

                };

        }

        if(openButton){

            openButton.onclick =
                async (event) => {

                    event.stopPropagation();

                    await handleCardAction(
                        site,
                        online
                    );

                };

        }

        if(restartButton){

            restartButton.onclick =
                async (event) => {

                    event.stopPropagation();

                    if(restartingSites[site.id]){

                        return;

                    }

                    delete failedSites[site.id];
                    restartingSites[site.id] =
                        Date.now();

                    let restartFailed =
                        false;

                    renderCards(
                        currentFilter
                    );

                    try {

                        const response =
                            await fetchWithTimeout(
                                `/api/restart/${site.id}`,
                                {
                                    method:"POST"
                                }
                            );

                        if(!response.ok){

                            restartFailed =
                                true;

                        }

                    }
                    catch(error){

                        restartFailed =
                            true;

                        console.error(error);

                    }
                    finally{

                        delete restartingSites[site.id];

                        await loadStatus();

                        if(restartFailed){
                            ProjectNotice.error('Не удалось перезапустить '+(site.name || site.id),{key:'hub-restart-'+site.id});

                            failedSites[site.id] =
                                "RESTART ERROR";

                        }

                        renderCards(
                            currentFilter
                        );

                    }

                };

        }
        if(stopButton){

            stopButton.onclick =
                async (event) => {

                    event.stopPropagation();

                    await fetchWithTimeout(
                        `/api/stop/${site.id}`,
                        {
                            method:"POST"
                        }
                    );

                    await loadStatus();

                    renderCards(
                        currentFilter
                    );

                };

        }

        card.onclick = async () => {

            await handleCardAction(
                site,
                online
            );

        };
        currentCategoryGrid.appendChild(
            card
        );

    });

}

async function handleCardAction(site, online){
    if (!online && !IS_ADMIN && !HUB_PERMISSIONS.start) return;

    if(online){

        openSite(
            site
        );

        return;

    }

    if(startingSites[site.id]){

        return;

    }

    try {

        delete failedSites[site.id];

        startingSites[site.id] =
            Date.now();

        renderCards(
            currentFilter
        );

        const result =
            await fetchJson(
            `/api/start/${site.id}`,
            {
                method: "POST"
            },
            API_TIMEOUT_MS
        );

        if(
            !result.response.ok ||
            !result.data.success
        ){

            failedSites[site.id] =
                result.data.message ||
                "START FAILED";

            return;

        }

        let started = false;

        for(let i = 0; i < 30; i++){

            await new Promise(
                resolve => setTimeout(
                    resolve,
                    1000
                )
            );

            await loadStatus();

            if(siteStatus[site.id]){

                started = true;

                break;

            }

        }

        if(!started){
            ProjectNotice.error('Не удалось запустить '+(site.name || site.id),{key:'hub-start-'+site.id});

            failedSites[site.id] =
                "START TIMEOUT";

        }

    }

    catch(error){

        failedSites[site.id] =
            "START ERROR";
        ProjectNotice.error('Не удалось запустить '+(site.name || site.id),{key:'hub-start-'+site.id});

        console.error(
            error
        );

    }

    finally{

        delete startingSites[site.id];

        await loadStatus();

        renderCards(
            currentFilter
        );

    }

}

async function loadSites() {

    if (sitesLoading) return;
    sitesLoading = true;
    if (!sitesLoaded) sitesPlaceholder.dataset.state = 'loading';
    try {

        const result =
            await fetchJson(
                "/api/sites"
            );

        if (!result.response.ok || !Array.isArray(result.data)) throw new Error('Список сервисов недоступен');
        allSites = result.data;
        sitesLoaded = true;
        ProjectNotice.clear('hub-sites');

        if (currentFilter.startsWith("category:") && !allSites.some(site => getCategoryFilter(getSiteCategory(site)) === currentFilter)) {
            currentFilter = "all";
        }
        renderCards(
            currentFilter
        );

        loadStatus().then(() => {

            renderCards(
                currentFilter
            );

        });

        startStatusRefresh();

    }

    catch(error){

        console.error(
            error
        );
        if (!sitesLoaded) sitesPlaceholder.dataset.state = 'error';
        ProjectNotice.error('Не удалось загрузить список сервисов',{key:'hub-sites',passive:true});

    }
    finally {

        sitesLoading = false;

    }

}

async function refreshStatusAndRender(forceRender = false){

    if(statusRefreshRunning){

        return;

    }

    statusRefreshRunning = true;

    try{

        const changed =
            await loadStatus();

        if(changed || forceRender){

            renderCards(
                currentFilter
            );

        }

    }

    finally{

        statusRefreshRunning = false;

    }

}

function startStatusRefresh(){

    if(statusRefreshTimer){

        clearInterval(
            statusRefreshTimer
        );

    }

    statusRefreshTimer =
        setInterval(
            () => refreshStatusAndRender(),
            REFRESH_MS
        );

}

async function wakeHub(){

    lastStatusSignature = "";

    await loadSites();

    await refreshStatusAndRender(
        true
    );

}

document.addEventListener(
    "visibilitychange",
    () => {

        if(!document.hidden){

            wakeHub();

        }

    }
);

window.addEventListener(
    "pageshow",
    wakeHub
);

window.addEventListener(
    "focus",
    wakeHub
);

window.addEventListener(
    "online",
    wakeHub
);

setupHubNavigation();

loadSites();

