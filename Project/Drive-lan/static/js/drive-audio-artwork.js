import { endpoint } from "./drive-api.js";

const PLACEHOLDER = "/static/icons/icon/music-placeholder.png";

export function mountAudioArtwork(stage, miniCover, root) {
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    const placeholder = new Image();
    placeholder.src = PLACEHOLDER;
    placeholder.alt = "Обложка трека";
    placeholder.draggable = false;
    stage.append(placeholder);
    miniCover.src = PLACEHOLDER;

    const controller = new AbortController();
    const {signal} = controller;
    const covers = new Map();
    const waiting = new Set();
    const objectUrls = new Set();
    let loading = false;
    let animation = null;
    let revision = 0;

    async function readCover(entry) {
        let url = "";
        try {
            const response = await fetch(endpoint("/api/audio-cover", root.id, entry.path), {
                signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
            });
            if (!response.ok) return PLACEHOLDER;
            const blob = await response.blob();
            if (signal.aborted) return PLACEHOLDER;
            url = URL.createObjectURL(blob);
            objectUrls.add(url);
            const image = new Image();
            image.src = url;
            await image.decode();
            return url;
        } catch {
            if (url && objectUrls.delete(url)) URL.revokeObjectURL(url);
            return PLACEHOLDER;
        }
    }

    async function loadCovers() {
        if (loading) return;
        loading = true;
        while (waiting.size && !signal.aborted) {
            let next;
            for (const candidate of waiting) {
                if (!next || candidate.priority > next.priority) next = candidate;
                if (next.priority === 2) break;
            }
            waiting.delete(next);
            next.resolve(await readCover(next.entry));
        }
        loading = false;
    }

    function coverFor(entry, priority = 0) {
        if (signal.aborted) return Promise.resolve(PLACEHOLDER);
        const existing = covers.get(entry.path);
        if (existing) {
            existing.priority = Math.max(existing.priority, priority);
            return existing.ready;
        }
        const task = {entry, priority};
        task.ready = new Promise(resolve => { task.resolve = resolve; });
        covers.set(entry.path, task);
        waiting.add(task);
        void loadCovers();
        return task.ready;
    }

    function turn(from, to) {
        animation = stage.animate(
            [{transform: "rotateY(" + from + "deg)"}, {transform: "rotateY(" + to + "deg)"}],
            {duration: 260, easing: "cubic-bezier(.2,.7,.2,1)", fill: "forwards"},
        );
        return animation.finished;
    }

    async function show(entry, direction) {
        const version = ++revision;
        animation?.cancel();
        animation = null;
        const url = await coverFor(entry, 2);
        if (version !== revision) return;
        const image = new Image();
        image.alt = "Обложка трека";
        image.draggable = false;
        image.src = url;
        await image.decode().catch(() => {});
        if (version !== revision) return;
        const display = () => {
            stage.replaceChildren(image);
            miniCover.src = image.src;
        };
        if (!direction || reducedMotion.matches) {
            display();
            return;
        }
        try {
            await turn(0, -direction * 90);
            if (version !== revision) return;
            display();
            animation.cancel();
            await turn(direction * 90, 0);
        } catch {
            // Переключение трека отменяет предыдущий поворот.
        } finally {
            if (version === revision) {
                animation?.cancel();
                animation = null;
            }
        }
    }

    return {
        show,
        async prepareRow(image, entry) {
            const url = await coverFor(entry);
            if (signal.aborted) return;
            image.src = url;
            try {
                await image.decode();
            } catch {
                if (signal.aborted) return;
                image.src = PLACEHOLDER;
                await image.decode().catch(() => image.remove());
            }
        },
        preload(entry) {
            void coverFor(entry, 1);
        },
        destroy() {
            revision++;
            animation?.cancel();
            controller.abort();
            for (const task of waiting) task.resolve(PLACEHOLDER);
            waiting.clear();
            covers.clear();
            for (const url of objectUrls) URL.revokeObjectURL(url);
            objectUrls.clear();
        },
    };
}
