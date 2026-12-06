function lineType(text) {
    const upper = text.toUpperCase();
    if (/\b(CRITICAL|FATAL|PANIC|EMERGENCY|CORRUPT(?:ED|ION)?)\b|\b5\d{2}\b/.test(upper)) return "critical";
    if (/\b(ERROR|EXCEPTION|TRACEBACK|FAILED|FAILURE|FAIL|DENIED|UNAUTHORIZED|FORBIDDEN|CRASH(?:ED)?|ABORT(?:ED)?|TIMEOUT|UNREACHABLE|REFUSED|MISSING|NOT[ _-]?FOUND)\b/.test(upper)) return "error";
    if (/\b(WARNING|WARN|RETRY(?:ING)?|SKIPPED|DEGRADED|STALE|SLOW|CONFLICT|DUPLICATE|DEPRECATED)\b|\b4\d{2}\b/.test(upper)) return "warning";
    if (/\b(RESTART|RESTARTED|RELOAD|RELOADED)\b/.test(upper)) return "restart";
    if (/\b(STOP|STOPPED|OFFLINE|SHUTDOWN|KILLED|TERMINATED|DISABLED)\b/.test(upper)) return "stop";
    if (/\b(START|STARTED|ONLINE|AUTOSTART|BOOT|RUNNING|LAUNCH(?:ED)?|ENABLED|READY)\b/.test(upper)) return "start";
    if (/\b(SUCCESS|SUCCESSFUL|DONE|OK|PASSED|ACCEPTED|CONNECTED|HEALTHY|SAVED|CREATED|UPDATED)\b|\b2\d{2}\b/.test(upper)) return "success";
    return "info";
}

function tokenClass(token) {
    const upper = token.toUpperCase();
    if (/^\[\d{4}-\d{2}-\d{2}/.test(token)) return "log-date";
    if (/^\[[A-Z0-9_.-]+\]$/.test(upper)) return "log-source";
    if (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(token)) return "log-ip";
    if (/^(CRITICAL|FATAL|PANIC|EMERGENCY|CORRUPTED?|CORRUPTION)$/.test(upper)) return "log-token-critical";
    if (/^(ERROR|EXCEPTION|TRACEBACK|FAILED|FAILURE|FAIL|DENIED|UNAUTHORIZED|FORBIDDEN|CRASHED?|ABORTED?|TIMEOUT|UNREACHABLE|REFUSED|MISSING)$/.test(upper)) return "log-token-error";
    if (/^(WARNING|WARN|RETRYING?|SKIPPED|DEGRADED|STALE|SLOW|CONFLICT|DUPLICATE|DEPRECATED)$/.test(upper)) return "log-token-warning";
    if (/^(SUCCESS|SUCCESSFUL|DONE|OK|PASSED|ACCEPTED|CONNECTED|HEALTHY|SAVED|CREATED|UPDATED)$/.test(upper)) return "log-token-success";
    if (/^(START|STARTED|ONLINE|AUTOSTART|BOOT|RUNNING|LAUNCHED?|ENABLED|READY)$/.test(upper)) return "log-token-start";
    if (/^(STOP|STOPPED|OFFLINE|SHUTDOWN|KILLED|TERMINATED|DISABLED)$/.test(upper)) return "log-token-stop";
    if (/^(RESTART|RESTARTED|RELOAD|RELOADED)$/.test(upper)) return "log-token-restart";
    if (/^(INFO|DEBUG)$/.test(upper)) return "log-token-info";
    if (/^(GET|POST|PUT|PATCH|DELETE)$/.test(upper)) return "log-token-method";
    if (/^(LIKE|DISLIKE)$/.test(upper)) return "log-token-like";
    if (/^(LOGIN|LOGOUT|AUTH|TOKEN|SESSION)$/.test(upper)) return "log-token-auth";
    if (/^(SAVE|CREATE|UPDATE|WRITE|UPLOAD|DOWNLOAD|COPY|MOVE)$/.test(upper)) return "log-token-action";
    if (/^(DELETE|REMOVE|DROP|PURGE)$/.test(upper)) return "log-token-destructive";
    if (/^[1-5]\d{2}$/.test(upper)) return `log-token-http-${upper[0]}`;
    return "";
}

function createLogLine(text) {
    const line = document.createElement("div");
    line.className = `log-line log-${lineType(text)}`;
    const pattern = /(\[\d{4}-\d{2}-\d{2}[^\]]*\]|\[[A-Z0-9_.-]+\]|(?:\d{1,3}\.){3}\d{1,3}|\b[1-5]\d{2}\b|\b(?:CRITICAL|FATAL|PANIC|EMERGENCY|CORRUPTED?|CORRUPTION|ERROR|EXCEPTION|TRACEBACK|FAILED|FAILURE|FAIL|DENIED|UNAUTHORIZED|FORBIDDEN|CRASHED?|ABORTED?|TIMEOUT|UNREACHABLE|REFUSED|MISSING|WARNING|WARN|RETRYING?|SKIPPED|DEGRADED|STALE|SLOW|CONFLICT|DUPLICATE|DEPRECATED|SUCCESSFUL|SUCCESS|DONE|OK|PASSED|ACCEPTED|CONNECTED|HEALTHY|SAVED|CREATED|UPDATED|STARTED|START|AUTOSTART|ONLINE|BOOT|RUNNING|LAUNCHED?|ENABLED|READY|STOPPED|STOP|OFFLINE|SHUTDOWN|KILLED|TERMINATED|DISABLED|RESTARTED|RESTART|RELOADED|RELOAD|INFO|DEBUG|GET|POST|PUT|PATCH|DELETE|LIKE|DISLIKE|LOGIN|LOGOUT|AUTH|TOKEN|SESSION|SAVE|CREATE|UPDATE|WRITE|UPLOAD|DOWNLOAD|COPY|MOVE|REMOVE|DROP|PURGE)\b)/gi;
    let cursor = 0;

    for (const match of text.matchAll(pattern)) {
        if (match.index > cursor) line.append(document.createTextNode(text.slice(cursor, match.index)));
        const span = document.createElement("span");
        span.className = tokenClass(match[0]);
        span.textContent = match[0];
        line.appendChild(span);
        cursor = match.index + match[0].length;
    }

    if (cursor < text.length) line.append(document.createTextNode(text.slice(cursor)));
    return line;
}

function createAuthEntry(entry) {
    const values = new Map(entry.fields || []);
    const result = String(values.get("Результат") || "").toLowerCase();
    const reason = String(values.get("Причина") || "");
    const status = Number(values.get("HTTP") || 0);
    const denied = result === "denied" || result === "отказ" || status >= 400;
    const type = denied ? (reason === "cooldown" ? "warning" : "error")
        : /REVOKED|DELETED|RECOVERED/.test(entry.header) ? "warning"
        : result === "success" || result === "успешно" ? "success" : "info";
    const row = document.createElement("article");
    row.className = "auth-entry log-" + type;
    const header = createLogLine(entry.header || "");
    header.className = "auth-entry-heading";
    row.append(header);
    if (entry.partial) {
        const note = document.createElement("span");
        note.className = "log-token-warning";
        note.textContent = "ПРОДОЛЖЕНИЕ ЗАПИСИ";
        row.append(note);
    }
    const fields = document.createElement("dl");
    fields.className = "auth-fields";
    for (const [label, value] of entry.fields || []) {
        const key = document.createElement("dt");
        key.textContent = label;
        const content = document.createElement("dd");
        content.textContent = value;
        if (label === "Результат") content.className = "log-token-" + type;
        else if (label === "HTTP") content.className = tokenClass(String(value));
        else if (label === "IP") content.className = "log-ip";
        else if (label.includes("учётка") || label === "Пользователь") content.className = "log-source";
        else if (label === "Причина") content.className = "log-token-warning";
        fields.append(key, content);
    }
    row.append(fields);
    return row;
}

let journalQueue = Promise.resolve();
const journalTab = document.getElementById('logs');
const journalLoading = document.getElementById('logs-placeholder');
const pendingJournals = new Set(['auth', 'log']);
const journalsVisible = () => !journalTab.hidden && !document.hidden;

function createJournal(kind) {
    const container = document.getElementById(kind + "Logs");
    const noticeKey = "logs-" + kind;
    const placeholder = container.querySelector(".hub-placeholder");
    const clearButton = journalTab.querySelector(`[data-clear-journal="${kind}"]`);
    let before = null;
    let busy = false;
    let revision = 0;
    let hasLoaded = false;
    let identity = "";
    let signature = "";

    function atEnd() {
        return container.clientHeight > 0 && container.scrollHeight - container.clientHeight - container.scrollTop < 48;
    }

    function loadOlder() {
        if (before !== null && atEnd()) load(before);
    }

    function load(cursor = null) {
        if (busy || !journalsVisible()) return;
        busy = true;
        const requestRevision = revision;
        journalQueue = journalQueue.then(async () => {
            let loaded = false;
            let requested = false;
            try {
                if (requestRevision !== revision || !journalsVisible() || (cursor === null ? container.scrollTop >= 12 : !atEnd())) return;
                const query = new URLSearchParams({kind, limit: 50});
                if (cursor !== null) {
                    query.set("before", cursor);
                    query.set("identity", identity);
                } else if (signature) query.set("signature", signature);

                requested = true;
                const response = await fetch("/api/logs?" + query, {
                    cache: "no-store", signal: AbortSignal.timeout(10000)
                });
                if (!response.ok) throw new Error("HTTP " + response.status);
                const data = await response.json();
                if (requestRevision !== revision) return;
                ProjectNotice.clear(noticeKey);
                if (data.changed === false || (cursor === null && container.scrollTop >= 12)) return;

                const replacing = cursor === null || data.reset;
                if (replacing) {
                    container.replaceChildren();
                    identity = data.identity;
                    signature = data.signature;
                }
                if (data.entries.length) {
                    placeholder.remove();
                    const block = document.createDocumentFragment();
                    for (const entry of data.entries) {
                        block.append(kind === "auth" ? createAuthEntry(entry) : createLogLine(entry));
                    }
                    container.append(block);
                } else if (replacing) {
                    placeholder.dataset.state = 'empty';
                    container.append(placeholder);
                }

                before = data.has_older && data.before > 0 && (replacing || data.before < cursor)
                    ? data.before : null;
                if (data.reset) {
                    container.scrollTop = 0;
                    ProjectNotice.show("Файл журнала обновлён", {key: noticeKey});
                }
                hasLoaded = true;
                loaded = true;
            } catch {
                if (requestRevision !== revision) return;
                if (!hasLoaded) placeholder.dataset.state = 'error';
                if (journalsVisible()) ProjectNotice.error("Не удалось загрузить журнал", {key: noticeKey, passive: true});
            } finally {
                if (requested && pendingJournals.delete(kind) && !pendingJournals.size) {
                    journalLoading.dataset.state = 'ready';
                }
                busy = false;
                if (requestRevision !== revision) load();
                else if (loaded) loadOlder();
            }
        });
    }

    clearButton.onclick = async () => {
        clearButton.disabled = true;
        try {
            const response = await fetch(`/api/logs/${kind}/clear`, {method:'POST'});
            const result = await response.json();
            if (!response.ok || !result.success) throw new Error(result.error || 'Не удалось очистить журнал');
            revision++;
            before = null;
            identity = signature = '';
            hasLoaded = false;
            placeholder.dataset.state = 'loading';
            container.replaceChildren(placeholder);
            container.scrollTop = 0;
            load();
        } catch (error) {
            if (error.message !== 'Действие отменено') ProjectNotice.error(error.message, {key:noticeKey + '-clear'});
        } finally {
            clearButton.disabled = false;
            if (journalsVisible()) clearButton.focus({preventScroll:true});
        }
    };

    container.addEventListener("scroll", loadOlder, {passive: true});
    window.addEventListener("resize", loadOlder);
    return () => {
        if (before !== null && atEnd()) loadOlder();
        else if (container.scrollTop < 12) load();
    };
}

const refreshJournals = [createJournal("auth"), createJournal("log")];
let journalTimer;

function syncJournals() {
    clearInterval(journalTimer);
    if (!journalsVisible()) return;
    refreshJournals.forEach(refresh => refresh());
    journalTimer = setInterval(() => refreshJournals.forEach(refresh => refresh()), 3000);
}

document.getElementById('settingsMain').addEventListener('settings:tab-change', syncJournals);
document.addEventListener('visibilitychange', syncJournals);
syncJournals();
