export function createElement(tagName, className, text) {
    const element = document.createElement(tagName);

    if (className) {
        element.className = className;
    }

    if (text !== undefined) {
        element.textContent = text;
    }

    return element;
}

export function normalizePath(path) {
    const normalized = String(path || "").replaceAll("\\", "/");
    return normalized === "." ? "" : normalized.replace(/^\/+|\/+$/g, "");
}

export function query(params) {
    return new URLSearchParams(params).toString();
}

export function formatBytes(bytes) {
    const value = Number(bytes) || 0;

    if (value < 1024) {
        return `${value} B`;
    }

    const units = ["KB", "MB", "GB", "TB"];
    let amount = value / 1024;
    let index = 0;

    while (amount >= 1024 && index < units.length - 1) {
        amount /= 1024;
        index += 1;
    }

    return `${amount.toFixed(amount >= 100 || index === 0 ? 0 : 1)} ${units[index]}`;
}

const fileDateFormat = new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
});

export function formatDate(value) {
    const date = value ? new Date(value) : null;
    return date && !Number.isNaN(date.getTime()) ? fileDateFormat.format(date).replace(", ", " ") : "—";
}

export function typeLabel(entry) {
    const labels = {
        folder: "ПАПКА",
        image: "ФОТО",
        video: "ВИДЕО",
        audio: "АУДИО",
        pdf: "PDF",
        html: "HTML",
        text: "ТЕКСТ",
        file: entry.extension ? entry.extension.slice(1, 8).toUpperCase() : "ФАЙЛ",
    };

    return labels[entry.kind] || "ФАЙЛ";
}
