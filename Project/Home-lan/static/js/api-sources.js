(() => {
    const {api, field, dialog, element, button} = window.HomeLANUI;
    const $ = id => document.getElementById(id);
    let sources = [], signature = '', busy = false, admin = false;
    const labels = {ready:'Ответ получен',error:'Ошибка проверки',stale:'Данные устарели',waiting:'Ожидание первой проверки',disabled:'Выключен'};
    function editor(source = null) {
        dialog(source ? 'ИЗМЕНИТЬ ИСТОЧНИК API' : 'НОВЫЙ ИСТОЧНИК API', () => {
            const name = field('Название API', source?.name || '');
            const enabled = field('Проверка', String(source?.enabled ?? true), [['true','Включена'],['false','Выключена']]);
            const url = field('URL API', source?.url || 'https://'); url.maxLength = 2048;
            const mode = field('Что проверять', source?.mode || 'http', [['http','Сервер отвечает — HTTP 2xx'],['json','Параметр из JSON']]);
            const parameter = field('Путь параметра JSON', source?.parameter || ''); parameter.maxLength = 256;
            const kind = field('Тип параметра', source?.value_type || 'boolean', [['boolean','Да / Нет'],['number','Число'],['text','Текст']]);
            const poll = field('Интервал проверки, секунд', source?.poll_seconds ?? 15); poll.type = 'number'; poll.min = 10; poll.max = 86400;
            const timeout = field('Таймаут запроса, секунд', source?.timeout_seconds ?? 5); timeout.type = 'number'; timeout.min = 1; timeout.max = 30;
            const headers = field('Новые HTTP-заголовки, JSON', ''); headers.type = 'password'; headers.maxLength = 8192; headers.autocomplete = 'new-password';
            const clear = field('Сохранённые заголовки', 'false', [['false',source?.headers_set ? 'Сохранить текущие' : 'Не заданы'],['true','Очистить']]);
            function modeChanged() { parameter.parentElement.hidden = kind.parentElement.hidden = mode.value !== 'json'; }
            mode.onchange = modeChanged; modeChanged();
            $('dialog-fields').append(element('p','home-hint','Только GET. JSON: data.online или /data/online. Заголовки: {"Authorization":"Bearer …"}. Пустое поле сохраняет текущие. Перенаправления не выполняются. Первый ответ задаёт исходное состояние; сценарий реагирует на следующие изменения.'));
            return () => {
                if (!name.value.trim()) throw new Error('Введите название источника API');
                const p = Number(poll.value), t = Number(timeout.value);
                if (!Number.isInteger(p) || p < 10 || p > 86400 || !Number.isInteger(t) || t < 1 || t > 30) throw new Error('Проверьте интервал (10–86400) и таймаут (1–30)');
                const result = {name:name.value,enabled:enabled.value==='true',url:url.value.trim(),mode:mode.value,
                    parameter:parameter.value.trim(),value_type:kind.value,poll_seconds:p,timeout_seconds:t,clear_headers:clear.value==='true'};
                if (headers.value.trim()) {
                    try { result.headers = JSON.parse(headers.value); }
                    catch { throw new Error('HTTP-заголовки должны быть объектом JSON'); }
                }
                return result;
            };
        }, read => api('/api/api-sources'+(source?'/'+encodeURIComponent(source.id):''),source?'PUT':'POST',read()));
    }
    $('api-source-add').onclick = () => editor();
    $('api-source-toggle').onclick = () => {
        $('api-source-panel').hidden = !$('api-source-panel').hidden;
        $('api-source-toggle').setAttribute('aria-expanded', String(!$('api-source-panel').hidden));
    };
    window.HomeAPIs = {
        sources: () => sources,
        async refresh(access) {
            admin = !!access.admin; $('api-source-toggle').hidden = !admin;
            if (!admin) { sources = []; $('api-source-panel').hidden = true; return; }
            if (busy) return; busy = true;
            try {
                const data = await api('/api/api-sources'); sources = data.sources;
                const next = JSON.stringify(data); if (next === signature) return; signature = next;
                $('api-source-list').replaceChildren(); $('api-source-empty').hidden = sources.length > 0;
                for (const source of sources) {
                    const card = element('article','device-card api-source-card'); card.dataset.source = source.id;
                    card.append(element('h3','device-name',source.name));
                    card.append(element('p','device-location',source.mode === 'http'?'Доступность сервера':source.parameter));
                    const observation = source.observation;
                    const value = observation.valid ? source.mode === 'http' ? observation.value?'Сервер отвечает':'Сервер не отвечает'
                        : typeof observation.value === 'boolean' ? observation.value?'Да':'Нет' : String(observation.value) : labels[observation.status];
                    card.append(element('p','api-source-status',value));
                    ProjectNotice.show(observation.error ? source.name+': '+observation.error : '',{key:'api-source-'+source.id,passive:true});
                    if (observation.observed_at) card.append(element('p','device-location','Проверено: '+new Date(observation.observed_at*1000).toLocaleString()));
                    const actions = element('div','scenario-actions'); actions.append(button('ИЗМЕНИТЬ',()=>editor(source)));
                    const remove = button('УДАЛИТЬ',()=>dialog('УДАЛИТЬ ИСТОЧНИК API',()=>{
                        $('dialog-fields').append(element('p','home-hint','Источник «'+source.name+'» будет удалён. Связанные сценарии выключатся.'));
                    },()=>api('/api/api-sources/'+encodeURIComponent(source.id),'DELETE'),true)); remove.classList.add('warning'); actions.append(remove);
                    card.append(actions); $('api-source-list').append(card);
                }
                ProjectNotice.report($('api-source-feedback'), data.error || '', {passive:true});
            } catch (error) { ProjectNotice.report($('api-source-feedback'), error.message,{passive:true}); }
            finally { busy = false; }
        }
    };
})();
