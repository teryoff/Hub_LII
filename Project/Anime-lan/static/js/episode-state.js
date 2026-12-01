(function (root, factory) {
    "use strict";

    const api = factory();

    if (typeof module === "object" && module.exports) {
        module.exports = api;
    }

    if (root) {
        root.VideoEpisodeState = api;
    }
})(typeof window !== "undefined" ? window : null, function () {
    "use strict";

    function folderLocalSeriesNumber(index) {
        const numericIndex = Number(index);
        if (!Number.isInteger(numericIndex) || numericIndex < 0) return "";
        return String(numericIndex + 1);
    }

    function buildCurrentFolderEpisodes(items, folder) {
        return Array.from(items || []).map((item, index) => ({
            ...item,
            folder: item.folder || folder,
            localIndex: index,
            seriesNumber: folderLocalSeriesNumber(index)
        }));
    }

    return {
        buildCurrentFolderEpisodes,
        folderLocalSeriesNumber
    };
});
