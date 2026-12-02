/* Уведомления ShareLAN: повтор остаётся до действия, обычные сообщения скрываются через 3 секунды. */
(() => {
    const clear=()=>ProjectNotice.clear('share');
    window.ShareNotice={clear,show(message,error=false,action=null) {
        return ProjectNotice.show(message,{key:'share',kind:error?'error':'status',
            actions:action?[{label:'Повторить',run:action}]:[]});
    }};
    document.addEventListener('share:session-notice',clear);
})();
