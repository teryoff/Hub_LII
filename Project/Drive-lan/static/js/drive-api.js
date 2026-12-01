import { normalizePath, query } from "./drive-utils.js";

export async function requestJson(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));

    if (!response.ok || data.ok === false) {
        throw new Error(data.error || `HTTP ${response.status}`);
    }

    return data;
}

export function endpoint(name, rootId, path = "", extra = {}) {
    return `${name}?${query({ root: rootId, path: normalizePath(path), ...extra })}`;
}

export function downloadUrl(rootId, path) {
    return endpoint("/api/download", rootId, path);
}

export function fileUrl(rootId, path) {
    return endpoint("/api/file", rootId, path);
}
