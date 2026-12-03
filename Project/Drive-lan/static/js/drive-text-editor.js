import { requestJson } from "./drive-api.js";
import { highlightCode, isCodeEntry } from "./drive-syntax-highlight.js";
import { createElement } from "./drive-utils.js";

function errorText(error) {
    return error instanceof Error ? error.message : "Не удалось сохранить файл";
}

export function createTextEditor({ root, data, onStatus, onSaved }) {
    const shell = createElement("div", "text-editor-shell");
    const editorBody = createElement("div", "text-editor-body");
    const bracketBar = createElement("div", "text-editor-brackets");
    bracketBar.setAttribute("role", "group");
    bracketBar.setAttribute("aria-label", "Вставить парные символы");
    const editor = document.createElement("textarea");
    const codeMode = isCodeEntry(data.entry);
    const codeStage = codeMode ? createElement("div", "text-editor-code-stage") : null;
    const highlight = codeMode ? createElement("pre", "text-editor-highlight") : null;
    const highlightCodeElement = codeMode ? document.createElement("code") : null;
    const saveButton = createElement("button", "", "СОХРАНИТЬ");
    saveButton.title = "Сохранить файл";
    const editable = data.editable === true && data.truncated !== true;
    let original = String(data.text || "");
    let saving = false;
    let pendingSnapshot = null;
    let historyLocked = false;
    const undoStack = [];
    const redoStack = [];

    editor.className = "text-editor";
    editor.value = original;
    editor.spellcheck = false;
    editor.wrap = "off";
    editor.readOnly = !editable;
    editor.setAttribute("aria-label", `Редактор ${data.entry.name}`);
    saveButton.hidden = !editable;
    saveButton.disabled = true;
    bracketBar.hidden = !editable;

    if (codeMode) {
        editor.classList.add("syntax-input");
        highlight.append(highlightCodeElement);
        codeStage.append(highlight, editor);
    }

    if (!editable) {
        const message = data.truncated
            ? "ФАЙЛ СЛИШКОМ БОЛЬШОЙ: ПОКАЗАНА ТОЛЬКО ЧАСТЬ, СОХРАНЕНИЕ ОТКЛЮЧЕНО"
            : "РЕДАКТИРОВАНИЕ ЭТОГО ТЕКСТА НЕДОСТУПНО";
        shell.append(createElement("div", "text-editor-notice", message));
    }
    const pairs = [
        ["()", "(", ")"],
        ["[]", "[", "]"],
        ["{}", "{", "}"],
        ["<>", "<", ">"],
        ['""', '"', '"'],
        ["''", "'", "'"],
        ["``", "`", "`"],
    ];

    function insertPair(opening, closing) {
        if (!editable) {
            return;
        }
        const start = editor.selectionStart;
        const end = editor.selectionEnd;
        const selected = editor.value.slice(start, end);
        pushUndo(snapshot());
        redoStack.length = 0;
        historyLocked = true;
        editor.setRangeText(`${opening}${selected}${closing}`, start, end, "end");
        historyLocked = false;
        const nextStart = start + opening.length;
        const nextEnd = selected ? nextStart + selected.length : nextStart;
        editor.setSelectionRange(nextStart, nextEnd);
        editor.dispatchEvent(new Event("input", { bubbles: true }));
        editor.focus({ preventScroll: true });
    }

    pairs.forEach(([label, opening, closing]) => {
        const button = createElement("button", "ui-button text-editor-bracket", label);
        button.type = "button";
        button.title = `Вставить ${label}`;
        button.addEventListener("pointerdown", (event) => event.preventDefault());
        button.addEventListener("click", () => insertPair(opening, closing));
        bracketBar.append(button);
    });

    editorBody.append(codeStage || editor);
    shell.append(editorBody);

    function snapshot() {
        return {
            value: editor.value,
            start: editor.selectionStart,
            end: editor.selectionEnd,
        };
    }

    function pushUndo(value) {
        const last = undoStack.at(-1);
        if (!last || last.value !== value.value || last.start !== value.start || last.end !== value.end) {
            undoStack.push(value);
            if (undoStack.length > 300) {
                undoStack.shift();
            }
        }
    }

    function applySnapshot(value) {
        historyLocked = true;
        editor.value = value.value;
        editor.setSelectionRange(value.start, value.end);
        historyLocked = false;
        renderHighlight();
        updateDirtyState();
    }

    function undo() {
        const previous = undoStack.pop();
        if (!previous) {
            return false;
        }
        redoStack.push(snapshot());
        applySnapshot(previous);
        return true;
    }

    function redo() {
        const next = redoStack.pop();
        if (!next) {
            return false;
        }
        pushUndo(snapshot());
        applySnapshot(next);
        return true;
    }

    function renderHighlight() {
        if (highlightCodeElement) {
            highlightCodeElement.innerHTML = highlightCode(editor.value);
        }
    }

    function updateDirtyState() {
        const dirty = editable && editor.value !== original;
        saveButton.disabled = saving || !dirty;
    }

    async function save() {
        if (!editable || saving || editor.value === original) {
            return;
        }
        saving = true;
        updateDirtyState();
        onStatus("СОХРАНЕНИЕ...");

        try {
            const result = await requestJson("/api/text", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    root: root.id,
                    path: data.entry.path,
                    text: editor.value,
                    encoding: data.encoding,
                }),
            });
            original = editor.value;
            Object.assign(data.entry, result.entry || {});
            data.encoding = result.encoding || data.encoding;
            onSaved?.(result);
            onStatus("ФАЙЛ СОХРАНЁН");
        } catch (error) {
            onStatus(errorText(error), true);
        } finally {
            saving = false;
            updateDirtyState();
        }
    }

    editor.addEventListener("beforeinput", () => {
        if (!historyLocked) {
            pendingSnapshot = snapshot();
        }
    });
    editor.addEventListener("input", () => {
        if (!historyLocked && pendingSnapshot) {
            pushUndo(pendingSnapshot);
            redoStack.length = 0;
        }
        pendingSnapshot = null;
        renderHighlight();
        updateDirtyState();
    });
    editor.addEventListener("scroll", () => {
        if (highlight) {
            highlight.scrollTop = editor.scrollTop;
            highlight.scrollLeft = editor.scrollLeft;
        }
    });
    editor.addEventListener("keydown", (event) => {
        const command = event.ctrlKey || event.metaKey;
        const key = event.key.toLowerCase();
        if (command && key === "z" && (event.shiftKey ? redo() : undo())) {
            event.preventDefault();
            return;
        }
        if (command && key === "y" && redo()) {
            event.preventDefault();
            return;
        }
        if (command && key === "s") {
            event.preventDefault();
            save();
        }
    });
    saveButton.addEventListener("click", save);
    renderHighlight();

    return {
        element: shell,
        editor,
        bracketBar,
        saveButton,
        save,
        setVisible(visible) {
            shell.hidden = !visible;
            bracketBar.hidden = !visible || !editable;
            saveButton.hidden = !visible || !editable;
            if (visible) {
                requestAnimationFrame(() => editor.focus({ preventScroll: true }));
            }
        },
    };
}
