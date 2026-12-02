/* Только поле боковой панели. Запросами каталога и навигацией управляет плеер. */
(() => {
    "use strict";
    window.createVideoCatalogSearch = ({onSearch, onClear}) => {
        const input = document.getElementById("catalogSearchInput");
        const clear = document.getElementById("catalogSearchClear");
        let timer = null;
        const cancel = () => { clearTimeout(timer); timer = null; };
        const submit = () => {
            cancel();
            const query = input.value.trim();
            clear.hidden = !input.value;
            if (query) onSearch(query);
            else onClear();
        };
        input.addEventListener("input", () => {
            cancel();
            clear.hidden = !input.value;
            timer = setTimeout(submit, 200);
        });
        input.addEventListener("keydown", event => {
            if (event.isComposing) return;
            if (event.key === "Enter") { event.preventDefault(); submit(); }
            if (event.key === "Escape") { event.preventDefault(); input.value = ""; submit(); }
        });
        clear.addEventListener("click", () => { input.value = ""; submit(); input.focus(); });
        return {
            setQuery(query) { cancel(); input.value = query; clear.hidden = !query; },
            reset() { cancel(); input.value = ""; clear.hidden = true; }
        };
    };
})();
