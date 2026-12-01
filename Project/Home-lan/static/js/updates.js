(() => {
    const {api,dialog,element,refresh}=window.HomeLANUI,$=id=>document.getElementById(id);
    let pending=false;
    const names={not_started:'Менеджер обновлений не запущен',checking:'Проверяем версии',preparing:'Подготовка пакета',stopping:'Остановка компонентов',
        snapshot:'Создание снимка',testing:'Проверка новой версии',committing:'Сохранение результата',committed:'Обновление завершено',
        rolling_back:'Восстановление прежней версии',rolled_back:'Прежняя версия восстановлена',failed:'Обновление не выполнено',blocked:'Восстановление требует внимания'};
    const progress = new Set(['checking','preparing','stopping','snapshot','testing','committing','rolling_back']);
    const title = $('updates-status').querySelector('strong');

    function version(id) {
        const parts = /^linux-x64-z2m-([0-9_]+)-mosquitto-([0-9_]+)$/.exec(id);
        return parts ? 'Zigbee2MQTT ' + parts[1].replaceAll('_','.') + ' · Mosquitto ' + parts[2].replaceAll('_','.') : id;
    }

    function text(node, value) {
        if (node.textContent !== value) node.textContent = value;
        node.hidden = !value;
    }

    function renderStatus(data) {
        let label;
        if (data.busy && progress.has(data.phase)) label = names[data.phase];
        else if (data.blocked) label = names.blocked;
        else if (data.busy) label = 'Скачиваем и проверяем компоненты';
        else if (data.phase === 'not_started') label = names.not_started;
        else if (!data.supported) label = 'Обновление доступно на Linux x86_64';
        else if (!data.configured) label = 'Встроенные компоненты не установлены';
        else if (!data.installed_release) label = 'Установленная версия недоступна';
        else if (data.target === data.installed_release) label = 'Обновлений нет';
        else if (data.target) label = 'Обновление доступно';
        else if (data.phase === 'rolled_back') label = names.rolled_back;
        else label = 'Проверьте наличие обновлений';

        if (title.textContent !== label) title.textContent = label;
        text($('updates-installed'), data.installed_release ? 'Установлено: ' + version(data.installed_release) :
            data.bundled_release ? 'Встроенная сборка: ' + version(data.bundled_release) : '');
        text($('updates-summary'), data.target && data.target !== data.installed_release ? 'Доступно: ' + version(data.target) : '');
    }

    $('updates-check').onclick=async()=>{
        $('updates-check').disabled=true;
        try { await api('/api/updates/action','POST',{operation:'check'}); }
        catch(error) { ProjectNotice.report($('updates-feedback'),error.message); }
        finally { await refresh(true); }
    };
    function operate(operation){
        dialog(operation==='apply'?'ОБНОВИТЬ КОМПОНЕНТЫ':'ОТКАТИТЬ КОМПОНЕНТЫ',()=>{
            $('dialog-fields').append(element('p','home-hint',operation==='apply'?
                'HomeLAN скачает компоненты, сохранит снимок и проверит запуск. Zigbee временно станет недоступен при переключении.':
                'Вернутся версия и данные из снимка перед последним обновлением. Последующие изменения Zigbee в этом снимке отсутствуют. Текущие файлы сохранятся в отдельной папке.'));
        },async()=>{await api('/api/updates/action','POST',{operation});await refresh();},operation==='rollback');
        $('dialog-save').textContent=operation==='apply'?'ОБНОВИТЬ':'ОТКАТИТЬ';
    }
    $('updates-apply').onclick=()=>operate('apply');$('updates-rollback').onclick=()=>operate('rollback');
    window.HomeUpdates={async refresh(rights){
        $('updates-section').hidden=!rights.admin;if(!rights.admin || pending)return;pending=true;
        try {
            const current=await api('/api/updates');
            renderStatus(current);
            ProjectNotice.report($('updates-feedback'), current.error || '', {passive:true});
            const unavailable=current.phase==='not_started' || current.busy || current.blocked;
            const checkBlocked=unavailable || !current.supported || !current.configured || !current.installed_release;
            $('updates-check').disabled=checkBlocked;
            $('updates-apply').disabled=checkBlocked || !current.target || current.target===current.installed_release;
            $('updates-rollback').hidden=!current.can_rollback;$('updates-rollback').disabled=unavailable;
        }catch(error){
            title.textContent = 'Статус обновлений недоступен';
            text($('updates-installed'), '');
            text($('updates-summary'), '');
            $('updates-check').disabled = $('updates-apply').disabled = $('updates-rollback').disabled = true;
            ProjectNotice.report($('updates-feedback'), error.message,{passive:true});
        }finally{pending=false;}
    }};
})();
