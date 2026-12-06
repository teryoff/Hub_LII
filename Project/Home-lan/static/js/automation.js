(() => {
    'use strict';
    const {api, element, button, dialog, field} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const ns = 'http://www.w3.org/2000/svg';
    const types = ['boolean','number','string','color','object','list'];
    const labels = {boolean:'ВКЛ/ВЫКЛ',number:'Число',string:'Текст',color:'Цвет',object:'Объект',list:'Список',any:'Значение',event:'Событие',control:'Переход'};
    const scenarioActionLabels = {enable:'Включить',disable:'Выключить',toggle:'Переключить'};
    const snapshotModeLabels = {save:'Сохранить',read:'Прочитать',restore:'Восстановить всё',restore_on:'Включить ранее включённые'};
    const portalTypes = ['boolean', 'number', 'string', 'object'];
    const portalEntryTypes = ['trigger.manual', 'trigger.dashboard', 'trigger.call'];
    const portLabels = {in:'Вход',next:'Далее',error:'Ошибка',timeout:'Тайм-аут',unknown:'Данных нет',true:'Да',false:'Нет',value:'Значение',event:'Событие',condition:'Условие',available:'Доступно',continue:'Повторить',body:'Тело цикла',done:'Завершено',result:'Результат',seconds:'Секунды',amount:'Прибавить'};
    const repeaterPortLabels = {out1:'Выход 1',out2:'Выход 2',out3:'Выход 3',out4:'Выход 4',out5:'Выход 5'};
    const dashboardPortLabels = {next:'1 нажатие',double:'2 нажатия',triple:'3 нажатия',hold:'Удержание'};
    function switchPorts(node) {
        const keys=Array.from({length:Math.min(4,Math.max(0,Number(node.params.count)||0))},(_,i)=>i+1);
        return Object.fromEntries(keys.flatMap(key=>node.params.mode==='press'
            ? [['key'+key,'control']] : [['on'+key,'control'],['off'+key,'control']]));
    }
    function switchPortLabel(node,port) {
        const match=/^(on|off|key)([1-4])$/.exec(port);
        if(!match)return '';
        const name=node.params.labels?.[Number(match[2])-1]?.trim?.()||'Клавиша '+match[2];
        return name+({on:' · ВКЛ',off:' · ВЫКЛ',key:''})[match[1]];
    }
    const launching = new Set();
    const portLabel = (node, key) => catalog?.nodes[node?.type]?.output_labels?.[key]
        || (node?.type?.startsWith('text.') && key.startsWith('part') && 'Часть '+key.slice(4))
        || (node?.type === 'trigger.dashboard' && dashboardPortLabels[key])
        || (node?.type==='trigger.dashboard_switch' && switchPortLabel(node,key))
        || (node?.type === 'flow.repeater' && repeaterPortLabels[key])
        || (node?.type === 'flow.switch' && node.params.cases.find(item=>item.id===key)?.value?.toString())
        || (node?.type === 'flow.hysteresis' && {true:'Включить',false:'Выключить',unchanged:'Без изменений'}[key])
        || (node?.type === 'random.choice' && key.startsWith('choice') && 'Ветка '+key.slice(6))
        || (node?.type === 'data.aggregate' && key.startsWith('value') && key!=='value' && 'Значение '+key.slice(5))
        || (node?.type === 'event.filter' && {true:'Подходит',false:'Не подходит'}[key])
        || (node?.type === 'device.snapshot' && key.startsWith('state:') && snapshotPortLabel(node,key))
        || {default:'Иначе',suppressed:'Подавлено',run_id:'ID запуска',previous:'Предыдущее',delta:'Разница',
            absolute:'Модуль разницы',changed:'Изменилось',initial:'Первое значение',unchanged:'Без изменений',
            matched:'Совпало',pending:'Ожидание',reset:'Сброс',min:'Минимум',max:'Максимум',mean:'Среднее',
            completed:'Завершено',unavailable:'Сценарий недоступен',states:'Сохранённые состояния'}[key] || portLabels[key]
            || (/^(arg|ret):/.test(key) ? key.slice(4) : key);
    const statuses = {running:'Выполняется',waiting:'Ожидание',succeeded:'Выполнен',reported:'Выполнен по состоянию устройств',dispatched:'Отправлено',failed:'Ошибка',unknown:'Результат неизвестен',cancelled:'Отменён',started:'Выполняется',completed:'Выполнен',evaluated:'Вычислено',simulated:'Тестовая команда',message:'Сообщение',error:'Ошибка',timeout:'Тайм-аут'};
    let catalog, rows = [], current = null, graph, selected = null, armed = null, busy = false, access = {}, dirty = false;
    let runId = null, traceCursor = 0, zoom = 1, saving = false, signatures = '', fixtureReaders = [], catalogSignature = '', catalogAt = 0;
    const coordinateLimit = 1e12;
    const gridSpacing = 5;
    const nodeHeightStep = 20;
    const nodeWidth = 260;
    const coordinate = value => Number.isFinite(value) ? Math.max(-coordinateLimit,Math.min(coordinateLimit,value)) : 0;
    const dragCoordinate = (value, snap) => coordinate(snap ? Math.round(value/gridSpacing)*gridSpacing : value);
    const clampZoom = value => Number.isFinite(value) ? Math.max(.1,Math.min(1.5,value)) : 1;
    let camera = {x:0,y:0}, drawFrame = 0;
    let validationTimer=0,validationSerial=0,validationPaused=false,invalidNodes=new Set(),blockedNodes=new Set();
    let selectedEdge=null,selectedPoint=null,editRoute=false,routeDrag=null,lastLineClick=null;
    const wireDeleteTimers=new Map();
    const views = new Map();
    const sizeObserver=new ResizeObserver(entries=>{
        for(const card of new Set(entries.map(entry=>entry.target.closest('.graph-node'))))if(card)fitNode(card);
        scheduleDraw();
    });
    const id = () => Array.from(crypto.getRandomValues(new Uint8Array(12)),v=>v.toString(16).padStart(2,'0')).join('');
    const clone = value => structuredClone(value);
    const notice = message => ProjectNotice.report($('scenario-feedback'), message);
    const attempt = handler => async () => {try {await handler();} catch(error) {notice(error.message);}};
    const makeButton = (text,title,handler) => {const result=button(text,attempt(handler));result.title=title;return result;};

    function createNode(type,x=40,y=40) {
        return {id:'n'+id(),type,x:dragCoordinate(x,true),y:dragCoordinate(y,true),params:Object.fromEntries(Object.entries(catalog.nodes[type].params).map(([key,f])=>[key,clone(f.default)]))};
    }
    function changed() {dirty=true;scheduleValidation();}
    function scheduleValidation() {
        if(validationPaused)return;
        clearTimeout(validationTimer);const serial=++validationSerial,currentGraph=graph;
        validationTimer=setTimeout(async()=>{
            try{
                const result=await api('/api/automation/validate','POST',{graph:currentGraph});
                if(serial!==validationSerial||graph!==currentGraph)return;
                invalidNodes=new Set((result.node_issues||result.issues).map(issue=>issue.node).filter(Boolean));
                paintNodeStates();
            }catch(error){
                if(error.code==='csrf_failed')validationPaused=true;
                // Сохраняем последний результат диагностики при разрыве связи.
            }
        },350);
    }
    function newGraph() {
        if (dirty) {confirmDiscard(newGraphFresh);return;}
        newGraphFresh();
    }
    function newGraphFresh() {
        current=null;runId=null;traceCursor=0;
        graph={schema_version:2,name:'Новый сценарий',enabled:false,allow_manual:false,nodes:[],edges:[],variables:[],policy:clone(catalog.policy),layout:{zoom:1}};
        const start=createNode('trigger.manual'),end=createNode('flow.log',380,40);
        graph.nodes.push(start,end);graph.edges.push({from:start.id,out:'next',to:end.id,in:'in',kind:'control'});
        dirty=false;loadEditor();
    }
    function confirmDiscard(next) {
        const modal=$('home-dialog');
        dialog('НЕСОХРАНЁННЫЕ ИЗМЕНЕНИЯ',()=>{
            $('dialog-fields').append(element('p','home-hint','Сохранить изменения в черновик перед выходом?'));
        },async()=>{
            if(saving)throw new Error('Дождитесь завершения сохранения');
            await save(false);
            next();
        });
        const discard=makeButton('БЕЗ СОХРАНЕНИЯ','Выйти без сохранения',()=>{
            dirty=false;
            modal.close();
            next(true);
        });
        discard.classList.add('graph-discard','warning');
        $('dialog-actions').prepend(discard);
        $('dialog-close').focus();
    }
    function open(row, after=()=>{}) {
        if(dirty){confirmDiscard(()=>open(current?.id===row.id?current:row,after));return;}
        current=clone(row);graph=clone(row.draft);runId=null;traceCursor=0;loadEditor();
        after();
    }
    function loadEditor() {
        graph.policy??=clone(catalog.policy);graph.layout??={};
        for(const node of graph.nodes){
            node.x=dragCoordinate(node.x,true);node.y=dragCoordinate(node.y,true);
        }
        graph.layout.routes=Array.isArray(graph.layout.routes)?graph.layout.routes:[];
        cleanRoutes();
        selectedEdge=selectedPoint=null;editRoute=false;
        invalidNodes.clear();blockedNodes.clear();
        selected=armed=null;views.clear();
        fixtureReaders=[];
        $('graph-name').value=graph.name;$('graph-enabled').checked=graph.enabled;$('graph-manual').checked=graph.allow_manual;
        $('graph-validation').replaceChildren();$('graph-trace').replaceChildren();$('graph-run-state').textContent='';
        zoom=clampZoom(graph.layout.zoom);
        camera={x:coordinate(graph.layout.x),y:coordinate(graph.layout.y)};
        render();renderVariables();renderPolicy();renderFixtures();
        scheduleValidation();
    }
    function resolveType(node,type) {
        if(type==='capability') {
            const cap=catalog.devices.find(d=>d.id===node.params.device_id)?.capabilities.find(c=>c.id===node.params.capability_id);
            if(cap?.type==='enum')return cap.values.every(v=>typeof v==='string')?'string':'any';
            return ({text:'string',event:'any'})[cap?.type]||cap?.type||'any';
        }
        if(type==='variable')return graph.variables.find(v=>v.name===node.params.name)?.type||'any';
        if(type==='declared')return node.params.value_type;
        if(type==='group_capability') {
            const cap=nodeCapability(node);
            return ({text:'string',enum:'any'})[cap?.type]||cap?.type||'any';
        }
        return type;
    }
    function kindOf(type) {return type==='control'?'control':type==='event'?'event':'data';}
    function callEntry(node) {
        return rows.find(row=>row.id===node.params.scenario_id)?.published?.nodes.find(item=>item.id===node.params.entry_id);
    }
    function declaredPorts(entries, prefix) {
        if (!Array.isArray(entries)) return {};
        return Object.fromEntries(entries.filter(item=>item && /^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(item.name)
            && portalTypes.includes(item.type)).map(({name,type})=>[prefix+name,type]));
    }
    function snapshotSource(node) {
        if(node?.type!=='device.snapshot')return null;
        return node.params.mode==='save'?node:graph.nodes.find(item=>item.type==='device.snapshot'&&!item.muted&&
            item.params.mode==='save'&&item.params.name===node.params.name);
    }
    function snapshotTargets(node) {
        const targets=snapshotSource(node)?.params.targets;
        return Array.isArray(targets)?targets.filter(item=>item&&typeof item.id==='string'):[];
    }
    function snapshotCapability(target) {
        return catalog.devices.find(device=>device.id===target.device_id)?.capabilities.find(cap=>cap.id===target.capability_id);
    }
    function snapshotPortLabel(node,key) {
        const target=snapshotTargets(node).find(item=>item.id===key.slice(6));
        if(!target)return '';
        const device=catalog.devices.find(item=>item.id===target.device_id),cap=snapshotCapability(target);
        return (device?.name||target.device_id)+' · '+(cap?.name||target.capability_id);
    }
    function nodePorts(node,side) {
        let ports=catalog.nodes[node.type][side];
        const count=Math.max(0,Math.min(16,Math.floor(node.params.count||0)));
        if(node.type==='flow.switch'&&side==='outputs')ports={...Object.fromEntries(node.params.cases.map(item=>[item.id,'control'])),...ports};
        if(node.type==='random.choice'&&side==='outputs')ports={...Object.fromEntries(Array.from({length:count},(_,i)=>['choice'+(i+1),'control'])),...ports};
        if(node.type==='data.aggregate'&&side==='inputs')ports={...Object.fromEntries(Array.from({length:count},(_,i)=>['value'+(i+1),'number'])),...ports};
        if(['text.join','text.template'].includes(node.type)&&side==='inputs')ports={...Object.fromEntries(Array.from({length:count},(_,i)=>['part'+(i+1),'any'])),...ports};
        if(node.type==='trigger.dashboard_switch'&&side==='outputs')ports={...switchPorts(node),...ports};
        if(node.type==='device.snapshot'&&side==='outputs'){
            ports={...ports};
            for(const target of snapshotTargets(node)){
                const cap=snapshotCapability(target);
                ports['state:'+target.id]=cap?.type==='enum'
                    ? (cap.values.every(value=>typeof value==='string')?'string':'any')
                    : cap?.type==='text'?'string':cap?.type||'any';
            }
        }
        if(node.type==='trigger.call'&&side==='outputs')ports={...ports,...declaredPorts(node.params.arguments,'arg:')};
        if(node.type==='scenario.return'&&side==='inputs') {
            const entry=graph.nodes.find(item=>item.id===node.params.entry_id);
            ports={...ports,...declaredPorts(entry?.params.returns,'ret:')};
        }
        if(node.type==='scenario.call') {
            const entry=callEntry(node);
            ports={...ports};
            if(side==='inputs'&&entry?.type==='trigger.call'){
                delete ports.value;
                Object.assign(ports,declaredPorts(entry.params.arguments,'arg:'));
            }
            if(side==='outputs'){
                if(node.params.wait==='started')delete ports.completed;
                else Object.assign(ports,declaredPorts(entry?.params.returns,'ret:'));
            }
        }
        const order=side==='outputs'&&catalog.nodes[node.type].output_order;
        if(order)ports=Object.fromEntries([...new Set([...order,...Object.keys(ports)])].filter(key=>Object.hasOwn(ports,key)).map(key=>[key,ports[key]]));
        return ports;
    }
    function updateActivity() {
        const nodes=new Map(graph.nodes.filter(node=>!node.muted).map(node=>[node.id,node]));
        let active, starts;
        while (true) {
            const links=graph.edges.filter(edge=>nodes.has(edge.from)&&nodes.has(edge.to));
            const control=links.filter(edge=>edge.kind==='control');
            const values=links.filter(edge=>edge.kind!=='control');
            starts=new Set(control.filter(edge=>catalog.nodes[nodes.get(edge.from).type]?.trigger).map(edge=>edge.from));
            active=new Set(starts);
            for (const source of active) for (const edge of control) if (edge.from===source) active.add(edge.to);
            for (const target of active) for (const edge of values) {
                if (edge.to===target&&catalog.nodes[nodes.get(edge.from).type]?.pure) active.add(edge.from);
            }
            const blocked=graph.edges.filter(edge=>edge.kind!=='control'&&active.has(edge.to)&&!active.has(edge.from));
            if (!blocked.length) break;
            for (const edge of blocked) nodes.delete(edge.to);
        }
        for (const [id,view] of views) view.toggleAttribute('data-inactive',!active.has(id));
        const muted=new Set(graph.nodes.filter(node=>node.muted).map(node=>node.id));
        for(const source of muted)for(const edge of graph.edges)if(edge.from===source)muted.add(edge.to);
        blockedNodes=new Set([...muted].filter(id=>!active.has(id)));
        paintNodeStates();
        const entry=$('graph-test-entry'),previous=entry.value;
        entry.replaceChildren(...graph.nodes.filter(node=>starts.has(node.id))
            .map(node=>new Option(catalog.nodes[node.type].label+' · '+node.id.slice(0,6),node.id)));
        if (starts.has(previous)) entry.value=previous;
        updateTestGesture();
    }
    function connectionsChanged() {
        cleanRoutes();changed();renderPorts();updateActivity();draw();renderLinks();
    }
    function select(nodeId) {
        if(nodeId){selectedEdge=selectedPoint=null;editRoute=false;scheduleDraw();}
        selected=nodeId;
        for(const [key,view] of views)view.toggleAttribute('data-selected',key===nodeId);
        renderLinks();
    }
    function paintNodeStates() {
        for(const node of graph.nodes){
            const card=views.get(node.id);if(!card)continue;
            const state=node.muted||blockedNodes.has(node.id)?'disabled'
                :invalidNodes.has(node.id)?'invalid':card.hasAttribute('data-inactive')?'unconnected':'active';
            card.dataset.status=state;
            card.title={active:'В работе',disabled:'Отключена',unconnected:'Не подключена к запуску',invalid:'Неверные значения или связи'}[state];
        }
    }
    function fitNode(card) {
        const content=[...card.children].reduce((height,child)=>height+child.offsetHeight,2);
        card.style.height=Math.ceil(content/nodeHeightStep)*nodeHeightStep+'px';
    }
    function connect(nodeId,port,out) {
        if(out){armed=armed?.node===nodeId&&armed.port===port?null:{node:nodeId,port};renderPorts();return;}
        if(!armed){notice('Сначала выберите выход узла');return;}
        const source=graph.nodes.find(n=>n.id===armed.node),target=graph.nodes.find(n=>n.id===nodeId);
        const output=resolveType(source,nodePorts(source,'outputs')[armed.port]);
        const input=resolveType(target,nodePorts(target,'inputs')[port]);
        if(!output||!input){notice('Этот порт больше недоступен');armed=null;renderPorts();return;}
        if(source.id===target.id||kindOf(output)!==kindOf(input)||kindOf(output)==='data'&&output!==input&&!['any'].some(t=>[output,input].includes(t))){notice('Эти порты несовместимы');return;}
        if(kindOf(output)!=='control')graph.edges=graph.edges.filter(e=>e.to!==nodeId||e.in!==port);
        if(!graph.edges.some(e=>e.from===source.id&&e.out===armed.port&&e.to===nodeId&&e.in===port))graph.edges.push({from:source.id,out:armed.port,to:nodeId,in:port,kind:kindOf(output)});
        armed=null;connectionsChanged();
    }
    function control(label,value,options,onchange,type='text') {
        const wrap=element('label','',label),input=element(options?'select':'input');input.setAttribute('aria-label',label);
        if(options) {
            const groups=new Map(),rooms=new Map((catalog.rooms||[]).map(room=>[room.id,room.name]));
            for(const [key,text,roomId] of options) {
                const option=new Option(text,key);
                if(roomId===undefined){input.append(option);continue;}
                if(!groups.has(roomId)) {
                    const group=element('optgroup');group.label=rooms.get(roomId)||'Без комнаты';group.dataset.room=roomId;
                    groups.set(roomId,group);input.append(group);
                }
                groups.get(roomId).append(option);
            }
        }
        else input.type=type;
        input.value=value??'';
        input.addEventListener('change',()=>{onchange(input.value);changed();});
        wrap.append(input);return wrap;
    }
    function jsonControl(label,value,onchange) {
        const wrap=control(label,JSON.stringify(value),null,text=>{
            try{onchange(JSON.parse(text));}catch{notice('Значение должно быть корректным JSON');}
        });return wrap;
    }
    function nodeCapability(node) {
        const devices=node.type==='device.group'
            ? catalog.devices.filter(d=>!node.params.device_ids.length||node.params.device_ids.includes(d.id))
            : catalog.devices.filter(d=>d.id===node.params.device_id);
        return devices.flatMap(d=>d.capabilities).find(c=>c.id===node.params.capability_id);
    }
    function valueControl(label,value,node,onchange) {
        const cap=nodeCapability(node);
        const type=cap?.type||node.params.value_type||graph.variables.find(v=>v.name===node.params.name)?.type;
        if(type==='boolean')return control(label,JSON.stringify(value),[['true','Включено'],['false','Выключено']],v=>onchange(v==='true'));
        if(type==='enum')return control(label,JSON.stringify(value),cap.values.map(v=>[JSON.stringify(v),String(v)]),v=>onchange(JSON.parse(v)));
        if(type==='color')return control(label,typeof value==='string'&&/^#[0-9a-f]{6}$/i.test(value)?value:'#ffffff',null,onchange,'color');
        if(type==='number')return control(label,value,null,v=>onchange(Number(v)),'number');
        if(type==='string'||type==='text')return control(label,value,null,onchange);
        return jsonControl(label,value,onchange);
    }
    function scenarioOptions() {
        return new Map(rows.filter(row=>row.published&&row.id!==current?.id)
            .map(row=>[row.id,row.published.name]));
    }
    function scenarioTargets(label,value,onchange) {
        const title=element('p','graph-targets-title',label);
        const list=element('div','graph-scenario-targets');list.setAttribute('role','group');list.setAttribute('aria-label',label);
        const options=scenarioOptions(),selectedIds=new Set(value);
        for(const id of selectedIds) {
            if(!options.has(id))options.set(id,'Недоступный сценарий · '+id);
        }
        if(!options.size)list.append(element('p','home-hint','Нет опубликованных сценариев'));
        for(const [id,name] of options) {
            const row=element('label'),input=element('input');
            input.type='checkbox';input.checked=selectedIds.has(id);
            input.addEventListener('change',()=>{
                if(input.checked)selectedIds.add(id);
                else selectedIds.delete(id);
                onchange([...selectedIds]);changed();
            });
            row.append(input,element('span','',name));list.append(row);
        }
        const wrap=element('div');wrap.append(title,list);return wrap;
    }
    function groupTargets(node,label,onchange) {
        const selected=new Set(node.params.device_ids),wrap=element('div','graph-device-group');
        wrap.setAttribute('role','group');wrap.setAttribute('aria-label',label);
        const rooms=new Map((catalog.rooms||[]).map(room=>[room.id,{name:room.name,devices:[]}]));
        rooms.set('',{name:'Без комнаты',devices:[]});
        const available=catalog.devices.filter(device=>device.capabilities.some(cap=>cap.id===node.params.capability_id&&cap.writable&&!cap.event_only));
        for(const device of available) (rooms.get(device.room_id)||rooms.get('')).devices.push(device);
        const commit=()=>{onchange([...selected]);changed();renderPorts();renderFixtures();scheduleDraw();};
        for(const room of rooms.values()){
            if(!room.devices.length)continue;
            const section=element('div','graph-scenario-targets'),inputs=[];
            const all=makeButton(room.name,'Выбрать или снять выбор устройств комнаты «'+room.name+'»',()=>{
                const include=!room.devices.every(device=>selected.has(device.id));
                for(const device of room.devices){
                    if(include)selected.add(device.id);else selected.delete(device.id);
                }
                for(const [input,id] of inputs)input.checked=selected.has(id);
                commit();
            });
            all.classList.add('graph-room-select');section.append(all);
            for(const device of room.devices){
                const row=element('label'),input=element('input');
                input.type='checkbox';input.checked=selected.has(device.id);inputs.push([input,device.id]);
                input.addEventListener('change',()=>{if(input.checked)selected.add(device.id);else selected.delete(device.id);commit();});
                row.append(input,element('span','',device.name));section.append(row);
            }
            wrap.append(section);
        }
        for(const id of selected){
            if(available.some(device=>device.id===id))continue;
            const row=element('label'),input=element('input');input.type='checkbox';input.checked=true;
            input.addEventListener('change',()=>{selected.delete(id);commit();});
            row.append(input,element('span','','Недоступно · '+id));wrap.append(row);
        }
        if(!available.length)wrap.append(element('p','home-hint','Нет подходящих устройств'));
        return wrap;
    }
    function snapshotTargetPicker(node,label,body) {
        const wrap=element('div','graph-snapshot-picker'),list=element('div','graph-device-group graph-snapshot-targets');
        list.setAttribute('role','group');list.setAttribute('aria-label',label);
        const chosen=[...snapshotTargets(node)];
        const rooms=new Map((catalog.rooms||[]).map(room=>[room.id,{name:room.name,targets:[]}]));
        rooms.set('',{name:'Без комнаты',targets:[]});
        for(const device of catalog.devices)for(const cap of device.capabilities){
            if(cap.readable&&cap.writable&&!cap.event_only)(rooms.get(device.room_id)||rooms.get('')).targets.push({
                device_id:device.id,capability_id:cap.id,label:device.name+' · '+(cap.name||cap.id),
            });
        }
        const same=(a,b)=>a.device_id===b.device_id&&a.capability_id===b.capability_id;
        const available=[...rooms.values()].flatMap(room=>room.targets);
        const commit=()=>{
            node.params.targets=chosen;
            const scrollTop=list.scrollTop;
            nodeFields(node,body);
            body.querySelector('.graph-snapshot-targets').scrollTop=scrollTop;
            connectionsChanged();renderFixtures();
        };
        const selectFromGraph=makeButton('Из нод сценария','Выбрать свойства устройств из нод сценария',()=>{
            for(const item of graph.nodes){
                if(item.muted||item.type==='device.snapshot')continue;
                const identities=item.type==='device.group'?item.params.device_ids:[item.params.device_id];
                for(const identity of identities||[]){
                    const target={device_id:identity,capability_id:item.params.capability_id};
                    if(chosen.length<64&&available.some(value=>same(value,target))&&!chosen.some(value=>same(value,target))){
                        chosen.push({id:id(),...target});
                    }
                }
            }
            commit();
        });
        function option(target) {
            const row=element('label'),input=element('input');
            const selected=chosen.find(item=>same(item,target));
            input.type='checkbox';input.checked=!!selected;input.disabled=!selected&&chosen.length>=64;
            input.onchange=()=>{
                if(selected){
                    chosen.splice(chosen.indexOf(selected),1);
                    graph.edges=graph.edges.filter(edge=>edge.out!=='state:'+selected.id||
                        snapshotSource(graph.nodes.find(item=>item.id===edge.from)||node)!==node);
                }else chosen.push({id:id(),device_id:target.device_id,capability_id:target.capability_id});
                commit();
            };
            row.append(input,element('span','',target.label));return row;
        }
        for(const room of rooms.values()){
            if(!room.targets.length)continue;
            const group=element('div','graph-scenario-targets');
            group.append(element('strong','graph-targets-title',room.name),...room.targets.map(option));list.append(group);
        }
        const unavailable=chosen.filter(item=>!available.some(value=>same(value,item)));
        if(unavailable.length){
            const group=element('div','graph-scenario-targets');
            group.append(...unavailable.map(target=>option({...target,label:'Недоступно · '+target.device_id+' · '+target.capability_id})));
            list.append(group);
        }
        if(!list.childElementCount)list.append(element('p','home-hint','Нет подходящих свойств'));
        wrap.append(selectFromGraph,list);return wrap;
    }
    function switchCases(node,label,body) {
        const wrap=element('div','graph-switch-cases');wrap.append(element('p','graph-targets-title',label));
        const update=()=>{nodeFields(node,body);connectionsChanged();};
        for(const item of node.params.cases){
            const row=element('div','graph-switch-case');
            const input=valueControl('Вариант',item.value,node,value=>{item.value=value;renderPorts();scheduleDraw();});
            const remove=makeButton('−','Удалить вариант',()=>{
                node.params.cases=node.params.cases.filter(caseItem=>caseItem!==item);
                graph.edges=graph.edges.filter(edge=>edge.from!==node.id||edge.out!==item.id);update();
            });
            remove.setAttribute('aria-label','Удалить вариант');
            row.append(input,remove);wrap.append(row);
        }
        const add=makeButton('Добавить вариант','Добавить вариант выбора ветки',()=>{
            const id=Array.from({length:16},(_,i)=>'case'+(i+1)).find(id=>!node.params.cases.some(item=>item.id===id));
            node.params.cases.push({id,value:node.params.value_type==='number'?node.params.cases.length:node.params.value_type==='boolean'?false:''});
            update();
        });
        add.disabled=node.params.cases.length>=(node.params.value_type==='boolean'?2:16);wrap.append(add);
        return wrap;
    }
    function sequenceSteps(node,label,body) {
        const wrap=element('div','graph-sequence-steps');wrap.append(element('p','graph-targets-title',label));
        const update=()=>{nodeFields(node,body);changed();scheduleDraw();};
        node.params.steps.forEach((value,index)=>{
            const row=element('div','graph-switch-case');
            const input=valueControl('Шаг '+(index+1),value,node,value=>{node.params.steps[index]=value;});
            const remove=makeButton('−','Удалить шаг',()=>{node.params.steps.splice(index,1);update();});
            remove.setAttribute('aria-label','Удалить шаг');row.append(input,remove);wrap.append(row);
        });
        const add=makeButton('Добавить шаг','Добавить шаг последовательности',()=>{
            node.params.steps.push(node.params.value_type==='string'?'':node.params.value_type==='number'?0:false);update();
        });
        add.disabled=node.params.steps.length>=16;wrap.append(add);return wrap;
    }
    function eventRules(node,label,body) {
        const wrap=element('div','graph-event-rules');wrap.append(element('p','graph-targets-title',label));
        const update=()=>{nodeFields(node,body);changed();scheduleDraw();};
        for(const rule of node.params.rules){
            const section=element('div','graph-event-rule');
            section.append(control('Поле события',rule.path,null,value=>rule.path=value),
                control('Сравнение',rule.operator,[['eq','Равно'],['ne','Не равно'],['gt','Больше'],
                    ['gte','Не меньше'],['lt','Меньше'],['lte','Не больше']],value=>rule.operator=value),
                jsonControl('Ожидаемое значение',rule.value,value=>rule.value=value));
            section.append(makeButton('Удалить условие','Удалить условие фильтра',()=>{
                node.params.rules=node.params.rules.filter(item=>item!==rule);update();
            }));
            wrap.append(section);
        }
        const add=makeButton('Добавить условие','Добавить условие фильтра',()=>{
            node.params.rules.push({path:'value',operator:'eq',value:true});update();
        });
        add.disabled=node.params.rules.length>=16;wrap.append(add);return wrap;
    }
    function jumpToNode(graphId, nodeId) {
        const reveal=()=>{
            if(!graph.nodes.some(node=>node.id===nodeId)){
                notice('Узел отсутствует в текущем черновике');
                return;
            }
            select(nodeId);revealNode(nodeId);
        };
        if(graphId===current?.id){reveal();return;}
        const row=rows.find(item=>item.id===graphId);
        if(row?.draft)open(row,reveal);
        else notice('Сценарий недоступен');
    }
    function signalSubscriptions(channel, type) {
        return rows.flatMap(row=>(row.published?.nodes||[])
            .filter(node=>node.type==='trigger.signal'&&node.params.channel===channel&&node.params.value_type===type)
            .map(node=>({graph:row.id,node:node.id,name:row.published.name})));
    }
    function signalChannel(node,label,body) {
        const channelNames=new Set();
        for(const item of [...graph.nodes,...rows.flatMap(row=>row.published?.nodes||[])]){
            if(['trigger.signal','signal.send'].includes(item.type))channelNames.add(item.params.channel);
        }
        const editor=control(label,node.params.channel,null,value=>{
            node.params.channel=value.trim();
            nodeFields(node,body);
            scheduleDraw();
        });
        const list=element('datalist');
        list.id='graph-channels-'+node.id;
        for(const name of [...channelNames].filter(Boolean).sort())list.append(new Option(name,name));
        editor.querySelector('input').setAttribute('list',list.id);
        editor.append(list);
        return editor;
    }
    function portalContract(node,key,label,body) {
        const values=node.params[key],wrap=element('div','graph-event-rules');
        wrap.append(element('p','graph-targets-title',label));
        const update=()=>{
            nodeFields(node,body);
            connectionsChanged();
        };
        const changePort=(previous,next)=>{
            const returns=new Set(graph.nodes.filter(item=>item.type==='scenario.return'&&item.params.entry_id===node.id).map(item=>item.id));
            graph.edges=graph.edges.flatMap(edge=>{
                const side=key==='arguments'&&edge.from===node.id&&edge.out==='arg:'+previous?'out'
                    :key==='returns'&&returns.has(edge.to)&&edge.in==='ret:'+previous?'in':'';
                return !side?[edge]:next?[{...edge,[side]:(side==='out'?'arg:':'ret:')+next}]:[];
            });
        };
        for(const item of values){
            const section=element('div','graph-event-rule');
            section.append(control('Имя параметра',item.name,null,value=>{
                const name=value.trim();
                if(!/^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(name)||values.some(other=>other!==item&&other.name===name)){
                    notice('Введите уникальное имя латиницей');nodeFields(node,body);return;
                }
                changePort(item.name,name);item.name=name;update();
            }),control('Тип параметра',item.type,portalTypes.map(type=>[type,labels[type]]),value=>{
                item.type=value;update();
            }),makeButton('Удалить параметр','Удалить параметр',()=>{
                changePort(item.name,'');values.splice(values.indexOf(item),1);update();
            }));
            wrap.append(section);
        }
        const add=makeButton('Добавить параметр','Добавить параметр',()=>{
            let index=1;
            while(values.some(item=>item.name==='value'+index))index++;
            values.push({name:'value'+index,type:'number'});update();
        });
        add.disabled=values.length>=16;wrap.append(add);
        return wrap;
    }
    function nodeFields(node,body) {
        body.replaceChildren();
        const spec=catalog.nodes[node.type];
        if(!spec){body.append(element('p','home-hint','Тип узла недоступен'));return;}
        for(const key of spec.param_order) {
            const f=spec.params[key];
            const set=value=>{node.params[key]=value;};
            let options=null;
            const target=rows.find(row=>row.id===node.params.scenario_id)?.published;
            const entry=callEntry(node);
            if(node.type==='scenario.call'&&key==='gesture'&&entry?.type!=='trigger.dashboard')continue;
            if(node.type==='scenario.call'&&key==='timeout'&&node.params.wait==='started')continue;
            if(node.type==='scenario.call'&&key==='value'&&entry?.type==='trigger.call')continue;
            if(node.type==='device.snapshot'){
                const mode=node.params.mode;
                if(key==='targets'&&mode!=='save'||key==='timeout'&&!['restore','restore_on'].includes(mode))continue;
                if(key==='name'){
                    body.append(control(f.label,node.params.name,null,value=>{
                        set(value.trim());connectionsChanged();renderFixtures();
                    }));
                    continue;
                }
            }
            if(f.kind==='device') {
                const groups=new Map((catalog.rooms||[]).map(room=>[room.id,[]]));groups.set('',[]);
                for(const device of catalog.devices) {
                    const roomId=groups.has(device.room_id)?device.room_id:'';
                    groups.get(roomId).push([device.id,device.name,roomId]);
                }
                options=[...groups.values()].flat();
            }
            if(f.kind==='capability') {
                let caps=catalog.devices.find(d=>d.id===node.params.device_id)?.capabilities||[];
                if(node.type==='device.command'||node.type==='device.toggle')caps=caps.filter(c=>c.writable&&!c.event_only&&(node.type!=='device.toggle'||c.type==='boolean'&&c.readable));
                else if(node.type==='device.read')caps=caps.filter(c=>c.readable&&!c.event_only);
                options=caps.map(c=>[c.id,c.name||c.property||c.id]);
            }
            if(f.kind==='variable')options=graph.variables.map(v=>[v.name,v.name]);
            if(f.kind==='global_variable')options=graph.variables.filter(v=>v.scope==='global').map(v=>[v.name,v.name]);
            if(f.kind==='source')options=catalog.sources.map(v=>[v.id,v.name]);
            if(f.kind==='camera')options=catalog.cameras.map(v=>[v.id,v.name]);
            if(f.kind==='room'){
                options=catalog.rooms.map(room=>[room.id,room.name]);
                if(f.scenarios_tab)options.push([f.scenarios_tab,'Сценарии']);
            }
            if(f.kind==='wake')options=catalog.wake.map(v=>[v.id,v.name]);
            if(f.kind==='relay')options=[['all','Все включённые VPS'],...(catalog.relays||[]).map(v=>[v.id,v.name])];
            if(f.kind==='info_host')options=(catalog.infolan||[]).map(v=>[v.id,v.name]);
            if(f.kind==='info_disk')options=(catalog.infolan||[]).find(v=>v.id===node.params.host)?.disks.map(v=>[v.id,v.name])||[];
            if(f.kind==='info_gpu')options=(catalog.infolan||[]).find(v=>v.id===node.params.host)?.gpus.map(v=>[v.id,v.name])||[];
            if(f.kind==='scenario')options=[...scenarioOptions()];
            if(f.kind==='signal_sender')options=[['','Любой'],...scenarioOptions()];
            if(f.kind==='scenario_entry')options=(target?.nodes||[]).filter(item=>portalEntryTypes.includes(item.type))
                .map(item=>[item.id,(item.params.name||catalog.nodes[item.type].label)+' · '+item.id.slice(0,6)]);
            if(f.kind==='function_entry')options=graph.nodes.filter(item=>item.type==='trigger.call')
                .map(item=>[item.id,item.params.name+' · '+item.id.slice(0,6)]);
            if(f.kind==='group_capability')options=[...new Map(catalog.devices.flatMap(device=>device.capabilities)
                .filter(cap=>cap.writable&&!cap.event_only).map(cap=>[cap.id,[cap.id,(cap.name||cap.id)+' · '+cap.id]])).values()];
            if(f.kind==='select')options=f.choices.map(v=>[v,({change:'Изменилось',match:'Стало равно',event:'Событие',all:'Все',any:'Первая',eq:'Равно',ne:'Не равно',gt:'Больше',gte:'Не меньше',lt:'Меньше',lte:'Не больше',add:'Сложить',sub:'Вычесть',mul:'Умножить',div:'Разделить',min:'Минимум',max:'Максимум',integer:'Целое',decimal:'Дробное',mean:'Среднее',on:'Включено',off:'Выключено',completed:'После завершения',started:'Сразу после запуска',single:'1 нажатие',double:'2 нажатия',triple:'3 нажатия',hold:'Удержание',...scenarioActionLabels,...labels})[v]||v]);
            if(options) {
                if(node.type==='signal.send'&&key==='delivery')options=[['one','Один подписчик'],['broadcast','Все подписчики']];
                if(node.type==='trigger.signal'&&key==='mode')options=[['all','Все'],['any','Любое']];
                if(node.type==='trigger.dashboard_switch'&&key==='mode')options=[['toggle','ВКЛ/ВЫКЛ'],['press','Нажатие']];
                if(node.type==='device.snapshot'&&key==='mode')options=f.choices.map(mode=>[mode,snapshotModeLabels[mode]]);
                if(node.type==='scenario.call'&&key==='gesture')options=options.filter(([gesture])=>target.edges.some(edge=>edge.from===entry.id&&edge.out===({single:'next',double:'double',triple:'triple',hold:'hold'})[gesture]&&edge.kind==='control'));
                if(!options.some(([v])=>v===node.params[key])&&!node.params[key])node.params[key]=options[0]?.[0]||'';
                if(node.params[key]&&!options.some(([v])=>v===node.params[key]))options.unshift([node.params[key],'Недоступно · '+node.params[key]]);
                body.append(control(f.label,node.params[key],options,value=>{
                    set(node.type==='trigger.dashboard_switch'&&key==='count'?Number(value):value);
                    if(node.type==='trigger.dashboard_switch'&&(key==='count'||key==='mode')){
                        const outputs=nodePorts(node,'outputs');
                        graph.edges=graph.edges.filter(edge=>edge.from!==node.id||Object.hasOwn(outputs,edge.out));
                        cleanRoutes();
                    }
                    if(key==='device_id'){node.params.capability_id='';}
                    if(key==='host'){
                        if('disk' in node.params)node.params.disk='';
                        if('gpu' in node.params)node.params.gpu='0';
                    }
                    if(key==='scenario_id')node.params.entry_id='';
                    if(key==='entry_id'&&node.type==='scenario.call')node.params.gesture='';
                    if((key==='entry_id'||key==='scenario_id')&&node.type==='scenario.call'){
                        graph.edges=graph.edges.filter(edge=>!(edge.to===node.id&&edge.in.startsWith('arg:'))
                            &&!(edge.from===node.id&&edge.out.startsWith('ret:'))
                            &&!(edge.to===node.id&&edge.in==='value'&&callEntry(node)?.type==='trigger.call'));
                    }
                    if(key==='wait'&&node.type==='scenario.call'&&value==='started'){
                        graph.edges=graph.edges.filter(edge=>edge.from!==node.id||edge.out!=='completed'&&!edge.out.startsWith('ret:'));
                    }
                    if(key==='entry_id'&&node.type==='scenario.return'){
                        graph.edges=graph.edges.filter(edge=>edge.to!==node.id||!edge.in.startsWith('ret:'));
                    }
                    if(key==='capability_id'&&node.type==='device.group')node.params.device_ids=[];
                    if(key==='capability_id'&&'value' in spec.params) {
                        const cap=nodeCapability(node);
                        if(cap?.type==='boolean')node.params.value=false;
                        else if(cap?.type==='number')node.params.value=cap.min??0;
                        else if(cap?.type==='enum')node.params.value=cap.values[0];
                        else if(cap?.type==='color')node.params.value='#ffffff';
                        else node.params.value='';
                        if(node.type==='trigger.device')node.params.mode=cap?.event_only?'event':'change';
                    }
                    if(key==='value_type'&&'value' in spec.params)node.params.value=({boolean:false,number:0,string:'',color:'#ffffff',object:{},list:[]})[value];
                    if(key==='value_type'&&node.type==='flow.switch'){
                        node.params.cases=node.params.cases.slice(0,value==='boolean'?2:16)
                            .map((item,index)=>({...item,value:value==='number'?index:value==='boolean'?!!index:String(index+1)}));
                        const ports=new Set(node.params.cases.map(item=>item.id));
                        graph.edges=graph.edges.filter(edge=>edge.from!==node.id||!edge.out.startsWith('case')||ports.has(edge.out));
                    }
                    if(key==='value_type'&&node.type==='flow.sequence'){
                        node.params.steps=node.params.steps.map((_,index)=>value==='number'?index:value==='boolean'?!!index:String(index+1));
                    }
                    nodeFields(node,body);renderPorts();draw();renderFixtures();
                }));
            } else if(f.kind==='multiline'){
                const wrap=element('label','',f.label),input=element('textarea');
                input.value=node.params[key];input.rows=3;input.maxLength=4000;input.setAttribute('aria-label',f.label);
                input.addEventListener('change',()=>{set(input.value);changed();});wrap.append(input);body.append(wrap);
            } else if(f.kind==='text_parts'){
                for(let index=0;index<node.params.count;index++){
                    body.append(control('Часть '+(index+1)+' · текст без провода',node.params.parts?.[index]||'',null,value=>{
                        const parts=Array.from({length:node.params.count},(_,i)=>node.params.parts?.[i]||'');
                        parts[index]=value;set(parts);
                    }));
                }
            } else if(f.kind==='signal_channel')body.append(signalChannel(node,f.label,body));
            else if(f.kind==='portal_contract')body.append(portalContract(node,key,f.label,body));
            else if(f.kind==='scenarios')body.append(scenarioTargets(f.label,node.params[key],set));
            else if(f.kind==='device_group')body.append(groupTargets(node,f.label,set));
            else if(f.kind==='snapshot_targets')body.append(snapshotTargetPicker(node,f.label,body));
            else if(f.kind==='dashboard_key_labels'){
                const count=Math.min(4,Math.max(0,Number(node.params.count)||0));
                for(let index=0;index<count;index++){
                    const label='Клавиша '+(index+1);
                    const row=control('Подпись клавиши '+(index+1),node.params.labels?.[index]||'',null,value=>{
                        const names=Array.isArray(node.params.labels)?[...node.params.labels]:[];
                        while(names.length<=index)names.push('');
                        names[index]=value.trim();set(names);changed();renderPorts();renderLinks();scheduleDraw();
                    });
                    const input=row.querySelector('input');
                    input.maxLength=64;input.placeholder=label;body.append(row);
                }
            }
            else if(f.kind==='switch_cases')body.append(switchCases(node,f.label,body));
            else if(f.kind==='sequence_steps')body.append(sequenceSteps(node,f.label,body));
            else if(f.kind==='event_rules')body.append(eventRules(node,f.label,body));
            else if(key==='value')body.append(valueControl(f.label,node.params[key],node,set));
            else if(f.kind==='json')body.append(jsonControl(f.label,node.params[key],set));
            else {
                const dynamic=key==='count'&&['random.choice','data.aggregate','text.join','text.template'].includes(node.type);
                const update=v=>{
                    const value=f.kind==='number'?Number(v):v,previous=node.params[key];
                    set(value);
                    if(dynamic&&previous!==value&&Number.isInteger(value)&&value>=(node.type==='text.template'?1:2)&&value<=16){
                        graph.edges=graph.edges.filter(edge=>!(node.type==='random.choice'&&edge.from===node.id&&edge.out.startsWith('choice')&&Number(edge.out.slice(6))>value)
                            &&!(node.type==='data.aggregate'&&edge.to===node.id&&edge.in.startsWith('value')&&Number(edge.in.slice(5))>value)
                            &&!(['text.join','text.template'].includes(node.type)&&edge.to===node.id&&edge.in.startsWith('part')&&Number(edge.in.slice(4))>value));
                        if(node.type==='text.join'){
                            node.params.parts=Array.from({length:value},(_,i)=>node.params.parts?.[i]||'');
                            queueMicrotask(()=>nodeFields(node,body));
                        }
                        connectionsChanged();
                    }
                };
                const editor=control(f.label,node.params[key],null,update,f.kind==='number'?'number':'text');
                if(dynamic)editor.querySelector('input').addEventListener('input',event=>{update(event.target.value);changed();});
                body.append(editor);
            }
        }
        if(['signal.send','trigger.signal'].includes(node.type)){
            const subscribers=signalSubscriptions(node.params.channel,node.params.value_type);
            body.append(element('p','graph-targets-title','Сценариев подписано: '+new Set(subscribers.map(item=>item.graph)).size));
            if(node.type==='signal.send'&&subscribers.length){
                const links=element('details');links.append(element('summary','','Получатели канала'));
                for(const item of subscribers)links.append(makeButton(item.name,'Открыть узел получателя',()=>jumpToNode(item.graph,item.node)));
                body.append(links);
            }
        }
        if(node.type==='trigger.device'&&catalog.devices.some(device=>
            device.id===node.params.device_id&&device.connection_type==='lan')){
            const cap=nodeCapability(node);
            if(cap?.event_only&&cap.values?.length){
                body.append(element('p','graph-targets-title','События: '+cap.values.join(', ')));
            }
        }
    }
    function renderPorts() {
        for(const node of graph.nodes) {
            const view=views.get(node.id);if(!view)continue;
            renderNodePorts(node,view.querySelector('.graph-ports'));
            fitNode(view);
        }
    }
    function renderNodePorts(node,container) {
        container.replaceChildren();
        container.classList.toggle('graph-snapshot-ports',node.type==='device.snapshot');
        if(!catalog.nodes[node.type])return;
        for(const side of ['inputs','outputs']) {
            const column=element('div');
            const ports=nodePorts(node,side);
            const keys=node.type==='trigger.dashboard'&&side==='outputs'
                ? [...Object.keys(dashboardPortLabels),'event'].filter(key=>key in ports) : Object.keys(ports);
            for(const key of keys) {
                const type=ports[key];
                // Существующие графы могут отображать и использовать первоначальное соединение события.
                if(node.type==='trigger.dashboard'&&key==='event'&&!graph.edges.some(edge=>edge.from===node.id&&edge.out===key))continue;
                const actual=resolveType(node,type),out=side==='outputs';
                const label=portLabel(node,key);
                const point=makeButton('',(out?'Выход':'Вход')+' · '+(labels[actual]||actual)+' · '+label,()=>connect(node.id,key,out));
                point.append(element('span','graph-port-dot'),element('span','graph-port-label',label));
                point.className='graph-port'+(out?' out':'');point.dataset.port=key;point.dataset.side=side;point.dataset.kind=kindOf(actual);
                point.toggleAttribute('data-armed',out&&armed?.node===node.id&&armed.port===key);
                column.append(point);
            }
            container.append(column);
        }
    }
    function render() {
        cleanRoutes();sizeObserver.disconnect();
        const canvas=$('graph-canvas');canvas.replaceChildren();views.clear();
        for(const node of graph.nodes) {
            const card=element('article','graph-node'),head=element('div','graph-node-head');card.dataset.node=node.id;
            const actions=element('div','graph-node-actions');
            const mute=makeButton('⏻','Исключить узел из выполнения',()=>{
                if (node.muted) delete node.muted;
                else node.muted=true;
                paintMute();changed();updateActivity();draw();
            });
            function paintMute() {
                const label=node.muted?'Вернуть узел в выполнение':'Исключить узел из выполнения';
                mute.title=label;mute.setAttribute('aria-label',label);
                mute.setAttribute('aria-pressed',String(!!node.muted));
                card.toggleAttribute('data-muted',!!node.muted);
            }
            paintMute();
            const remove=makeButton('','Удалить узел',()=>removeNode(node.id));
            remove.setAttribute('aria-label','Удалить узел');
            const trash=document.createElementNS(ns,'svg');
            trash.setAttribute('viewBox','0 0 24 24');
            trash.setAttribute('aria-hidden','true');
            const outline=document.createElementNS(ns,'path');
            outline.setAttribute('d','M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7');
            trash.append(outline);remove.append(trash);
            actions.append(mute,remove);
            head.append(element('strong','',catalog.nodes[node.type]?.label||node.type),actions);
            const body=element('div','graph-node-fields'),ports=element('div','graph-ports');
            card.append(head,body,ports);
            card.addEventListener('pointerdown',event=>{if(event.button===0)select(node.id);});
            nodeFields(node,body);canvas.append(card);views.set(node.id,card);
            for(const part of [head,body,ports])sizeObserver.observe(part);
            let drag;
            head.onpointerdown=event=>{
                if(event.button!==0||!event.isPrimary||event.target.closest('button'))return;
                const bounds=card.getBoundingClientRect();
                drag={id:event.pointerId,x:(event.clientX-bounds.left)/zoom,y:(event.clientY-bounds.top)/zoom};
                head.setPointerCapture(event.pointerId);
            };
            head.onpointermove=event=>{
                if(drag?.id!==event.pointerId)return;
                const bounds=$('graph-viewport').getBoundingClientRect();
                node.x=dragCoordinate(camera.x+(event.clientX-bounds.left)/zoom-drag.x,event.ctrlKey);
                node.y=dragCoordinate(camera.y+(event.clientY-bounds.top)/zoom-drag.y,event.ctrlKey);
                positionNode(node,card);changed();scheduleDraw();
            };
            head.onlostpointercapture=event=>{if(drag?.id===event.pointerId)drag=null;};
        }
        renderPorts();updateActivity();applyView();select(selected);scheduleValidation();
    }
    function positionNode(node,card) {
        card.style.left=(node.x-camera.x)*zoom+'px';
        card.style.top=(node.y-camera.y)*zoom+'px';
    }
    function applyView() {
        const viewport=$('graph-viewport'), gridStep=gridSpacing*zoom;
        viewport.style.backgroundSize=`${gridStep}px ${gridStep}px`;
        viewport.style.setProperty('--graph-dot-radius',Math.max(.15,.9*zoom)+'px');
        viewport.style.backgroundPosition=`${(-camera.x*zoom-gridStep/2)%gridStep}px ${(-camera.y*zoom-gridStep/2)%gridStep}px`;
        $('graph-canvas').style.setProperty('--graph-zoom',zoom);
        for(const node of graph.nodes)positionNode(node,views.get(node.id));
        $('graph-zoom').textContent=Math.round(zoom*100)+'%';
        scheduleDraw();
    }
    function moveView(x,y) {
        camera={x:coordinate(x),y:coordinate(y)};
        applyView();
    }
    function zoomView(value, anchor) {
        const {clientWidth,clientHeight}=$('graph-viewport'), next=clampZoom(value);
        const point=anchor ?? {x:clientWidth/2,y:clientHeight/2};
        const shift=1/zoom-1/next;
        if(!shift)return;
        zoom=next;
        moveView(camera.x+point.x*shift,camera.y+point.y*shift);
    }
    function revealNode(id) {
        const card=views.get(id),node=graph.nodes.find(node=>node.id===id);
        if(!card||!node)return;
        const viewport=$('graph-viewport');
        moveView(node.x-Math.max(30,(viewport.clientWidth/zoom-card.offsetWidth)/2),
                 node.y-Math.max(30,(viewport.clientHeight/zoom-card.offsetHeight)/2));
    }
    function scheduleDraw() {
        if(drawFrame)return;
        drawFrame=requestAnimationFrame(()=>{drawFrame=0;draw();});
    }
    function bindBoardFullscreen() {
        const workspace=$('graph-workspace'), toggle=$('graph-fullscreen');
        let fallback=false, pending=false;
        function sync() {
            const active=fallback||document.fullscreenElement===workspace;
            workspace.toggleAttribute('data-fullscreen',active);
            workspace.toggleAttribute('data-fullscreen-fallback',fallback);
            const label=active?'Выйти из полноэкранного режима':'Развернуть на весь экран';
            toggle.title=label;
            toggle.setAttribute('aria-label',label);
            toggle.setAttribute('aria-pressed',String(active));
            toggle.querySelector('path').setAttribute('d',active
                ? 'M4 9h5V4m11 5h-5V4M9 20v-5H4m11 5v-5h5'
                : 'M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5');
            scheduleDraw();
        }
        toggle.onclick=attempt(async()=>{
            if(pending)return;
            pending=true;
            try {
                if(fallback)fallback=false;
                else if(document.fullscreenElement===workspace)await document.exitFullscreen();
                else if(workspace.requestFullscreen) {
                    try {await workspace.requestFullscreen();}
                    catch {fallback=true;}
                } else fallback=true;
            } finally {
                pending=false;
                sync();
            }
        });
        document.addEventListener('fullscreenchange',sync);
        document.addEventListener('keydown',event=>{
            if(!fallback||event.key!=='Escape')return;
            event.preventDefault();
            fallback=false;sync();toggle.focus({preventScroll:true});
        });
    }
    function bindBoardPan() {
        const viewport=$('graph-viewport');
        const fields='input,textarea,select,[contenteditable]';
        let pan=null;
        viewport.addEventListener('pointerdown',event=>{
            if(pan||!event.isPrimary||event.target.closest(fields)||event.target.closest('.graph-wires path,.graph-route-handle'))return;
            const viaMouse=event.button===2;
            const viaTouch=event.pointerType==='touch'&&event.button===0&&!event.target.closest('.graph-node,.graph-wires path');
            if(!viaMouse&&!viaTouch)return;
            pan={id:event.pointerId,x:event.clientX,y:event.clientY,origin:camera};
            viewport.setPointerCapture(event.pointerId);
            viewport.classList.add('is-panning');
            event.preventDefault();
        });
        viewport.addEventListener('pointermove',event=>{
            if(pan?.id!==event.pointerId)return;
            moveView(pan.origin.x-(event.clientX-pan.x)/zoom,pan.origin.y-(event.clientY-pan.y)/zoom);
        });
        function endPan() {
            if(!pan)return;
            const {id}=pan;pan=null;
            viewport.classList.remove('is-panning');
            if(viewport.hasPointerCapture(id))viewport.releasePointerCapture(id);
        }
        for(const type of ['pointerup','pointercancel','lostpointercapture']){
            viewport.addEventListener(type,event=>{if(pan?.id===event.pointerId)endPan();});
        }
        window.addEventListener('blur',endPan);
        viewport.addEventListener('contextmenu',event=>{if(!event.target.closest(fields))event.preventDefault();});
        viewport.addEventListener('wheel',event=>{
            if(pan||!event.deltaY||event.ctrlKey||event.target.closest('.graph-snapshot-targets')||
                event.target.closest(fields)===document.activeElement)return;
            event.preventDefault();
            const scale=event.deltaMode===1 ? 18 : event.deltaMode===2 ? viewport.clientHeight : 1;
            const delta=Math.max(-150,Math.min(150,event.deltaY*scale));
            const bounds=viewport.getBoundingClientRect();
            zoomView(zoom*Math.exp(-delta*.002),{x:event.clientX-bounds.left,y:event.clientY-bounds.top});
        },{passive:false});
        viewport.addEventListener('keydown',event=>{
            if(event.target!==viewport||event.altKey||event.ctrlKey||event.metaKey)return;
            const direction={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
            if(!Array.isArray(direction))return;
            event.preventDefault();
            moveView(camera.x+direction[0]*60/zoom,camera.y+direction[1]*60/zoom);
        });
    }
    const edgeFields=['from','out','to','in','kind'];
    const sameEdge=(left,right)=>!!left&&!!right&&edgeFields.every(key=>left[key]===right[key]);
    function cleanRoutes() {
        graph.layout??={};
        const routes=Array.isArray(graph.layout.routes)?graph.layout.routes:[];
        graph.layout.routes=routes.filter(route=>route&&graph.edges.some(edge=>sameEdge(edge,route.edge))&&Array.isArray(route.points));
        for(const route of graph.layout.routes){
            route.points=route.points.filter(point=>point&&Number.isFinite(point.x)&&Number.isFinite(point.y)
                &&Math.abs(point.x)<=coordinateLimit&&Math.abs(point.y)<=coordinateLimit).slice(0,128);
        }
        graph.layout.routes=graph.layout.routes.filter(route=>route.points.length);
        for(const edge of wireDeleteTimers.keys())if(!graph.edges.includes(edge))cancelWireDelete(edge);
        if(selectedEdge&&!graph.edges.includes(selectedEdge)){selectedEdge=selectedPoint=null;editRoute=false;}
    }
    function edgeRoute(edge,create=false) {
        let route=graph.layout.routes.find(route=>sameEdge(route.edge,edge));
        if(!route&&create){
            route={edge:Object.fromEntries(edgeFields.map(key=>[key,edge[key]])),points:[]};
            graph.layout.routes.push(route);
        }
        return route;
    }
    function selectEdge(edge,edit=false) {
        select(null);selectedEdge=edge;selectedPoint=null;editRoute=edit;
        $('graph-viewport').focus({preventScroll:true});renderLinks();scheduleDraw();
    }
    function removeEdge(edge) {
        cancelWireDelete(edge);
        if(lastLineClick?.edge===edge)lastLineClick=null;
        graph.edges=graph.edges.filter(item=>item!==edge);connectionsChanged();
    }
    function cancelWireDelete(edge) {
        clearTimeout(wireDeleteTimers.get(edge));wireDeleteTimers.delete(edge);
    }
    function addRoutePoint(edge,event,ends) {
        cancelWireDelete(edge);
        const route=edgeRoute(edge,true);
        if(route.points.length>=128){notice('У линии уже 128 точек');return;}
        const bounds=$('graph-viewport').getBoundingClientRect();
        const point={x:dragCoordinate(camera.x+(event.clientX-bounds.left)/zoom,true),
                     y:dragCoordinate(camera.y+(event.clientY-bounds.top)/zoom,true)};
        const vertices=[ends[0],...route.points,ends[1]];
        let nearest=0,distance=Infinity;
        for(let index=0;index<vertices.length-1;index++){
            const a=vertices[index],b=vertices[index+1],dx=b.x-a.x,dy=b.y-a.y;
            const ratio=dx||dy?Math.max(0,Math.min(1,((point.x-a.x)*dx+(point.y-a.y)*dy)/(dx*dx+dy*dy))):0;
            const candidate=Math.hypot(point.x-a.x-ratio*dx,point.y-a.y-ratio*dy);
            if(candidate<distance){nearest=index;distance=candidate;}
        }
        route.points.splice(nearest,0,point);
        const editing=selectedEdge===edge&&editRoute;
        selectEdge(edge,editing);changed();draw();
    }
    function bindRouteHandles() {
        const handles=$('graph-route-handles');
        handles.addEventListener('pointerdown',event=>{
            const handle=event.target.closest('.graph-route-handle');
            if(!handle||event.button!==0||!event.isPrimary)return;
            event.preventDefault();event.stopPropagation();
            selectedPoint=Number(handle.dataset.point);
            routeDrag={edge:selectedEdge,index:selectedPoint,pointer:event.pointerId};
            handles.setPointerCapture(event.pointerId);
            $('graph-viewport').focus({preventScroll:true});scheduleDraw();
        });
        handles.addEventListener('pointermove',event=>{
            if(routeDrag?.pointer!==event.pointerId)return;
            const route=edgeRoute(routeDrag.edge),bounds=$('graph-viewport').getBoundingClientRect();
            if(!route?.points[routeDrag.index])return;
            route.points[routeDrag.index]={x:dragCoordinate(camera.x+(event.clientX-bounds.left)/zoom,true),
                y:dragCoordinate(camera.y+(event.clientY-bounds.top)/zoom,true)};
            changed();scheduleDraw();
        });
        const stop=event=>{
            if(routeDrag?.pointer!==event.pointerId)return;
            routeDrag=null;
            if(handles.hasPointerCapture(event.pointerId))handles.releasePointerCapture(event.pointerId);
        };
        for(const name of ['pointerup','pointercancel','lostpointercapture'])handles.addEventListener(name,stop);
        window.addEventListener('blur',()=>{
            if(!routeDrag)return;
            const pointer=routeDrag.pointer;routeDrag=null;
            if(handles.hasPointerCapture(pointer))handles.releasePointerCapture(pointer);
        });
    }
    function roundedRoute(vertices) {
        const result=[`M${vertices[0].x},${vertices[0].y}`];
        for(let index=1;index<vertices.length-1;index++){
            const before=vertices[index-1],corner=vertices[index],after=vertices[index+1];
            const incoming=Math.hypot(corner.x-before.x,corner.y-before.y);
            const outgoing=Math.hypot(after.x-corner.x,after.y-corner.y);
            if(!incoming||!outgoing)continue;
            const radius=Math.min(12*zoom,incoming/2,outgoing/2);
            const entry={x:corner.x+(before.x-corner.x)*radius/incoming,y:corner.y+(before.y-corner.y)*radius/incoming};
            const exit={x:corner.x+(after.x-corner.x)*radius/outgoing,y:corner.y+(after.y-corner.y)*radius/outgoing};
            result.push(`L${entry.x},${entry.y} Q${corner.x},${corner.y} ${exit.x},${exit.y}`);
        }
        const last=vertices.at(-1);
        result.push(`L${last.x},${last.y}`);
        return result.join(' ');
    }
    function draw() {
        const wires=$('graph-wires'),hoverWire=$('graph-hover-wire');
        if(!wires)return;
        wires.replaceChildren();hoverWire.replaceChildren();
        const handles=$('graph-route-handles');handles.replaceChildren();
        const base=$('graph-viewport').getBoundingClientRect();
        for(const edge of graph.edges) {
            const a=views.get(edge.from)?.querySelector(`[data-side="outputs"][data-port="${edge.out}"]`),b=views.get(edge.to)?.querySelector(`[data-side="inputs"][data-port="${edge.in}"]`);
            if(!a||!b)continue;
            const ar=a.querySelector('.graph-port-dot').getBoundingClientRect(),br=b.querySelector('.graph-port-dot').getBoundingClientRect();
            const ax=ar.left+ar.width/2-base.left,ay=ar.top+ar.height/2-base.top,
                bx=br.left+br.width/2-base.left,by=br.top+br.height/2-base.top,curve=Math.max(50*zoom,Math.abs(bx-ax)*.4);
            const route=edgeRoute(edge),points=route?.points||[];
            const screen=points.map(point=>({x:(point.x-camera.x)*zoom,y:(point.y-camera.y)*zoom}));
            const xs=[ax+curve,bx-curve,ax,bx,...screen.map(point=>point.x)],ys=[ay,by,...screen.map(point=>point.y)];
            if(Math.max(...ys)<-2||Math.min(...ys)>base.height+2||Math.max(...xs)<-2||Math.min(...xs)>base.width+2)continue;
            const path=document.createElementNS(ns,'path');
            for(const key of ['from','to','out','in'])path.dataset[key]=edge[key];
            path.setAttribute('d',points.length
                ? roundedRoute([{x:ax,y:ay},...screen,{x:bx,y:by}])
                : `M${ax},${ay} C${ax+curve},${ay} ${bx-curve},${by} ${bx},${by}`);
            path.style.stroke=edge.kind==='control'?'var(--graph-control)':edge.kind==='event'?'var(--graph-event)':'var(--graph-data)';
            path.toggleAttribute('data-inactive',views.get(edge.from).hasAttribute('data-inactive')||views.get(edge.to).hasAttribute('data-inactive'));
            path.addEventListener('pointerenter',event=>{
                if(event.pointerType!=='touch'){
                    hoverWire.querySelector('[data-hover]')?.remove();
                    const highlight=path.cloneNode(false);highlight.dataset.hover='';hoverWire.append(highlight);
                }
            });
            path.addEventListener('pointerleave',()=>hoverWire.querySelector('[data-hover]')?.remove());
            path.addEventListener('click',event=>{
                event.stopPropagation();
                const double=lastLineClick?.edge===edge&&event.timeStamp-lastLineClick.time<500
                    &&Math.hypot(event.clientX-lastLineClick.x,event.clientY-lastLineClick.y)<8;
                lastLineClick=double?null:{edge,time:event.timeStamp,x:event.clientX,y:event.clientY};
                cancelWireDelete(edge);
                selectEdge(edge,double);
                if(!double)wireDeleteTimers.set(edge,setTimeout(()=>{
                    wireDeleteTimers.delete(edge);
                    if(graph.edges.includes(edge))removeEdge(edge);
                },550));
            });
            path.addEventListener('dblclick',event=>{
                event.preventDefault();event.stopPropagation();cancelWireDelete(edge);selectEdge(edge,true);
            });
            path.addEventListener('contextmenu',event=>{
                event.preventDefault();event.stopPropagation();
                addRoutePoint(edge,event,[{x:camera.x+ax/zoom,y:camera.y+ay/zoom},{x:camera.x+bx/zoom,y:camera.y+by/zoom}]);
            });
            wires.append(path);
            if(edge===selectedEdge){
                hoverWire.append(path.cloneNode(false));
                if(editRoute)for(const [index,point] of screen.entries()){
                    const handle=document.createElementNS(ns,'circle');
                    handle.classList.add('graph-route-handle');handle.dataset.point=index;
                    handle.setAttribute('cx',point.x);handle.setAttribute('cy',point.y);handle.setAttribute('r','6');
                    handle.style.stroke=path.style.stroke;
                    handle.toggleAttribute('data-selected',selectedPoint===index);
                    handles.append(handle);
                }
            }
        }
    }
    function removeNode(nodeId) {graph.nodes=graph.nodes.filter(n=>n.id!==nodeId);graph.edges=graph.edges.filter(e=>e.from!==nodeId&&e.to!==nodeId);selected=null;changed();render();renderFixtures();}
    function renderLinks() {
        $('graph-links').replaceChildren();
        if(!selected&&!selectedEdge)return;
        for(const edge of selectedEdge?[selectedEdge]:graph.edges.filter(e=>e.from===selected||e.to===selected)) {
            const name=nodeId=>{const type=graph.nodes.find(n=>n.id===nodeId).type;return catalog.nodes[type]?.label||type;};
            const source=graph.nodes.find(node=>node.id===edge.from);
            $('graph-links').append(makeButton(`${name(edge.from)} · ${portLabel(source,edge.out)} → ${name(edge.to)}`,'Удалить это соединение',()=>removeEdge(edge)));
        }
    }
    function renderVariables() {
        const parent=$('graph-variables');parent.replaceChildren();
        for(const variable of graph.variables) {
            const row=element('div','graph-variable');
            row.append(control('Имя',variable.name,null,v=>{variable.name=v;render();}),
                control('Тип',variable.type,types.map(t=>[t,labels[t]]),v=>{variable.type=v;render();}),
                control('Хранение',variable.scope,[['run','Один запуск'],['scenario','Сценарий'],['global','Общее']],v=>variable.scope=v),
                jsonControl('Начальное значение',variable.initial,v=>variable.initial=v),
                makeButton('×','Удалить переменную',()=>{graph.variables=graph.variables.filter(v=>v!==variable);changed();renderVariables();render();}));
            parent.append(row);
        }
    }
    function renderPolicy() {
        const parent=$('graph-policy');parent.replaceChildren();
        for(const [key,label] of [['timeout','Лимит времени, с'],['max_steps','Предел шагов'],['max_parallel','Веток за такт'],['cooldown','Между запусками, с']])parent.append(control(label,graph.policy[key]??catalog.policy[key],null,v=>graph.policy[key]=Number(v),'number'));
    }
    function renderFixtures() {
        const previous=new Map(fixtureReaders.map(read=>read()));
        const parent=$('graph-fixtures');parent.replaceChildren();fixtureReaders=[];
        const devices=new Map();
        for(const node of graph.nodes){
            if(node.type==='device.snapshot'){
                for(const {device_id,capability_id} of snapshotTargets(node)){
                    if(!devices.has(device_id))devices.set(device_id,new Set());
                    devices.get(device_id).add(capability_id);
                }
                continue;
            }
            const identities=node.type==='device.group'?node.params.device_ids:node.params.device_id?[node.params.device_id]:[];
            for(const identity of identities){
                const caps=devices.get(identity)||new Set();
                if(node.params.capability_id)caps.add(node.params.capability_id);
                devices.set(identity,caps);
            }
        }
        for(const [identity,caps] of devices) {
            const device=catalog.devices.find(d=>d.id===identity);if(!device)continue;
            const box=element('div','graph-fixture');box.append(element('strong','',device.name));
            const state={};let availability=previous.get(identity)?.availability||'online';
            box.append(control('Состояние',availability,[['online','В сети'],['offline','Не в сети'],['unknown','Нет данных']],v=>availability=v));
            for(const key of caps){
                const cap=device.capabilities.find(c=>c.id===key);if(!cap)continue;
                const value=previous.get(identity)?.state[key]??device.state?.[key]??(cap.type==='boolean'?false:cap.type==='number'?cap.min??0:cap.type==='enum'?cap.values[0]:cap.type==='color'?'#ffffff':'');state[key]=value;
                box.append(valueControl(cap.name||key,value,{params:{device_id:identity,capability_id:key}},v=>state[key]=v));
            }
            fixtureReaders.push(()=>[identity,{state:clone(state),availability}]);parent.append(box);
        }
    }
    function updateTestGesture() {
        const entry=graph.nodes.find(node=>node.id===$('graph-test-entry').value);
        $('graph-test-gesture').hidden=entry?.type!=='trigger.dashboard';
    }
    function sync() {graph.name=$('graph-name').value.trim();graph.enabled=$('graph-enabled').checked;graph.allow_manual=$('graph-manual').checked;graph.layout={...graph.layout,zoom,x:camera.x,y:camera.y};}
    function exportGraph() {
        sync();
        const link=element('a');
        const options={type:'application/json'};
        const formatted=new Blob([JSON.stringify(graph,null,2)+'\n'],options);
        const url=URL.createObjectURL(formatted.size<=256*1024?formatted:new Blob([JSON.stringify(graph)],options));
        link.href=url;
        link.download=(graph.name.replace(/[<>:"/\\|?*\x00-\x1f]/g,'_').replace(/[. ]+$/,'')||'scenario')+'.json';
        link.click();
        setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
    async function withGraphTransfer(button, transfer, minFrames=0) {
        const spinner=button.querySelector('.graph-transfer-spinner');
        const frames=['⠙','⠸','⠴','⠦','⠇','⠋'];
        const frameDuration=130, visibleUntil=performance.now()+minFrames*frameDuration;
        let frame=0;spinner.textContent=frames[frame];spinner.hidden=false;
        button.disabled=true;button.setAttribute('aria-busy','true');
        const timer=setInterval(()=>{frame=(frame+1)%frames.length;spinner.textContent=frames[frame];},frameDuration);
        try{
            await transfer();
        }finally{
            const remaining=visibleUntil-performance.now();
            if(remaining>0)await new Promise(resolve=>setTimeout(resolve,remaining));
            clearInterval(timer);spinner.hidden=true;spinner.textContent='';button.disabled=false;button.removeAttribute('aria-busy');
        }
    }
    async function importGraph(file) {
        if(file.size>256*1024)throw new Error('Файл сценария слишком большой');
        await withGraphTransfer($('graph-import'),async()=>{
            let data;
            try{data=JSON.parse((await file.text()).replace(/^\uFEFF/,''));}
            catch{throw new Error('Не удалось прочитать JSON сценария');}
            const incoming=data?.draft??data;
            const result=await api('/api/automation/validate','POST',{graph:incoming});
            if(!result.shape_valid)throw new Error(result.issues[0]?.message||'Некорректный конфиг сценария');
            if(incoming.nodes.some(node=>!Object.hasOwn(catalog.nodes,node.type))){
                throw new Error('В файле есть неизвестные типы нод');
            }
            const load=(discarded=false)=>{
                sync();
                const previous={current,graph,runId,traceCursor,dirty:discarded};
                current=null;graph={...incoming,enabled:false};runId=null;traceCursor=0;dirty=true;
                try{loadEditor();}
                catch{
                    ({current,graph,runId,traceCursor,dirty}=previous);loadEditor();
                    notice('Не удалось открыть конфиг сценария');return;
                }
                notice('Конфиг открыт как новый черновик');
            };
            if(dirty)confirmDiscard(load);
            else load();
        });
    }
    async function check() {
        sync();const result=await api('/api/automation/validate','POST',{graph});$('graph-validation').replaceChildren();
        validationPaused=false;
        invalidNodes=new Set((result.node_issues||result.issues).map(issue=>issue.node).filter(Boolean));paintNodeStates();
        for(const issue of result.issues)$('graph-validation').append(makeButton(issue.message,'Показать узел с ошибкой',()=>{select(issue.node);revealNode(issue.node);}));
        if(result.valid)notice(Object.keys(result.ports).length?'Граф проверен':'Граф проверен, активных веток нет');return result.valid;
    }
    async function save(publish=false) {
        if(saving)return;saving=true;
        try {
            sync();if(publish&&!await check())return;
            const result=await api('/api/automation/graphs'+(current?'/'+encodeURIComponent(current.id):''),current?'PUT':'POST',
                {graph,revision:current?.revision||0,publish,...(current?{base_enabled:current.draft.enabled}:{})});
            current=result.graph;dirty=false;signatures='';await refresh();notice(publish?'Сценарий опубликован':'Черновик сохранён');
        } finally {saving=false;}
    }
    async function startDebug() {
        await save(false);if(!current)return;
        let event;try{event=JSON.parse($('graph-test-event').value);}catch{throw new Error('Некорректные данные события');}
        const gesture=$('graph-test-gesture');
        if(!gesture.hidden){
            if(!event||typeof event!=='object'||Array.isArray(event))throw new Error('Некорректные данные события');
            event.gesture=gesture.value;
        }
        const result=await api(`/api/automation/graphs/${current.id}/debug`,'POST',{request_id:id(),entry:$('graph-test-entry').value,event,devices:Object.fromEntries(fixtureReaders.map(read=>read()))});
        follow(result.run.id);
    }
    function follow(identity){runId=identity;traceCursor=0;$('graph-trace').replaceChildren();for(const view of views.values())delete view.dataset.state;}
    async function runControl(action,extra={}) {
        if(!runId)throw new Error('Сначала начните тестовый запуск');
        await api(`/api/automation/runs/${runId}/control`,'POST',{action,...extra});await pollRun();
    }
    async function pollRun() {
        if(!runId)return;
        const identity=runId,result=await api(`/api/automation/runs/${identity}?after=${traceCursor}`);if(runId!==identity)return;
        $('graph-run-state').textContent=(result.run.debug?'Тест · ':'')+(statuses[result.run.status]||result.run.status)+(result.run.paused?' · пошаговый режим':'')+' · шагов '+result.run.steps;
        for(const record of result.trace){
            traceCursor=record.id;const entry=element('details'),summary=element('summary');
            const n=graph.nodes.find(n=>n.id===record.node),title=n?(catalog.nodes[n.type]?.label||n.type):record.node||'Сценарий';
            const signalStatus={signal_sent:'Сигнал поставлен в очередь',signal_received:'Сигнал получен',
                signal_delivered:'Сигнал доставлен',signal_skipped:'Сигнал пропущен'};
            const action=signalStatus[record.status]||statuses[record.status]||record.status;
            summary.textContent=new Date(record.time*1000).toLocaleTimeString()+' · '+title+' · '+action
                +(record.data.channel?' · '+record.data.channel:'');
            entry.append(summary,element('pre','',JSON.stringify(record.data,null,2)));$('graph-trace').append(entry);
            const targets = record.data.targets || (record.data.sender
                ? [{graph:record.data.sender,node:record.data.sender_node}]
                : record.data.scenario_id&&record.data.entry_id?[{graph:record.data.scenario_id,node:record.data.entry_id}]:[]);
            for(const target of targets){
                const destination=rows.find(row=>row.id===target.graph);
                if(destination?.draft&&target.node)entry.append(makeButton(destination.draft.name,'Открыть связанный узел',
                    ()=>jumpToNode(target.graph,target.node)));
            }
            const view=views.get(record.node);if(view)view.dataset.state=record.status;
        }
        if(result.run.error)ProjectNotice.show(result.run.error,{key:'graph-run-'+identity,passive:true});
        while($('graph-trace').children.length>200)$('graph-trace').firstChild.remove();
    }
    async function launchScenario(graphId, mode) {
        if (launching.has(graphId)) return;
        launching.add(graphId);
        try {
            const manual = mode === 'manual';
            const action = manual ? 'run' : 'dashboard-run';
            const body = manual ? {request_id:id()} : {request_id:id(),gesture:mode};
            const result = await api(`/api/automation/graphs/${encodeURIComponent(graphId)}/${action}`,'POST',body);
            follow(result.run.id);
            await pollRun();
        } finally {
            launching.delete(graphId);
        }
    }
    function scenarioRunButton(row) {
        const choices = row.can_run ? [['manual','Ручной запуск']] : [];
        for (const gesture of row.dashboard_gestures || []) {
            choices.push([gesture,'Кнопка на главной · '+dashboardPortLabels[gesture === 'single' ? 'next' : gesture]]);
        }
        const run = makeButton('ЗАПУСТИТЬ','Запустить опубликованный сценарий',async()=>{
            if (choices.length === 1) {
                await launchScenario(row.id,choices[0][0]);
            } else if (choices.length) {
                dialog('ЗАПУСТИТЬ СЦЕНАРИЙ',()=>field('Причина запуска',choices[0][0],choices),
                    input=>launchScenario(row.id,input.value));
                $('dialog-save').textContent='ЗАПУСТИТЬ';
            }
        });
        run.disabled = !choices.length;
        return run;
    }
    async function refresh() {
        const previousOptions=JSON.stringify(rows.map(row=>[row.id,row.revision]));
        const data=await api('/api/automation/graphs');rows=data.graphs;
        const latest=current&&rows.find(row=>row.id===current.id);
        if(latest&&latest.revision===current.revision&&$('graph-enabled').checked===current.draft.enabled){
            graph.enabled=latest.draft.enabled;
            $('graph-enabled').checked=latest.draft.enabled;
            current.draft.enabled=latest.draft.enabled;
        }
        if(previousOptions!==JSON.stringify(rows.map(row=>[row.id,row.revision]))){
            for(const node of graph?.nodes||[]){
                if(['scenario.set_enabled','scenario.call','signal.send','trigger.signal'].includes(node.type)){
                    const fields=views.get(node.id)?.querySelector('.graph-node-fields');
                    if(fields)nodeFields(node,fields);
                }
            }
            if(graph)renderPorts();
            scheduleDraw();
        }
        const next=JSON.stringify(data);if(next===signatures)return;signatures=next;
        $('scenario-list').replaceChildren();$('scenario-empty').hidden=rows.length>0;
        for(const row of rows) {
            const card=element('article','device-card scenario-card'),draft=row.draft,published=row.published;
            card.append(element('h3','device-name',draft?.name||row.name));
            card.append(element('p','home-hint',published?(published.enabled?'Включён':'Выключен')+' · версия '+row.revision:'Черновик'));
            if(row.last_run)card.append(element('p','scenario-status',statuses[row.last_run.status]||row.last_run.status));
            const actions=element('div','scenario-actions');
            actions.append(scenarioRunButton(row));
            if(access.admin){
                actions.append(makeButton('ИЗМЕНИТЬ','Открыть граф сценария',()=>open(row)));
                if(published)actions.append(makeButton(published.enabled?'ВЫКЛЮЧИТЬ':'ВКЛЮЧИТЬ','Изменить доступность сценария',async()=>{await api(`/api/automation/graphs/${row.id}/enabled`,'POST',{enabled:!published.enabled,revision:row.revision});signatures='';await refresh();}));
                actions.append(makeButton('УДАЛИТЬ','Удалить сценарий',()=>dialog('УДАЛИТЬ СЦЕНАРИЙ',()=>{$('dialog-fields').append(element('p','home-hint',draft.name));},async()=>{await api('/api/automation/graphs/'+row.id,'DELETE');if(current?.id===row.id){dirty=false;newGraphFresh();}signatures='';await refresh();},true)));
            }
            card.append(actions);$('scenario-list').append(card);
        }
        ProjectNotice.report($('scenario-feedback'),data.error||'',{passive:true});
    }
    function setup() {
        $('scenario-add').onclick=newGraph;
        $('graph-name').oninput=changed;$('graph-enabled').onchange=changed;$('graph-manual').onchange=changed;
        const palette=$('graph-palette'),groups=new Map();
        const workspace=$('graph-workspace'),preview=element('article','graph-node-preview');
        preview.hidden=true;preview.inert=true;preview.setAttribute('aria-hidden','true');workspace.append(preview);
        const hidePreview=()=>{preview.hidden=true;preview.classList.remove('graph-node');preview.replaceChildren();};
        function showPreview(type,button) {
            const node=createNode(type),head=element('div','graph-node-head');
            head.append(element('strong','',catalog.nodes[type].label));
            const fields=element('div','graph-node-fields'),ports=element('div','graph-ports');
            nodeFields(node,fields);renderNodePorts(node,ports);
            preview.replaceChildren(head,fields,ports);preview.classList.add('graph-node');preview.hidden=false;
            preview.style.maxHeight=Math.max(0,workspace.clientHeight-20)+'px';
            const bounds=workspace.getBoundingClientRect(),anchor=button.getBoundingClientRect();
            const left=Math.min(anchor.right-bounds.left+12,workspace.clientWidth-preview.offsetWidth-10);
            const top=Math.min(anchor.top-bounds.top,workspace.clientHeight-preview.offsetHeight-10);
            preview.style.left=Math.max(10,left)+'px';preview.style.top=Math.max(10,top)+'px';
        }
        palette.addEventListener('scroll',()=>{
            if(preview.hidden)return;
            const hovered=palette.querySelector('button:hover');
            if(hovered)showPreview(hovered.dataset.nodeType,hovered);
            else hidePreview();
        });
        window.addEventListener('resize',hidePreview);
        document.addEventListener('fullscreenchange',hidePreview);
        for(const type of catalog.order) {
            const spec=catalog.nodes[type];
            if(!groups.has(spec.group)){const group=element('details');group.open=true;group.append(element('summary','',spec.group));palette.append(group);groups.set(spec.group,group);}
            const add=makeButton(spec.label,'Добавить узел «'+spec.label+'»',()=>{
                hidePreview();
                const view=$('graph-viewport'),left=camera.x+30/zoom,top=camera.y+30/zoom;
                let x=left,y=top;
                for(let tries=0;tries<512;tries++) {
                    const occupied=graph.nodes.some(n=>x<n.x+nodeWidth+20&&x+nodeWidth+20>n.x&&y<n.y+(views.get(n.id)?.offsetHeight||300)+20&&y+340>n.y);
                    if(!occupied)break;
                    x+=nodeWidth+20;if(x>left+Math.max(560,view.clientWidth/zoom)-nodeWidth){x=left;y+=360;}
                }
                const n=createNode(type,coordinate(x),coordinate(y));graph.nodes.push(n);selected=n.id;changed();render();renderFixtures();
            });
            add.dataset.nodeType=type;
            add.addEventListener('pointerenter',event=>{if(event.pointerType!=='touch')showPreview(type,add);});
            add.addEventListener('pointerleave',hidePreview);
            add.addEventListener('focus',()=>{if(add.matches(':focus-visible'))showPreview(type,add);});
            add.addEventListener('blur',hidePreview);
            groups.get(spec.group).append(add);
        }
        $('graph-save').onclick=attempt(()=>save(false));$('graph-publish').onclick=attempt(()=>save(true));$('graph-check').onclick=attempt(check);
        $('graph-export').onclick=attempt(()=>withGraphTransfer($('graph-export'),exportGraph,3));
        const fileInput=$('graph-import-file');
        $('graph-import').onclick=()=>fileInput.click();
        fileInput.onchange=attempt(async()=>{
            const file=fileInput.files[0];fileInput.value='';
            if(file)await importGraph(file);
        });
        $('graph-plus').onclick=()=>zoomView(zoom+.1);$('graph-minus').onclick=()=>zoomView(zoom-.1);
        $('graph-home').onclick=()=>{
            if(graph.nodes.length)revealNode(graph.nodes[0].id);
            else moveView(0,0);
        };
        bindBoardPan();
        bindRouteHandles();
        bindBoardFullscreen();
        $('graph-add-variable').onclick=()=>{graph.variables.push({name:'value'+(graph.variables.length+1),type:'number',scope:'run',initial:0});changed();renderVariables();render();};
        $('graph-debug').onclick=attempt(startDebug);
        $('graph-test-entry').onchange=updateTestGesture;
        for(const action of ['step','continue','pause','cancel'])$('graph-'+action).onclick=attempt(()=>runControl(action));
        $('graph-advance').onclick=attempt(()=>runControl('advance',{seconds:Number($('graph-seconds').value)}));
        $('graph-event-send').onclick=attempt(()=>runControl('event',{event:JSON.parse($('graph-test-event').value)}));
        $('graph-fixture-send').onclick=attempt(()=>runControl('devices',{devices:Object.fromEntries(fixtureReaders.map(read=>{const [key,value]=read();return [key,value.state];}))}));
        new ResizeObserver(scheduleDraw).observe($('graph-viewport'));
        document.addEventListener('keydown',event=>{
            if($('graph-editor').hidden||!$('settings-scenarios').checkVisibility())return;
            if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){event.preventDefault();attempt(()=>save(false))();}
            if(event.key==='Escape'){hidePreview();armed=null;selectedEdge=selectedPoint=null;editRoute=false;renderPorts();scheduleDraw();}
            if(event.key==='Delete'&&!event.target.closest('input,textarea,select')){
                if(selectedEdge&&selectedPoint!==null){
                    edgeRoute(selectedEdge)?.points.splice(selectedPoint,1);selectedPoint=null;connectionsChanged();
                }else if(selectedEdge)removeEdge(selectedEdge);
                else if(selected)removeNode(selected);
            }
        });
        window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
        newGraphFresh();
    }
    window.HomeScenarios={async refresh(rights,snapshot){
        access=rights;$('scenario-add').hidden=!rights.admin;$('graph-editor').hidden=!rights.admin;
        if(busy)return;busy=true;
        try{
            await window.HomeAPIs.refresh(rights);
            const next=JSON.stringify([snapshot?.rooms,snapshot?.devices.map(d=>[d.id,d.name,d.room_id,d.capabilities])]);
            if(rights.admin&&(!catalog||next!==catalogSignature||Date.now()-catalogAt>30000)){
                const first=!catalog;catalog=await api('/api/automation/catalog');catalogSignature=next;catalogAt=Date.now();
                if(first)setup();else{render();renderFixtures();}
            }
            await refresh();await pollRun();
        }catch(error){ProjectNotice.report($('scenario-feedback'),error.message,{passive:true});}
        finally{busy=false;}
    }};
})();
