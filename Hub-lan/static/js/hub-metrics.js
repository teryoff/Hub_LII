const HUB_METRICS_REFRESH_MS = 10000;

let hubUptimeSeconds = 0;
let hubUptimeSyncedAt = Date.now();
let hubMetricValues = {
    time: "00:00:00",
    uptime: "00:00:00",
    online: "0",
    offline: "0",
    logs: "0"
};
let hubMetricsResizeTimer = null;

function createFlap(char, dimmed = false){

    const cell = document.createElement("span");

    cell.className = "hub-flap";
    cell.dataset.char = char;
    cell.textContent = char === " " ? "\u00a0" : char;

    if(dimmed){

        cell.classList.add("hub-flap-dimmed");

    }

    return cell;

}

function getRowColumnCount(row){

    const style = getComputedStyle(row);
    const cellWidth = parseFloat(
        style.getPropertyValue("--hub-flap-width")
    ) || 44;
    const gap = parseFloat(
        style.getPropertyValue("--hub-flap-gap")
    ) || 3;

    return Math.max(
        1,
        Math.floor((row.clientWidth + gap) / (cellWidth + gap))
    );

}

function renderMetricRow(row){

    const emptyRow =
        row.classList.contains(
            "hub-metric-empty-row"
        );
    const label = String(row.dataset.label || "").toUpperCase();
    const metric = row.dataset.metric || "";
    const value = emptyRow
        ? ""
        : String(hubMetricValues[metric] || "0").toUpperCase();
    const columns = getRowColumnCount(row);
    const characters = Array(columns).fill(" ");
    const kinds = Array(columns).fill("empty");

    if(emptyRow){

        const fragment = document.createDocumentFragment();

        characters.forEach(() => {

            const cell = createFlap(" ");

            cell.classList.add("hub-flap-empty");
            fragment.appendChild(cell);

        });

        row.style.setProperty("--hub-flap-columns", columns);
        row.replaceChildren(fragment);
        row.dataset.value = characters.join("");

        return;

    }

    let labelStart = Math.floor(columns * .2);
    const valueEnd = Math.min(
        columns,
        Math.ceil(columns * .8)
    );
    let valueStart = valueEnd - value.length;

    if(labelStart + label.length + 2 > valueStart){

        labelStart = 0;
        valueStart = columns - value.length;

    }

    Array.from(label).forEach((char, index) => {

        const position = labelStart + index;

        if(position >= 0 && position < columns){

            characters[position] = char;
            kinds[position] = "label";

        }

    });

    Array.from(value).forEach((char, index) => {

        const position = valueStart + index;

        if(position >= 0 && position < columns){

            characters[position] = char;
            kinds[position] = "value";

        }

    });

    const current = row.dataset.value || "";
    const fragment = document.createDocumentFragment();

    characters.forEach((char, index) => {

        const cell = createFlap(
            char,
            kinds[index] === "label"
        );

        if(kinds[index] === "empty"){

            cell.classList.add("hub-flap-empty");

        }

        if(current[index] !== char){

            cell.classList.add("hub-flap-changing");

        }

        fragment.appendChild(cell);

    });

    row.style.setProperty("--hub-flap-columns", columns);
    row.replaceChildren(fragment);
    row.dataset.value = characters.join("");
    row.setAttribute(
        "aria-label",
        `${label}: ${value}`
    );

}

function setMetricValue(metric, value){

    hubMetricValues[metric] = String(value);

    const row = document.querySelector(
        `.hub-metric-row[data-metric="${metric}"]`
    );

    if(row){

        renderMetricRow(row);

    }

}

function formatUptime(totalSeconds){

    const safeSeconds = Math.max(0, Math.floor(totalSeconds));
    const days = Math.floor(safeSeconds / 86400);
    const hours = String(
        Math.floor((safeSeconds % 86400) / 3600)
    ).padStart(2, "0");
    const minutes = String(
        Math.floor((safeSeconds % 3600) / 60)
    ).padStart(2, "0");
    const seconds = String(
        safeSeconds % 60
    ).padStart(2, "0");

    return days > 0
        ? `${days}D ${hours}:${minutes}:${seconds}`
        : `${hours}:${minutes}:${seconds}`;

}

function renderUptime(){

    const elapsed = Math.floor(
        (Date.now() - hubUptimeSyncedAt) / 1000
    );

    setMetricValue(
        "uptime",
        formatUptime(hubUptimeSeconds + elapsed)
    );

}

function renderCurrentTime(){

    setMetricValue(
        "time",
        new Date().toLocaleTimeString(
            "ru-RU"
        )
    );

}

async function loadHubMetrics(){

    try{

        const response = await fetch(
            "/api/hub-metrics",
            {
                cache: "no-store"
            }
        );

        if(!response.ok){

            return;

        }

        const metrics = await response.json();

        hubUptimeSeconds = Number(metrics.uptime_seconds) || 0;
        ProjectNotice.clear('hub-metrics');
        hubUptimeSyncedAt = Date.now();

        renderUptime();
        setMetricValue(
            "logs",
            Number(metrics.log_count || 0).toLocaleString("en-US")
        );

    }

    catch(error){

        console.error("Hub metrics error", error);
        ProjectNotice.error('Не удалось загрузить показатели Hub',{key:'hub-metrics',passive:true});

    }

}

document.querySelectorAll(".hub-metric-row").forEach(row => {

    renderMetricRow(row);

});

document.addEventListener("hub:status", event => {

    const status = event.detail || {};

    setMetricValue(
        "online",
        Number(status.online || 0).toLocaleString("en-US")
    );
    setMetricValue(
        "offline",
        Number(status.offline || 0).toLocaleString("en-US")
    );

});

window.addEventListener("resize", () => {

    clearTimeout(hubMetricsResizeTimer);

    hubMetricsResizeTimer = setTimeout(() => {

        document.querySelectorAll(".hub-metric-row").forEach(row => {

            renderMetricRow(row);

        });

    }, 120);

});

document.addEventListener("visibilitychange", () => {

    if(!document.hidden){

        loadHubMetrics();

    }

});

renderCurrentTime();
renderUptime();
loadHubMetrics();

setInterval(renderCurrentTime, 1000);
setInterval(renderUptime, 1000);
setInterval(loadHubMetrics, HUB_METRICS_REFRESH_MS);
