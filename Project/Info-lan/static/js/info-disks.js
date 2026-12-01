(() => {
    'use strict';
    const root=document.getElementById('diskGroups');
    let clients={},health={configured:null,disks:[],checked_at:0},reachable=true,loading=false,timer;
    const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const num=value=>typeof value==='number'&&Number.isFinite(value)?value:null;
    const bytes=value=>{if(num(value)===null)return 'Нет данных';const units=['Б','КБ','МБ','ГБ','ТБ','ПБ'];let i=0;while(value>=1024&&i<units.length-1){value/=1024;i++;}return `${value.toLocaleString('ru',{maximumFractionDigits:1})} ${units[i]}`;};
    const date=value=>value?new Date(value*1000).toLocaleString('ru'):'Ещё не проверялся';
    const labels={ok:'ИСПРАВЕН',warning:'ВНИМАНИЕ',failed:'НЕИСПРАВНОСТЬ',sleeping:'СПЯЩИЙ РЕЖИМ',unknown:'НЕТ ДАННЫХ',unavailable:'НЕТ ДАННЫХ'};
    const reasons={not_mounted:'Том не смонтирован или недоступен',unsupported:'Устройство не предоставляет SMART',helper_required:'Чтение SMART не настроено или недоступно',linux_required:'SMART сервера поддерживается на Linux',permission:'Нет доступа к SMART',read_failed:'Не удалось прочитать SMART',invalid_output:'Некорректный ответ SMART',timeout:'Диск не ответил вовремя',standby:'Диск спит; проверка пропущена без пробуждения'};
    const warnings={reallocated:'Есть переназначенные секторы',pending:'Есть нестабильные секторы',uncorrectable:'Есть неисправимые секторы',nvme_critical:'Критическое предупреждение NVMe',life_exhausted:'Расчётный ресурс исчерпан',media_errors:'Ошибки носителя',spare_low:'Резерв ниже порога',incomplete_read:'Часть SMART не прочитана',attribute_failed:'SMART-атрибут ниже порога',past_attribute_failure:'В прошлом атрибут был ниже порога',self_test_log:'Есть ошибки прежних самопроверок'};
    const smartWaiting='<div class="info-empty disk-smart-wait" role="status"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="4"/><path d="m12 10 5 5M8 18h.01M16 18h.01"/></svg><strong>Ожидание проверки SMART</strong></div>';
    const icon='<img class="disk-card-icon" src="/static/icons/icon/disk.png" alt="" draggable="false">';
    function field(label,value){return `<div><dt>${label}</dt><dd>${escape(value??'Нет данных')}</dd></div>`;}
    function physical(row){
        const state=labels[row.status]?row.status:'unknown';
        const notes=(row.warnings||[]).filter(w=>w!=='error_log');
        const details=[field('Модель',row.model||null),field('Серийный номер',row.serial||null),field('Прошивка',row.firmware||null),field('Интерфейс',row.protocol||null),field('Объём диска',num(row.capacity)===null?null:bytes(row.capacity)),field('Температура',num(row.temperature)===null?null:`${row.temperature} °C`),field('Наработка',num(row.power_on_hours)===null?null:`${row.power_on_hours.toLocaleString('ru')} ч`),field('Включения',row.power_cycles),field('Остаток ресурса',num(row.remaining_percent)===null?null:`${row.remaining_percent}%`)];
        if((row.warnings||[]).includes('error_log'))details.push(field('Журнал ошибок','Есть записи'));
        for(const [key,label] of [['media_errors','Ошибки носителя'],['available_spare','Резерв NVMe, %'],['unsafe_shutdowns','Нештатные выключения'],['error_log_entries','Записи ошибок NVMe']])if(num(row[key])!==null)details.push(field(label,row[key]));
        for(const [key,label] of [['bytes_read','Прочитано'],['bytes_written','Записано']])if(num(row[key])!==null)details.push(field(label,bytes(row[key])));
        const attrs=(row.attributes||[]).map(a=>`<tr><td>${escape(a.id)}</td><td>${escape(a.name)}</td><td>${escape(a.value??'—')}</td><td>${escape(a.worst??'—')}</td><td>${escape(a.threshold??'—')}</td><td>${escape(a.raw)}</td><td>${a.failed&&a.failed!=='-'?'Сбой':'—'}</td></tr>`).join('');
        return `<section class="disk-physical"><div class="disk-physical-head"><span>${escape(row.device)}</span><strong class="disk-state ${state}">${labels[state]}</strong></div>${row.reason?`<p class="disk-note">${escape(reasons[row.reason]||'SMART недоступен')}</p>`:''}<dl class="disk-facts">${details.join('')}</dl>${notes.length?`<ul class="disk-warnings">${notes.map(w=>`<li>${escape(warnings[w]||'Предупреждение SMART')}</li>`).join('')}</ul>`:''}${attrs?`<details class="disk-attributes"><summary>SMART-АТРИБУТЫ</summary><div class="disk-table-scroll"><table><thead><tr><th>ID</th><th>Атрибут</th><th>Тек.</th><th>Худш.</th><th>Порог</th><th>RAW</th><th>Сбой</th></tr></thead><tbody>${attrs}</tbody></table></div></details>`:''}</section>`;
    }
    function diskState(mount,smart){
        if(mount.available===false||smart?.reason==='not_mounted')return 'unavailable';
        const states=(smart?.physical||[]).map(disk=>disk.status);
        if(states.includes('failed'))return 'failed';
        if(states.includes('warning'))return 'warning';
        if(states.length&&states.every(state=>state==='ok'))return 'ok';
        if(states.length&&states.every(state=>state==='sleeping'))return 'sleeping';
        return 'unknown';
    }
    function card(host,mount,smart,isServer){
        const total=num(mount.total),used=num(mount.used),free=num(mount.free)??(total!==null&&used!==null?Math.max(0,total-used):null);
        const percent=num(mount.percent)??(total>0&&used!==null?used/total*100:0);
        const present=mount.available!==false&&total!==null;
        const status=isServer?'':!reachable?'СВЯЗЬ ПОТЕРЯНА':Date.now()/1000-(clients[host]?.timestamp||0)>=120?'НЕ В СЕТИ':'ДАННЫЕ АГЕНТА';
        const name=mount.name||mount.mountpoint||mount.device||'Диск';
        const data=smart?.physical||[];
        const state=diskState(mount,smart);
        const stateLabel=state==='unavailable'?'ТОМ НЕДОСТУПЕН':labels[state];
        return `<article class="disk-card" data-health-state="${state}" aria-label="${escape(name+' · '+stateLabel)}" data-key="${escape(JSON.stringify([host,mount.mountpoint||mount.device||name]))}" data-search="${escape([host,clients[host]?.display_name,name,mount.mountpoint,mount.device,mount.fstype,...data.flatMap(d=>[d.model,d.serial,d.device])].join(' '))}"><div class="disk-card-head">${icon}<div><h3>${escape(name)}</h3><span>${escape(mount.mountpoint||mount.device||'')}</span></div>${status?`<span class="disk-client-state">${status}</span>`:''}</div><div class="disk-usage"><div><span>${present?`Занято ${bytes(used)}`:'Том недоступен'}</span><span>${present?`Свободно ${bytes(free)}`:''}</span></div><div class="disk-meter"><i style="width:${Math.max(0,Math.min(100,percent))}%"></i></div><span>${present?`Объём ${bytes(total)}`:'Нет данных о заполненности'}${mount.fstype?' · '+escape(mount.fstype):''}</span></div>${isServer?`<div class="disk-checked">Проверка: ${escape(date(health.checked_at))}</div>${data.length?data.map(physical).join(''):smart?`<p class="disk-note">${escape(reasons[smart.reason]||'SMART недоступен')}</p>`:smartWaiting}`:''}</article>`;
    }
    function render(){
        const groups=[];
        const serverMetrics=Object.entries(clients).find(([h])=>h.toUpperCase()==='SERVER')?.[1]||{};
        const mounts=health.configured??serverMetrics.disks??[];
        groups.push(['SERVER','СЕРВЕР',mounts.map(m=>card('SERVER',{...(serverMetrics.disks||[]).find(d=>d.mountpoint===m.mountpoint),...m},health.disks.find(d=>d.mountpoint===m.mountpoint),true))]);
        for(const [host,metrics] of Object.entries(clients).filter(([h])=>h.toUpperCase()!=='SERVER').sort((a,b)=>(a[1].display_name||a[0]).localeCompare(b[1].display_name||b[0],'ru'))){
            groups.push([host,metrics.display_name||host,(metrics.disks||[]).map(m=>card(host,m,null,false))]);
        }
        const existing=new Map([...root.querySelectorAll('.disk-card')].map(n=>[n.dataset.key,n]));
        const groupNodes=new Map([...root.children].map(n=>[n.dataset.host,n]));
        for(const [host,name,cards] of groups){
            if(!cards.length)continue;
            let group=groupNodes.get(host);
            if(!group){group=document.createElement('section');group.className='disk-host';group.dataset.host=host;group.innerHTML='<div class="disk-group-heading"><h2></h2></div><div class="disk-grid"></div>';}
            group.querySelector('h2').textContent=name;
            const grid=group.querySelector('.disk-grid');
            for(const html of cards){
                const template=document.createElement('template');template.innerHTML=html;let node=template.content.firstElementChild;
                const previous=existing.get(node.dataset.key);
                if(previous?.dataset.render===html)node=previous;
                else if(previous){const opened=[...previous.querySelectorAll('details')].map(d=>d.open);node.querySelectorAll('details').forEach((d,i)=>d.open=Boolean(opened[i]));previous.replaceWith(node);}
                node.dataset.render=html;grid.append(node);existing.delete(node.dataset.key);
            }
            root.append(group);groupNodes.delete(host);
        }
        for(const node of existing.values())node.remove();
        for(const node of groupNodes.values())node.remove();
        window.InfoNavigation?.refresh('disks');
    }
    async function load(){
        if(loading||document.hidden)return;
        loading=true;clearTimeout(timer);const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),10000);
        try{
            const response=await fetch('/api/disk-health',{cache:'no-store',signal:controller.signal});
            if(!response.ok)throw new Error('HTTP '+response.status);
            health=await response.json();ProjectNotice.clear('info-disks');render();
        }catch{ProjectNotice.error('Не удалось получить состояние дисков',{key:'info-disks',passive:true});}
        finally{clearTimeout(deadline);loading=false;if(!document.hidden)timer=setTimeout(load,30000);}
    }
    window.InfoDisks={updateClients(value){clients=value;reachable=true;render();},offline(){reachable=false;render();}};
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)load();else clearTimeout(timer);});
    load();
})();
