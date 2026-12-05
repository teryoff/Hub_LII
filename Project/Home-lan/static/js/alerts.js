(() => {
    'use strict';
    const {api}=window.HomeLANUI, $=id=>document.getElementById(id);
    const list=$('alerts-list'),create=$('alerts-create'),feedback=$('alerts-feedback');
    const panel=$('settings-alerts');
    const levels=[['info','Информация'],['warning','Предупреждение'],['danger','Опасность'],['critical','Критично']];
    let loaded=false,admin=false,loading=false;
    const el=(tag,cls,text)=>{const n=document.createElement(tag);n.className=cls||'';if(text)n.textContent=text;return n;};
    function field(parent,label,name,type='text',value='') {
        const wrap=el('label','',label),input=el('input');input.name=name;input.type=type;input.value=value;
        input.autocomplete=type==='password'?'new-password':'off';wrap.append(input);parent.append(wrap);return input;
    }
    function button(parent,text,action,title=text) {
        const b=el('button','ui-button',text);b.type='button';b.title=title;b.onclick=action;parent.append(b);return b;
    }
    async function refreshList() {
        if(loading||!admin)return;loading=true;
        try {
            const data=await api('/api/alerts/servers');list.replaceChildren();
            $('alerts-package').textContent=data.package_error||('Шунт в Offline: '+data.bundled_version);
            $('alerts-empty').hidden=data.servers.length>0;
            data.servers.forEach(card);loaded=true;
        } catch(error){feedback.textContent=error.message;}finally{loading=false;}
    }
    function card(server) {
        const root=el('article','device-card connection-card alerts-card');root.dataset.state=server.installed?'ready':'';
        root.append(el('h3','',server.name),el('p','home-hint alerts-address',server.host+':'+server.port));
        const status=el('p','connection-status',server.installed?(server.enabled?'Отправка включена':'Отправка выключена'):'Не установлен');root.append(status);
        const actions=el('div','connection-actions');root.append(actions);
        const notice='homelan-alerts-'+server.id;
        let busy=false,spinner=null,timer=null;
        async function run(work){
            if(busy)return;busy=true;root.dataset.state='busy';
            const previousStatus=status.textContent;
            const controls=[...root.querySelectorAll('button,input')],states=controls.map(c=>c.disabled);controls.forEach(c=>c.disabled=true);
            const frames=['⠙','⠸','⠴','⠦','⠇','⠋'];let frame=0;
            spinner=el('span','alerts-progress',frames[0]);status.replaceChildren(spinner,document.createTextNode(' Выполняется'));
            timer=setInterval(()=>{spinner.textContent=frames[frame=(frame+1)%frames.length];},130);
            try{await work();root.dataset.state='ready';}
            catch(error){
                status.textContent=previousStatus;root.dataset.state='error';
                ProjectNotice.error(server.name+' — '+error.message,{key:notice});
            }
            finally{clearInterval(timer);spinner?.remove();busy=false;controls.forEach((c,i)=>c.disabled=states[i]);}
        }
        const checkVersion=button(actions,'ПРОВЕРИТЬ',()=>run(async()=>{
            const result=await api('/api/alerts/servers/'+server.id+'/check','POST',{});
            status.textContent=result.version+' · '+({update:'Доступна обнова '+result.bundled_version,current:'Обновлений нет',newer:'На VPS версия новее локальной'})[result.status];
        }));
        checkVersion.disabled=!server.installed;
        const enabled=button(actions,server.enabled?'ВЫКЛЮЧИТЬ':'ВКЛЮЧИТЬ',()=>run(async()=>{
            await api('/api/alerts/servers/'+server.id,'PATCH',{enabled:!server.enabled});await refreshList();
        }));
        enabled.disabled=!server.installed;
        const test=button(actions,'ТЕСТ',()=>run(async()=>{
            const {job}=await api('/api/alerts/servers/'+server.id+'/test','POST',{});
            if(job.status==='failed')throw new Error(job.message);
            status.textContent=job.message;
        }));
        test.disabled=!server.installed;
        let deleteArmed=false,mode='install';
        const remove=button(actions,'УДАЛИТЬ',()=>{
            if(busy)return;
            if(server.installed||server.has_identity){setMode('remove');return;}
            if(!deleteArmed){deleteArmed=true;remove.textContent='ПОДТВЕРДИТЬ';status.textContent='Установка на этот VPS не начиналась. Удалить пустое подключение?';return;}
            run(async()=>{await api('/api/alerts/servers/'+server.id,'DELETE',{});await refreshList();});
        },'Удалить шунт с VPS через SSH и затем убрать подключение');
        const details=el('details'),summary=el('summary','',server.installed?'ОБНОВИТЬ ЧЕРЕЗ SSH':'УСТАНОВИТЬ НА VPS');details.append(summary);
        const form=el('form');form.autocomplete='off';form.noValidate=true;const fields=el('fieldset','connection-fields');form.append(fields);
        const port=field(fields,'SSH-порт','ssh_port','number','22');port.min='1';port.max='65535';
        const user=field(fields,'Пользователь root или с sudo без пароля','username','text','root');
        const password=field(fields,'SSH-пароль — только на время операции','password','password');password.maxLength=1024;
        const key=el('p','connection-status alerts-key',server.ssh_fingerprint||'SSH-ключ ещё не проверен');form.append(key);
        const confirm=el('label','alerts-confirm'),check=el('input');check.type='checkbox';
        const confirmationText=document.createTextNode('Подтверждаю SSH-ключ и установку HomeLAN Alerts на этом VPS');
        confirm.append(check,confirmationText);form.append(confirm);
        let fingerprint=server.ssh_fingerprint;
        button(form,'ПОЛУЧИТЬ SSH-КЛЮЧ',()=>run(async()=>{
            const result=await api('/api/alerts/servers/'+server.id+'/ssh-key','POST',{ssh_port:Number(port.value)});
            fingerprint=result.fingerprint;key.textContent=fingerprint;check.checked=false;status.textContent='Сверьте SSH-ключ выбранного VPS';
        }));
        port.oninput=()=>{fingerprint='';check.checked=false;key.textContent='Получите ключ для нового SSH-порта';};
        const install=el('button','ui-button',server.installed?'ОБНОВИТЬ':'УСТАНОВИТЬ');install.type='submit';form.append(install);
        const cancel=button(form,'ОТМЕНА',()=>{setMode('install');details.open=false;});cancel.hidden=true;
        function setMode(value){
            mode=value;password.value='';check.checked=false;cancel.hidden=mode!=='remove';
            summary.textContent=mode==='remove'?'УДАЛЕНИЕ С VPS':server.installed?'ОБНОВИТЬ ЧЕРЕЗ SSH':'УСТАНОВИТЬ НА VPS';
            install.textContent=mode==='remove'?'УДАЛИТЬ С VPS':server.installed?'ОБНОВИТЬ':'УСТАНОВИТЬ';
            confirmationText.textContent=mode==='remove'
                ?'Подтверждаю SSH-ключ и удаление шунта, базы, сертификатов и служебной учётки с этого VPS'
                :'Подтверждаю SSH-ключ и установку HomeLAN Alerts на этом VPS';
            status.textContent=mode==='remove'?'Введите SSH-пароль. После удаления шунта подключение исчезнет из HomeLAN. Общие службы VPS сохраняются.':server.enabled?'Отправка включена':'Отправка выключена';
            if(mode==='remove'){details.open=true;password.focus();}
        }
        form.onsubmit=event=>{
            event.preventDefault();
            if(busy)return;
            if(!fingerprint||!check.checked){ProjectNotice.error('Получите и подтвердите SSH-ключ',{key:notice});return;}
            const removing=mode==='remove';
            const body={ssh_port:Number(port.value),username:user.value,password:password.value,fingerprint};password.value='';
            run(async()=>{
                let response;
                try{response=await api('/api/alerts/servers/'+server.id+(removing?'':'/install'),removing?'DELETE':'POST',body);}finally{body.password='';}
                let job=response.job;
                const deadline=Date.now()+630000;
                while(job.status==='running'&&Date.now()<deadline){
                    await new Promise(resolve=>setTimeout(resolve,1000));
                    job=(await api('/api/alerts/install-jobs/'+encodeURIComponent(job.id))).job;
                }
                if(job.status==='done'){status.textContent=job.message;await refreshList();}
                else {
                    const message=job.status==='running'?'Истекло время ожидания операции с VPS':job.message;
                    if(removing)await refreshList();
                    throw new Error(message);
                }
            });
        };
        details.append(form);root.append(details);
        if(server.installed){
            const discord=el('details');discord.append(el('summary','','DISCORD'));
            const bot=el('form'),botFields=el('div','connection-fields');bot.noValidate=true;bot.append(botFields);
            const token=field(botFields,'Новый токен бота','token','password'),channel=field(botFields,'ID канала','channel_id');
            const save=el('button','ui-button','СОХРАНИТЬ');save.type='submit';bot.append(save);
            bot.onsubmit=event=>{event.preventDefault();const data={token:token.value,channel_id:channel.value};token.value='';run(async()=>{
                try{await api('/api/alerts/servers/'+server.id+'/discord','POST',data);status.textContent='Discord настроен';}finally{data.token='';}
            });};
            discord.append(bot);root.append(discord);
            button(root,'СКАЧАТЬ КЛЮЧ ТЕЛЕФОНА',()=>run(async()=>{
                const data=await api('/api/alerts/servers/'+server.id+'/reader','POST',{});
                const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
                const a=el('a');a.href=url;a.download='homelan-alerts-reader-'+server.id.slice(0,6)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
                status.textContent='Ключ телефона скачан';
            }));
        }
        list.append(root);
        if(server.installed)queueMicrotask(()=>checkVersion.click());
    }
    $('alerts-add').onclick=()=>{create.hidden=false;create.elements.name.focus();};
    $('alerts-create-cancel').onclick=()=>{create.hidden=true;};
    create.onsubmit=async event=>{
        event.preventDefault();const f=create.elements;
        try{await api('/api/alerts/servers','POST',{name:f.name.value,host:f.host.value,port:Number(f.port.value)});create.hidden=true;create.reset();await refreshList();}
        catch(error){feedback.textContent=error.message;}
    };
    document.addEventListener('homelan:settings-section',event=>{if(event.detail==='settings-alerts'&&admin&&!loaded)refreshList();});
    window.HomeAlerts={levels,refresh(rights){
        admin=!!rights.admin;
        document.querySelector('[data-settings-section="settings-alerts"]').hidden=!admin;
        $('alerts-add').disabled=!admin;
        if(!admin){loaded=false;list.replaceChildren();create.reset();create.hidden=true;}
        else if(!loaded&&!loading&&panel.classList.contains('is-active'))refreshList();
    }};
})();
