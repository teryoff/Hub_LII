(function () {
    "use strict";

    const list = document.getElementById("recordingsList");
    const gallery = document.getElementById("cameraGallery");
    const column = document.querySelector('.recordings-column');
    let loading = false;

    function formatSize(bytes) {
        const value = Number(bytes) || 0;
        if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))} КБ`;
        if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} МБ`;
        return `${(value / 1024 / 1024 / 1024).toFixed(2)} ГБ`;
    }

    function formatDate(value) {
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return value || "Неизвестно";
        return date.toLocaleString("ru-RU", {
            day: "2-digit", month: "2-digit", year: "numeric",
            hour: "2-digit", minute: "2-digit",
        });
    }

    function render(recordings) {
        list.replaceChildren();
        if (!recordings.length) {
            const message = document.createElement("p");
            message.className = "empty-state";
            message.textContent = "ЗАПИСЕЙ НЕТ";
            list.appendChild(message);
            return;
        }

        const groups = new Map();
        recordings.forEach((recording) => {
            const cameraName = !recording.camera || recording.camera === 'OTHER' ? 'Другое' : recording.camera;
            if (!groups.has(cameraName)) groups.set(cameraName, []);
            groups.get(cameraName).push(recording);
        });

        const fragment = document.createDocumentFragment();
        groups.forEach((items, cameraName) => {
            const group = document.createElement("section");
            group.className = "recording-group";

            const heading = document.createElement("h3");
            heading.className = "recording-group-title";
            heading.textContent = cameraName;
            group.appendChild(heading);

            items.forEach((recording) => {
                const item = document.createElement("button");
                item.type = "button";
                item.className = "recording-item recording-button";
                item.title = "Воспроизвести запись";
                item.addEventListener('click',()=>document.dispatchEvent(new CustomEvent('camlan:open-recording',{detail:recording})));

                const play = document.createElement("span");
                play.className = "recording-play";
                play.setAttribute("aria-hidden", "true");
                const previewIcon = document.createElement("img");
                previewIcon.src = "/static/icons/icon/CAMERA.png";
                previewIcon.alt = "";
                play.appendChild(previewIcon);

                const copy = document.createElement("span");
                copy.className = "recording-copy";
                const name = document.createElement("span");
                name.className = "recording-name";
                name.textContent = recording.name.replace(/\.mp4$/i, "");
                const meta = document.createElement("span");
                meta.className = "recording-meta";
                const modified = document.createElement("span");
                modified.textContent = formatDate(recording.modified);
                const size = document.createElement("span");
                size.textContent = formatSize(recording.size);
                meta.append(modified, size);
                copy.append(name, meta);
                item.append(play, copy);
                group.appendChild(item);
            });
            fragment.appendChild(group);
        });
        list.appendChild(fragment);
    }

    function synchronizeHeight() {
        const grid = document.getElementById('cameraGrid');
        const cards = [...grid.querySelectorAll(':scope > .camera-card')];
        if (window.matchMedia('(min-width: 769px)').matches && cards.length) {
            const rows = 2;
            const gap = parseFloat(getComputedStyle(grid).rowGap) || 0;
            const bottom = parseFloat(getComputedStyle(document.querySelector('.camlan-layout')).paddingBottom) || 0;
            const available = window.innerHeight - grid.getBoundingClientRect().top - window.scrollY - bottom;
            const chrome = Math.max(...cards.map(card =>
                card.querySelector('.camera-header').getBoundingClientRect().height +
                card.querySelector('.camera-footer').getBoundingClientRect().height + 2));
            const videoLimit = Math.max(48,Math.floor((available - gap * (rows - 1)) / rows - chrome));
            grid.style.setProperty('--camera-video-limit',`${videoLimit}px`);
        } else {
            grid.style.removeProperty('--camera-video-limit');
        }
        const first = cards[0]?.getBoundingClientRect();
        const measured = !gallery.hidden && first ? Math.max(...cards.map(card => {
            const bounds = card.getBoundingClientRect();
            return Math.abs(bounds.top - first.top) < 1 ? bounds.bottom - first.top : 0;
        })) : 0;
        const bottom = parseFloat(getComputedStyle(document.querySelector('.camlan-layout')).paddingBottom) || 0;
        const gap = parseFloat(getComputedStyle(grid).rowGap) || 0;
        const emptyRow = (window.innerHeight - gallery.getBoundingClientRect().top - window.scrollY - bottom - gap) / 2;
        const height = Math.max(160,measured || Math.floor(Math.min(420,emptyRow)));
        column.style.setProperty('--camera-row-height',`${height}px`);
        column.parentElement.style.setProperty('--camera-row-height',`${height}px`);
    }

    async function refresh() {
        if (loading || document.hidden) return;
        loading = true;
        try {
            const response = await fetch("/api/recordings", { cache: "no-store" });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            ProjectNotice.clear('recordings-list');
            const recordings = Array.isArray(data.recordings) ? data.recordings : [];
            render(recordings);
            document.dispatchEvent(new CustomEvent('camlan:recordings', {detail:recordings}));
        } catch (error) {
            ProjectNotice.error('Не удалось загрузить записи',{key:'recordings-list',passive:true});
            list.innerHTML = '<p class="recordings-message">ЗАПИСИ НЕДОСТУПНЫ</p>';
        } finally {
            loading = false;
        }
    }

    if (window.ResizeObserver) {
        const observer = new ResizeObserver(synchronizeHeight);
        observer.observe(gallery);
        observer.observe(document.getElementById('cameraGrid'));
    }
    window.addEventListener("resize", synchronizeHeight);
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
            refresh();
            synchronizeHeight();
        }
    });

    refresh();
    synchronizeHeight();
    window.setInterval(refresh, 10000);
})();
