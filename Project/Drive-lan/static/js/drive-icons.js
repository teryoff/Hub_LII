const ICON_ROOT = "/static/icons/windows";
const FILE_IMAGES = new Set(["image", "video", "audio", "pdf", "html", "text"]);
const FILE_EXTENSIONS = Object.entries({
    archive: "7z bz2 gz rar tar tgz xz zip zst cab",
    document: "doc docx docm epub odt rtf",
    spreadsheet: "csv ods tsv xls xlsm xlsx",
    presentation: "odp ppt pptm pptx",
    application: "com exe jar",
    installer: "appx msi msix",
    script: "ps1 psm1 psd1",
    batch: "bat cmd",
    disc: "iso img vhd vhdx vmdk",
});
const IMAGE_BY_EXTENSION = new Map(
    FILE_EXTENSIONS.flatMap(([kind, names]) => names.split(" ").map(name => ["." + name, kind])),
);

export function fileIcon(entry) {
    const type = IMAGE_BY_EXTENSION.get(entry.extension?.toLowerCase()) ||
        (FILE_IMAGES.has(entry.kind) ? entry.kind : "file");
    const kind = entry.isRoot ? "drive" : entry.is_dir ? "folder" : type;
    const image = document.createElement("img");
    image.className = "file-icon";
    image.src = `${ICON_ROOT}/${kind}.png`;
    image.width = image.height = 24;
    image.alt = "";
    image.draggable = false;
    return image;
}
