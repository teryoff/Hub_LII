function downloadFilename(disposition, fallback) {
    const encoded = /;\s*filename\*=utf-8'[^']*'([^;]+)/i.exec(disposition);
    if (encoded) {
        try {
            return decodeURIComponent(encoded[1]);
        } catch {
            // Если имя повреждено, используем обычный параметр заголовка.
        }
    }
    const plain = /;\s*filename\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^;]+))/i.exec(disposition);
    return plain ? (plain[1] ?? plain[2].trim()).replace(/\\(.)/g, "$1") : fallback;
}

export async function saveDriveDownload(url, fallbackName) {
    const response = await fetch(url);
    const disposition = response.headers.get("Content-Disposition") || "";
    if (!response.ok || !/^attachment\b/i.test(disposition)) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload.error || "Не удалось скачать файл");
    }

    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = downloadFilename(disposition, fallbackName);
    document.body.append(link);
    try {
        link.click();
    } finally {
        link.remove();
        setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    }
}
