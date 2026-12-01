(() => {
    const {api, field, dialog, refresh, element, button, snapshot} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    const triggers = [['manual','Вручную'],['button','Нажатие кнопки ESP / LAN'],['state','Изменение состояния'],['event','Событие кнопки'],['camera_motion','Движение камеры · CamLAN'],['api','Изменение ответа API'],['interval','Каждые N секунд'],['daily','Ежедневно'],['external','Именованное событие']];
    const statuses = {queued:'В очереди',running:'Выполняется',waiting:'Ожидание',succeeded:'Выполнен',reported:'Выполнен по сообщениям устройств',dispatched:'Отправлено · конечный результат не подтверждён',failed:'Ошибка',cancelled:'Отменён',interrupted:'Прерван при остановке',skipped:'Условия не выполнены'};
    let rights = {}, pending = false, signature = '';
    const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2,'0')).join('');
    function input(parent,label,value,options) {
        const wrap=element('label','dialog-field');wrap.append(element('span','',label));
        const control=element(options?'select':'input');control.setAttribute('aria-label',label);
        if(options) for(const [key,title] of options){const opt=element('option','',title);opt.value=key;control.append(opt);}
        control.value=value;wrap.append(control);parent.append(wrap);return control;
    }
    function timeInput(parent,label,value,{base=1,min=1,max=86400,step=1}={}) {
        const control=input(parent,label,value);control.type='number';
        const unit=input(parent,label+' — единицы',base,[[1,'Секунды'],[60,'Минуты']]);let previous=base;
        function bounds(){const factor=base/Number(unit.value);control.min=min*factor;control.max=max*factor;control.step=step?step*factor:'any';}
        unit.onchange=()=>{control.value=Number(control.value)*previous/Number(unit.value);previous=Number(unit.value);bounds();};bounds();
        return ()=>{
            const value=Number((Number(control.value)*Number(unit.value)/base).toPrecision(14));
            const n=step?(value-min)/step:0;
            if(control.value==='' || !Number.isFinite(value) || value<min || value>max || step && Math.abs(n-Math.round(n))>1e-7)
                throw new Error(label+': проверьте диапазон и шаг');
            return value;
        };
    }
    function target(parent, initial={}, mode='condition') {
        const buttonCap=c=>c.type==='boolean' && c.readable && !c.writable && !c.event_only;
        const devices=snapshot().devices.filter(d=>mode!=='button' || d.connection_type==='lan' && d.capabilities.some(buttonCap));
        const device=input(parent,'Устройство',initial.device_id || devices[0]?.id || '',devices.map(d=>[d.id,d.name]));
        const details=element('div');parent.append(details);let cap,value,op,timeValue;
        function buildValue() {
            details.querySelectorAll('.scenario-value').forEach(node=>node.remove());
            const box=element('div','scenario-value');details.append(box);
            const d=devices.find(d=>d.id===device.value), c=d?.capabilities.find(c=>c.id===cap.value);
            if(mode==='button')return;
            if(mode==='condition')op=input(box,'Сравнение',initial.operator || 'eq',c?.type==='number'
                ? [['eq','Равно'],['ne','Не равно'],['gt','Больше'],['gte','Не меньше'],['lt','Меньше'],['lte','Не больше']]
                : [['eq','Равно'],['ne','Не равно']]);
            const options=c?.type==='boolean' ? [['false',c.boolean_labels?.[0] || 'Выключено'],['true',c.boolean_labels?.[1] || 'Включено']]
                : c?.type==='enum' ? c.values.map((v,i)=>[JSON.stringify(v),c.value_labels?.[i] || String(v)]) : null;
            const selected=initial.value ?? (c?.type==='boolean'?false:c?.type==='number'?c.min ?? 0:c?.type==='enum'?c.values[0]:'');
            timeValue=null;
            if(c?.time_base_seconds){
                const limits=mode==='command'?{min:c.min??-Infinity,max:c.max??Infinity,step:c.step??0}:{min:-Infinity,max:Infinity,step:0};
                timeValue=timeInput(box,'Значение',selected,{base:c.time_base_seconds,...limits});return;
            }
            value=input(box,'Значение',options?JSON.stringify(selected):selected,options);
            if(c?.type==='color') {value.type='color';value.value=/^#[0-9a-f]{6}$/i.test(selected)?selected:'#ffffff';}
            if(c?.type==='number') {value.type='number';value.step='any';}
            value.maxLength=1024;
        }
        function buildCaps() {
            details.replaceChildren();
            const d=devices.find(d=>d.id===device.value);
            const caps=(d?.capabilities || []).filter(c=>mode==='button'?buttonCap(c):mode==='command'?c.writable:mode==='event'?c.event_only:c.readable && !c.event_only);
            cap=input(details,'Возможность',caps.some(c=>c.id===initial.capability_id)?initial.capability_id:caps[0]?.id || '',caps.map(c=>[c.id,c.name || c.id]));
            cap.onchange=()=>{initial={};buildValue();};buildValue();
        }
        device.onchange=()=>{initial={};buildCaps();};buildCaps();
        return () => {
            const c=devices.find(d=>d.id===device.value)?.capabilities.find(c=>c.id===cap.value);
            if(!c)throw new Error('Выберите устройство и подходящую возможность.');
            if(mode==='button')return {device_id:device.value,capability_id:cap.value,operator:'eq',value:true};
            const data={device_id:device.value,capability_id:cap.value,value:timeValue?timeValue():c.type==='number'?Number(value.value):['boolean','enum'].includes(c.type)?JSON.parse(value.value):value.value};
            if(mode==='condition')data.operator=op.value;
            return data;
        };
    }
    function apiTarget(parent, initial={}) {
        const sources=window.HomeAPIs.sources();
        const source=input(parent,'Источник API',initial.source_id || sources[0]?.id || '',sources.map(s=>[s.id,s.name]));
        const details=element('div');parent.append(details);let value,op,kind;
        function build() {
            details.replaceChildren();const current=sources.find(s=>s.id===source.value);
            kind=current?.mode==='http'?'boolean':current?.value_type;
            op=input(details,'Сравнение',initial.operator || 'eq',kind==='number'
                ? [['eq','Равно'],['ne','Не равно'],['gt','Больше'],['gte','Не меньше'],['lt','Меньше'],['lte','Не больше']]
                : [['eq','Равно'],['ne','Не равно']]);
            const options=kind==='boolean' ? current?.mode==='http' ? [['true','Сервер отвечает'],['false','Сервер не отвечает']] : [['true','Да'],['false','Нет']] : null;
            value=input(details,'Значение',initial.value ?? (kind==='boolean'?true:kind==='number'?0:''),options);
            if(kind==='number'){value.type='number';value.step='any';}value.maxLength=1024;
            if(!current)details.append(element('p','home-hint','Сначала добавьте источник в «ИСТОЧНИКИ API».'));
        }
        source.onchange=()=>{initial={};build();};build();
        return ()=>{
            if(!sources.some(s=>s.id===source.value))throw new Error('Выберите источник API');
            if(kind==='number' && (value.value==='' || !Number.isFinite(Number(value.value))))throw new Error('Введите число для сравнения API');
            return {source_id:source.value,operator:op.value,value:kind==='boolean'?value.value==='true':kind==='number'?Number(value.value):value.value};
        };
    }
    async function editor(scenario=null) {
        let wolTargets=[],wolError='';
        let cameras=[],cameraError='';
        try {wolTargets=(await api('/api/scenario-wol-devices')).devices;}
        catch(error){wolError=error.message;}
        try {cameras=(await api('/api/scenario-cameras')).cameras;}
        catch(error){cameraError=error.message;}
        dialog(scenario?'ИЗМЕНИТЬ СЦЕНАРИЙ':'НОВЫЙ СЦЕНАРИЙ', () => {
            const title=field('Название сценария',scenario?.name || '');
            const enabled=field('Сценарий',String(scenario?.enabled ?? false),[['false','Выключен'],['true','Включён']]);
            const manual=field('Ручной запуск пользователями',String(scenario?.allow_manual ?? false),[['false','Только администратор'],['true','Пользователи с правом управления']]);
            function triggerInput(parent,savedTrigger={},primary=false) {
            const savedDevice=snapshot().devices.find(d=>d.id===savedTrigger?.device_id);
            const savedCap=savedDevice?.capabilities.find(c=>c.id===savedTrigger?.capability_id);
            const savedButton=savedTrigger?.type==='state' && savedTrigger.operator==='eq' && savedTrigger.value===true &&
                savedDevice?.connection_type==='lan' && savedCap?.type==='boolean' && savedCap.readable && !savedCap.writable && !savedCap.event_only;
            const kind=input(parent,primary?'Когда запускать':'Или когда',savedButton?'button':savedTrigger?.type || 'manual',
                primary?triggers:triggers.filter(([value])=>value!=='manual'));
            const triggerFields=element('div');parent.append(triggerFields);let readTrigger;
            function triggerEditor() {
                triggerFields.replaceChildren();const old=savedTrigger?.type===kind.value || kind.value==='button' && savedButton?savedTrigger:{};
                if(kind.value==='button')readTrigger=target(triggerFields,old,'button');
                else if(['state','event'].includes(kind.value))readTrigger=target(triggerFields,old,kind.value==='event'?'event':'condition');
                else if(kind.value==='api')readTrigger=apiTarget(triggerFields,old);
                else if(kind.value==='camera_motion') {
                    const camera=input(triggerFields,'Камера CamLAN',old.camera_id || cameras[0]?.id || '',
                        cameras.map(camera=>[camera.id,camera.name]));
                    const hint=element('p','home-hint');triggerFields.append(hint);
                    const describe=()=>{
                        const selected=cameras.find(item=>item.id===camera.value);
                        hint.textContent=cameraError || (!selected?'Сначала добавьте и включите IP-камеру в CamLAN.':
                            selected.detection_enabled?'Сценарий запускается при новом движении только этой камеры. Пауза между запусками задаётся ниже.':
                            'В CamLAN включите у камеры «ОБНАРУЖЕНИЕ ДВИЖЕНИЯ» и «ДВИЖЕНИЕ ДЛЯ СЦЕНАРИЕВ HOMELAN».');
                    };
                    camera.onchange=describe;describe();
                    readTrigger=()=>{if(!cameras.some(item=>item.id===camera.value))throw new Error('Выберите камеру CamLAN');return {camera_id:camera.value};};
                }
                else if(kind.value==='interval') {const read=timeInput(triggerFields,'Интервал',old.seconds || 60,{min:10,max:86400});readTrigger=()=>({seconds:read()});}
                else if(kind.value==='daily') {const c=input(triggerFields,'Время на сервере',old.time || '12:00');c.type='time';readTrigger=()=>({time:c.value});}
                else if(kind.value==='external') {const c=input(triggerFields,'Имя события',old.name || '');c.maxLength=64;readTrigger=()=>({name:c.value});}
                else readTrigger=()=>({});
            }
            kind.onchange=triggerEditor;triggerEditor();
            return ()=>({type:kind.value==='button'?'state':kind.value,...readTrigger()});
            }
            const triggerBlock=element('div');$('dialog-fields').append(triggerBlock);
            const readTrigger=triggerInput(triggerBlock,scenario?.trigger,true);
            const additionalBlock=element('div');$('dialog-fields').append(additionalBlock);
            const triggerReaders=[];
            function addTrigger(value={type:'button'}) {
                if(additionalBlock.children.length>=7)return;
                const row=element('div','scenario-row');additionalBlock.append(row);
                const read=triggerInput(row,value);
                triggerReaders.push({row,read});row.append(button('УБРАТЬ ПРИЧИНУ ЗАПУСКА',()=>row.remove()));
            }
            (scenario?.additional_triggers || []).forEach(addTrigger);
            $('dialog-fields').append(button('ДОБАВИТЬ ПРИЧИНУ ЗАПУСКА',()=>addTrigger()));
            $('dialog-fields').append(element('h3','scenario-editor-title','УСЛОВИЯ'));
            const conditionMode=input($('dialog-fields'),'Связь условий',scenario?.conditions_mode || 'all',
                [['all','И — выполнены все условия'],['any','ИЛИ — выполнено хотя бы одно']]);
            const conditions=element('div');$('dialog-fields').append(conditions);
            function conditionList(parent,values,depth=0) {
                const rows=element('div');parent.append(rows);const readers=[];
                function add(value={}) {
                    if(rows.children.length>=8)return;
                    const row=element('div','scenario-row');rows.append(row);
                    const options=[['device','Устройство'],['api','API'],['time','Время и дни']];
                    if(depth<3)options.push(['group','Группа И / ИЛИ']);
                    const kind=input(row,'Тип условия',value.type || (value.source_id?'api':'device'),options);
                    const details=element('div');row.append(details);let read;
                    function build() {
                        details.replaceChildren();
                        const old=(value.type || (value.source_id?'api':'device'))===kind.value?value:{};
                        if(kind.value==='group') {
                            const mode=input(details,'Связь группы',old.mode || 'all',
                                [['all','И — выполнены все'],['any','ИЛИ — выполнено хотя бы одно']]);
                            const children=conditionList(details,old.conditions?.length?old.conditions:[{}],depth+1);
                            read=()=>({type:'group',mode:mode.value,conditions:children()});
                        } else if(kind.value==='time') {
                            const days=new Set(old.days || [0,1,2,3,4,5,6]);
                            const week=element('div','scenario-days');details.append(week);
                            ['ПН','ВТ','СР','ЧТ','ПТ','СБ','ВС'].forEach((name,index)=>{
                                const day=button(name,()=>{
                                    if(days.has(index))days.delete(index);else days.add(index);
                                    day.setAttribute('aria-pressed',String(days.has(index)));
                                });
                                day.setAttribute('aria-pressed',String(days.has(index)));day.setAttribute('aria-label','День '+name);week.append(day);
                            });
                            const start=input(details,'С',old.start || '00:00');start.type='time';
                            const end=input(details,'До',old.end || '00:00');end.type='time';
                            read=()=>{if(!days.size)throw new Error('Выберите дни недели');return {type:'time',days:[...days].sort(),start:start.value,end:end.value};};
                        } else read=kind.value==='api'?apiTarget(details,old):target(details,old);
                        const duration=timeInput(details,'Держится',old.for_seconds || 0,{min:0,max:86400});
                        const fields=read;read=()=>({...fields(),for_seconds:duration()});
                    }
                    kind.onchange=build;build();readers.push({row,read:()=>read()});
                    row.append(button('УБРАТЬ УСЛОВИЕ',()=>row.remove()));
                }
                values.forEach(add);parent.append(button('ДОБАВИТЬ УСЛОВИЕ',()=>add()));
                return ()=>readers.filter(v=>v.row.isConnected).map(v=>v.read());
            }
            const readConditions=conditionList(conditions,scenario?.conditions || []);
            $('dialog-fields').append(element('h3','scenario-editor-title','ДЕЙСТВИЯ · ПО ПОРЯДКУ'));
            function actionList(parent,initial,required) {
            const actions=element('div');parent.append(actions);const actionReaders=[];
            function addAction(old={type:snapshot().devices.some(d=>d.capabilities.some(c=>c.writable))?'command':'delay',seconds:1}) {
                if(actions.children.length>=16)return;
                const row=element('div','scenario-row');actions.append(row);
                const type=input(row,'Действие',old.type,old.type==='plugin'?[['plugin','Установленное расширение']]:[['command','Команда устройству'],['toggle','Переключить ВКЛ / ВЫКЛ'],['wol','Wake-on-LAN'],['alerts','HomeLAN Alerts'],['delay','Подождать']]);
                const details=element('div');row.append(details);let read;
                function build() {
                    details.replaceChildren();
                    if(type.value==='command')read=target(details,old,'command');
                    else if(type.value==='toggle') {
                        const devices=snapshot().devices.filter(d=>d.capabilities.some(c=>c.type==='boolean' && c.readable && c.writable));
                        const device=input(details,'Устройство',old.device_id || devices[0]?.id || '',devices.map(d=>[d.id,d.name]));
                        const capability=input(details,'Возможность',old.capability_id || '',[]);
                        function choices(){
                            capability.replaceChildren();
                            for(const c of devices.find(d=>d.id===device.value)?.capabilities.filter(c=>c.type==='boolean' && c.readable && c.writable) || []){
                                const option=element('option','',c.name);option.value=c.id;capability.append(option);
                            }
                            if([...capability.options].some(o=>o.value===old.capability_id))capability.value=old.capability_id;
                        }
                        device.onchange=choices;choices();
                        details.append(element('p','home-hint','Переключает последнее свежее ВКЛ/ВЫКЛ. Если показания устарели, сначала запросит состояние. Старый кэш для выбора команды не используется.'));
                        read=()=>{if(!capability.value)throw new Error('Выберите управляемое ВКЛ/ВЫКЛ');return {device_id:device.value,capability_id:capability.value};};
                    }
                    else if(type.value==='wol') {
                        const device=input(details,'Компьютер из InfoLAN',old.wol_target || wolTargets[0]?.id || '',wolTargets.map(d=>[d.id,d.name]));
                        details.append(element('p','home-hint',wolError || 'Magic packet отправит сам HomeLAN. InfoLAN может быть выключен. Данные берутся из его конфигурации; включение ПК не считается подтверждённым.'));
                        read=()=>{if(!device.value)throw new Error('Добавьте устройство с правильным MAC в конфиг InfoLAN');return {wol_target:device.value};};
                    }
                    else if(type.value==='alerts'){
                        const level=input(details,'Уровень опасности',old.level || 'info',window.HomeAlerts.levels);
                        const text=input(details,'Текст push',old.text || '');text.maxLength=1000;
                        details.append(element('p','home-hint','Уведомление сохранится в очередь включённых VPS. Подключения — вкладка «Уведомления».'));
                        read=()=>{if(!text.value.trim())throw new Error('Введите текст push');return {level:level.value,text:text.value};};
                    }
                    else if(type.value==='delay'){const seconds=timeInput(details,'Ожидание',old.seconds || 1,{max:3600});read=()=>({seconds:seconds()});}
                    else {details.append(element('p','home-hint',old.name+' · параметры установленного расширения сохраняются'));read=()=>({name:old.name,arguments:old.arguments,targets:old.targets});}
                }
                type.onchange=build;build();actionReaders.push({row,read:()=>({type:type.value,...read()})});
                row.append(button('УБРАТЬ ДЕЙСТВИЕ',()=>row.remove()));
            }
            initial.forEach(addAction);if(required && !initial.length)addAction();
            parent.append(button('ДОБАВИТЬ ДЕЙСТВИЕ',()=>addAction()));
            return ()=>actionReaders.filter(v=>v.row.isConnected).map(v=>v.read());
            }
            const thenBlock=element('div');$('dialog-fields').append(thenBlock);
            const readActions=actionList(thenBlock,scenario?.actions || [],true);
            $('dialog-fields').append(element('h3','scenario-editor-title','ИНАЧЕ'));
            const elseBlock=element('div');$('dialog-fields').append(elseBlock);
            const readElse=actionList(elseBlock,scenario?.else_actions || [],false);
            const cooldown=timeInput($('dialog-fields'),'Минимум между запусками',scenario?.cooldown_seconds ?? 2,{min:0,max:3600});
            const timeout=timeInput($('dialog-fields'),'Лимит выполнения',scenario?.timeout_seconds ?? 300,{max:86400});
            $('dialog-fields').append(element('p','home-hint','Условия проверяются по свежим показаниям перед выполнением. После перезапуска Home сценарий не продолжается; пропущенные запуски не догоняются.'));
            return () => ({name:title.value,enabled:enabled.value==='true',allow_manual:manual.value==='true',
                trigger:readTrigger(),additional_triggers:triggerReaders.filter(v=>v.row.isConnected).map(v=>v.read()),
                conditions_mode:conditionMode.value,conditions:readConditions(),
                actions:readActions(),else_actions:readElse(),cooldown_seconds:cooldown(),timeout_seconds:timeout()});
        }, data => api('/api/scenarios'+(scenario?'/'+encodeURIComponent(scenario.id):''),scenario?'PUT':'POST',data()));
    }
    $('scenario-add').onclick=()=>editor();
    async function act(path,body) {
        try {await api(path,'POST',body);signature='';await window.HomeScenarios.refresh(rights);}
        catch(error){ProjectNotice.report($('scenario-feedback'), error.message);}
    }
    window.HomeScenarios={
        async refresh(access) {
            rights=access;$('scenario-add').hidden=!rights.admin;
            if(pending)return;pending=true;
            try {
                await window.HomeAPIs.refresh(rights);
                const data=await api('/api/scenarios');ProjectNotice.report($('scenario-feedback'), data.error || '',{passive:true});
                const next=JSON.stringify([rights.admin,data]);if(next===signature)return;signature=next;
                $('scenario-list').replaceChildren();$('scenario-empty').hidden=data.scenarios.length>0;
                for(const scenario of data.scenarios) {
                    const card=element('article','device-card scenario-card');card.dataset.scenario=scenario.id;
                    card.append(element('h3','device-name',scenario.name),element('p','home-hint',(scenario.enabled?'Включён':'Выключен')+' · шагов: '+scenario.action_count));
                    const last=scenario.last_run;
                    card.append(element('p','scenario-status',last?(statuses[last.status] || last.status):'Ещё не запускался'));
                    ProjectNotice.show(last?.error ? scenario.name+': '+last.error : '',{key:'scenario-'+scenario.id,passive:true});
                    const actions=element('div','scenario-actions');
                    const run=button('ЗАПУСТИТЬ',()=>act('/api/scenarios/'+encodeURIComponent(scenario.id)+'/run',{request_id:requestId()}));
                    run.disabled=!scenario.can_run || !!last && ['queued','running','waiting'].includes(last.status);actions.append(run);
                    if(scenario.can_cancel)actions.append(button('ОСТАНОВИТЬ',()=>act('/api/scenario-runs/'+encodeURIComponent(last.id)+'/cancel',{})));
                    if(rights.admin) {
                        actions.append(button('ИЗМЕНИТЬ',()=>editor(scenario)));
                        const remove=button('УДАЛИТЬ',()=>dialog('УДАЛИТЬ СЦЕНАРИЙ',()=>{
                            $('dialog-fields').append(element('p','home-hint','Сценарий «'+scenario.name+'» будет удалён. Выполненные действия не откатываются.'));
                        },()=>api('/api/scenarios/'+encodeURIComponent(scenario.id),'DELETE'),true));remove.classList.add('warning');actions.append(remove);
                    }
                    card.append(actions);$('scenario-list').append(card);
                }
            } catch(error){ProjectNotice.report($('scenario-feedback'), error.message);}
            finally {pending=false;}
        }
    };
})();
