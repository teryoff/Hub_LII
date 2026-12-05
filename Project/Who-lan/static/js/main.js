(function () {
    "use strict";

    const devicesElement = document.getElementById("devices");
    const permissions = Object.fromEntries(["register", "modify", "delete", "ping"]
        .map(action => [action, document.body.dataset["can" + action[0].toUpperCase() + action.slice(1)] === "true"]));
    const canSaveDevice = device => permissions[device.deleted || isNewDevice(device) ? "register" : "modify"];
    const canOpenDevice = device => canSaveDevice(device) || permissions.delete;
    let originalMac = "";
    let editorCanSave = false;
    let restoringDevice = false;
    let iconLoadController = null;
    let currentDevices = [], deletedDevices = [], currentSubnets = [];
    let devicesLoaded = false;
    const viewTitle = document.getElementById('whoViewTitle');
    const whoCrumb = document.getElementById('whoCrumb');
    const viewCrumb = document.getElementById('whoViewCrumb');
    const viewSeparator = document.getElementById('whoViewSeparator');
    const deviceTitles = {registered:'Учтённые',unregistered:'Неучтённые',deleted:'Удалённые'};
    const viewHeading = viewTitle.parentElement;
    const refreshButton = document.getElementById('refreshDevices');
    let deviceReadGeneration = 0;
    const navigation = window.createWhoNavigation({onChange: renderCurrentDevices});
    const deviceView = document.getElementById('whoDevicesView');
    const netlanView = window.createNetlan?.(navigation);
    const deviceDialog = document.getElementById("deviceDialog");
    const deviceForm = document.getElementById("deviceForm");
    const dialogTitle = document.getElementById("deviceDialogTitle");
    const originalIpInput = document.getElementById("deviceOriginalIp");
    const nameInput = document.getElementById("deviceName");
    const ipInput = document.getElementById("deviceIp");
    const macInput = document.getElementById("deviceMac");
    const iconInput = document.getElementById("deviceIcon");
    const iconGrid = document.getElementById("deviceIconGrid");
    const formError = document.getElementById("deviceFormError");
    const saveButton = document.getElementById("deviceDialogSave");
    const deleteButton = document.getElementById("deviceDialogDelete");
    const purgeButton = document.getElementById("deviceDialogPurge");
    const dialogActions = deleteButton.closest(".dialog-actions");
    const pingPanel = document.getElementById("pingPanel");
    const pingPanelTitle = document.getElementById("pingPanelTitle");
    const pingOutput = document.getElementById("pingOutput");
    const pingToggle = document.getElementById("pingToggle");
    const pingPanelClose = document.getElementById("pingPanelClose");
    const defaultDeviceIcon = "УСТРОЙСТВА.png";
    let pingTargetIp = "";
    let pingRunning = false;
    let pingGeneration = 0;
    let pingTimer = null;
    let pingController = null;

    function createText(className, text) {
        const element = document.createElement("div");
        element.className = className;
        element.textContent = text;
        return element;
    }

    function updateDeviceTitleMarquee(element) {
        const content = element.querySelector(".device-title-text");
        if (!content) return;

        element.classList.remove("is-marquee");
        element.style.removeProperty("--marquee-distance");
        element.style.removeProperty("--marquee-duration");

        const distance = Math.max(0, content.scrollWidth - element.clientWidth);
        if (distance <= 2) return;

        element.style.setProperty("--marquee-distance", `${distance}px`);
        element.style.setProperty("--marquee-duration", `${Math.max(7, distance / 34)}s`);
        element.classList.add("is-marquee");
    }

    function createDeviceTitle(text) {
        const element = document.createElement("div");
        element.className = "device-title";

        const content = document.createElement("span");
        content.className = "device-title-text";
        content.textContent = String(text || "");
        element.appendChild(content);

        requestAnimationFrame(() => updateDeviceTitleMarquee(element));
        return element;
    }

    function updateIconLabelMarquee(element) {
        const content = element.querySelector(".device-icon-label-text");
        if (!content) return;

        element.classList.remove("is-marquee");
        element.style.removeProperty("--marquee-distance");
        element.style.removeProperty("--marquee-duration");

        const distance = Math.max(0, content.scrollWidth - element.clientWidth);
        if (distance <= 2) return;

        element.style.setProperty("--marquee-distance", `${distance}px`);
        element.style.setProperty("--marquee-duration", `${Math.max(6, distance / 24)}s`);
        element.classList.add("is-marquee");
    }

    function iconUrl(name) {
        return `/static/icons/icon/${encodeURIComponent(name || defaultDeviceIcon)}`;
    }

    function createDeviceIcon(device) {
        const wrapper = document.createElement("button");
        wrapper.type = "button";
        wrapper.disabled = !canOpenDevice(device);
        wrapper.className = "device-icon";
        wrapper.title = "Изменить устройство: " + (device.name || device.ip || "устройство");
        wrapper.setAttribute("aria-label", `Изменить ${device.name || device.ip || "устройство"}`);
        wrapper.setAttribute("aria-haspopup", "dialog");
        wrapper.setAttribute("aria-controls", "deviceDialog");

        const image = document.createElement("img");
        image.src = iconUrl(device.icon);
        image.alt = "";
        image.loading = "lazy";
        image.decoding = "async";
        image.addEventListener("error", () => {
            image.src = iconUrl(defaultDeviceIcon);
        }, { once: true });
        wrapper.appendChild(image);
        wrapper.addEventListener("click", event => {
            event.stopPropagation();
            openDeviceEditor(device);
        });
        return wrapper;
    }

    function fallbackCopy(text) {
        const input = document.createElement("textarea");
        input.value = text;
        input.style.position = "fixed";
        input.style.opacity = "0";
        document.body.appendChild(input);
        input.select();
        try {
            if (!document.execCommand("copy")) throw new Error("Не удалось скопировать значение");
        } finally {
            input.remove();
        }
    }

    async function copyValue(button, value) {
        const original = button.textContent;
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(value);
            } else {
                fallbackCopy(value);
            }
            button.textContent = "COPIED";
        } catch (error) {
            console.error("WhoLAN copy failed", error);
            ProjectNotice.error("Не удалось скопировать значение",{key:"copy"});
            button.textContent = "ERROR";
        }
        window.setTimeout(() => {
            button.textContent = original;
        }, 900);
    }

    function createCopyButton(label, value) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ui-button device-copy-button";
        button.textContent = label;
        button.title = label.includes("MAC") ? "Копировать MAC-адрес" : "Копировать IP-адрес";
        button.addEventListener("click", event => {
            event.stopPropagation();
            copyValue(button, value);
        });
        return button;
    }

    function trimPingOutput() {
        while (pingOutput.children.length > 80) {
            pingOutput.firstElementChild.remove();
        }
        pingOutput.scrollTop = pingOutput.scrollHeight;
    }

    function appendPingEvent(text) {
        const timestamp = new Date().toLocaleTimeString("ru-RU");
        const row = document.createElement("div");
        row.className = "ping-event-row";
        row.append(
            createText("ping-time", timestamp),
            createText("ping-event-text", String(text || "PING EVENT"))
        );
        pingOutput.appendChild(row);
        trimPingOutput();
    }

    function appendPingResult(data) {
        const timestamp = new Date().toLocaleTimeString("ru-RU");
        const status = ["online", "timeout", "unreachable", "error"].includes(data.status)
            ? data.status
            : (data.reachable ? "online" : "timeout");
        const row = document.createElement("div");
        row.className = "ping-result-row";
        row.append(
            createText("ping-time", timestamp),
            createText(`ping-status ${status}`, status.toUpperCase()),
            createText("ping-latency", data.latency_label || "-"),
            createText("ping-ttl", data.ttl == null ? "-" : String(data.ttl))
        );
        pingOutput.appendChild(row);
        trimPingOutput();
    }

    function stopPing(showStatus = true) {
        const wasRunning = pingRunning;
        pingRunning = false;
        pingGeneration += 1;
        window.clearTimeout(pingTimer);
        pingTimer = null;
        if (pingController) {
            pingController.abort();
            pingController = null;
        }
        pingToggle.textContent = "ПРОДОЛЖИТЬ";
        pingToggle.classList.remove("is-running");
        if (showStatus && wasRunning) appendPingEvent("PING STOPPED");
    }

    async function runPingProbe(generation) {
        if (!pingRunning || generation !== pingGeneration || !pingTargetIp) return;

        const controller = new AbortController();
        pingController = controller;
        try {
            const response = await fetch("/api/ping", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ip: pingTargetIp }),
                signal: controller.signal,
                cache: "no-store"
            });
            const data = await response.json();
            if (!pingRunning || generation !== pingGeneration) return;
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            appendPingResult(data);
            if (data.devices_snapshot) {
                const snapshot = data.devices_snapshot;
                renderDevices(responseDevices(snapshot), snapshot.subnets, snapshot.deleted_devices);
            }
        } catch (error) {
            if (error.name !== "AbortError") {
                ProjectNotice.error(error.message || "Не удалось выполнить ping",{key:"ping-request",passive:true});
            }
        } finally {
            if (pingController === controller) pingController = null;
        }

        if (pingRunning && generation === pingGeneration) {
            pingTimer = window.setTimeout(() => runPingProbe(generation), 350);
        }
    }

    function startPing() {
        if (pingRunning || !pingTargetIp) return;
        pingRunning = true;
        pingGeneration += 1;
        pingToggle.textContent = "СТОП";
        pingToggle.classList.add("is-running");
        appendPingEvent(`PING STARTED: ${pingTargetIp}`);
        runPingProbe(pingGeneration);
    }

    function closePingPanel() {
        stopPing(false);
        pingPanel.hidden = true;
        pingTargetIp = "";
    }

    function openPingPanel(device) {
        stopPing(false);
        pingTargetIp = String(device.ip || "").trim();
        pingPanelTitle.textContent = `PING ${pingTargetIp}`;
        pingOutput.replaceChildren();
        pingPanel.hidden = false;
        startPing();
    }

    function createPingButton(device) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ui-button device-copy-button device-ping-button";
        button.textContent = "PING";
        button.title = "Проверить связь с устройством";
        button.addEventListener("click", event => {
            event.stopPropagation();
            openPingPanel(device);
        });
        return button;
    }

    function closeDeviceEditor() {
        iconLoadController?.abort();
        iconLoadController = null;
        iconGrid.classList.remove("loading");
        deviceDialog.hidden = true;
        document.body.classList.remove("device-editor-open");
    }

    function deviceIconLabel(name) {
        return String(name || "").replace(/\.[^.]+$/, "");
    }

    function selectDeviceIcon(name) {
        const selected = name || defaultDeviceIcon;
        iconInput.value = selected;
        iconGrid.querySelectorAll(".device-icon-choice").forEach(button => {
            const active = button.dataset.icon === selected;
            button.classList.toggle("selected", active);
            button.setAttribute("aria-checked", String(active));
        });
    }

    function renderDeviceIcons(icons, selected) {
        const list = Array.isArray(icons) && icons.length ? icons : [defaultDeviceIcon];
        const fragment = document.createDocumentFragment();

        const images = list.map(name => {
            const displayName = deviceIconLabel(name);
            const button = document.createElement("button");
            button.type = "button";
            button.className = "device-icon-choice";
            button.dataset.icon = name;
            button.title = "Выбрать иконку: " + displayName;
            button.setAttribute("role", "radio");
            button.setAttribute("aria-label", displayName);

            const image = document.createElement("img");
            image.alt = "";
            image.decoding = "async";

            const label = document.createElement("span");
            label.className = "device-icon-label";

            const labelText = document.createElement("span");
            labelText.className = "device-icon-label-text";
            labelText.textContent = displayName;
            label.appendChild(labelText);

            button.append(image, label);
            button.addEventListener("click", () => selectDeviceIcon(name));
            fragment.appendChild(button);

            requestAnimationFrame(() => updateIconLabelMarquee(label));
            return { image, url: iconUrl(name) };
        });

        iconGrid.replaceChildren(fragment);
        selectDeviceIcon(list.includes(selected) ? selected : list[0]);
        return images;
    }

    async function loadDeviceIcons(selected) {
        iconLoadController?.abort();
        const controller = new AbortController();
        const { signal } = controller;
        iconLoadController = controller;
        iconGrid.replaceChildren();
        iconGrid.classList.add("loading");
        let icons;
        try {
            const response = await fetch("/api/device-icons", { cache: "no-store", signal });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            icons = data.icons;
        } catch (error) {
            if (signal.aborted) return;
            console.error("WhoLAN icons failed", error);
            ProjectNotice.error("Не удалось загрузить иконки",{key:"icons"});
            icons = [defaultDeviceIcon];
        } finally {
            if (iconLoadController === controller) iconGrid.classList.remove("loading");
        }

        if (signal.aborted) return;
        for (const { image, url } of renderDeviceIcons(icons, selected)) {
            if (signal.aborted) break;
            const cancel = () => image.removeAttribute("src");
            signal.addEventListener("abort", cancel, { once: true });
            image.src = url;
            try {
                await image.decode();
            } catch {
                cancel();
            } finally {
                signal.removeEventListener("abort", cancel);
            }
        }
        if (iconLoadController === controller) iconLoadController = null;
    }

    function openDeviceEditor(device) {
        if (!canOpenDevice(device)) return;
        closePingPanel();
        const newDevice = isNewDevice(device);
        restoringDevice = Boolean(device.deleted);
        deviceDialog.querySelector('.device-dialog').classList.toggle('is-restoring', restoringDevice);
        editorCanSave = canSaveDevice(device);
        originalMac = device.mac || "";
        const selectedIcon = device.icon || defaultDeviceIcon;
        originalIpInput.value = device.ip || "";
        nameInput.value = newDevice ? "" : (device.name || "");
        nameInput.placeholder = newDevice ? "НАЗВАНИЕ УСТРОЙСТВА" : "";
        ipInput.value = device.ip || "";
        macInput.value = device.mac || "";
        dialogTitle.textContent = restoringDevice ? 'ВОССТАНОВИТЬ УСТРОЙСТВО' : newDevice ? "РЕГИСТРАЦИЯ УСТРОЙСТВА" : "ИЗМЕНИТЬ УСТРОЙСТВО";
        saveButton.textContent = restoringDevice ? 'ВОССТАНОВИТЬ' : newDevice ? "ЗАРЕГИСТРИРОВАТЬ" : "СОХРАНИТЬ";
        saveButton.title = restoringDevice ? "Восстановить устройство" : newDevice ? "Зарегистрировать устройство" : "Сохранить устройство";
        saveButton.hidden = !editorCanSave;
        deleteButton.hidden = !permissions.delete || restoringDevice;
        purgeButton.hidden = !restoringDevice || !permissions.delete;
        dialogActions.classList.toggle('restore-only', restoringDevice && (!editorCanSave || !permissions.delete));
        dialogActions.classList.toggle("has-delete", !deleteButton.hidden);
        dialogActions.classList.toggle("delete-only", !deleteButton.hidden && !editorCanSave);
        for (const input of [nameInput, ipInput, macInput]) input.disabled = !editorCanSave || restoringDevice;
        formError.textContent = "";
        iconInput.value = selectedIcon;
        deviceDialog.hidden = false;
        document.body.classList.add("device-editor-open");
        if (restoringDevice) {
            iconGrid.replaceChildren();(editorCanSave ? saveButton : purgeButton).focus();
        } else if (editorCanSave) {
            loadDeviceIcons(selectedIcon);
            nameInput.focus();
        } else {
            iconGrid.replaceChildren();
            deleteButton.focus();
        }
    }

    function createDeviceCard(device) {
        const state = ["online", "afk", "offline"].includes(device.state)
            ? device.state
            : (device.online ? "online" : "offline");
        const card = document.createElement("article");
        card.className = `device-card ${state}-card${device.deleted ? ' deleted-card' : ''}`;
        const deviceLabel = device.name || device.ip || "UNKNOWN DEVICE";
        card.setAttribute("aria-label", `${deviceLabel}: ${state.toUpperCase()}`);

        const head = document.createElement("div");
        head.className = "device-head";
        head.appendChild(createDeviceIcon(device));

        const identity = document.createElement("div");
        identity.className = "device-identity";
        identity.appendChild(createDeviceTitle(device.name || device.ip || "UNKNOWN DEVICE"));
        head.appendChild(identity);

        const divider = document.createElement("div");
        divider.className = "device-divider";

        const details = document.createElement("div");
        details.className = "device-details";
        details.appendChild(createText("device-meta-label", "IP ADDRESS"));
        details.appendChild(createText("device-value", device.ip || "UNKNOWN"));
        details.appendChild(createText("device-meta-label", "MAC ADDRESS"));
        details.appendChild(createText("device-value", device.mac || "UNKNOWN"));

        const copyActions = document.createElement("div");
        copyActions.className = "device-copy-actions";
        const pingButton = createPingButton(device);
        pingButton.disabled = !permissions.ping;
        copyActions.append(
            pingButton,
            createCopyButton("COPY IP", device.ip || ""),
            createCopyButton("COPY MAC", device.mac || "")
        );

        const footer = document.createElement("div");
        footer.className = "device-footer";
        footer.appendChild(copyActions);

        card.append(head, divider, details, footer);
        return card;
    }

    function isNewDevice(device) {
        if (typeof device.registered === "boolean") {
            return !device.registered;
        }
        const ip = String(device.ip || "").trim();
        const name = String(device.name || "").trim();
        return !name || name === ip;
    }

    function createDeviceGroup(title, devices, className) {
        const group = document.createElement("section");
        group.className = `device-group ${className}`;

        const grid = document.createElement("div");
        grid.className = "device-group-grid";
        devices.forEach(device => grid.appendChild(createDeviceCard(device)));

        if (title) {
            const heading = document.createElement("div");
            heading.className = "device-group-heading";
            heading.appendChild(createText("device-group-title", title));
            group.appendChild(heading);
        }

        group.appendChild(grid);
        return group;
    }

    function normalizeSubnet(value) {
        const parts = String(value || "").trim().replace(/\.+$/, "").split(".");
        if (
            parts.length !== 3
            || parts.some(part => !/^\d+$/.test(part))
            || parts.some(part => Number(part) < 0 || Number(part) > 255)
        ) {
            return "";
        }
        return parts.map(part => String(Number(part))).join(".");
    }

    function deviceSubnet(device) {
        return normalizeSubnet(String(device.ip || "").split(".").slice(0, 3).join("."));
    }

    function subnetLabel(subnet) {
        return `LOCAL ${subnet.split(".").at(-1)}`;
    }

    function orderedSubnets(devices, configuredSubnets) {
        const result = [];
        const append = value => {
            const subnet = normalizeSubnet(value);
            if (subnet && !result.includes(subnet)) result.push(subnet);
        };

        if (Array.isArray(configuredSubnets)) configuredSubnets.forEach(append);
        devices.forEach(device => append(deviceSubnet(device)));
        return result;
    }

    function createNetworkGroup(subnet, devices, showHeading = true, splitTypes = true) {
        const network = document.createElement("section");
        network.className = "network-group";
        network.dataset.subnet = subnet;

        const heading = document.createElement("div");
        heading.className = "network-group-heading";
        heading.appendChild(createText("network-group-title", subnetLabel(subnet)));
        if (showHeading) network.appendChild(heading);
        if (!splitTypes) {
            network.appendChild(createDeviceGroup('',devices,'selected-devices'));
            return network;
        }

        const homeDevices = devices.filter(device => !device.deleted && !isNewDevice(device));
        const newDevices = devices.filter(device => !device.deleted && isNewDevice(device));
        const removedDevices = devices.filter(device => device.deleted);

        if (homeDevices.length) {
            network.appendChild(createDeviceGroup("УЧТЁННЫЕ", homeDevices, "home-devices"));
        }
        if (newDevices.length) {
            network.appendChild(createDeviceGroup("НЕУЧТЁННЫЕ", newDevices, "new-devices"));
        }
        if (removedDevices.length) network.appendChild(createDeviceGroup('УДАЛЁННЫЕ',removedDevices,'deleted-devices'));
        return network;
    }

    function createEmptyState(view, query) {
        const icons = {
            devices: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
            deleted: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
            search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>'
        };
        const labels = {
            registered: 'Учтённых устройств пока нет',
            unregistered: 'Неучтённых устройств пока нет',
            deleted: 'Удалённых устройств нет'
        };
        const title = query ? 'НЕЧЕГО НЕ НАЙДЕНО' : !view ? 'ВЫБЕРИТЕ РАЗДЕЛ ИЛИ СЕТЬ' : labels[view] || 'Устройства не найдены';
        const empty = document.createElement('div');
        empty.className = 'empty-state';
        empty.classList.toggle('is-overview', !view && !query);
        empty.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">'
            + icons[query ? 'search' : view === 'deleted' ? 'deleted' : 'devices']
            + '</svg><strong></strong>';
        empty.querySelector('strong').textContent = title;
        return empty;
    }

    function renderCurrentDevices(resetScroll = true) {
        const previousScroll = devicesElement.scrollTop;
        const {view,query}=navigation.current();
        deviceView.hidden = view === 'netlan' || view.startsWith('netlan:');
        const network=view.startsWith('network:')?view.slice(8):'';
        const label = query ? 'ПОИСК' : network ? subnetLabel(network) : deviceTitles[view];
        viewCrumb.textContent = label || '';
        viewCrumb.hidden = viewSeparator.hidden = deviceView.hidden || !label;
        whoCrumb.classList.toggle('breadcrumb-current', !deviceView.hidden && !label);
        netlanView?.setView(deviceView.hidden ? view.slice(7) : null);
        if (deviceView.hidden) return;
        let list=query ? [...currentDevices,...deletedDevices] : view==='deleted' ? deletedDevices : view ? currentDevices : [];
        if(query) {
            const words=query.toLocaleLowerCase('ru').replaceAll(':','-').split(/\s+/).filter(Boolean);
            list=list.filter(device=>{
                const text=[device.name,device.ip,device.mac].join(' ').toLocaleLowerCase('ru').replaceAll(':','-');
                return words.every(word=>text.includes(word));
            });
        } else if(network) list=list.filter(device=>deviceSubnet(device)===network);
        else if(view==='registered') list=list.filter(device=>!isNewDevice(device));
        else if(view==='unregistered') list=list.filter(isNewDevice);
        const category = !query && !network;
        const refreshFocused = document.activeElement === refreshButton;
        viewTitle.textContent = (label || 'Устройства').toLocaleUpperCase('ru');
        const fragment=document.createDocumentFragment();
        if(!list.length && (!query || devicesLoaded))fragment.append(createEmptyState(view,query));
        else for(const subnet of currentSubnets) {
            const matches=list.filter(device=>deviceSubnet(device)===subnet);
            if(matches.length)fragment.append(createNetworkGroup(subnet,matches,Boolean(query)||!network,Boolean(query)||Boolean(network)));
        }
        const networkHeading = category && fragment.querySelector('.network-group-heading');
        viewHeading.hidden = Boolean(networkHeading);
        const refreshHeading = networkHeading || viewHeading;
        if (refreshButton && refreshButton.parentElement !== refreshHeading) {
            refreshHeading.appendChild(refreshButton);
        }
        devicesElement.replaceChildren(fragment);devicesElement.scrollTop=resetScroll?0:previousScroll;
        if (refreshFocused) refreshButton.focus({preventScroll:true});
    }

    function renderDevices(devices, configuredSubnets, deleted = []) {
        const list = Array.isArray(devices) ? devices : [];
        devicesLoaded = true;
        currentDevices=list;
        deletedDevices=(Array.isArray(deleted)?deleted:[]).map(device=>({...device,deleted:true}));
        currentSubnets=orderedSubnets([...list,...deletedDevices],configuredSubnets);
        navigation.setNetworks(currentSubnets);renderCurrentDevices(false);
        navigation.setCounts({
            registered:list.filter(device=>!isNewDevice(device)).length,
            unregistered:list.filter(isNewDevice).length,
            deleted:deletedDevices.length,
            networks:Object.fromEntries(currentSubnets.map(subnet=>[
                subnet,list.filter(device=>deviceSubnet(device)===subnet).length
            ]))
        });
    }

    function responseDevices(data) {
        if (
            Array.isArray(data.registered_devices)
            && Array.isArray(data.unregistered_devices)
        ) {
            return [
                ...data.registered_devices.map(device => ({ ...device, registered: true })),
                ...data.unregistered_devices.map(device => ({ ...device, registered: false }))
            ];
        }
        return Array.isArray(data.devices) ? data.devices : [];
    }

    async function loadDevices() {
        if (refreshButton?.disabled) return;
        const generation = ++deviceReadGeneration;
        try {
            const response = await fetch("/api/devices", {cache:"no-store"});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (generation !== deviceReadGeneration) return;
            renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
            ProjectNotice.clear("devices-load");
        } catch (error) {
            if (generation !== deviceReadGeneration) return;
            console.error("WhoLAN refresh failed", error);
            ProjectNotice.error(error,{key:"devices-load",passive:true});
        }
    }

    async function refreshDevices() {
        if (refreshButton.disabled) return;
        const generation = ++deviceReadGeneration;
        refreshButton.disabled = true;
        refreshButton.setAttribute("aria-busy", "true");
        const spinner = refreshButton.querySelector(".who-refresh-spinner");
        const frames = ["⠙", "⠸", "⠴", "⠦", "⠇", "⠋"];
        let frame = 0;
        spinner.textContent = frames[frame];
        const timer = window.setInterval(() => {
            frame = (frame + 1) % frames.length;
            spinner.textContent = frames[frame];
        }, 130);
        try {
            const response = await fetch("/api/scan", {method:"POST", signal:AbortSignal.timeout(120000)});
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(error.error || "Не удалось обновить список устройств");
            }
            const data = await response.json();
            if (generation === deviceReadGeneration) {
                renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
            }
            ProjectNotice.clear("devices-load");
            ProjectNotice.clear("devices-scan");
        } catch (error) {
            ProjectNotice.error(error,{key:"devices-scan"});
        } finally {
            window.clearInterval(timer);
            spinner.textContent = "";
            refreshButton.removeAttribute("aria-busy");
            refreshButton.disabled = false;
        }
    }

    function setupNetworkDialog() {
        const open = document.getElementById("addNetwork");
        if (!open) return;
        const dialog = document.getElementById("networkDialog");
        const form = document.getElementById("networkForm");
        const prefix = document.getElementById("networkPrefix");
        const close = document.getElementById("closeNetworkDialog");
        const save = form.querySelector('button[type="submit"]');

        open.addEventListener("click", () => {
            form.reset();
            ProjectNotice.clear("network-add");
            dialog.showModal();
        });
        close.addEventListener("click", () => dialog.close());
        dialog.addEventListener("cancel", event => {
            if (save.disabled) event.preventDefault();
        });
        form.addEventListener("submit", async event => {
            event.preventDefault();
            if (save.disabled) return;
            save.disabled = close.disabled = prefix.readOnly = true;
            ProjectNotice.clear("network-add");
            try {
                const response = await fetch("/api/subnets", {
                    method: "POST",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify({subnet: prefix.value})
                });
                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
                ++deviceReadGeneration;
                renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
                dialog.close();
                navigation.selectNetwork(data.subnet);
                ProjectNotice.show("Сеть добавлена", {key: "network-add", kind: "status"});
            } catch (failure) {
                prefix.focus();
                ProjectNotice.error(failure, {key:"network-add"});
            } finally {
                save.disabled = close.disabled = prefix.readOnly = false;
            }
        });
    }

    async function saveDevice(event) {
        event.preventDefault();
        if (!editorCanSave) return;
        saveButton.disabled = true;
        formError.textContent = "";

        try {
            const response = await fetch(restoringDevice ? '/api/device/restore' : "/api/device", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(restoringDevice ? {ip: originalIpInput.value, mac: originalMac} : {
                    original_ip: originalIpInput.value,
                    name: nameInput.value,
                    ip: ipInput.value,
                    mac: macInput.value,
                    icon: iconInput.value
                })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
            closeDeviceEditor();
        } catch (error) {
            ProjectNotice.report(formError, error.message || "SAVE FAILED");
        } finally {
            saveButton.disabled = false;
        }
    }

    async function deleteDevice() {
        if (!permissions.delete) return;
        deleteButton.disabled = true;
        formError.textContent = "";

        try {
            const response = await fetch("/api/device", {
                method: "DELETE",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    ip: originalIpInput.value,
                    mac: originalMac
                })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
            closeDeviceEditor();
        } catch (error) {
            ProjectNotice.report(formError, error.message || "DELETE FAILED");
        } finally {
            deleteButton.disabled = false;
        }
    }

    async function purgeDevice() {
        if (!restoringDevice || !permissions.delete || purgeButton.disabled || saveButton.disabled) return;
        purgeButton.disabled = saveButton.disabled = true;
        try {
            const response = await fetch('/api/device/deleted', {
                method: 'DELETE', headers: {'Content-Type':'application/json'},
                body: JSON.stringify({ip: originalIpInput.value, mac: originalMac})
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            renderDevices(responseDevices(data), data.subnets, data.deleted_devices);
            closeDeviceEditor();
        } catch (error) {
            ProjectNotice.report(formError, error.message || 'Не удалось удалить устройство');
        } finally {
            purgeButton.disabled = saveButton.disabled = false;
        }
    }

    setupNetworkDialog();
    refreshButton?.addEventListener('click', refreshDevices);
    purgeButton.addEventListener('click', purgeDevice);
    pingToggle.addEventListener("click", () => {
        if (pingRunning) stopPing();
        else startPing();
    });
    pingPanelClose.addEventListener("click", closePingPanel);
    deviceForm.addEventListener("submit", saveDevice);
    deleteButton.addEventListener("click", deleteDevice);
    document.getElementById("deviceDialogClose").addEventListener("click", closeDeviceEditor);
    document.addEventListener("keydown", event => {
        if (event.key !== "Escape") return;
        if (!deviceDialog.hidden) closeDeviceEditor();
        if (!pingPanel.hidden) closePingPanel();
    });
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) stopPing(false);
        else loadDevices();
    });
    window.addEventListener("pagehide", () => stopPing(false));
    window.addEventListener("focus", loadDevices);
    window.addEventListener("online", loadDevices);
    window.addEventListener("resize", () => {
        document.querySelectorAll(".device-title").forEach(updateDeviceTitleMarquee);
        document.querySelectorAll(".device-icon-label").forEach(updateIconLabelMarquee);
    });

    renderCurrentDevices();
    loadDevices();
    window.setInterval(() => { if (!document.hidden) loadDevices(); }, 30000);
})();
