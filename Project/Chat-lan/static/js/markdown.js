(() => {
    function inline(element, text) {
        const marks = /\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|`([^`\n]+)`|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*/g;
        let offset = 0;
        for (const match of text.matchAll(marks)) {
            element.append(text.slice(offset, match.index));
            const formatted = document.createElement(match[1] ? 'a' : match[3] ? 'code' : match[4] ? 'strong' : 'em');
            if (match[1]) {
                formatted.href = match[2];
                formatted.target = '_blank';
                formatted.rel = 'noopener noreferrer';
            }
            formatted.textContent = match[1] || match[3] || match[4] || match[5];
            element.append(formatted);
            offset = match.index + match[0].length;
        }
        element.append(text.slice(offset));
    }

    window.renderChatMarkdown = (target, text) => {
        const output = document.createDocumentFragment();
        let fence = null;
        let list = null;
        let paragraph = [];

        function flushParagraph() {
            if (!paragraph.length) return;
            const block = document.createElement('p');
            inline(block, paragraph.join('\n'));
            output.append(block);
            paragraph = [];
        }

        function flushCode() {
            const block = document.createElement('div');
            block.className = 'message-code';
            if (fence.language) {
                const label = document.createElement('div');
                label.className = 'message-code-language';
                label.textContent = fence.language;
                block.append(label);
            }
            const pre = document.createElement('pre');
            pre.tabIndex = 0;
            pre.setAttribute('aria-label', 'Блок кода');
            const code = document.createElement('code');
            code.textContent = fence.lines.join('\n');
            pre.append(code);
            block.append(pre);
            output.append(block);
            fence = null;
        }

        for (const line of text.replace(/\r\n?/g, '\n').split('\n')) {
            if (fence) {
                const end = line.match(/^ {0,3}(`{3,}|~{3,})[\t ]*$/)?.[1];
                if (end && end[0] === fence.marker[0] && end.length >= fence.marker.length) flushCode();
                else fence.lines.push(line);
                continue;
            }
            const block = line.match(/^ {0,3}(`{3,}|~{3,})[\t ]*([^\s`~]*)[^`~]*$/);
            const heading = line.match(/^(#{1,6})[\t ]+(.+)$/);
            const item = line.match(/^ {0,3}([-+*]|\d{1,9}[.)])[\t ]+(.+)$/);
            if (block || heading || item || !line.trim()) flushParagraph();
            if (!item) list = null;
            if (block) {
                fence = {marker: block[1], language: block[2].slice(0, 30), lines: []};
            } else if (heading) {
                const title = document.createElement(`h${Math.min(6, heading[1].length + 2)}`);
                inline(title, heading[2]);
                output.append(title);
            } else if (item) {
                const ordered = /^\d/.test(item[1]);
                const tag = ordered ? 'OL' : 'UL';
                if (list?.tagName !== tag) {
                    list = document.createElement(tag);
                    if (ordered) list.start = Number.parseInt(item[1], 10);
                    output.append(list);
                }
                const entry = document.createElement('li');
                inline(entry, item[2]);
                list.append(entry);
            } else if (line.trim()) {
                paragraph.push(line);
            }
        }
        if (fence) flushCode();
        flushParagraph();
        target.replaceChildren(output);
    };
})();
