/* Подключение общих уведомлений об ошибках архивов для читалки ZIM. */
(() => {
    window.ZimNotice={
        show(owner,message) { return ProjectNotice.error(message,{key:'zim-'+owner,passive:true}); },
        clear(owner) { ProjectNotice.clear('zim-'+owner); },
        clearAll() { ProjectNotice.clearAll(); }
    };
    for (const [index,entry] of [...document.querySelectorAll('#zimInitialErrors span')].entries()) ZimNotice.show('initial-'+index,entry.textContent);
    document.getElementById('zimInitialErrors')?.remove();
})();
