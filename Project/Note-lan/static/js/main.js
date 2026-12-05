let notes = [];
let currentNote = null;
let dirty = false;
let noteBusy = false;
let noteRequest = 0;
let missingLinkedNote = false;
let noteHistoryIndex = history.state?.noteIndex ?? 0;
let restoringNoteHistory = false;
history.replaceState({noteIndex: noteHistoryIndex}, "", location.href);

const notesList = document.getElementById("notesList");
const personalNotes = document.getElementById("personalNotes");
const sharedNotes = document.getElementById("sharedNotes");
const sharedNotesGroup = document.getElementById("sharedNotesGroup");
const notesListStatus = document.getElementById("notesListStatus");
const notesMenu = document.getElementById("notesMenu");
const notesBackdrop = document.getElementById("notesBackdrop");
const notesHomeCrumb = document.getElementById("notesHomeCrumb");
const noteCrumb = document.getElementById("noteCrumb");
const noteCrumbSeparator = document.getElementById("noteCrumbSeparator");
const searchInput = document.getElementById("searchInput");
searchInput.value = new URLSearchParams(location.search).get("q") || "";
const searchClear = document.getElementById("searchClear");
const newNoteBtn = document.getElementById("newNoteBtn");
const emptyState = document.getElementById("emptyState");
const notesOverviewHeading = document.getElementById("notesOverviewHeading");
const emptyTitle = document.getElementById("emptyTitle");
const editorWrap = document.getElementById("editorWrap");
const editorNoteTitle = document.getElementById("editorNoteTitle");
const titleInput = document.getElementById("titleInput");
const contentInput = document.getElementById("contentInput");
const saveBtn = document.getElementById("saveBtn");
const deleteBtn = document.getElementById("deleteBtn");
const shareBtn = document.getElementById("shareBtn");
const copyNoteLinkBtn = document.getElementById("copyNoteLinkBtn");
const formatButtons = document.querySelectorAll("[data-format]");
const textColorInput = document.getElementById("textColorInput");
const colorGlyph = document.getElementById("colorGlyph");
const linkBtn = document.getElementById("linkBtn");
const linkEditor = document.getElementById("linkEditor");
const linkTextInput = document.getElementById("linkTextInput");
const linkUrlInput = document.getElementById("linkUrlInput");
const applyLinkBtn = document.getElementById("applyLinkBtn");
const closeLinkBtn = document.getElementById("closeLinkBtn");
const confirmOverlay = document.getElementById("confirmOverlay");
const confirmTitle = document.getElementById("confirmTitle");
const confirmMessage = document.getElementById("confirmMessage");
const confirmAcceptBtn = document.getElementById("confirmAcceptBtn");
const confirmCloseBtn = document.getElementById("confirmCloseBtn");

let linkSelection = null;
let colorSelection = null;
let savedEditorRange = null;
let confirmResolver = null;

const RICH_CONTENT_PREFIX = "<!--NOTELAN_RICH_V1-->";

function setNotesSidebar(open) {
    document.body.classList.toggle("notes-sidebar-open", open);
    notesBackdrop.hidden = !open;
    notesMenu.setAttribute("aria-expanded", String(open));
    notesMenu.title = open ? "Закрыть список записок" : "Открыть список записок";
    notesMenu.setAttribute("aria-label", notesMenu.title);
}

function noteUrl(id, owner = currentNote?.owner_id) {
    const path = "/api/notes/" + id
        .split("/")
        .map(encodeURIComponent)
        .join("/");
    return path + (owner ? "?owner=" + encodeURIComponent(owner) : "");
}

function notePageUrl(id, owner) {
    return "/?" + new URLSearchParams({note: id, owner});
}

function setNoteAddress(path, replace = false) {
    const url = new URL(path, location.origin);
    const search = searchInput.value.trim();
    if (search) url.searchParams.set("q", search);
    else url.searchParams.delete("q");
    path = url.pathname + url.search;
    if (path === location.pathname + location.search) return;
    if (replace) {
        history.replaceState({noteIndex: noteHistoryIndex}, "", path);
    } else {
        noteHistoryIndex += 1;
        history.pushState({noteIndex: noteHistoryIndex}, "", path);
    }
}

async function copyNoteLink() {
    if (!currentNote) return;
    const url = new URL(notePageUrl(currentNote.id, currentNote.owner_id), location.origin).href;
    try {
        await navigator.clipboard.writeText(url);
    } catch {
        const field = document.createElement("textarea");
        field.value = url;
        field.readOnly = true;
        field.style.cssText = "position:fixed;left:-9999px";
        document.body.append(field);
        field.focus({preventScroll: true});
        field.select();
        try {
            if (!document.execCommand("copy")) throw new Error("Clipboard unavailable");
        } catch {
            ProjectNotice.error("Скопируйте ссылку из адресной строки", {key:"note-link-copied"});
            return;
        } finally {
            field.remove();
            copyNoteLinkBtn.focus();
        }
    }
    ProjectNotice.show("Ссылка скопирована", {key:"note-link-copied", kind:"status"});
}

function canEditNote() {
    return currentNote?.can_edit === true;
}

function escapeHtml(text) {
    return String(text)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
}

function highlightCode(code, language) {
    const keywords = new Set([
        "function",
        "return",
        "const",
        "let",
        "var",
        "if",
        "else",
        "for",
        "while",
        "class",
        "new",
        "try",
        "catch",
        "finally",
        "import",
        "from",
        "export",
        "async",
        "await",
        "def",
        "None",
        "True",
        "False",
        "null",
        "true",
        "false",
        "break",
        "continue",
        "in",
        "of",
        "this",
        "do"
    ]);

    function token(className, value) {
        return `<span class="${className}">${escapeHtml(value)}</span>`;
    }

    function readString(line, start) {
        const quote = line[start];
        let index = start + 1;
        let escaped = false;

        while (index < line.length) {
            const char = line[index];

            if (escaped) {
                escaped = false;
            } else if (char === "\\") {
                escaped = true;
            } else if (char === quote) {
                index += 1;
                break;
            }

            index += 1;
        }

        return line.slice(
            start,
            index
        );
    }

    function highlightLine(line) {
        let html = "";
        let index = 0;

        while (index < line.length) {
            const rest = line.slice(
                index
            );

            if (
                rest.startsWith("//") ||
                rest.startsWith("/*") ||
                (
                    rest.startsWith("#") &&
                    (
                        index === 0 ||
                        /\s/.test(
                            line[index - 1]
                        )
                    )
                )
            ) {
                html += token(
                    "code-comment",
                    rest
                );
                break;
            }

            const char = line[index];

            if (
                char === "\"" ||
                char === "'" ||
                char === "`"
            ) {
                const value = readString(
                    line,
                    index
                );
                const after = line.slice(
                    index + value.length
                );
                const className = after.trimStart().startsWith(":")
                    ? "code-key"
                    : "code-string";

                html += token(
                    className,
                    value
                );
                index += value.length;
                continue;
            }

            const number = rest.match(
                /^\d+(?:\.\d+)?/
            );

            if (number) {
                html += token(
                    "code-number",
                    number[0]
                );
                index += number[0].length;
                continue;
            }

            const word = rest.match(
                /^[A-Za-z_$А-Яа-яЁё][A-Za-z0-9_$А-Яа-яЁё]*/
            );

            if (word) {
                html += keywords.has(
                    word[0]
                )
                    ? token(
                        "code-keyword",
                        word[0]
                    )
                    : escapeHtml(
                        word[0]
                    );
                index += word[0].length;
                continue;
            }

            if ("{}[]();,:".includes(char)) {
                html += token(
                    "code-punctuation",
                    char
                );
                index += 1;
                continue;
            }

            html += escapeHtml(
                char
            );
            index += 1;
        }

        return html;
    }

    return code
        .split("\n")
        .map(
            highlightLine
        )
        .join("\n");
}

function renderCodeBlock(code, language) {
    const lang = (
        language || ""
    ).trim().toLowerCase();

    return `
        <pre class="code-block" data-lang="${escapeHtml(lang || "code")}">
            <code>${highlightCode(code, lang)}</code>
        </pre>
    `;
}

function detectCodeLanguage(text) {
    const value = text.trim();

    if (!value) {
        return "";
    }

    if (
        (
            value.startsWith("{") &&
            value.endsWith("}")
        ) ||
        (
            value.startsWith("[") &&
            value.endsWith("]")
        )
    ) {
        return "json";
    }

    if (/^(function|const|let|var|class|import|export)\s/m.test(value)) {
        return "js";
    }

    if (/^(def|class|from|import)\s/m.test(value)) {
        return "python";
    }

    if (/[{};]\s*$/m.test(value) && /=|=>|\(|\)/.test(value)) {
        return "code";
    }

    return "";
}

function normalizeSafeLinkUrl(value) {
    let url = String(value || "").trim();

    if (/^www\./i.test(url)) {
        url = "https://" + url;
    }

    if (
        !/^(https?:\/\/|mailto:|tel:)/i.test(url) &&
        !url.startsWith("/") &&
        !url.startsWith("#")
    ) {
        return "";
    }

    return url
        .replaceAll(" ", "%20")
        .replaceAll("(", "%28")
        .replaceAll(")", "%29");
}

function renderMarkdown(text) {
    const blocks = [];
    let inCode = false;
    let codeLanguage = "";
    let codeLines = [];
    let listLines = [];
    let listType = "";

    function flushList() {
        if (!listLines.length) {
            return;
        }

        const tag = listType === "ordered"
            ? "ol"
            : "ul";

        blocks.push(
            `<${tag}>` +
            listLines.map(
                item => `<li>${inlineMarkdown(item)}</li>`
            ).join("") +
            `</${tag}>`
        );
        listLines = [];
        listType = "";
    }

    function addListItem(type, item) {
        if (listType && listType !== type) {
            flushList();
        }

        listType = type;
        listLines.push(
            item
        );
    }

    function decorateInline(value) {
        return value
            .replace(
                /\[color=(#[0-9a-f]{6})\]([\s\S]+?)\[\/color\]/gi,
                '<span style="color:$1">$2</span>'
            )
            .replace(
                /==([^=]+)==/g,
                "<mark>$1</mark>"
            )
            .replace(
                /~~([^~]+)~~/g,
                "<s>$1</s>"
            )
            .replace(
                /__([^_]+)__/g,
                "<u>$1</u>"
            )
            .replace(
                /\*\*([^*]+)\*\*/g,
                "<strong>$1</strong>"
            )
            .replace(
                /\*([^*]+)\*/g,
                "<em>$1</em>"
            );
    }

    function inlineMarkdown(value) {
        const tokens = [];
        const stash = html => {
            const index = tokens.push(
                html
            ) - 1;

            return `\uE000${index}\uE001`;
        };

        let source = String(value);

        source = source.replace(
            /`([^`\n]+)`/g,
            (_, code) => stash(
                `<code>${escapeHtml(code)}</code>`
            )
        );

        source = source.replace(
            /\[([^\]\n]+)\]\(([^)\n]+)\)/g,
            (full, label, rawUrl) => {
                const url = normalizeSafeLinkUrl(
                    rawUrl
                );

                if (!url) {
                    return full;
                }

                return stash(
                    `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${decorateInline(escapeHtml(label))}</a>`
                );
            }
        );

        source = source.replace(
            /https?:\/\/[^\s<>"']+/gi,
            rawUrl => {
                let url = rawUrl;
                let suffix = "";

                while (/[.,!?;:)]$/.test(url)) {
                    suffix = url.slice(-1) + suffix;
                    url = url.slice(0, -1);
                }

                const safeUrl = normalizeSafeLinkUrl(
                    url
                );

                if (!safeUrl) {
                    return rawUrl;
                }

                return stash(
                    `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(url)}</a>`
                ) + suffix;
            }
        );

        return decorateInline(
            escapeHtml(source)
        ).replace(
            /\uE000(\d+)\uE001/g,
            (_, index) => tokens[Number(index)]
        );
    }

    text.split(/\r?\n/).forEach(line => {
        if (line.trim().startsWith("```")) {
            if (inCode) {
                blocks.push(
                    renderCodeBlock(
                        codeLines.join("\n"),
                        codeLanguage
                    )
                );
                codeLines = [];
                codeLanguage = "";
                inCode = false;
            } else {
                flushList();
                codeLanguage = line.trim().slice(3).trim();
                inCode = true;
            }
            return;
        }

        if (inCode) {
            codeLines.push(
                line
            );
            return;
        }

        if (!line.trim()) {
            flushList();
            return;
        }

        if (line.startsWith("### ")) {
            flushList();
            blocks.push(
                `<h3>${inlineMarkdown(line.slice(4))}</h3>`
            );
            return;
        }

        if (line.startsWith("## ")) {
            flushList();
            blocks.push(
                `<h2>${inlineMarkdown(line.slice(3))}</h2>`
            );
            return;
        }

        if (line.startsWith("# ")) {
            flushList();
            blocks.push(
                `<h1>${inlineMarkdown(line.slice(2))}</h1>`
            );
            return;
        }

        if (line.startsWith("> ")) {
            flushList();
            blocks.push(
                `<blockquote>${inlineMarkdown(line.slice(2))}</blockquote>`
            );
            return;
        }

        const orderedItem = line.match(
            /^\d+\.\s+(.*)$/
        );

        if (orderedItem) {
            addListItem(
                "ordered",
                orderedItem[1]
            );
            return;
        }

        if (/^[-*] /.test(line)) {
            addListItem(
                "unordered",
                line.slice(2)
            );
            return;
        }

        flushList();
        blocks.push(
            `<p>${inlineMarkdown(line)}</p>`
        );
    });

    flushList();

    if (inCode) {
        blocks.push(
            renderCodeBlock(
                codeLines.join("\n"),
                codeLanguage
            )
        );
    }

    return blocks.join("");
}

function notifyEditorChanged() {
    contentInput.dispatchEvent(
        new Event("input", {
            bubbles: true
        })
    );
}

function safeCssColor(value) {
    const candidate = String(value || "").trim();

    if (!candidate || /url|var|expression/i.test(candidate)) {
        return "";
    }

    const probe = document.createElement("span");
    probe.style.color = candidate;
    return probe.style.color;
}

function sanitizeRichHtml(value) {
    const template = document.createElement("template");
    template.innerHTML = String(value || "");
    const allowedTags = new Set([
        "P", "DIV", "BR", "STRONG", "B", "EM", "I", "U", "S", "STRIKE",
        "MARK", "SPAN", "A", "OL", "UL", "LI", "BLOCKQUOTE",
        "PRE", "CODE", "H1", "H2", "H3"
    ]);

    [...template.content.querySelectorAll("font")].forEach(font => {
        const span = document.createElement("span");
        const color = safeCssColor(
            font.getAttribute("color")
        );

        if (color) {
            span.style.color = color;
        }

        while (font.firstChild) {
            span.appendChild(
                font.firstChild
            );
        }

        font.replaceWith(
            span
        );
    });

    [...template.content.querySelectorAll("*")].forEach(element => {
        if (!allowedTags.has(element.tagName)) {
            element.replaceWith(
                ...element.childNodes
            );
            return;
        }

        const color = safeCssColor(
            element.style.color
        );
        const backgroundColor = safeCssColor(
            element.style.backgroundColor
        );
        const rawHref = element.getAttribute("href");

        [...element.attributes].forEach(attribute => {
            element.removeAttribute(
                attribute.name
            );
        });

        if (element.tagName === "A") {
            const href = normalizeSafeLinkUrl(
                rawHref
            );

            if (href) {
                element.setAttribute("href", href);
                element.setAttribute("target", "_blank");
                element.setAttribute("rel", "noopener noreferrer");
            }
        }

        if (color && color !== "rgb(243, 243, 243)") {
            element.style.color = color;
        }

        if (
            backgroundColor &&
            backgroundColor !== "transparent" &&
            backgroundColor !== "rgba(0, 0, 0, 0)"
        ) {
            element.style.backgroundColor = backgroundColor;
        }
    });

    const commentWalker = document.createTreeWalker(
        template.content,
        NodeFilter.SHOW_COMMENT
    );
    const comments = [];
    let comment = commentWalker.nextNode();

    while (comment) {
        comments.push(
            comment
        );
        comment = commentWalker.nextNode();
    }

    comments.forEach(node => node.remove());
    return template.innerHTML;
}

function renderLegacyCodeContent(value) {
    const tokens = [];
    const stash = html => {
        const index = tokens.push(
            html
        ) - 1;
        return `\uE000${index}\uE001`;
    };
    let source = String(value || "");

    source = source.replace(
        /\[([^\]\n]+)\]\(([^)\n]+)\)/g,
        (full, label, rawUrl) => {
            const url = normalizeSafeLinkUrl(
                rawUrl
            );

            if (!url) {
                return full;
            }

            return stash(
                `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`
            );
        }
    );

    source = source.replace(
        /https?:\/\/[^\s<>"']+/gi,
        rawUrl => stash(
            `<a href="${escapeHtml(rawUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(rawUrl)}</a>`
        )
    );

    const html = escapeHtml(source)
        .replace(
            /\[color=(#[0-9a-f]{6})\]([\s\S]+?)\[\/color\]/gi,
            '<span style="color:$1">$2</span>'
        )
        .replace(
            /\*\*([^*\n]+)\*\*/g,
            "<strong>$1</strong>"
        )
        .replace(
            /==([^=\n]+)==/g,
            "<mark>$1</mark>"
        )
        .replace(
            /~~([^~\n]+)~~/g,
            "<s>$1</s>"
        )
        .replace(
            /\uE000(\d+)\uE001/g,
            (_, index) => tokens[Number(index)]
        );

    return `<pre>${html}</pre>`;
}

function deserializeContent(value) {
    const content = String(value || "");

    if (content.startsWith(RICH_CONTENT_PREFIX)) {
        return sanitizeRichHtml(
            content.slice(RICH_CONTENT_PREFIX.length)
        );
    }

    if (detectCodeLanguage(content)) {
        return sanitizeRichHtml(
            renderLegacyCodeContent(content)
        );
    }

    return sanitizeRichHtml(
        renderMarkdown(content)
    );
}

function serializeContent() {
    return RICH_CONTENT_PREFIX + sanitizeRichHtml(
        contentInput.innerHTML
    );
}

function captureEditorRange() {
    const selection = window.getSelection();

    if (!selection || !selection.rangeCount) {
        return savedEditorRange;
    }

    const range = selection.getRangeAt(0);

    if (!contentInput.contains(range.commonAncestorContainer)) {
        return savedEditorRange;
    }

    savedEditorRange = range.cloneRange();
    return savedEditorRange;
}

function restoreEditorRange(range = savedEditorRange) {
    contentInput.focus();

    if (!range) {
        return false;
    }

    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(
        range
    );
    return true;
}

function getEditorRange(range = savedEditorRange) {
    if (!restoreEditorRange(range)) {
        return null;
    }

    const selection = window.getSelection();

    if (!selection || !selection.rangeCount) {
        return null;
    }

    const activeRange = selection.getRangeAt(0);
    return contentInput.contains(activeRange.commonAncestorContainer)
        ? activeRange
        : null;
}

function getSelectedEditorRange(range = savedEditorRange) {
    const activeRange = getEditorRange(range);

    if (!activeRange || activeRange.collapsed || !activeRange.toString()) {
        ProjectNotice.error("Выделите текст", {key:"note-format"});
        return null;
    }

    return activeRange;
}

function moveCaretOutsideInlineStyle(styleProperty, tagNames = []) {
    const selection = window.getSelection();

    if (!selection || !selection.rangeCount) {
        return;
    }

    selection.collapseToEnd();
    let node = selection.focusNode;

    if (node && node.nodeType === Node.TEXT_NODE) {
        node = node.parentElement;
    }

    let formattedAncestor = null;

    while (node && node !== contentInput) {
        const hasInlineStyle = node.style && node.style[styleProperty];
        const hasFormattingTag = tagNames.includes(node.tagName);

        if (hasInlineStyle || hasFormattingTag) {
            formattedAncestor = node;
        }

        node = node.parentElement;
    }

    if (formattedAncestor && formattedAncestor.parentNode) {
        const range = document.createRange();
        range.setStartAfter(formattedAncestor);
        range.collapse(true);
        selection.removeAllRanges();
        selection.addRange(range);
    }

    captureEditorRange();
}

function rangeEdgeNode(range, useStart) {
    let node = useStart
        ? range.startContainer
        : range.endContainer;
    const offset = useStart
        ? range.startOffset
        : range.endOffset;

    if (node.nodeType === Node.ELEMENT_NODE && node.childNodes.length) {
        const index = useStart
            ? Math.min(offset, node.childNodes.length - 1)
            : Math.max(0, offset - 1);
        node = node.childNodes[index];
    }

    while (
        node &&
        node.nodeType === Node.ELEMENT_NODE &&
        node.childNodes.length
    ) {
        node = useStart
            ? node.firstChild
            : node.lastChild;
    }

    return node;
}

function runEditorCommand(command, value = null) {
    restoreEditorRange();
    document.execCommand(
        "styleWithCSS",
        false,
        false
    );
    document.execCommand(
        command,
        false,
        value
    );
    captureEditorRange();
    notifyEditorChanged();
}

function runInlineEditorCommand(command, tagNames) {
    if (!getSelectedEditorRange()) {
        return;
    }

    document.execCommand(
        "styleWithCSS",
        false,
        false
    );
    document.execCommand(
        command,
        false,
        null
    );
    moveCaretOutsideInlineStyle(
        "",
        tagNames
    );
    captureEditorRange();
    notifyEditorChanged();
}

function applyHighlight() {
    const selectedRange = getSelectedEditorRange();

    if (!selectedRange) {
        return;
    }

    const yellow = safeCssColor("#e4c746");
    const startEdge = rangeEdgeNode(selectedRange, true);
    const endEdge = rangeEdgeNode(selectedRange, false);
    let node = startEdge && startEdge.nodeType === Node.TEXT_NODE
        ? startEdge.parentElement
        : startEdge;
    let highlightedAncestor = null;

    while (node && node !== contentInput) {
        const backgroundColor = safeCssColor(
            getComputedStyle(node).backgroundColor
        );

        if (
            backgroundColor === yellow &&
            endEdge &&
            node.contains(endEdge)
        ) {
            highlightedAncestor = node;
        }

        node = node.parentElement;
    }

    if (highlightedAncestor) {
        if (highlightedAncestor.tagName === "MARK") {
            const replacement = document.createElement("span");

            while (highlightedAncestor.firstChild) {
                replacement.appendChild(
                    highlightedAncestor.firstChild
                );
            }

            highlightedAncestor.replaceWith(replacement);
            highlightedAncestor = replacement;
        } else {
            highlightedAncestor.style.removeProperty("background-color");
        }

        const range = document.createRange();
        range.setStartAfter(highlightedAncestor);
        range.collapse(true);
        restoreEditorRange(range);
        savedEditorRange = range.cloneRange();
        notifyEditorChanged();
        return;
    }

    const command = document.queryCommandSupported("hiliteColor")
        ? "hiliteColor"
        : "backColor";

    document.execCommand(
        "styleWithCSS",
        false,
        true
    );
    document.execCommand(
        command,
        false,
        "#e4c746"
    );
    moveCaretOutsideInlineStyle(
        "backgroundColor",
        ["MARK"]
    );
    document.execCommand(
        "styleWithCSS",
        false,
        false
    );
    captureEditorRange();
    notifyEditorChanged();
}

function applyTextColor(range, color) {
    if (!getSelectedEditorRange(range)) {
        return false;
    }

    document.execCommand(
        "styleWithCSS",
        false,
        true
    );
    document.execCommand(
        "foreColor",
        false,
        color
    );

    const selection = window.getSelection();
    colorSelection = selection && selection.rangeCount
        ? selection.getRangeAt(0).cloneRange()
        : null;

    moveCaretOutsideInlineStyle(
        "color",
        ["FONT"]
    );
    document.execCommand(
        "styleWithCSS",
        false,
        false
    );
    captureEditorRange();
    notifyEditorChanged();
    return true;
}

function applyFormatting(type) {
    if (!canEditNote() || noteBusy) return;
    const blockCommands = {
        ordered: "insertOrderedList",
        unordered: "insertUnorderedList"
    };
    const inlineCommands = {
        bold: ["bold", ["B", "STRONG"]],
        italic: ["italic", ["I", "EM"]],
        underline: ["underline", ["U"]],
        strike: ["strikeThrough", ["S", "STRIKE"]]
    };

    if (blockCommands[type]) {
        runEditorCommand(
            blockCommands[type]
        );
    } else if (inlineCommands[type]) {
        runInlineEditorCommand(
            inlineCommands[type][0],
            inlineCommands[type][1]
        );
    } else if (type === "highlight") {
        applyHighlight();
    } else if (type === "quote") {
        runEditorCommand("formatBlock", "BLOCKQUOTE");
    } else if (type === "code") {
        runEditorCommand("formatBlock", "PRE");
    }
}

function exitStructuredEditorBlock(event) {
    if (event.key !== "Enter" || !event.shiftKey) {
        return;
    }

    const range = getEditorRange();

    if (!range) {
        return;
    }

    let node = range.startContainer.nodeType === Node.TEXT_NODE
        ? range.startContainer.parentElement
        : range.startContainer;
    let structuredBlock = null;

    while (node && node !== contentInput) {
        if (node.matches && node.matches("blockquote, ol, ul")) {
            structuredBlock = node;
        }

        node = node.parentElement;
    }

    if (!structuredBlock) {
        return;
    }

    event.preventDefault();
    const normalBlock = document.createElement("div");
    normalBlock.appendChild(document.createElement("br"));
    structuredBlock.after(normalBlock);

    const nextRange = document.createRange();
    nextRange.setStart(normalBlock, 0);
    nextRange.collapse(true);
    restoreEditorRange(nextRange);
    savedEditorRange = nextRange.cloneRange();
    notifyEditorChanged();
}

function openLinkEditor() {
    if (!canEditNote() || noteBusy) return;
    linkSelection = captureEditorRange();
    linkTextInput.value = linkSelection
        ? linkSelection.toString().replaceAll("\n", " ")
        : "";
    linkUrlInput.value = "https://";
    linkEditor.hidden = false;

    if (linkTextInput.value) {
        linkUrlInput.focus();
        linkUrlInput.select();
    } else {
        linkTextInput.focus();
    }
}

function closeLinkEditor() {
    linkEditor.hidden = true;
    restoreEditorRange(
        linkSelection
    );
    linkSelection = null;
}

function applyLink() {
    if (!linkSelection) {
        return;
    }

    const url = normalizeSafeLinkUrl(
        linkUrlInput.value
    );

    if (!url) {
        ProjectNotice.error("Укажите корректную ссылку", {key:"note-link"});
        linkUrlInput.focus();
        return;
    }

    const label = linkTextInput.value.trim() || url;
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    anchor.textContent = label;
    linkSelection.deleteContents();
    linkSelection.insertNode(
        anchor
    );
    linkSelection.setStartAfter(
        anchor
    );
    linkSelection.collapse(
        true
    );
    restoreEditorRange(
        linkSelection
    );
    savedEditorRange = linkSelection.cloneRange();
    linkEditor.hidden = true;
    linkSelection = null;
    notifyEditorChanged();
}

function showConfirmDialog(title, message, acceptText = "ДА") {
    if (confirmResolver) {
        confirmResolver(
            false
        );
    }

    confirmTitle.textContent = title;
    confirmMessage.textContent = message;
    confirmAcceptBtn.textContent = acceptText;
    confirmOverlay.hidden = false;

    return new Promise(resolve => {
        confirmResolver = resolve;
        requestAnimationFrame(
            () => confirmCloseBtn.focus()
        );
    });
}

function resolveConfirmDialog(result) {
    if (!confirmResolver) {
        return;
    }

    const resolve = confirmResolver;
    confirmResolver = null;
    confirmOverlay.hidden = true;
    resolve(
        result
    );
}

function setDirty(value) {
    if (value && !canEditNote()) return;
    dirty = value;
}

function updateEditorNoteTitle() {
    const title = titleInput.value.trim() || "Без названия";
    editorNoteTitle.textContent = title;
    setNoteCrumb(title);
}

function setNoteCrumb(title) {
    noteCrumb.firstElementChild.textContent = title;
    noteCrumb.title = title;
    noteCrumb.hidden = noteCrumbSeparator.hidden = !title;
    notesHomeCrumb.classList.toggle("breadcrumb-current", !title);
}

function showEditor(note) {
    currentNote = note;
    missingLinkedNote = false;

    emptyState.style.display = "none";
    notesOverviewHeading.hidden = true;
    editorWrap.style.display = "flex";

    titleInput.value = note.title || "Без названия";
    updateEditorNoteTitle();
    contentInput.innerHTML = deserializeContent(
        note.content
    );
    titleInput.readOnly = !canEditNote();
    contentInput.contentEditable = String(canEditNote());
    contentInput.setAttribute("aria-readonly", String(!canEditNote()));
    document.querySelector(".editor-actions").hidden = !canEditNote();
    linkEditor.hidden = true;
    savedEditorRange = linkSelection = colorSelection = null;
    for (const button of [saveBtn, deleteBtn, shareBtn]) button.disabled = !canEditNote();
    shareBtn.hidden = document.body.dataset.canPublish === 'false' && note.shared !== true;
    shareBtn.setAttribute("aria-pressed", String(note.shared === true));
    shareBtn.setAttribute("aria-label", note.shared ? "Сделать личной" : "Показать всем");
    shareBtn.title = note.shared ? "Сделать записку личной" : "Показать всем";
    setDirty(false);
}

function hideEditor() {
    noteRequest += 1;
    currentNote = null;
    dirty = false;
    titleInput.value = "";
    setNoteCrumb("");
    contentInput.replaceChildren();
    emptyState.style.display = "flex";
    notesOverviewHeading.hidden = false;
    editorWrap.style.display = "none";
}

function filteredNotes() {
    const query = searchInput.value.trim().toLowerCase();

    if (!query) {
        return notes;
    }

    return notes.filter(note => {
        return (
            note.title || ""
        ).toLowerCase().includes(query) ||
        (
            note.preview || ""
        ).toLowerCase().includes(query);
    });
}

function renderNotesList() {
    const list = filteredNotes();
    const personal = [];
    const shared = [];
    emptyTitle.textContent = missingLinkedNote ? "Записка недоступна" :
        notes.length ? "Выберите записку" : "Записок пока нет";
    searchClear.hidden = !searchInput.value;

    window.dispatchEvent(new CustomEvent("notelan:notes", {
        detail: {
            count: notes.length
        }
    }));

    for (const note of list) {
        const active = currentNote && currentNote.id === note.id && currentNote.owner_id === note.owner_id;
        const title = note.title || "Без названия";

        const card = label => `
            <a href="${escapeHtml(notePageUrl(note.id, note.owner_id))}"
                    class="note-card${active ? " active" : ""}"
                    ${active ? 'aria-current="true"' : ""}
                    title="${escapeHtml(label)}"
                    data-id="${escapeHtml(note.id)}"
                    data-owner="${escapeHtml(note.owner_id)}"
            >
                <span class="note-dot" aria-hidden="true"></span>
                <span class="note-title">${escapeHtml(label)}</span>
            </a>
        `;

        if (note.can_edit === true) personal.push(card(title));
        if (note.shared === true) shared.push(card(note.owner_name ? `${title} · ${note.owner_name}` : title));
    }

    personalNotes.innerHTML = personal.join("");
    sharedNotes.innerHTML = shared.join("");
    sharedNotesGroup.hidden = shared.length === 0;
    notesListStatus.hidden = list.length > 0 || !searchInput.value.trim();
}

async function loadNotes() {
    const response = await fetch(
        "/api/notes"
    );
    const data = await response.json();
    if (!response.ok) throw new Error("Не удалось загрузить записки");
    notes = data.notes || [];
    if (currentNote && !dirty && !notes.some(note => note.id === currentNote.id && note.owner_id === currentNote.owner_id)) {
        missingLinkedNote = true;
        hideEditor();
    }
    renderNotesList();
}

async function allowNoteNavigation(closing = false) {
    if (noteBusy || !confirmOverlay.hidden) return false;
    if (!dirty) return true;
    return showConfirmDialog(
        "НЕСОХРАНЁННЫЕ ИЗМЕНЕНИЯ",
        closing ? "Закрыть записку и отменить текущие изменения?" : "Открыть другую записку и отменить текущие изменения?",
        closing ? "ЗАКРЫТЬ" : "ОТКРЫТЬ"
    );
}

async function openNote(id, owner, fromLocation = false) {
    if (currentNote?.id === id && currentNote.owner_id === owner) {
        setNotesSidebar(false);
        return;
    }
    if (!fromLocation && !await allowNoteNavigation()) return;
    const request = ++noteRequest;
    try {
        const response = await fetch(noteUrl(id, owner));
        if (request !== noteRequest) return;
        if (response.status === 404 && fromLocation) {
            missingLinkedNote = true;
            hideEditor();
            renderNotesList();
            return;
        }
        if (!response.ok) throw new Error("Note unavailable");
        const note = await response.json();
        if (request !== noteRequest) return;
        setNotesSidebar(false);
        showEditor(note);
        if (!fromLocation) setNoteAddress(notePageUrl(note.id, note.owner_id));
        renderNotesList();
    } catch {
        if (request === noteRequest) ProjectNotice.error("Не удалось открыть записку", {key:"note-open"});
    }
}

async function openNoteFromAddress() {
    const params = new URLSearchParams(location.search);
    const id = params.get("note");
    const owner = params.get("owner");
    searchInput.value = params.get("q") || "";
    if (id && owner && !id.includes("/")) {
        await openNote(id, owner, true);
    } else {
        noteRequest += 1;
        missingLinkedNote = params.has("note");
        hideEditor();
    }
    renderNotesList();
}

window.addEventListener("popstate", async event => {
    if (restoringNoteHistory) {
        restoringNoteHistory = false;
        return;
    }
    const index = event.state?.noteIndex;
    const params = new URLSearchParams(location.search);
    const sameNote = params.get("note") === (currentNote?.id ?? null) &&
        params.get("owner") === (currentNote?.owner_id ?? null);
    if (!sameNote && !await allowNoteNavigation()) {
        if (Number.isInteger(index) && index !== noteHistoryIndex) {
            restoringNoteHistory = true;
            history.go(noteHistoryIndex - index);
        }
        return;
    }
    if (Number.isInteger(index)) noteHistoryIndex = index;
    if (sameNote) {
        searchInput.value = params.get("q") || "";
        renderNotesList();
    } else await openNoteFromAddress();
});

async function createNote() {
    if (noteBusy) return;
    const response = await fetch(
        "/api/notes",
        {
            method:"POST",
            headers:{
                "Content-Type":"application/json"
            },
            body:JSON.stringify({
                title:"Новая записка",
                content:RICH_CONTENT_PREFIX
            })
        }
    );

    if (!response.ok) {
        ProjectNotice.error("Не удалось создать записку", {key:"note-create"});
        return;
    }

    const note = await response.json();
    await loadNotes();
    setNotesSidebar(false);
    showEditor(
        note
    );
    setNoteAddress(notePageUrl(note.id, note.owner_id));
    renderNotesList();
}

async function saveCurrentNote(shared) {
    if (!canEditNote() || noteBusy) {
        return;
    }
    noteBusy = true;
    for (const button of [saveBtn, deleteBtn, shareBtn]) button.disabled = true;
    try {
        const response = await fetch(noteUrl(currentNote.id), {
            method:"PUT",
            headers:{
                "Content-Type":"application/json"
            },
            body:JSON.stringify({
                title:titleInput.value,
                content:serializeContent(),
                ...(typeof shared === "boolean" ? {shared} : {})
            })
        });
        if (!response.ok) throw new Error("Не удалось сохранить записку");

        const note = await response.json();
        currentNote = note;
        await loadNotes().catch(() => {
            ProjectNotice.error("Не удалось обновить список записок", {key:"notes-load"});
        });
        showEditor(note);
        renderNotesList();
        ProjectNotice.show(
            typeof shared === "boolean" ? (shared ? "Видно всем" : "Личная записка") : "Сохранено",
            {key:"note-save", kind:"status"}
        );
    } catch {
        ProjectNotice.error("Не удалось сохранить записку", {key:"note-save"});
    } finally {
        noteBusy = false;
        for (const button of [saveBtn, deleteBtn, shareBtn]) button.disabled = !canEditNote();
    }
}

async function deleteCurrentNote() {
    if (!canEditNote() || noteBusy) {
        return;
    }

    const ok = await showConfirmDialog(
        "УДАЛИТЬ ЗАПИСКУ",
        `Записка "${currentNote.title}" будет удалена без восстановления.`,
        "УДАЛИТЬ"
    );

    if (!ok) {
        return;
    }

    const response = await fetch(
        noteUrl(currentNote.id),
        {
            method:"DELETE"
        }
    );

    if (!response.ok) {
        ProjectNotice.error("Не удалось удалить записку", {key:"note-delete"});
        return;
    }

    missingLinkedNote = false;
    hideEditor();
    setNoteAddress("/", true);
    await loadNotes();
}

notesMenu.addEventListener("click", () => setNotesSidebar(notesBackdrop.hidden));
notesHomeCrumb.addEventListener("click", async event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
        event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (!await allowNoteNavigation(true)) return;
    missingLinkedNote = false;
    hideEditor();
    setNoteAddress("/");
    renderNotesList();
});
notesBackdrop.addEventListener("click", () => setNotesSidebar(false));
matchMedia("(max-width: 700px)").addEventListener("change", () => setNotesSidebar(false));

notesList.addEventListener(
    "click",
    event => {
        const card = event.target.closest(
            ".note-card[data-id]"
        );

        if (!card || event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
            event.metaKey || event.shiftKey || event.altKey) {
            return;
        }

        event.preventDefault();
        openNote(
            card.dataset.id,
            card.dataset.owner
        );
    }
);
copyNoteLinkBtn.addEventListener("click", copyNoteLink);

function searchNotes() {
    const previous = new URLSearchParams(location.search).get("q");
    setNoteAddress(location.pathname + location.search, Boolean(previous && searchInput.value.trim()));
    renderNotesList();
}
searchInput.addEventListener("input", searchNotes);
searchClear.addEventListener("click", () => {
    searchInput.value = "";
    searchNotes();
    searchInput.focus();
});

newNoteBtn.addEventListener(
    "click",
    createNote
);

saveBtn.addEventListener(
    "click",
    saveCurrentNote
);

shareBtn.addEventListener("click", async () => {
    if (!canEditNote() || noteBusy) return;
    const note = currentNote;
    const publishing = !note.shared;
    const confirmed = await showConfirmDialog(
        publishing ? "ПОКАЗАТЬ ВСЕМ" : "СНЯТЬ ПУБЛИКАЦИЮ",
        publishing
            ? `Записка «${note.title}» будет сохранена и станет доступна для чтения пользователям NoteLAN.`
            : `Записка «${note.title}» будет сохранена и доступна только тебе.`,
        publishing ? "ПОКАЗАТЬ ВСЕМ" : "СДЕЛАТЬ ЛИЧНОЙ"
    );
    if (currentNote !== note) return;
    if (confirmed) await saveCurrentNote(publishing);
    else shareBtn.focus();
});

deleteBtn.addEventListener(
    "click",
    deleteCurrentNote
);

formatButtons.forEach(button => {
    button.addEventListener(
        "pointerdown",
        captureEditorRange
    );
    button.addEventListener(
        "click",
        () => applyFormatting(
            button.dataset.format
        )
    );
});

textColorInput.addEventListener(
    "pointerdown",
    () => {
        const range = captureEditorRange();
        colorSelection = range
            ? range.cloneRange()
            : null;
    }
);

textColorInput.addEventListener(
    "input",
    () => {
        colorGlyph.style.color = textColorInput.value;
    }
);

textColorInput.addEventListener(
    "click",
    () => {
        applyTextColor(
            colorSelection || savedEditorRange,
            textColorInput.value
        );
    }
);

textColorInput.addEventListener(
    "change",
    () => {
        applyTextColor(
            colorSelection || savedEditorRange,
            textColorInput.value
        );
        colorSelection = null;
    }
);

linkBtn.addEventListener(
    "pointerdown",
    captureEditorRange
);

linkBtn.addEventListener(
    "click",
    openLinkEditor
);

applyLinkBtn.addEventListener(
    "click",
    applyLink
);

closeLinkBtn.addEventListener(
    "click",
    closeLinkEditor
);

linkEditor.addEventListener(
    "keydown",
    event => {
        if (event.key === "Enter") {
            event.preventDefault();
            applyLink();
        } else if (event.key === "Escape") {
            event.preventDefault();
            closeLinkEditor();
        }
    }
);

titleInput.addEventListener(
    "input",
    () => {
        updateEditorNoteTitle();
        setDirty(true);
    }
);

contentInput.addEventListener(
    "input",
    () => {
        setDirty(
            true
        );
    }
);

contentInput.addEventListener(
    "keydown",
    exitStructuredEditorBlock
);

contentInput.addEventListener(
    "click",
    event => {
        const anchor = event.target.closest("a[href]");

        if (!anchor || !contentInput.contains(anchor)) {
            return;
        }

        const url = normalizeSafeLinkUrl(
            anchor.getAttribute("href")
        );

        if (!url) {
            return;
        }

        event.preventDefault();
        event.stopPropagation();
        window.open(
            url,
            "_blank",
            "noopener,noreferrer"
        );
    }
);

contentInput.addEventListener(
    "paste",
    event => {
        event.preventDefault();
        if (!canEditNote() || noteBusy) return;
        const html = event.clipboardData.getData("text/html");
        const text = event.clipboardData.getData("text/plain");
        const safeContent = html
            ? sanitizeRichHtml(html)
            : escapeHtml(text).replaceAll("\n", "<br>");

        document.execCommand(
            "insertHTML",
            false,
            safeContent
        );
        notifyEditorChanged();
    }
);

document.addEventListener(
    "selectionchange",
    captureEditorRange
);

confirmAcceptBtn.addEventListener(
    "click",
    () => resolveConfirmDialog(true)
);

confirmCloseBtn.addEventListener(
    "click",
    () => resolveConfirmDialog(false)
);

window.addEventListener(
    "keydown",
    event => {
        const modifier = event.ctrlKey || event.metaKey;
        const key = event.key.toLowerCase();

        if (event.key === "Escape" && !confirmOverlay.hidden) {
            event.preventDefault();
            resolveConfirmDialog(false);
            return;
        }

        if (event.key === "Escape" && !notesBackdrop.hidden) {
            setNotesSidebar(false);
            notesMenu.focus();
            return;
        }

        if (
            modifier &&
            key === "s"
        ) {
            event.preventDefault();
            saveCurrentNote();
            return;
        }

        if (
            !modifier ||
            !(
                event.target === contentInput ||
                contentInput.contains(event.target)
            )
        ) {
            return;
        }

        const shortcuts = {
            b: "bold",
            i: "italic",
            u: "underline"
        };

        if (shortcuts[key]) {
            event.preventDefault();
            applyFormatting(
                shortcuts[key]
            );
        } else if (key === "k") {
            event.preventDefault();
            openLinkEditor();
        }
    }
);

async function refreshVisibleNotes() {
    if (dirty || noteBusy || !confirmOverlay.hidden || document.hidden) return;
    await loadNotes();
    if (currentNote && !canEditNote()) {
        const openedNote = currentNote;
        const response = await fetch(noteUrl(openedNote.id, openedNote.owner_id));
        if (currentNote !== openedNote) return;
        if (response.ok) showEditor(await response.json());
        else if (response.status === 404) {
            missingLinkedNote = true;
            hideEditor();
            renderNotesList();
        }
    }
}

setInterval(() => refreshVisibleNotes().catch(() => {}), 10000);

loadNotes().then(openNoteFromAddress).catch(
    () => {
        ProjectNotice.error("Не удалось загрузить записки", {key:"notes-load"});
    }
);
