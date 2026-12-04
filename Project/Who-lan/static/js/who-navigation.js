"use strict";

window.createWhoNavigation = ({onChange}) => {
    const networks=document.getElementById('networkNav');
    const sections=document.getElementById('deviceNav');
    const sidebar=document.getElementById('whoSidebar');
    const toggle=document.getElementById('whoMenuToggle');
    const backdrop=document.getElementById('whoSidebarBackdrop');
    const input=document.getElementById('whoSearch');
    const clear=document.getElementById('whoSearchClear');
    const categories=[['registered','Учтённые'],['unregistered','Неучтённые'],['deleted','Удалённые']];
    const icons={
        registered:'<path d="m5 12 4 4L19 6"/>',
        unregistered:'<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 3v18M12 7h4"/>',
        deleted:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>'
    };
    let view='',query='',ranges=[];
    function close() {
        document.body.classList.remove('who-sidebar-open');
        toggle.setAttribute('aria-expanded','false');
    }
    function select(value) {
        view=value;paint();onChange();close();
    }
    function button(value,label) {
        const node=document.createElement('button');node.type='button';node.className='who-nav-item';
        node.dataset.view=value;node.title='Открыть раздел: '+label;
        const dot=document.createElement('span');dot.className=icons[value]?'who-nav-icon':'who-nav-dot';dot.setAttribute('aria-hidden','true');
        if(icons[value])dot.innerHTML='<svg viewBox="0 0 24 24">'+icons[value]+'</svg>';
        const text=document.createElement('span');text.className='who-nav-label';text.textContent=label;
        const count=document.createElement('span');count.className='who-nav-count';count.textContent='0';
        node.append(dot,text,count);node.addEventListener('click',()=>select(value));return node;
    }
    function paint() {
        sidebar.querySelectorAll('.who-nav-item').forEach(node=>{
            const active=node.dataset.view===view;
            node.classList.toggle('active',active);node.setAttribute('aria-pressed',String(active));
        });
    }
    categories.forEach(([value,label])=>sections.append(button(value,label)));
    toggle.addEventListener('click',()=>{
        const open=document.body.classList.toggle('who-sidebar-open');
        toggle.setAttribute('aria-expanded',String(open));
    });
    backdrop.addEventListener('click',close);
    document.addEventListener('keydown',event=>{if(event.key==='Escape')close();});
    window.addEventListener('resize',()=>{if(innerWidth>700)close();});
    function search() {
        query=input.value.trim();clear.hidden=!input.value;onChange();
    }
    input.addEventListener('input',search);
    input.addEventListener('keydown',event=>{
        if(event.key==='Enter'){event.preventDefault();search();close();}
        if(event.key==='Escape'&&input.value){event.preventDefault();input.value='';search();}
    });
    clear.addEventListener('click',()=>{input.value='';search();input.focus();});
    return {
        current:()=>({view,query}),
        selectNetwork(subnet) {
            query='';input.value='';clear.hidden=true;
            select('network:'+subnet);
        },
        setCounts(counts) {
            sidebar.querySelectorAll('.who-nav-item').forEach(node=>{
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
                    networks.append(button('network:'+subnet,duplicate?label+' · '+subnet:label));
                }
            }
            if(!view||(view.startsWith('network:')&&!ranges.includes(view.slice(8))))view=ranges.length?'network:'+ranges[0]:'registered';
            paint();
        }
    };
};
