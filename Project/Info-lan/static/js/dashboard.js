(function () {
    "use strict";
    const permissions = {
        wake: document.body.dataset.canWake === "true",
        restart: document.body.dataset.canRestart === "true",
        serverRestart: document.body.dataset.canServerRestart === "true",
        shutdown: document.body.dataset.canShutdown === "true",
        wakeDelete: document.body.dataset.canWakeDelete === 'true',
        clientDelete: document.body.dataset.canClientDelete === 'true'
    };

    const ONLINE_TTL_SECONDS = 30;
    const AFK_TTL_SECONDS = 120;

    const nodesElement = document.getElementById("nodesStats");
    const wakeElement = document.getElementById("wakeStats");
    const wakeClientButton = document.getElementById("infoWakeClient");
    const commandDialog = document.getElementById("commandDialog");
    const commandDialogText = document.getElementById("commandDialogText");
    const commandDialogError = document.getElementById("commandDialogError");
    const commandDialogClose = document.getElementById("commandDialogClose");
    const commandDialogConfirm = document.getElementById("commandDialogConfirm");
    const deviceActions = [
        [document.getElementById("infoRestart"), "restart"],
        [document.getElementById("infoShutdown"), "shutdown"],
        [document.getElementById("infoDeleteClient"), "deleteClient"]
    ];
    let pendingCommand = null;
    let clientsRequest = 0;
    let clientsLoading = false;
    let clientsTimer = 0;
    let serverReachable = false;
    let serverMetrics = null;
    let wakingClient = false;
    const wakeClients = new Map();

    function escapeHtml(value) {
        return String(value ?? "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#039;");
    }

    function number(value, fallback = 0) {
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : fallback;
    }

    function clamp(value, min = 0, max = 100) {
        return Math.min(max, Math.max(min, number(value)));
    }

    function formatBytes(value) {
        const bytes = number(value);
        if (bytes >= 1024 ** 4) return `${(bytes / 1024 ** 4).toFixed(1)} TB`;
        if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
        if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
        if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
        return `${Math.round(bytes)} B`;
    }

    function formatSpeed(value) { return window.InfoTelemetry.speed(value); }

    function usageClass(value) {
        if (number(value) >= 85) return "high";
        if (number(value) >= 60) return "medium";
        return "";
    }

    function canCommand(hostname, command) {
        if (!['restart','shutdown'].includes(command)) return false;
        if (String(hostname).toUpperCase() === 'SERVER') return command === 'restart' && permissions.serverRestart;
        return permissions[command] === true;
    }

    window.addEventListener("info:device-view", ({detail: card}) => {
        const host = card?.dataset.hostname || "";
        const client = host && host.toUpperCase() !== "SERVER";
        const wakeAvailable = card?.dataset.wakeAvailable === "true";
        wakeClientButton.hidden = !client || !permissions.wake;
        wakeClientButton.dataset.host = wakeClientButton.hidden ? "" : host;
        wakeClientButton.dataset.wakeAvailable = String(wakeAvailable);
        wakeClientButton.disabled = wakingClient || !wakeAvailable;
        wakeClientButton.title = wakeAvailable ? "Разбудить клиента" : "Агент клиента ещё не передал MAC-адрес";
        for (const [button, action] of deviceActions) {
            const deleting = action === "deleteClient";
            const allowed = host && (deleting ? permissions.clientDelete && host.toUpperCase() !== "SERVER" : canCommand(host, action));
            button.hidden = !allowed;
            if (allowed) {
                button.dataset.name = card.dataset.displayName || host;
                if (deleting) button.dataset.deleteClient = host;
                else {
                    button.dataset.host = host;
                    button.dataset.command = action;
                }
            } else if (deleting) {
                delete button.dataset.deleteClient;
            } else {
                delete button.dataset.host;
                delete button.dataset.command;
            }
        }
    });

    function clientState(hostname, metrics) {
        if (String(hostname).toUpperCase() === 'SERVER') return serverReachable ? 'online' : 'offline';
        if (!metrics?.timestamp) return "offline";
        const age = Date.now() / 1000 - metrics.timestamp;
        if (age < ONLINE_TTL_SECONDS) return "online";
        if (age < AFK_TTL_SECONDS) return "afk";
        return "offline";
    }

    function macKey(mac) {
        const key = String(mac ?? "").trim().replace(/[:-]/g, "").toUpperCase();
        return /^[0-9A-F]{12}$/.test(key) ? key : "";
    }

    function updateWakeStates() {
        for (const card of wakeElement.querySelectorAll('.wake-device[data-mac]')) {
            const state = wakeClients.get(card.dataset.mac)?.state || '';
            if (card.dataset.clientState !== state) card.dataset.clientState = state;
        }
    }

    function renderDisks(disks, hostname) {
        if (!Array.isArray(disks) || !disks.length) {
            return `<div class="empty-state"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="4"/><path d="m12 10 5 5M8 18h.01M16 18h.01"/></svg><strong>${hostname === 'SERVER' ? 'Диски сервера не указаны' : 'Данные о дисках недоступны'}</strong></div>`;
        }

        return disks.map((disk) => {
            const percent = clamp(disk.percent);
            const label = disk.name || disk.mountpoint || disk.device || "DISK";
            if (disk.available === false) return `<div class="disk-row disk-offline"><div class="disk-label"><span>${escapeHtml(label)}</span><span>Не смонтирован / недоступен</span></div></div>`;
            return `<div class="disk-row">
                <div class="disk-label">
                    <span>${escapeHtml(label)}</span>
                    <span>${formatBytes(disk.used)} / ${formatBytes(disk.total)} · ${percent.toFixed(0)}%</span>
                </div>
                <div class="meter"><div class="meter-fill ${usageClass(percent)}" style="width:${percent}%"></div></div>
            </div>`;
        }).join("");
    }

    function renderClient(hostname, metrics, expanded = false) {
        const state = clientState(hostname, metrics);
        const isOnline = state === "online";
        const displayName = metrics?.display_name || hostname;
        const cpu = metrics?.cpu || {};
        const ram = metrics?.ram || {};
        const gpu = metrics?.gpu?.[0] || {};
        const network = metrics?.network || {};
        const item = window.InfoTelemetry.record(hostname, metrics || {}, isOnline);
        const isServer = String(hostname).toUpperCase() === 'SERVER';
        const showDiskUsageGraph = !isServer || metrics?.disk_usage_graph === true;

        const cpuDetail = `${cpu.cores_physical || "?"}C / ${cpu.cores_logical || "?"}T${cpu.freq_current ? ` · ${Math.round(cpu.freq_current)} MHz` : ""}`;
        const gpuDetail = gpu.name || "GPU недоступен";

        return `<article class="client-card ${state}" data-hostname="${escapeHtml(hostname)}" data-search="${escapeHtml([hostname,displayName,metrics.ip,metrics.ip_address,metrics.mac].filter(Boolean).join(' '))}" data-stamp="${number(metrics.timestamp)}" data-display-name="${escapeHtml(displayName)}" data-disk-usage-graph="${showDiskUsageGraph}" data-os="${escapeHtml(metrics.os)}" data-ip="${escapeHtml(metrics.ip || metrics.ip_address)}" data-mac="${escapeHtml(metrics.mac)}" data-wake-available="${metrics.wake_available === true}">
            <div class="client-header">
                <div class="client-identity">
                    <span class="client-icon"><img src="/static/icons/icon/${String(hostname).toUpperCase() === "SERVER" ? "server.png" : "client.png"}" alt=""></span>
                    <div>
                        <h2 class="client-name">${escapeHtml(displayName)}</h2>
                        <div class="client-os">${escapeHtml(metrics?.os || "Система не определена")}</div>
                    </div>
                </div>
            </div>

            <div class="summary-grid">
                <div class="summary-item">
                    <div class="summary-label">CPU</div>
                    <div class="summary-value">${typeof cpu.percent === 'number' ? cpu.percent.toFixed(1)+'%' : '—'}</div>
                    <div class="summary-detail">${escapeHtml(cpuDetail)}</div>
                </div>
                <div class="summary-item">
                    <div class="summary-label">ОЗУ · ЗАНЯТО / ВСЕГО</div>
                    <div class="summary-value">${typeof ram.total === 'number' ? formatBytes(ram.used)+' / '+formatBytes(ram.total) : '—'}</div>
                    <div class="summary-detail">${typeof ram.percent === 'number' ? ram.percent.toFixed(1)+'% занято' : 'Нет данных'}</div>
                </div>
                <div class="summary-item">
                    <div class="summary-label">GPU</div>
                    <div class="summary-value">${gpu.load == null ? "N/A" : `${number(gpu.load).toFixed(1)}%`}</div>
                    <div class="summary-detail">${escapeHtml(gpuDetail)}</div>
                </div>
                <div class="summary-item">
                    <div class="summary-label">UPLOAD</div>
                    <div class="summary-value">${formatSpeed(network.sent_speed)}</div>
                    <div class="summary-detail">исходящий трафик</div>
                </div>
                <div class="summary-item">
                    <div class="summary-label">DOWNLOAD</div>
                    <div class="summary-value">${formatSpeed(network.recv_speed)}</div>
                    <div class="summary-detail">входящий трафик</div>
                </div>
                <div class="summary-item">
                    <div class="summary-label">АПТАЙМ</div>
                    <div class="summary-value client-uptime" data-uptime="${typeof metrics.uptime_seconds === 'number' ? metrics.uptime_seconds : ''}" data-stamp="${number(metrics.timestamp)}" data-online="${isOnline}">${escapeHtml(window.InfoTelemetry.uptime(metrics, isOnline))}</div>
                    <div class="summary-detail">с момента загрузки ОС</div>
                </div>
            </div>

            ${window.InfoTelemetry.render(item, metrics || {}, isOnline, expanded, showDiskUsageGraph, isServer)}

            <div class="client-footer">
                <div class="disk-list">${renderDisks(metrics?.disks, hostname)}</div>
            </div>
        </article>`;
    }

    async function loadClients() {
        if (clientsLoading || document.hidden) return;
        clientsLoading = true;
        clearTimeout(clientsTimer);
        const requestId = ++clientsRequest;
        const controller = new AbortController();
        const deadline = setTimeout(() => controller.abort(), 10000);
        try {
            const response = await fetch("/api/clients", {cache: 'no-store', signal: controller.signal});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const clients = await response.json();
            if (requestId !== clientsRequest) return;
            serverReachable = true;
            const entries = Object.entries(clients).sort(([left, leftMetrics], [right, rightMetrics]) => {
                const leftIsServer = String(left).toUpperCase() === "SERVER";
                const rightIsServer = String(right).toUpperCase() === "SERVER";

                if (leftIsServer !== rightIsServer) {
                    return leftIsServer ? -1 : 1;
                }

                const leftName = leftMetrics?.display_name || left;
                const rightName = rightMetrics?.display_name || right;
                return leftName.localeCompare(rightName, "ru", {
                    numeric: true,
                    sensitivity: "base"
                });
            });
            const cards = new Map(Array.from(nodesElement.querySelectorAll('[data-hostname]'), node => [node.dataset.hostname, node]));
            wakeClients.clear();
            window.InfoTelemetry.prune(entries.map(([hostname]) => hostname));
            if (!entries.length) nodesElement.replaceChildren();
            else {
                for (const node of nodesElement.children) if (!node.dataset.hostname) node.remove();
                entries.forEach(([hostname, metrics], index) => {
                    let card = cards.get(hostname);
                    const state = clientState(hostname, metrics);
                    const isServer = hostname.toUpperCase() === 'SERVER';
                    if (isServer) serverMetrics = metrics;
                    const mac = isServer ? '' : macKey(metrics.mac);
                    const timestamp = number(metrics.timestamp);
                    if (mac && timestamp >= (wakeClients.get(mac)?.timestamp ?? 0)) {
                        wakeClients.set(mac, {state, timestamp});
                    }
                    const showDiskUsageGraph = !isServer || metrics.disk_usage_graph === true;
                    if (!card || card.dataset.stamp !== String(number(metrics.timestamp)) || !card.classList.contains(state) || card.dataset.displayName !== (metrics.display_name || hostname) || card.dataset.diskUsageGraph !== String(showDiskUsageGraph) || card.dataset.wakeAvailable !== String(metrics.wake_available === true)) {
                        const template = document.createElement('template');
                        template.innerHTML = renderClient(hostname, metrics, Boolean(card?.querySelector('.core-performance[open]')));
                        const next = template.content.firstElementChild;
                        if (card) card.replaceWith(next);
                        card = next;
                    }
                    if (nodesElement.children[index] !== card) nodesElement.insertBefore(card, nodesElement.children[index] || null);
                    cards.delete(hostname);
                });
                for (const card of cards.values()) card.remove();
            }
            updateWakeStates();
            ProjectNotice.clear('info-clients');
            window.InfoDisks.updateClients(clients);
            window.InfoNavigation.refresh('clients');
            window.InfoTelemetry.mount(nodesElement);
        } catch (error) {
            serverReachable = false;
            window.InfoDisks.offline();
            for (const card of nodesElement.querySelectorAll('[data-hostname]')) {
                if (card.dataset.hostname.toUpperCase() !== 'SERVER') continue;
                card.classList.remove('online', 'afk');
                card.classList.add('offline');
                const uptime = card.querySelector('.client-uptime');
                if (uptime) uptime.dataset.online = 'false';
                card.querySelector('.performance-grid')?.classList.add('performance-stale');
                if (serverMetrics) window.InfoTelemetry.record(card.dataset.hostname, serverMetrics, false);
            }
            if (!nodesElement.querySelector(".client-card")) {
                nodesElement.replaceChildren();
            }
            window.InfoNavigation.refresh('clients');
            ProjectNotice.error('Не удалось загрузить данные клиентов',{key:'info-clients',passive:true});
        } finally {
            clearTimeout(deadline);
            clientsLoading = false;
            if (!document.hidden) clientsTimer = setTimeout(loadClients, 1000);
        }
    }

    async function loadWakeDevices() {
        try {
            const response = await fetch("/api/devices");
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const devices = await response.json();
            ProjectNotice.clear('info-wake');
            wakeElement.innerHTML = devices.length
                ? devices.map((device) => `<article class="wake-device" data-mac="${macKey(device.mac)}" data-search="${escapeHtml([device.name,device.ip,device.mac].filter(Boolean).join(' '))}">
                    <div class="wake-device-head">
                        <span class="wake-device-icon"><img src="/static/icons/icon/client.png" alt="" draggable="false"></span>
                        <h2 class="wake-device-name">${escapeHtml(device.name || "Без имени")}</h2>
                    </div>
                    <div class="wake-device-divider"></div>
                    <div class="wake-device-meta">
                        <span class="wake-meta-label">IP ADDRESS</span><span class="wake-meta-value">${escapeHtml(device.ip || "N/A")}</span>
                        <span class="wake-meta-label">MAC ADDRESS</span><span class="wake-meta-value">${escapeHtml(device.mac || "N/A")}</span>
                    </div>
                    <div class="wake-device-actions">
                        ${permissions.wake ? `<button type="button" title="Разбудить устройство" aria-label="Разбудить устройство" class="ui-button info-icon-action" data-wake="${escapeHtml(device.name || "")}">
                            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9M6.3 5.8a9 9 0 1 0 11.4 0"/></svg>
                        </button>` : ""}
                        ${permissions.wakeDelete ? `<button type="button" title="Удалить из WakeLAN" aria-label="Удалить из WakeLAN" class="ui-button info-icon-action danger-button" data-delete-wake="${escapeHtml(device.name)}" data-name="${escapeHtml(device.name)}">
                            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/></svg>
                        </button>` : ''}
                    </div>
                </article>`).join("")
                : '';
            updateWakeStates();
            window.InfoNavigation.refresh('wake');
        } catch (error) {
            window.InfoNavigation.refresh('wake');
            ProjectNotice.error('Не удалось загрузить WAKELAN',{key:'info-wake',passive:true});
        }
    }

    async function wakeDevice(button) {
        if (!permissions.wake) return;
        const name = button.dataset.wake;
        if (!name || button.disabled) return;
        button.disabled = true;
        try {
            await sendWakeRequest(`/api/wake/${encodeURIComponent(name)}`);
            ProjectNotice.show("Пакет пробуждения отправлен", {key:"wake-command", kind:"status"});
        } catch (error) {
            ProjectNotice.error(error,{key:'wake-command'});
        } finally {
            window.setTimeout(() => { button.disabled = false; }, 1800);
        }
    }

    async function sendWakeRequest(url) {
        const response = await fetch(url, {method: "POST"});
        const result = await response.json().catch(() => ({}));
        if (!response.ok || !result.ok) throw new Error(result.error || 'Не удалось отправить пакет пробуждения');
    }

    wakeClientButton.addEventListener("click", async () => {
        const {host, wakeAvailable} = wakeClientButton.dataset;
        if (!permissions.wake || !host || wakingClient || wakeAvailable !== "true") return;
        wakingClient = wakeClientButton.disabled = true;
        try {
            await sendWakeRequest(`/api/clients/${encodeURIComponent(host)}/wake`);
            ProjectNotice.show("Пакет пробуждения отправлен", {key: "wake-client", kind: "status"});
        } catch (error) {
            ProjectNotice.error(error, {key: "wake-client"});
        } finally {
            wakingClient = false;
            wakeClientButton.disabled = wakeClientButton.dataset.wakeAvailable !== "true";
        }
    });

    function closeCommandDialog() {
        commandDialog.hidden = true;
        commandDialogError.textContent = "";
        pendingCommand = null;
    }

    function sendCommand(button) {
        if (commandDialogConfirm.disabled || !canCommand(button.dataset.host, button.dataset.command)) return;
        const hostname = button.dataset.host;
        const displayName = button.dataset.name || hostname;
        const command = button.dataset.command;
        const action = command === "restart" ? "перезапустить" : "выключить";
        if (!hostname || !command) return;

        pendingCommand = {button, hostname, command};
        commandDialogText.textContent = `${action.toUpperCase()} ${displayName}?`;
        commandDialogError.textContent = "";
        commandDialog.hidden = false;
        commandDialogConfirm.focus();
    }

    async function confirmCommand() {
        if (!pendingCommand || commandDialogConfirm.disabled) return;
        const {button, hostname, command} = pendingCommand;
        if (!canCommand(hostname, command)) return;
        const sameTarget = button.dataset.host === hostname;
        if (sameTarget) button.disabled = true;
        commandDialogConfirm.disabled = true;
        commandDialogConfirm.textContent = "ОТПРАВКА";

        try {
            const response = await fetch(`/api/command/${encodeURIComponent(hostname)}`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ command })
            });
            const result = await response.json();
            if (!response.ok || !result.ok) {
                throw new Error(result.error || `HTTP ${response.status}`);
            }
            closeCommandDialog();
        } catch (error) {
            ProjectNotice.report(commandDialogError,error.message);
        } finally {
            if (sameTarget) button.disabled = false;
            commandDialogConfirm.disabled = false;
            commandDialogConfirm.textContent = "ПОДТВЕРДИТЬ";
        }
    }

    document.addEventListener("click", (event) => {
        const wakeButton = event.target.closest("[data-wake]");
        if (wakeButton) {
            wakeDevice(wakeButton);
            return;
        }

        const commandButton = event.target.closest("[data-command]");
        if (commandButton) sendCommand(commandButton);
    });

    commandDialogClose.addEventListener("click", closeCommandDialog);
    commandDialogConfirm.addEventListener("click", confirmCommand);
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !commandDialog.hidden) {
            closeCommandDialog();
        }
    });

    loadWakeDevices();
    loadClients();
    window.addEventListener('info:clients-changed', loadClients);
    window.addEventListener('info:wake-changed', loadWakeDevices);
    window.setInterval(loadWakeDevices, 30000);
    document.addEventListener('visibilitychange', () => {
        clearTimeout(clientsTimer);
        if (!document.hidden) loadClients();
    });
    window.setInterval(() => {
        for (const node of nodesElement.querySelectorAll('.client-uptime')) {
            if (node.dataset.uptime === '') continue;
            node.textContent = window.InfoTelemetry.uptime({uptime_seconds: Number(node.dataset.uptime), timestamp: Number(node.dataset.stamp)}, node.dataset.online === 'true');
        }
    }, 1000);
})();
