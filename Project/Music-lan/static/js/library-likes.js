(function(){
    "use strict";

    function shortcutKey(type,id){
        return `${String(type || "").toLowerCase()}\u0000${String(id || "").toLowerCase()}`;
    }

    class LibraryLikesStore{
        constructor(fetchRequest = window.fetch.bind(window)){
            this.fetchRequest = fetchRequest;
            this.shortcuts = [];
            this.loading = null;
            this.loaded = false;
        }

        apply(shortcuts){
            this.shortcuts = Array.isArray(shortcuts)
                ? shortcuts.map(item => ({...item}))
                : [];
            this.loaded = true;
            return this.list();
        }

        list(){
            return this.shortcuts.map(item => ({...item}));
        }

        has(type,id){
            const key = shortcutKey(type,id);
            return this.shortcuts.some(
                item => shortcutKey(item.type,item.id) === key
            );
        }

        async load(){
            if(this.loaded){
                return this.list();
            }
            if(this.loading){
                return this.loading;
            }

            this.loading = this.fetchRequest("/api/likes",{cache:"no-store"})
                .then(async response => {
                    if(!response.ok){
                        throw new Error(`HTTP ${response.status}`);
                    }
                    const payload = await response.json();
                    return this.apply(payload.shortcuts);
                })
                .finally(() => {
                    this.loading = null;
                });
            return this.loading;
        }

        async setShortcut(shortcut,liked){
            const response = await this.fetchRequest(
                "/api/likes/shortcuts",
                {
                    method:"POST",
                    headers:{"Content-Type":"application/json"},
                    body:JSON.stringify({
                        type:shortcut.type,
                        id:shortcut.id,
                        name:shortcut.name,
                        liked:liked === true
                    })
                }
            );
            if(!response.ok){
                throw new Error(`HTTP ${response.status}`);
            }
            const payload = await response.json();
            return this.apply(payload.shortcuts);
        }
    }

    function stopControlEvent(event){
        event?.preventDefault?.();
        event?.stopPropagation?.();
    }

    window.MusicLibraryLikes = {
        LibraryLikesStore,
        shortcutKey,
        stopControlEvent
    };
})();
