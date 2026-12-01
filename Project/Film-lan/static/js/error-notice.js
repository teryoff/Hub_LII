/* Independent service adapter for the project notice policy. */
(() => {
    window.VideoErrorNotice = {
        show(owner,message,options={}) {
            const node = ProjectNotice.show(message,{key:'video-'+owner,
                actions:options.href?[{label:options.label || 'Открыть',href:options.href,newTab:!options.download}]:[]});
            if (options.download) node?.querySelector('a.notice-action')?.setAttribute('download','');
            return node;
        },
        clear(owner) { ProjectNotice.clear('video-'+owner); }
    };
})();
