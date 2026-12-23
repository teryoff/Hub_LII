(function () {
    "use strict";

    // После отклонения кандидата снова выбираем из всего списка.
    // Между группами отдаём управление интерфейсу, чтобы медиатека с одними дизлайками его не подвесила.
    async function select(files, dislikes, {random = Math.random,
        cancelled = () => false, yieldTurn = () => new Promise(resolve => setTimeout(resolve, 0))} = {}) {
        if (!files.length) return -1;
        let attempts = 0;
        while (!cancelled()) {
            const index = Math.floor(random() * files.length);
            if (!dislikes.has(files[index]) || Math.floor(random() * 10) + 1 === 1) return index;
            if (++attempts % 64 === 0) await yieldTurn();
        }
        return -1;
    }

    function createHistory(limit = 150) {
        const entries = [];
        let cursor = -1;
        let nextId = 0;

        function append(file) {
            entries.splice(cursor + 1);
            entries.push({file, id: ++nextId});
            if (entries.length > limit) entries.shift();
            cursor = entries.length - 1;
            return entries[cursor];
        }

        function restore(file, id) {
            const index = entries.findIndex(entry => entry.id === id && entry.file === file);
            if (index >= 0) {
                cursor = index;
                return entries[cursor];
            }
            return entries[cursor]?.file === file ? entries[cursor] : append(file);
        }

        function canMove(direction) {
            return cursor + direction >= 0 && cursor + direction < entries.length;
        }

        function move(direction) {
            if (!canMove(direction)) return null;
            cursor += direction;
            return entries[cursor];
        }

        return {append, restore, canMove, move, current: () => entries[cursor]};
    }

    window.TTFeedSelection = {select, createHistory};
})();
