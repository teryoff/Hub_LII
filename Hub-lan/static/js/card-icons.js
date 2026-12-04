const CARD_ICON_FILES = {
    infolan: "info.png",
    camlan: "cam.png",
    wholan: "who.png",
    musiclan: "musik.png",
    sharelan: "share.png",
    notelan: "note.png",
    animelan: "anime.png",
    youtubelan: "yt.png",
    filmlan: "film.png",
    ttlan: "TT.png",
    drivelan: "drive.png",
    homelan: "home.png",
    zimlan: "zim.png",
    boardlan: "board.png",
    photolan: "photo.png",
    chatlan: "chat.png"
};

function renderServiceCardIcon(container, site, allowBots = false) {
    const id = String(site.id || "").trim().toLowerCase();
    const label = String(site.name || site.title || site.id || "SERVICE").trim().slice(0, 2).toUpperCase();
    const useBotIcon = allowBots && String(site.category || "").trim().toUpperCase() === "BOTS";
    const file = Object.hasOwn(CARD_ICON_FILES, id) ? CARD_ICON_FILES[id] : useBotIcon ? "bots.png" : "";
    const source = site.icon_url || (file && "/static/img/" + encodeURIComponent(file));
    if (!source) {
        container.textContent = label;
        return;
    }

    const image = new Image(44, 44);
    image.alt = "";
    image.loading = "lazy";
    image.decoding = "async";
    image.addEventListener("error", () => {
        if (image.parentNode === container) container.textContent = label;
    }, {once: true});
    container.replaceChildren(image);
    image.src = source;
}
