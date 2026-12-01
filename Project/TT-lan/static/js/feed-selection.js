(function () {
    "use strict";

    // Each rejected candidate starts a fresh draw from the entire pool.
    // Yield between batches so even an all-disliked library cannot freeze UI.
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

    window.TTFeedSelection = {select};
})();
