(function () {
    "use strict";

    const overlay = document.getElementById("cameraEditorOverlay");
    const formSection = document.getElementById("ipCameraFormSection");
    const form = document.getElementById("ipCameraForm");
    const ipList = document.getElementById("ipCameraList");
    const message = document.getElementById("editorMessage");
    const confirmOverlay = document.getElementById("cameraConfirmOverlay");
    const confirmText = document.getElementById("cameraConfirmText");
    const rights = JSON.parse(document.getElementById('cameraPermissions').textContent);
    const navigation = window.CamLANNavigation;
    let config = null;
    let confirmResolver = null;
    const detection = document.getElementById('ipCameraDetection');
    const motionEvents = document.getElementById('ipCameraMotionEvents');
    const cameraMode = document.getElementById('ipCameraMode');
    function synchronizeMotion() {
        motionEvents.disabled = !detection.checked;
        if (!detection.checked) motionEvents.checked = false;
        cameraMode.querySelector('[value="DETECT"]').disabled = !detection.checked;
        if (!detection.checked && cameraMode.value === 'DETECT') cameraMode.value = 'STREAM';
    }
    detection.addEventListener('change', synchronizeMotion);

    const fields = {
        camera_width: "settingWidth", camera_height: "settingHeight", camera_fps: "settingFps",
        jpeg_quality: "settingQuality", motion_min_area: "settingMotionArea",
        motion_box_color: "settingMotionColor",
        save_before_seconds: "settingBefore", save_after_seconds: "settingAfter", max_records: "settingMaxRecords"
    };

    function setMessage(text, error = false) {
        if (error) { ProjectNotice.report(message,text); return; }
        ProjectNotice.clear(message.id || "camera-settings");
        message.textContent = text;
        message.classList.toggle("error", error);
    }

    async function loadConfig() {
        const response = await fetch("/api/camera-config", { cache: "no-store" });
        if (!response.ok) throw new Error("Не удалось загрузить настройки");
        config = await response.json();
        Object.entries(fields).forEach(([key, id]) => { document.getElementById(id).value = config[key] ?? ""; });
        renderList();
    }

    function renderList() {
        renderIpList();
        renderHiddenList();
    }

    function cameraIcon(path, alt) {
        const image = document.createElement("img");
        image.className = "camera-config-icon";
        image.src = path;
        image.alt = alt;
        return image;
    }

    function renderIpList() {
        ipList.replaceChildren();
        const cameras = config.ip_cameras || [];
        if (!cameras.length) {
            const empty = document.createElement("p");
            empty.className = "editor-message";
            empty.textContent = "IP-КАМЕРЫ НЕ НАСТРОЕНЫ";
            ipList.appendChild(empty);
            return;
        }
        cameras.forEach((camera) => {
            const item = document.createElement("article");
            item.className = "ip-camera-item";
            const icon = cameraIcon("/static/icons/icon/IP%20CAMERA.png", "IP-камера");
            const info = document.createElement("div");
            const title = document.createElement("h4");
            title.textContent = camera.name;
            const detail = document.createElement("p");
            detail.textContent = [camera.enabled ? 'ВКЛ' : 'ВЫКЛ',camera.protocol?.toUpperCase(),camera.host].filter(Boolean).join(' / ');
            info.append(title, detail);
            const actions = document.createElement("div");
            actions.className = "ip-camera-actions";
            const edit = document.createElement("button");
            edit.type = "button";
            edit.title = "Редактировать камеру";
            edit.textContent = "✎";
            edit.setAttribute("aria-label", "Редактировать камеру");
            edit.addEventListener("click", () => showForm(camera));
            const remove = document.createElement("button");
            remove.type = "button";
            remove.title = "Скрыть камеру";
            remove.textContent = "🗑️";
            remove.setAttribute("aria-label", "Скрыть камеру");
            remove.className = "danger";
            remove.addEventListener("click", () => removeCamera(camera));
            if (rights.settings) actions.append(edit);
            if (rights.hide) actions.append(remove);
            item.append(icon, info, actions);
            ipList.appendChild(item);
        });
    }

    function renderHiddenList() {
        const list=document.getElementById('hiddenCameraList');
        if (!list) return;
        list.replaceChildren();
        for (const camera of config.hidden_cameras || []) {
            const item=document.createElement('article');item.className='ip-camera-item';
            const name=document.createElement('h4');name.textContent=camera.name;
            const restore=document.createElement('button');restore.type='button';restore.className='ui-button';restore.textContent='ВОССТАНОВИТЬ';restore.title='Восстановить камеру';
            restore.onclick=async()=>{
                restore.disabled=true;
                try {
                    const response=await fetch(`/api/ip-cameras/${encodeURIComponent(camera.id)}/restore`,{method:'POST'});
                    const result=await response.json();if(!response.ok)throw new Error(result.error || 'Не удалось восстановить камеру');
                    await loadConfig();setMessage('КАМЕРА ВОССТАНОВЛЕНА');
                } catch(error) {setMessage(error.message,true);restore.disabled=false;}
            };
            item.append(cameraIcon('/static/icons/icon/IP%20CAMERA.png','IP-камера'),name,restore);list.append(item);
        }
        if (!list.childElementCount) {const empty=document.createElement('p');empty.className='editor-message';empty.textContent='СКРЫТЫХ КАМЕР НЕТ';list.append(empty);}
    }

    function showForm(camera = null) {
        if (camera ? !rights.settings : !rights.add) return;
        form.reset();
        document.getElementById("ipCameraFormTitle").textContent = camera ? "РЕДАКТИРОВАТЬ IP-КАМЕРУ" : "НОВАЯ IP-КАМЕРА";
        document.getElementById("ipCameraId").value = camera?.id || "";
        document.getElementById("ipCameraName").value = camera?.name || "";
        document.getElementById("ipCameraProtocol").value = camera?.protocol || "rtsp";
        document.getElementById("ipCameraHost").value = camera?.host || "";
        document.getElementById('ipCameraMac').value = camera?.mac || '';
        document.getElementById("ipCameraPort").value = camera?.port || 554;
        document.getElementById("ipCameraPath").value = camera?.path || "/stream";
        document.getElementById("ipCameraMode").value = camera?.mode || "STREAM";
        document.getElementById("ipCameraUsername").value = camera?.username || "";
        document.getElementById("ipCameraPassword").value = "";
        document.getElementById("ipCameraUrl").value = camera?.stream_url || "";
        document.getElementById("ipCameraEnabled").checked = camera?.enabled ?? true;
        document.getElementById('ipCameraContinuous').checked = camera?.continuous_recording?.enabled ?? false;
        document.getElementById('ipCameraMotionEvents').checked = camera?.motion_events ?? false;
        detection.checked = camera?.motion_detection ?? false;
        synchronizeMotion();
        document.getElementById('ipCameraRetention').value = camera?.continuous_recording?.retention_hours ?? 24;
        formSection.hidden = false;
        formSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    function closeConfirmation(result) {
        if (confirmOverlay.hidden) return;
        confirmOverlay.hidden = true;
        const resolver = confirmResolver;
        confirmResolver = null;
        if (resolver) resolver(result);
    }

    function confirmRemoval(camera) {
        if (confirmResolver) closeConfirmation(false);
        confirmText.textContent = `Скрыть ${camera.name}? Настройки и записи сохранятся. Восстановить камеру можно в разделе «СКРЫТЫЕ КАМЕРЫ».`;
        confirmOverlay.hidden = false;
        return new Promise((resolve) => { confirmResolver = resolve; });
    }

    async function removeCamera(camera) {
        if (!await confirmRemoval(camera)) return;
        const response = await fetch(`/api/ip-cameras/${encodeURIComponent(camera.id)}`, { method: "DELETE" });
        if (!response.ok) return setMessage("НЕ УДАЛОСЬ СКРЫТЬ КАМЕРУ", true);
        await loadConfig();
        setMessage("КАМЕРА СКРЫТА. НАСТРОЙКИ И ЗАПИСИ СОХРАНЕНЫ");
    }

    async function openEditor(showNew = false) {
        overlay.hidden = false;
        document.body.style.overflow = "hidden";
        setMessage("");
        try {
            if (rights.settings || rights.add || rights.hide) await loadConfig();
            if (showNew) showForm();
        } catch (error) {
            setMessage(error.message, true);
        }
    }

    function closeEditor() {
        overlay.hidden = true;
        if (!confirmOverlay.hidden) closeConfirmation(false);
        document.body.style.overflow = "";
        formSection.hidden = true;
        navigation.closed('settings');
    }

    function showEditor() {
        navigation.open('settings');
        openEditor();
    }
    navigation.register('settings', () => { openEditor(); return true; }, closeEditor);
    document.addEventListener("camlan:open-settings", showEditor);
    document.getElementById("openCameraSettings").addEventListener("click", showEditor);
    document.getElementById("closeCameraEditor").addEventListener("click", closeEditor);
    document.getElementById("newIpCamera").addEventListener("click", () => showForm());
    document.getElementById("cancelIpCamera").addEventListener("click", () => { formSection.hidden = true; });
    document.getElementById("cameraConfirmCancel").addEventListener("click", () => closeConfirmation(false));
    document.getElementById("cameraConfirmDelete").addEventListener("click", () => closeConfirmation(true));
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (!confirmOverlay.hidden) {
            closeConfirmation(false);
            return;
        }
        if (!overlay.hidden) closeEditor();
    });

    document.getElementById("saveGeneralSettings").addEventListener("click", async () => {
        if (!rights.settings) return setMessage('НЕТ ПРАВА ИЗМЕНЕНИЯ НАСТРОЕК',true);
        const payload = {};
        Object.entries(fields).forEach(([key, id]) => {
            const value=document.getElementById(id).value;
            payload[key] = key==='motion_box_color' ? value : Number(value);
        });
        const response = await fetch("/api/camera-config", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        if (!response.ok) return setMessage("НЕ УДАЛОСЬ СОХРАНИТЬ НАСТРОЙКИ", true);
        await loadConfig();
        setMessage("НАСТРОЙКИ СОХРАНЕНЫ");
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!document.getElementById('ipCameraName').value.trim()) return setMessage('УКАЖИТЕ НАЗВАНИЕ КАМЕРЫ', true);
        const cameraId = document.getElementById("ipCameraId").value;
        if (cameraId ? !rights.settings : !rights.add) return setMessage('НЕТ ПРАВА СОХРАНЕНИЯ КАМЕРЫ',true);
        const payload = {
            name: document.getElementById("ipCameraName").value,
            protocol: document.getElementById("ipCameraProtocol").value,
            host: document.getElementById("ipCameraHost").value,
            mac: document.getElementById('ipCameraMac').value,
            motion_events: document.getElementById('ipCameraMotionEvents').checked,
            motion_detection: detection.checked,
            port: Number(document.getElementById("ipCameraPort").value),
            path: document.getElementById("ipCameraPath").value,
            mode: document.getElementById("ipCameraMode").value,
            username: document.getElementById("ipCameraUsername").value,
            password: document.getElementById("ipCameraPassword").value,
            stream_url: document.getElementById("ipCameraUrl").value,
            enabled: document.getElementById("ipCameraEnabled").checked,
            continuous_recording: {
                enabled: document.getElementById('ipCameraContinuous').checked,
                retention_hours: Number(document.getElementById('ipCameraRetention').value)
            }
        };
        const url = cameraId ? `/api/ip-cameras/${encodeURIComponent(cameraId)}` : "/api/ip-cameras";
        const response = await fetch(url, { method: cameraId ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const data = await response.json();
        if (!response.ok) return setMessage(data.error || "НЕ УДАЛОСЬ СОХРАНИТЬ КАМЕРУ", true);
        formSection.hidden = true;
        await loadConfig();
        setMessage("КАМЕРА СОХРАНЕНА");
    });
})();
