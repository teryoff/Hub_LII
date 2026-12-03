import { endpoint } from "./drive-api.js";

const PLACEHOLDER = "/static/icons/icon/music-placeholder.png";

export function setTrackCover(image, root, entry) {
    image.addEventListener("error", () => { image.src = PLACEHOLDER; }, {once: true});
    image.src = endpoint("/api/audio-cover", root.id, entry.path);
}

export function mountAudioArtwork(stage, miniCover, root) {
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    const placeholder = new Image();
    placeholder.src = PLACEHOLDER;
    placeholder.alt = "Обложка трека";
    placeholder.draggable = false;
    stage.append(placeholder);
    miniCover.src = PLACEHOLDER;

    let staged = null;
    let animation = null;
    let revision = 0;

    function prepare(entry) {
        const image = new Image();
        image.alt = "Обложка трека";
        image.draggable = false;
        image.fetchPriority = "low";
        image.src = endpoint("/api/audio-cover", root.id, entry.path);
        const ready = image.decode().then(() => image, async () => {
            image.src = PLACEHOLDER;
            await image.decode().catch(() => {});
            return image;
        });
        return {key: entry.path, image, ready};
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
        const cover = staged?.key === entry.path ? staged : prepare(entry);
        cover.image.fetchPriority = "high";
        const image = await cover.ready;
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
        preload(entry) {
            if (staged?.key !== entry.path) staged = prepare(entry);
        },
        destroy() {
            revision++;
            animation?.cancel();
        },
    };
}
