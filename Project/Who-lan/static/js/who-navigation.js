"use strict";

window.createWhoNavigation = ({onChange}) => {
    const networks=document.getElementById('networkNav');
    const sections=document.getElementById('deviceNav');
    const monitor=document.getElementById('netlanNav');
    const sidebar=document.getElementById('whoSidebar');
    const toggle=document.getElementById('whoMenuToggle');
    const backdrop=document.getElementById('whoSidebarBackdrop');
    const input=document.getElementById('whoSearch');
    const clear=document.getElementById('whoSearchClear');
    const categories=[['registered','Учтённые'],['unregistered','Неучтённые'],['deleted','Удалённые']];
    const icons={
        registered:'<path d="m5 12 4 4L19 6"/>',
        unregistered:'<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 3v18M12 7h4"/>',
        deleted:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
        netlan:'<path d="M3 12h4l3-7 4 14 3-7h4"/>'
    };
    let view='',query='',ranges=[];
    let resourceItems=[];
    let overviewCount=null;
    const defaultView=()=>ranges.length?'network:'+ranges[0]:'registered';
    const monitorView=(id='')=>id ? 'netlan:'+id : 'netlan';
    const isMonitor=value=>value==='netlan'||value.startsWith('netlan:');
    function urlForView(value, search='') {
        const [type,id]=value.split(':');
        const params=new URLSearchParams({view:type});
        if(type==='netlan'&&id)params.set('resource',id);
        if(type==='network')params.set('subnet',id);
        if(search)params.set('q',search);
        return '/?'+params;
    }
    function readLocation() {
        const params=new URLSearchParams(location.search);
        const section=params.get('view'),subnet=params.get('subnet');
        if(section==='netlan'&&monitor)view=monitorView(params.get('resource'));
        else if(section==='network'&&subnet)view='network:'+subnet;
        else if(categories.some(([value])=>value===section))view=section;
        else view='';
        query=isMonitor(view)?'':(params.get('q')||'').slice(0,200).trim();
        input.value=query;
        clear.hidden=!query;
    }
    function updateUrl(replace=false) {
        const url=urlForView(view||defaultView(),query);
        if(url===location.pathname+location.search)return;
        if(replace)history.replaceState(null,'',url);
        else history.pushState(null,'',url);
    }
    function close() {
        document.body.classList.remove('who-sidebar-open');
        toggle.setAttribute('aria-expanded','false');
    }
    function select(value,replace=false) {
        query=''; input.value=''; clear.hidden=true;
        view=value;updateUrl(replace);paint();onChange();close();
    }
    function bindLink(node,value) {
        node.href=urlForView(value);
        node.addEventListener('click',event=>{
            if(event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
            event.preventDefault();
            select(value);
        });
    }
    function link(value,label,countText='0') {
        const node=document.createElement('a');node.className='who-nav-item';
        node.dataset.view=value;node.title='Открыть раздел: '+label;
        const dot=document.createElement('span');dot.className=icons[value]?'who-nav-icon':'who-nav-dot';dot.setAttribute('aria-hidden','true');
        if(icons[value])dot.innerHTML='<svg viewBox="0 0 24 24">'+icons[value]+'</svg>';
        const text=document.createElement('span');text.className='who-nav-label';text.textContent=label;
        node.append(dot,text);
        if(countText!==null) {
            const count=document.createElement('span');count.className='who-nav-count';count.textContent=countText;
            node.append(count);
        }
        bindLink(node,value);
        return node;
    }
    function paint() {
        sidebar.querySelectorAll('.who-nav-item').forEach(node=>{
            const active=node.dataset.view===view;
            node.classList.toggle('active',active);
            if(active)node.setAttribute('aria-current','page');
            else node.removeAttribute('aria-current');
        });
    }
    readLocation();
    categories.forEach(([value,label])=>sections.append(link(value,label)));
    if(monitor) {
        const node=link('netlan','Ресурсы','');
        overviewCount=node.querySelector('.who-nav-count');
        sections.append(node);
    }
    paint();
    window.addEventListener('popstate',()=>{
        readLocation();
        if(!view)view=defaultView();
        paint();onChange();close();
    });
    toggle.addEventListener('click',()=>{
        const open=document.body.classList.toggle('who-sidebar-open');
        toggle.setAttribute('aria-expanded',String(open));
    });
    backdrop.addEventListener('click',close);
    document.addEventListener('keydown',event=>{if(event.key==='Escape')close();});
    window.addEventListener('resize',()=>{if(innerWidth>700)close();});
    function search() {
        const leavingMonitor=isMonitor(view);
        if(leavingMonitor) {
            view=defaultView();
            paint();
        }
        query=input.value.trim();clear.hidden=!input.value;
        updateUrl(!leavingMonitor);onChange();
    }
    input.addEventListener('input',search);
    input.addEventListener('keydown',event=>{
        if(event.key==='Enter'){event.preventDefault();search();close();}
        if(event.key==='Escape'&&input.value){event.preventDefault();input.value='';search();}
    });
    clear.addEventListener('click',()=>{input.value='';search();input.focus();});
    return {
        current:()=>({view,query}),
        selectMonitor:(id='',replace=false)=>select(monitorView(id),replace),
        bindMonitorLink:(node,id='')=>bindLink(node,monitorView(id)),
        setMonitorResources(rows) {
            if(!monitor)return;
            const items=rows.map(({id,name})=>[id,name]);
            overviewCount.textContent=items.length;
            if(JSON.stringify(items)===JSON.stringify(resourceItems))return;
            resourceItems=items;
            monitor.replaceChildren(...items.map(([id,name])=>link(monitorView(id),name,null)));
            paint();
        },
        selectNetwork(subnet) {
            select('network:'+subnet);
        },
        setCounts(counts) {
            sidebar.querySelectorAll('#deviceNav .who-nav-item:not([data-view="netlan"]),#networkNav .who-nav-item').forEach(node=>{
                const value=node.dataset.view;
                node.querySelector('.who-nav-count').textContent=value.startsWith('network:')
                    ? counts.networks[value.slice(8)]||0 : counts[value]||0;
            });
        },
        setNetworks(values) {
            if(JSON.stringify(values)!==JSON.stringify(ranges)) {
                ranges=[...values];networks.replaceChildren();
                for(const subnet of ranges) {
                    const label='LOCAL '+subnet.split('.').at(-1);
                    const duplicate=ranges.filter(value=>value.split('.').at(-1)===subnet.split('.').at(-1)).length>1;
                    networks.append(link('network:'+subnet,duplicate?label+' · '+subnet:label));
                }
            }
            if(!view)view=defaultView();
            paint();
        }
    };
};
