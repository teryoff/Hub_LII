(() => {
    'use strict';

    const PREFIX = '<!--NOTELAN_MARKDOWN_V1-->\n';
    const root = document.getElementById('markdownEditor');
    const source = document.getElementById('markdownSource');
    const preview = document.getElementById('markdownPreview');
    const tools = root.querySelector('.markdown-tools');
    const modes = [...root.querySelectorAll('[data-md-mode]')];
    const parser = window.markdownit({html:false, linkify:true});
    const taskLine = /^((?:\s*>\s*)*\s*(?:[-+*]|\d+[.)])\s+)\[([ xX])\](?=\s|$)/;
    let activeNote = '';
    let editable = false;
    let mode = 'preview';
    let changed = () => {};
    let lines = [];

    parser.core.ruler.after('inline', 'note_tasks', ({tokens, src}) => {
        const sourceLines = src.split('\n');
        tokens.forEach((token, index) => {
            if (token.type !== 'list_item_open') return;
            const child = tokens[index + 2];
            const first = child?.children?.[0];
            const line = token.map[0];
            const marker = sourceLines[line]?.match(taskLine);
            if (!marker || child?.type !== 'inline' || first?.type !== 'text' || !/^\[[ xX]\](\s|$)/.test(first.content)) return;
            first.content = first.content.slice(3).replace(/^\s+/, '');
            token.attrSet('data-task-line', String(line));
            token.attrSet('data-task-checked', String(marker[2].toLowerCase() === 'x'));
        });
    });
    parser.renderer.rules.table_open = (tokens, index, options, env, renderer) => {
        const token = tokens[index];
        if (token.level === 0) token.attrSet('data-markdown-table', String(index));
        return renderer.renderToken(tokens, index, options);
    };
    const renderImage = parser.renderer.rules.image;
    parser.renderer.rules.image = (tokens, index, options, env, renderer) => {
        tokens[index].attrSet('loading', 'lazy');
        tokens[index].attrSet('referrerpolicy', 'no-referrer');
        return renderImage(tokens, index, options, env, renderer);
    };

    function render() {
        const text = source.value;
        lines = text.split('\n');
        const env = {};
        const tokens = parser.parse(text, env);
        preview.innerHTML = parser.renderer.render(tokens, parser.options, env);
        if (!text.trim()) preview.textContent = 'Текст записки';
        preview.classList.toggle('is-empty', !text.trim());

        for (const item of preview.querySelectorAll('[data-task-line]')) {
            const input = document.createElement('input');
            input.type = 'checkbox';
            input.checked = item.dataset.taskChecked === 'true';
            input.disabled = !editable;
            input.setAttribute('aria-label', 'Отметить задачу');
            input.addEventListener('change', () => {
                const line = Number(item.dataset.taskLine);
                lines[line] = lines[line].replace(taskLine, (_, prefix) => `${prefix}[${input.checked ? 'x' : ' '}]`);
                source.value = lines.join('\n');
                item.dataset.taskChecked = String(input.checked);
                changed();
            });
            (item.firstElementChild?.matches('p') ? item.firstElementChild : item).prepend(input);
        }
        for (const table of preview.querySelectorAll('table')) {
            const wrapper = document.createElement('div');
            wrapper.className = 'markdown-table';
            table.before(wrapper);
            wrapper.append(table);
            const token = tokens[Number(table.dataset.markdownTable)];
            if (token?.map) renderCellTasks(table, token.map);
            if (editable && token?.map) {
                const button = document.createElement('button');
                button.className = 'ui-button markdown-edit-table';
                button.type = 'button';
                button.textContent = 'РЕДАКТИРОВАТЬ ТАБЛИЦУ';
                button.addEventListener('click', () => editTable(token.map));
                wrapper.before(button);
            }
        }
        for (const link of preview.querySelectorAll('a[href]')) {
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
        }
    }

    function findCellTask(value) {
        const marker = /^(?:[-+*][ \t]+)?\[([ xX])\](?=\s|$)|[ \t]+(?:[-+*][ \t]+)?\[([ xX])\]$/.exec(value);
        if (!marker) return null;
        return {start: marker.index, end: marker.index + marker[0].length,
            offset: marker.index + marker[0].indexOf('[') + 1, checked: (marker[1] ?? marker[2]).toLowerCase() === 'x'};
    }

    function renderCellTasks(table, [start, end]) {
        for (const row of table.rows) {
            const lineIndex = start + (row.rowIndex ? row.rowIndex + 1 : 0);
            if (lineIndex >= end) continue;
            const fields = rowFields(lines[lineIndex]);
            for (const cell of row.cells) {
                const field = fields[cell.cellIndex];
                const sourceTask = field && findCellTask(field.value);
                if (!sourceTask) continue;
                const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
                while (walker.nextNode()) {
                    const node = walker.currentNode;
                    if (node.parentElement.closest('code,a')) continue;
                    const task = findCellTask(node.data);
                    if (!task) continue;
                    const input = document.createElement('input');
                    input.type = 'checkbox';
                    input.checked = task.checked;
                    input.disabled = !editable;
                    input.setAttribute('aria-label', 'Отметить задачу в ячейке');
                    const offset = field.start + sourceTask.offset;
                    input.addEventListener('change', () => {
                        const line = lines[lineIndex];
                        lines[lineIndex] = line.slice(0, offset) + (input.checked ? 'x' : ' ') + line.slice(offset + 1);
                        source.value = lines.join('\n');
                        changed();
                    });
                    node.replaceWith(node.data.slice(0, task.start), input, node.data.slice(task.end));
                    break;
                }
            }
        }
    }

    function changeMode(next) {
        mode = next;
        tools.hidden = !editable;
        source.hidden = next !== 'source';
        preview.hidden = next !== 'preview';
        for (const button of modes) button.setAttribute('aria-pressed', String(button.dataset.mdMode === next));
        if (next === 'preview') render();
    }

    function edit(start, end, value) {
        source.setRangeText(value, start, end, 'end');
        changed();
    }

    function format(action) {
        changeMode('source');
        const {selectionStart:start, selectionEnd:end, value} = source;
        const selected = value.slice(start, end);
        const wrap = {bold:['**','**'], italic:['*','*'], strike:['~~','~~'], code:['\n```\n','\n```\n'], link:['[','](https://)']}[action];
        if (wrap) {
            edit(start, end, wrap[0] + (selected || (action === 'link' ? 'Ссылка' : '')) + wrap[1]);
            source.setSelectionRange(start + wrap[0].length, start + wrap[0].length + selected.length);
        } else {
            const first = start === 0 ? 0 : value.lastIndexOf('\n', start - 1) + 1;
            const newline = value.indexOf('\n', end);
            const last = newline < 0 ? value.length : newline;
            const parts = value.slice(first, last).split('\n');
            const prefixed = parts.map((line, index) => {
                if (action === 'heading') {
                    const match = line.match(/^(#{1,6})\s(.*)$/);
                    return match ? match[1].length === 6 ? match[2] : `#${line}` : `# ${line}`;
                }
                const prefix = {bullet:'- ', ordered:`${index + 1}. `, task:'- [ ] ', quote:'> '}[action];
                return prefix + line;
            });
            edit(first, last, prefixed.join('\n'));
        }
        source.focus();
    }

    function rowFields(line) {
        const fields = [];
        const trimStart = line.length - line.trimStart().length;
        const limit = line.trimEnd().length;
        let start = trimStart + Number(line[trimStart] === '|');
        let escaped = false;
        const add = end => {
            const raw = line.slice(start,end);
            fields.push({start:start + raw.length - raw.trimStart().length, value:raw.trim()});
            start = end + 1;
        };
        for (let index = start; index < limit; index++) {
            const char = line[index];
            if (char === '|' && !escaped) {
                add(index);
            }
            escaped = char === '\\' && !escaped;
        }
        if (start < limit) add(limit);
        return fields;
    }

    function splitRow(line) {
        return rowFields(line).map(field => field.value.replaceAll('\\|','|'));
    }

    function tableText(rows, alignments) {
        const row = values => '| ' + values.map(value => String(value).trim().replaceAll('|', '\\|')).join(' | ') + ' |';
        return [row(rows[0]), row(alignments), ...rows.slice(1).map(row)].join('\n');
    }

    function editTable([from, to]) {
        const align = splitRow(lines[from + 1]);
        const rows = [lines[from], ...lines.slice(from + 2, to)].map(line => {
            const cells = splitRow(line);
            return align.map((_, index) => cells[index] ?? '');
        });
        window.NoteGrid.open(rows, align, (next, alignment) => {
            const start = from === 0 ? 0 : lines.slice(0, from).join('\n').length + 1;
            const end = lines.slice(0, to).join('\n').length;
            edit(start, end, tableText(next, alignment));
            changeMode('preview');
        });
    }

    function insertTable() {
        window.NoteGrid.open([['Столбец 1','Столбец 2','Столбец 3'],['','',''],['','','']], ['---','---','---'], (rows, alignment) => {
            const {value} = source;
            const start = mode === 'preview' ? value.length : source.selectionStart;
            const end = mode === 'preview' ? start : source.selectionEnd;
            const before = value.slice(0,start);
            const after = value.slice(end);
            edit(start, end, (before && !before.endsWith('\n\n') ? before.endsWith('\n') ? '\n' : '\n\n' : '')
                + tableText(rows, alignment) + (after.startsWith('\n\n') ? '' : after.startsWith('\n') ? '\n' : '\n\n'));
            changeMode('preview');
        });
    }

    source.addEventListener('input', () => changed());
    source.addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !event.ctrlKey && !event.metaKey) {
            const {selectionStart:start, selectionEnd:end, value} = source;
            const first = start === 0 ? 0 : value.lastIndexOf('\n', start - 1) + 1;
            const list = value.slice(first, start).match(/^( *)([-+*]|\d+[.)])\s+(\[[ xX]\]\s+)?(.*)$/);
            if (start === end && list && (start === value.length || value[start] === '\n')) {
                const line = value.slice(0, first).split('\n').length - 1;
                const insideCode = parser.parse(value, {}).some(token => token.type === 'fence' && token.map
                    && token.map[0] <= line && token.map[1] > line);
                if (!insideCode) {
                    event.preventDefault();
                    const [, indent, marker, task, body] = list;
                    const next = /^\d/.test(marker) ? `${Number.parseInt(marker, 10) + 1}${marker.at(-1)}` : marker;
                    if (body.trim()) edit(start, end, `\n${indent}${next} ${task ? '[ ] ' : ''}`);
                    else edit(first, end, '');
                }
            }
            return;
        }
        if (!(event.ctrlKey || event.metaKey)) return;
        const action = {b:'bold', i:'italic', k:'link'}[event.key.toLowerCase()];
        if (action) { event.preventDefault(); format(action); }
    });
    tools.addEventListener('click', event => {
        const button = event.target.closest('[data-md]');
        if (editable && button) format(button.dataset.md);
    });
    modes.forEach(button => button.addEventListener('click', () => changeMode(button.dataset.mdMode)));
    document.getElementById('markdownAddTable').addEventListener('click', insertTable);

    window.NoteMarkdown = {
        prefix: PREFIX,
        findCellTask,
        setDocument(content, key, canEdit, onChange) {
            editable = canEdit;
            changed = onChange;
            const next = content.startsWith(PREFIX) ? content.slice(PREFIX.length) : content;
            source.value = next;
            source.readOnly = !editable;
            root.hidden = false;
            changeMode(key === activeNote ? mode : next.trim() ? 'preview' : 'source');
            activeNote = key;
        },
        serialize: () => PREFIX + source.value,
        hide() { root.hidden = true; activeNote = ''; }
    };
})();
