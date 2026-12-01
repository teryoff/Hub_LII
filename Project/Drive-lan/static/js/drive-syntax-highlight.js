const CODE_EXTENSIONS = new Set([
    "bat", "c", "cfg", "conf", "cpp", "cs", "css", "go", "h", "hpp",
    "html", "ini", "java", "js", "json", "jsx", "md", "php", "ps1",
    "py", "rs", "scss", "sh", "sql", "toml", "ts", "tsx", "xml",
    "yaml", "yml",
]);

const KEYWORDS = new Set([
    "async", "await", "break", "catch", "class", "const", "continue", "def",
    "do", "else", "export", "false", "False", "finally", "for", "from",
    "function", "if", "import", "in", "let", "new", "None", "null", "of",
    "return", "this", "throw", "true", "True", "try", "var", "while",
]);

function escapeHtml(value) {
    return String(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
}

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
    return line.slice(start, index);
}

function highlightLine(line) {
    let html = "";
    let index = 0;
    while (index < line.length) {
        const rest = line.slice(index);
        if (rest.startsWith("//") || rest.startsWith("/*") || (rest.startsWith("#") && (index === 0 || /\s/.test(line[index - 1])))) {
            html += token("code-comment", rest);
            break;
        }

        const char = line[index];
        if (char === '"' || char === "'" || char === "`") {
            const value = readString(line, index);
            const after = line.slice(index + value.length);
            html += token(after.trimStart().startsWith(":") ? "code-key" : "code-string", value);
            index += value.length;
            continue;
        }

        const number = rest.match(/^\d+(?:\.\d+)?/);
        if (number) {
            html += token("code-number", number[0]);
            index += number[0].length;
            continue;
        }

        const word = rest.match(/^[A-Za-z_$\u0400-\u04ff][A-Za-z0-9_$\u0400-\u04ff]*/);
        if (word) {
            html += KEYWORDS.has(word[0]) ? token("code-keyword", word[0]) : escapeHtml(word[0]);
            index += word[0].length;
            continue;
        }

        if ("{}[]();,:<>".includes(char)) {
            html += token("code-punctuation", char);
            index += 1;
            continue;
        }

        html += escapeHtml(char);
        index += 1;
    }
    return html;
}

export function isCodeEntry(entry) {
    const extension = String(entry?.extension || entry?.name?.split(".").pop() || "")
        .toLowerCase()
        .replace(/^\./, "");
    return CODE_EXTENSIONS.has(extension);
}

export function highlightCode(value) {
    const text = String(value || "");
    const html = text.split("\n").map(highlightLine).join("\n");
    return text.endsWith("\n") ? `${html} ` : html;
}
