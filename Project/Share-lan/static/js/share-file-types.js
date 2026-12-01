(() => {
    'use strict';
    const kinds = [
        ['image', 'ИЗОБРАЖЕНИЕ', 2, 'png jpg jpeg jfif gif webp bmp svg tif tiff ico avif heic heif'],
        ['audio', 'АУДИО', 3, 'mp3 wav flac aac ogg oga opus m4a wma aif aiff alac mid midi amr'],
        ['video', 'ВИДЕО', 4, 'mp4 mkv avi webm mov m4v mpeg mpg wmv ts m2ts mts 3gp flv'],
        ['archive', 'АРХИВ', 6, 'zip rar 7z tar gz bz2 xz zst tgz tbz tbz2 txz cab lz lzma lz4'],
        ['pdf', 'ДОКУМЕНТ', 1, 'pdf'],
        ['html', 'HTML', 1, 'html htm'],
        ['document', 'ДОКУМЕНТ', 1, 'doc docx docm odt rtf'],
        ['spreadsheet', 'ТАБЛИЦА', 1, 'xls xlsx xlsm xlsb ods csv tsv'],
        ['presentation', 'ПРЕЗЕНТАЦИЯ', 1, 'ppt pptx pptm pps ppsx odp'],
        ['application', 'ПРИЛОЖЕНИЕ', 0, 'exe com scr'],
        ['installer', 'УСТАНОВЩИК', 0, 'msi msix appx msixbundle appxbundle'],
        ['disc', 'ОБРАЗ ДИСКА', 6, 'iso img vhd vhdx vmdk vdi'],
        ['script', 'СКРИПТ', 1, 'ps1 psm1 psd1'],
        ['batch', 'СКРИПТ', 1, 'bat cmd'],
        ['text', 'ТЕКСТ', 1, 'txt md log ini cfg conf config json jsonl yaml yml toml xml sql py js jsx tsx css scss sh c h cpp hpp cs java rs go lua']
    ];
    const extensions = new Map();
    for (const [icon, label, category, names] of kinds) {
        for (const name of names.split(' ')) extensions.set(name, {icon:icon + '.png', label, category});
    }
    window.ShareFileTypes = {
        describe(file) {
            if (file.is_dir) return {icon:'folder.png', type:'ПАПКА · ZIP ПРИ СКАЧИВАНИИ', category:5};
            const name = String(file.name || '');
            const extension = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
            const kind = extensions.get(extension);
            const suffix = extension.toUpperCase();
            return kind
                ? {icon:kind.icon, type:kind.label + ' · ' + suffix, category:kind.category}
                : {icon:'file.png', type:suffix ? 'ФАЙЛ · ' + suffix : 'ФАЙЛ', category:0};
        }
    };
})();
