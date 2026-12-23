(() => {
    'use strict';

    const dialog = document.getElementById('gridDialog');
    const table = document.getElementById('gridEditor');
    const position = document.getElementById('gridPosition');
    const actions = [...dialog.querySelectorAll('[data-grid-action]')];
    const MAX_ROWS = 100;
    const MAX_COLS = 30;
    let rows = [];
    let alignments = [];
    let cells = [];
    let selected = [];
    let cursor = [0, 0];
    let anchor = cursor;
    let apply = null;

    function colName(index) {
        return index < 26 ? String.fromCharCode(65 + index) : `A${colName(index - 26)}`;
    }

    function bounds() {
        const [row, col] = cursor;
        return [Math.min(anchor[0], row), Math.max(anchor[0], row), Math.min(anchor[1], col), Math.max(anchor[1], col)];
    }

    function select(row, col, extend = false, focus = false) {
        cursor = [Math.max(0, Math.min(row, rows.length - 1)), Math.max(0, Math.min(col, rows[0].length - 1))];
        if (!extend) anchor = cursor;
        for (const cell of selected) cell.classList.remove('grid-selected');
        selected = [];
        const [top, bottom, left, right] = bounds();
        for (let r = top; r <= bottom; r++) {
            for (let c = left; c <= right; c++) {
                const td = cells[r][c].parentElement;
                td.classList.add('grid-selected');
                selected.push(td);
            }
        }
        const label = `${colName(left)}${top + 1}`;
        position.value = top === bottom && left === right ? label : `${label}:${colName(right)}${bottom + 1}`;
        if (focus) {
            const input = cells[cursor[0]][cursor[1]];
            input.focus();
            input.select();
        }
    }

    function render() {
        const columns = rows[0].length;
        table.style.setProperty('--grid-columns', columns);
        const colGroup = document.createElement('colgroup');
        const indexColumn = document.createElement('col');
        indexColumn.className = 'grid-row-index';
        colGroup.append(indexColumn);
        for (let col = 0; col < columns; col++) colGroup.append(document.createElement('col'));
        const head = document.createElement('thead');
        const labels = head.insertRow();
        labels.append(document.createElement('th'));
        for (let col = 0; col < columns; col++) {
            const label = document.createElement('th');
            label.scope = 'col';
            label.textContent = colName(col);
            labels.append(label);
        }
        const body = document.createElement('tbody');
        cells = rows.map((row, y) => {
            const tr = body.insertRow();
            const label = document.createElement('th');
            label.scope = 'row';
            label.textContent = y + 1;
            tr.append(label);
            return row.map((value, x) => {
                const field = document.createElement('input');
                field.type = 'text';
                field.value = value;
                field.spellcheck = false;
                field.setAttribute('aria-label', `${colName(x)}${y + 1}`);
                field.addEventListener('focus', () => {
                    if (cursor[0] !== y || cursor[1] !== x) select(y, x);
                });
                field.addEventListener('pointerdown', event => {
                    if (event.shiftKey) event.preventDefault();
                    select(y, x, event.shiftKey, event.shiftKey);
                });
                field.addEventListener('input', () => { rows[y][x] = field.value; });
                tr.insertCell().append(field);
                return field;
            });
        });
        table.replaceChildren(colGroup, head, body);
        actions[0].disabled = rows.length >= MAX_ROWS;
        actions[1].disabled = columns >= MAX_COLS;
        actions[2].disabled = rows.length <= 1;
        actions[3].disabled = columns <= 1;
        select(...cursor, false, dialog.open);
    }

    function resize(action) {
        const [row, col] = cursor;
        switch (action) {
        case 'row-add': rows.splice(row + 1, 0, Array(rows[0].length).fill('')); cursor = [row + 1, col]; break;
        case 'col-add': rows.forEach(values => values.splice(col + 1, 0, '')); alignments.splice(col + 1, 0, '---'); cursor = [row, col + 1]; break;
        case 'row-remove': rows.splice(row, 1); break;
        case 'col-remove': rows.forEach(values => values.splice(col, 1)); alignments.splice(col, 1); break;
        }
        render();
    }

    function arrowKey(event) {
        const [row, col] = cursor;
        const field = event.target;
        const collapsed = field.selectionStart === field.selectionEnd;
        switch (event.key) {
        case 'Enter': return [row + (event.shiftKey ? -1 : 1), col, false];
        case 'Tab': {
            const width = rows[0].length;
            const index = row * width + col + (event.shiftKey ? -1 : 1);
            if (index >= 0 && index < rows.length * width) return [Math.floor(index / width), index % width, false];
            return null;
        }
        case 'ArrowUp': return [row - 1, col, event.shiftKey];
        case 'ArrowDown': return [row + 1, col, event.shiftKey];
        case 'ArrowLeft': return event.shiftKey || collapsed && field.selectionStart === 0 ? [row, col - 1, event.shiftKey] : null;
        case 'ArrowRight': return event.shiftKey || collapsed && field.selectionEnd === field.value.length ? [row, col + 1, event.shiftKey] : null;
        default: return null;
        }
    }

    table.addEventListener('keydown', event => {
        if (!(event.target instanceof HTMLInputElement) || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
        if (event.key === 'Delete' && selected.length > 1) {
            event.preventDefault();
            const [top, bottom, left, right] = bounds();
            for (let r = top; r <= bottom; r++) {
                for (let c = left; c <= right; c++) rows[r][c] = cells[r][c].value = '';
            }
            return;
        }
        const next = arrowKey(event);
        if (!next) return;
        event.preventDefault();
        select(...next, true);
    });

    table.addEventListener('copy', event => {
        if (selected.length <= 1) return;
        const [top, bottom, left, right] = bounds();
        event.clipboardData.setData('text/plain', rows.slice(top, bottom + 1).map(row => row.slice(left, right + 1).join('\t')).join('\n'));
        event.preventDefault();
    });

    table.addEventListener('paste', event => {
        const text = event.clipboardData.getData('text/plain').replace(/\r\n?/g, '\n').replace(/\n$/, '');
        if (!/[\t\n]/.test(text)) return;
        event.preventDefault();
        const [top, , left] = bounds();
        const pasted = text.split('\n', MAX_ROWS + 1).map(row => row.split('\t', MAX_COLS + 1));
        const width = Math.max(rows[0].length, left + Math.max(...pasted.map(row => row.length)));
        const height = Math.max(rows.length, top + pasted.length);
        if (width > MAX_COLS || height > MAX_ROWS) {
            ProjectNotice.error('Таблица не помещается в сетку 100 × 30', {key:'note-grid-size'});
            return;
        }
        while (rows.length < height) rows.push([]);
        rows.forEach(row => { while (row.length < width) row.push(''); });
        while (alignments.length < width) alignments.push('---');
        pasted.forEach((row, r) => row.forEach((value, c) => { rows[top + r][left + c] = value; }));
        cursor = [top, left];
        render();
    });

    actions.forEach(button => button.addEventListener('click', () => resize(button.dataset.gridAction)));
    document.getElementById('gridTask').addEventListener('click', () => {
        const [row, col] = cursor;
        const value = rows[row][col];
        if (!window.NoteMarkdown.findCellTask(value)) {
            rows[row][col] = cells[row][col].value = value ? `${value} - [ ]` : '[ ]';
        }
        select(row, col, false, true);
    });
    document.getElementById('gridClose').addEventListener('click', () => dialog.close());
    document.getElementById('gridApply').addEventListener('click', () => {
        apply(rows, alignments);
        dialog.close();
    });
    dialog.addEventListener('close', () => { if (!dialog.open) apply = null; });
    dialog.addEventListener('keydown', event => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
            event.preventDefault();
            event.stopPropagation();
            document.getElementById('gridApply').click();
        }
    });

    window.NoteGrid = {
        open(values, alignment, onApply) {
            if (values.length > MAX_ROWS || alignment.length > MAX_COLS) {
                ProjectNotice.error('Для таблиц больше 100 × 30 используйте Markdown', {key:'note-grid-size'});
                return;
            }
            rows = values.map(row => row.slice());
            alignments = alignment.slice();
            cursor = [0, 0];
            apply = onApply;
            render();
            dialog.showModal();
            select(0, 0, false, true);
        }
    };
})();
