/* ShareLAN adapter: retries stay until acted on, plain messages expire in 3s. */
(() => {
    const clear=()=>ProjectNotice.clear('share');
    window.ShareNotice={clear,show(message,error=false,action=null) {
        return ProjectNotice.show(message,{key:'share',kind:error?'error':'status',
            actions:action?[{label:'Повторить',run:action}]:[]});
    }};
    document.addEventListener('share:session-notice',clear);
})();
