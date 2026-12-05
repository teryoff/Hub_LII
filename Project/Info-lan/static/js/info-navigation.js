(() => {
    'use strict';
    const nav=document.getElementById('infoNav');
    const clientNav=document.getElementById('infoClientNav'),clientGroup=document.getElementById('infoClientGroup');
    const toggle=document.getElementById('infoMenuToggle'),input=document.getElementById('infoSearch');
    const clear=document.getElementById('infoSearchClear'),title=document.getElementById('infoViewTitle');
    const homeCrumb=document.getElementById('infoHomeCrumb'),searchCrumb=document.getElementById('infoSearchCrumb');
    const searchSeparator=document.getElementById('infoSearchSeparator');
    const results=document.getElementById('infoResults'),empty=document.getElementById('infoEmpty');
    const wake=document.getElementById('wakeSection'),clients=document.getElementById('clientsSection');
    const clientGrid=document.getElementById('clientGrid'),nodes=document.getElementById('nodesStats');
    const tileTemplate=document.getElementById('clientTileTemplate');
    const disks=document.getElementById('disksSection');
    const ready={wake:false,clients:false,disks:false};
    const icons={
        wake:'<path d="M12 3v9M6.3 5.8a9 9 0 1 0 11.4 0"/>',
        server:'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.01M7 17.5h.01M11 6.5h6M11 17.5h6"/>',
        clients:'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
        disks:'<rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="4"/><path d="m12 10 5 5M8 18h.01M16 18h.01"/>',
        search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>'
    };
    const labels={wake:'Включение',server:'Сервер',clients:'Клиенты',disks:'Диски'};
    const clientStatuses={online:'В сети',afk:'AFK',offline:'Не в сети'};
    const isServer=host=>host.toUpperCase()==='SERVER';
    let view='',query='',clientHost='',clientName='';
    const symbol=name=>'<svg viewBox="0 0 24 24" aria-hidden="true">'+icons[name]+'</svg>';
    function close() {document.body.classList.remove('info-sidebar-open');toggle.setAttribute('aria-expanded','false');}
    function viewUrl(value,host='') {
        const url=new URL(location.href);
        url.searchParams.delete('view');
        url.searchParams.delete('client');
        url.searchParams.delete('q');
        if(value==='client')url.searchParams.set('client',host);
        else url.searchParams.set('view',value);
        return url.pathname+url.search+url.hash;
    }
    function select(value,host='',updateHistory=true,search='') {
        if(updateHistory){
            const url=viewUrl(value,host);
            if(url!==location.pathname+location.search+location.hash)history.pushState(null,'',url);
        }
        view=value;clientHost=host;clientName='';query=search;input.value=search;clear.hidden=!search;
        results.scrollTop=0;refresh();close();
    }
    function readLocation() {
        const params=new URLSearchParams(location.search),host=params.get('client');
        const search=(params.get('q')||'').trim();
        if(host&&!isServer(host)){
            select('client',host,false,search);
            return;
        }
        const section=params.get('view');
        select(Object.hasOwn(labels,section)?section:'','',false,search);
    }
    function bindViewLink(link,value,host='') {
        link.addEventListener('click',event=>{
            if(event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
            event.preventDefault();
            select(value,host);
            if(value==='client')title.focus({preventScroll:true});
        });
    }
    function syncClientLinks(container,cards,updateLink) {
        const existing=new Map([...container.children].map(link=>[link.dataset.clientHost,link]));
        cards.forEach((card,index)=>{
            const host=card.dataset.hostname,name=card.dataset.displayName||host;
            let link=existing.get(host);
            if(!link){
                link=container===clientGrid ? tileTemplate.content.firstElementChild.cloneNode(true) : document.createElement('a');
                link.dataset.clientHost=host;
                bindViewLink(link,'client',host);
                if(container===clientNav){
                    link.className='info-nav-item';
                    link.dataset.view='client';
                    link.innerHTML='<span class="info-nav-dot" aria-hidden="true"></span><span class="info-nav-label"></span>';
                }
            }
            const href=viewUrl('client',host);
            if(link.getAttribute('href')!==href)link.setAttribute('href',href);
            updateLink(link,card,host,name);
            if(container.children[index]!==link)container.insertBefore(link,container.children[index]||null);
            existing.delete(host);
        });
        for(const link of existing.values())link.remove();
    }
    function setText(node,value) {
        if(node.textContent!==value)node.textContent=value;
    }
    function syncClients(cards) {
        syncClientLinks(clientNav,cards,(link,_card,host,name)=>{
            setText(link.querySelector('.info-nav-label'),name);
            link.title=name;
            const selected=view==='client'&&clientHost===host;
            link.classList.toggle('active',selected);
            if(selected){
                link.setAttribute('aria-current','page');
                clientName=name;
            }else link.removeAttribute('aria-current');
        });
        syncClientLinks(clientGrid,cards,(link,card,host,name)=>{
            const state=card.classList.contains('online')?'online':card.classList.contains('afk')?'afk':'offline';
            link.dataset.state=state;
            link.dataset.search=card.dataset.search;
            setText(link.querySelector('.client-name'),name);
            link.title=name;
            const accessibleName=name+', '+clientStatuses[state];
            if(link.getAttribute('aria-label')!==accessibleName)link.setAttribute('aria-label',accessibleName);
            const fields={os:card.dataset.os,hostname:host===name?'':host,
                ip:card.dataset.ip,mac:card.dataset.mac};
            for(const [field,value] of Object.entries(fields)){
                const cell=link.querySelector('[data-field="'+field+'"]');
                cell.parentElement.hidden=!value;
                setText(cell,value||'');
            }
            link.querySelector('.client-tile-details').hidden=!Object.values(fields).some(Boolean);
        });
        clientGroup.hidden=cards.length===0;
    }
    function refresh(source) {
        if(source)ready[source]=true;
        const wakeCards=[...document.querySelectorAll('#wakeStats > .wake-device')];
        const clientCards=[...nodes.querySelectorAll(':scope > .client-card')];
        const entries=clientCards.filter(card=>!isServer(card.dataset.hostname));
        syncClients(entries);
        const diskCards=[...disks.querySelectorAll('.disk-card')];
        const counts={wake:wakeCards.length,server:clientCards.length-entries.length,clients:entries.length,disks:diskCards.length};
        const normalize=value=>value.toLocaleLowerCase('ru').replaceAll(':','-');
        const words=normalize(query).split(/\s+/).filter(Boolean);
        const matches=node=>words.every(word=>normalize(node.dataset.search||'').includes(word));
        const filter=(cards,predicate)=>{let visible=0;for(const card of cards){card.hidden=!predicate(card);if(!card.hidden)visible++;}return visible;};
        const wakeCount=filter(wakeCards,node=>(query||view==='wake')&&matches(node));
        const tileCount=filter(clientGrid.children,node=>(query||view==='clients')&&matches(node));
        const detailCount=filter(clientCards,node=>(query||view==='server' ? isServer(node.dataset.hostname) : view==='client'&&node.dataset.hostname===clientHost)&&matches(node));
        const diskCount=filter(diskCards,node=>(query||view==='disks')&&matches(node));
        clientGrid.hidden=!tileCount;
        nodes.hidden=!detailCount;
        disks.hidden=!diskCount;
        disks.querySelectorAll('.disk-host').forEach(node=>node.hidden=![...node.querySelectorAll('.disk-card')].some(card=>!card.hidden));
        wake.hidden=!wakeCount;clients.hidden=!(tileCount+detailCount);
        document.querySelectorAll('.info-group-heading').forEach(node=>node.hidden=!query);
        nav.querySelectorAll('.info-nav-item').forEach(node=>{
            const active=node.dataset.view===view;
            node.classList.toggle('active',active);
            if(active)node.setAttribute('aria-current','page');
            else node.removeAttribute('aria-current');
            node.querySelector('.info-nav-count').textContent=counts[node.dataset.view];
        });
        title.textContent=query?'ПОИСК':view==='client'?clientName||clientHost:labels[view]?.toLocaleUpperCase('ru')||'УСТРОЙСТВА';
        searchCrumb.hidden=searchSeparator.hidden=!query;
        homeCrumb.classList.toggle('breadcrumb-current',!query);
        for(const [id,section] of [['addWakeDevice','wake'],['downloadClient','clients']]){
            const button=document.getElementById(id);
            if(button)button.hidden=Boolean(query)||view!==section;
        }
        const actions=document.getElementById('infoViewActions');
        const selectedDevice=query ? null : clientCards.find(card=>!card.hidden);
        window.dispatchEvent(new CustomEvent('info:device-view',{detail:selectedDevice}));
        actions.hidden=![...actions.children].some(button=>!button.hidden);
        const loading=query?(!ready.wake||!ready.clients):Boolean(view&&!ready[view==='wake'?'wake':view==='disks'?'disks':'clients']);
        empty.hidden=wakeCount+tileCount+detailCount+diskCount>0||Boolean(query&&loading);
        if(!empty.hidden){
            const text=loading?'Загрузка устройств…':query?'НЕЧЕГО НЕ НАЙДЕНО':!view?'ВЫБЕРИТЕ РАЗДЕЛ':view==='wake'?'Устройства WAKELAN не настроены':view==='server'?'Данные сервера пока недоступны':view==='disks'?'Диски не найдены':view==='client'?'Данные клиента пока недоступны':'Клиенты не найдены';
            empty.classList.toggle('is-overview',!view&&!query);
            empty.innerHTML=symbol(query?'search':!view||view==='client'?'clients':view)+'<strong></strong>';
            empty.querySelector('strong').textContent=text;
        }
    }
    for(const value of ['wake','server','clients','disks']){
        const link=document.createElement('a');
        link.className='info-nav-item';
        link.dataset.view=value;
        link.title='Открыть раздел: '+({wake:'пробуждение устройств',server:'сервер',clients:'клиенты',disks:'диски'}[value]);
        link.href=viewUrl(value);
        link.innerHTML=symbol(value)+'<span class="info-nav-label"></span><span class="info-nav-count">0</span>';
        link.querySelector('.info-nav-label').textContent=labels[value];
        bindViewLink(link,value);
        nav.append(link);
    }
    input.addEventListener('input',()=>{
        query=input.value.trim();
        const url=new URL(location.href), previous=url.searchParams.get('q')||'';
        if (previous!==query) {
            if (query) url.searchParams.set('q',query); else url.searchParams.delete('q');
            history[previous&&query?'replaceState':'pushState'](null,'',url);
        }
        clear.hidden=!input.value;results.scrollTop=0;refresh();
    });
    input.addEventListener('keydown',event=>{
        if(event.key==='Enter'){event.preventDefault();close();}
        if(event.key==='Escape'&&input.value){event.preventDefault();input.value='';input.dispatchEvent(new Event('input'));}
    });
    clear.addEventListener('click',()=>{input.value='';input.dispatchEvent(new Event('input'));input.focus();});
    toggle.addEventListener('click',()=>{const open=document.body.classList.toggle('info-sidebar-open');toggle.setAttribute('aria-expanded',String(open));});
    document.getElementById('infoSidebarBackdrop').addEventListener('click',close);
    document.addEventListener('keydown',event=>{if(event.key==='Escape')close();});
    window.addEventListener('resize',()=>{if(innerWidth>700)close();});
    window.addEventListener('popstate',readLocation);
    window.InfoNavigation={refresh};readLocation();
})();
