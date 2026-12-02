/* Буфер обмена использует ту же авторизованную загрузку и квоту, что выбор и перетаскивание файлов. */
(() => {
    'use strict';
    window.ShareClipboard = {
        init({canUpload, blocked, upload}) {
            document.addEventListener('paste', event => {
                if (event.defaultPrevented || !canUpload || blocked()) return;
                if (event.target.isContentEditable || event.target.closest?.(
                    'input,textarea,select,[contenteditable]:not([contenteditable="false"])')) return;
                const clipboard = event.clipboardData;
                if (!clipboard) return;
                const files = Array.from(clipboard.items || [])
                    .filter(item => item.kind === 'file')
                    .map(item => item.getAsFile()).filter(Boolean);
                if (!files.length) files.push(...Array.from(clipboard.files || []));
                if (files.length) {
                    event.preventDefault();
                    upload(files);
                    return;
                }
                const text = clipboard.getData('text/plain');
                if (!text.trim()) return;
                event.preventDefault();
                upload([new File([text], 'скопированный текст.txt', {
                    type: 'text/plain;charset=utf-8'
                })], {clipboardText: true});
            });
        }
    };
})();
