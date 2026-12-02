(() => {
    'use strict';
    const byId = id => document.getElementById(id);
    const slot = byId('musicArtSlot');
    const tilt = slot.querySelector('.music-art-tilt');
    const turn = slot.querySelector('.music-art-turn');
    const card = byId('musicArtCard');
    const front = card.querySelector('.music-art-front');
    const back = card.querySelector('.music-art-back');
    const ring = byId('coverRing');
    let picture = byId('musicCardCover');
    let standby = null;
    let upcoming = null;
    let coverFile = null;
    const reduced = matchMedia('(prefers-reduced-motion:reduce)');
    const desktop = matchMedia('(min-width:769px) and (hover:hover) and (pointer:fine)');
    let activeTrack = null;
    let details = null;
    let activeFile = '';
    let navigation = null;
    let flipped = false;
    let generation = 0;
    let animation = null;
    let box = null;
    let shareBlob = null;
    window.addEventListener('musiclan:track-navigation',event => { navigation = event.detail; });

    function flip(value) {
        flipped = value;
        card.setAttribute('aria-expanded',String(value));
        card.title = value ? 'Показать обложку' : 'Показать информацию';
        card.setAttribute('aria-label',card.title);
        front.inert = value;
        back.inert = !value;
        front.setAttribute('aria-hidden',String(value));
        back.setAttribute('aria-hidden',String(!value));
    }
    card.addEventListener('click',event => {
        if(!event.target.closest('button') && !animation) flip(!flipped);
    });
    card.addEventListener('keydown',event => {
        if(event.target === card && ['Enter',' '].includes(event.key)) {
            event.preventDefault(); event.stopPropagation(); flip(!flipped);
        }
    });
    const list = value => Array.isArray(value) ? value.join(', ') || 'Не указаны' : value || 'Не указано';
    const languageNames = {en:'Английский',ru:'Русский',ja:'Японский',ko:'Корейский',es:'Испанский',fr:'Французский',de:'Немецкий'};
    function row(label,value) {
        const item = document.createElement('div');
        item.className = 'music-art-row';
        const name = document.createElement('span');
        name.className = 'music-art-label'; name.textContent = label;
        const content = document.createElement('span'); content.textContent = value;
        item.append(name,content);
        return item;
    }
    function paintDetails(track) {
        activeTrack = track;
        if(coverFile === track.file) picture.alt = track.title;
        byId('musicArtFilename').textContent = track.title;
        byId('musicArtAuthor').textContent = track.artist ? track.group + ' — ' + track.artist : '';
        const profile = track.record.context?.profile || {};
        const meta = track.record.metadata || {};
        const seconds = Math.round(Number(track.record.duration) || 0);
        const rows = [
            ['ЯЗЫК',list((profile.languages || []).map(code => languageNames[code] || code))],
            ['ЖАНРЫ',list(profile.genres || meta.genre)],
            ['ТЕГИ',list(profile.tags)], ['СТРАНА',list(profile.country)],
            ['ТИП',({duo:'Дуэт',group:'Группа',solo:'Сольный исполнитель'})[profile.type] || list(profile.type)],
            ['ПСЕВДОНИМЫ',list(profile.aliases)],
            ['ПОХОЖИЕ ИСПОЛНИТЕЛИ',list(profile.similar_artists)],
            ['ПОИСКОВЫЕ ИМЕНА',list(profile.search_terms)],
            ['АЛЬБОМ',list(meta.album)],['ГОД',list(meta.year)],
            ['ФОРМАТ / КОДЕК',[meta.format,meta.codec].filter(Boolean).join(' · ') || track.file.split('.').pop().toUpperCase()],
            ['ДЛИТЕЛЬНОСТЬ',Math.floor(seconds/60) + ':' + String(seconds%60).padStart(2,'0')],
            ['РАЗМЕР',(Number(track.record.file_size || 0)/1048576).toFixed(2).replace('.',',') + ' МБ'],
            ['БИТРЕЙТ',meta.bitrate ? Math.round(meta.bitrate/1000) + ' кбит/с' : 'Не указан'],
            ['ЧАСТОТА',meta.sample_rate ? meta.sample_rate.toLocaleString('ru-RU') + ' Гц' : 'Не указана'],
            ['КАНАЛЫ',meta.channels ? String(meta.channels) : 'Не указаны']
        ];
        byId('musicArtMetadata').replaceChildren(...rows.map(([label,value]) => row(label,value)));
    }
    function stageCover(image) {
        if(!image || image === picture || image === standby) return;
        standby?.remove();
        image.className = 'music-card-cover is-standby';
        image.draggable = false;
        image.alt = '';
        image.setAttribute('aria-hidden','true');
        ring.append(image);
        standby = image;
    }

    function stageUpcoming() {
        if(!animation && upcoming?.current === coverFile) stageCover(upcoming.image);
    }

    function showCover(artwork) {
        const image = artwork.image;
        if(image && image !== picture) {
            stageCover(image);
            picture.removeAttribute('id');
            picture.classList.add('is-standby');
            picture.alt = '';
            picture.setAttribute('aria-hidden','true');
            standby = picture;
            picture = image;
            picture.id = 'musicCardCover';
            picture.classList.remove('is-standby');
            picture.removeAttribute('aria-hidden');
            ring.dataset.coverSource = artwork.source;
        }
        coverFile = artwork.file;
        picture.alt = 'Обложка трека';
        if(details?.file === coverFile) paintDetails(details);
    }

    function receiveDetails(track) {
        details = track;
        if(coverFile === track.file) paintDetails(track);
    }

    async function renderArtwork(artwork) {
        if(artwork.file === activeFile && animation) return;
        const changed = coverFile !== null && coverFile !== artwork.file && artwork.image !== picture;
        const step = navigation?.file === artwork.file ? -navigation.direction : -1;
        if(navigation?.file === artwork.file) navigation = null;
        activeFile = artwork.file;
        const revision = ++generation;
        animation?.cancel(); animation = null;
        tilt.style.removeProperty('transform'); box = null;
        if(!changed || reduced.matches || slot.hidden || byId('musicPlayerOverlay').hidden || !artwork.image) {
            if(changed) flip(false);
            showCover(artwork);
            stageUpcoming();
            return;
        }
        stageCover(artwork.image);
        const options = {duration:260,easing:'cubic-bezier(.2,.7,.2,1)',fill:'forwards'};
        try {
            animation = turn.animate([{transform:'perspective(750px) rotateY(0deg)'},{transform:'perspective(750px) rotateY(' + step*90 + 'deg)'}],options);
            await animation.finished;
            if(revision !== generation) return;
            card.style.transition = 'none';
            flip(false); card.getBoundingClientRect();
            card.style.removeProperty('transition');
            showCover(artwork);
            animation.cancel();
            animation = turn.animate([{transform:'perspective(750px) rotateY(' + -step*90 + 'deg)'},{transform:'perspective(750px) rotateY(0deg)'}],options);
            await animation.finished;
        } catch { /* Новый трек отменяет незавершённый визуальный переход. */ }
        finally {
            if(revision === generation) {
                animation?.cancel(); animation = null;
                stageUpcoming();
            }
        }
    }

    window.addEventListener('musiclan:next-artwork',event => {
        upcoming = event.detail;
        stageUpcoming();
    });
    window.addEventListener('musiclan:track-artwork',event => renderArtwork(event.detail));
    window.addEventListener('musiclan:track-described',event => receiveDetails(event.detail));
    function reset() {
        tilt.style.removeProperty('transform');
        tilt.style.removeProperty('transition');
        box = null;
    }
    document.addEventListener('pointermove',event => {
        if(!desktop.matches || slot.hidden || animation || byId('musicPlayerOverlay').hidden || event.pointerType !== 'mouse') { reset(); return; }
        box ??= slot.getBoundingClientRect();
        if(event.clientX < box.left-48 || event.clientX > box.right+48 || event.clientY < box.top-48 || event.clientY > box.bottom+48) { reset(); return; }
        const x = Math.max(-1,Math.min(1,(event.clientX-box.left)/box.width*2-1));
        const y = Math.max(-1,Math.min(1,(event.clientY-box.top)/box.height*2-1));
        tilt.style.transition = 'none';
        tilt.style.transform = 'perspective(750px) rotateX(' + -y*13 + 'deg) rotateY(' + x*13 + 'deg)';
    });
    for(const event of ['resize','blur','musiclan:player-view-change']) window.addEventListener(event,reset);
    document.addEventListener('scroll',reset,true);
    document.documentElement.addEventListener('pointerleave',reset);
    desktop.addEventListener('change',reset);
    let touch = null;
    slot.addEventListener('pointerdown',event => {
        if(event.pointerType !== 'mouse' && !flipped) touch = {id:event.pointerId,x:event.clientX,y:event.clientY};
    });
    slot.addEventListener('pointerup',event => {
        if(!touch || touch.id !== event.pointerId) return;
        const dx = event.clientX-touch.x, dy = event.clientY-touch.y; touch = null;
        if(Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy)*1.5) {
            byId(dx < 0 ? 'nextBtn' : 'prevBtn').click();
        }
    });
    slot.addEventListener('pointercancel',() => { touch = null; });

    function drawText(ctx,text,x,y,width,size,weight,maxLines) {
        ctx.font = weight + ' ' + size + 'px "Segoe UI", sans-serif';
        const lines = []; let line = '';
        for(const word of text.split(/\s+/)) {
            const candidate = line ? line + ' ' + word : word;
            if(ctx.measureText(candidate).width > width && line) { lines.push(line); line = word; }
            else line = candidate;
        }
        if(line) lines.push(line);
        lines.slice(0,maxLines).forEach((value,index) => {
            let text = value;
            if(index === maxLines-1 && lines.length > maxLines) text += '…';
            while(ctx.measureText(text).width > width && text.length > 1) text = text.slice(0,-2) + '…';
            ctx.fillText(text,x,y+index*size*1.2);
        });
        return Math.min(lines.length,maxLines);
    }
    byId('musicShareTrack').onclick = async event => {
        event.stopPropagation();
        if(!activeTrack || activeTrack.file !== activeFile) return;
        const button = event.currentTarget;
        button.disabled = true;
        try {
            const track = activeTrack;
            const cover = new Image(), icon = new Image();
            cover.src = track.source; icon.src = '/static/icons/musik.ico';
            await Promise.all([cover.decode(),icon.decode()]);
            const canvas = byId('musicShare').querySelector('canvas');
            const ctx = canvas.getContext('2d');
            ctx.drawImage(cover,0,0,720,960);
            ctx.fillStyle = 'rgba(20,20,20,.83)'; ctx.fillRect(0,0,720,960);
            ctx.save(); ctx.beginPath(); ctx.roundRect(60,88,600,600,16); ctx.clip();
            const side = Math.min(cover.naturalWidth,cover.naturalHeight);
            ctx.drawImage(cover,(cover.naturalWidth-side)/2,(cover.naturalHeight-side)/2,side,side,60,88,600,600); ctx.restore();
            ctx.fillStyle = '#fff';
            const lines = drawText(ctx,track.title,60,756,500,40,'700',2);
            ctx.fillStyle = '#ccc'; drawText(ctx,track.artist,60,756+lines*48,500,27,'400',1);
            ctx.drawImage(icon,588,726,72,72);
            ctx.strokeStyle = 'rgba(255,255,255,.18)'; ctx.beginPath(); ctx.moveTo(60,910); ctx.lineTo(660,910); ctx.stroke();
            const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/png'));
            if(!blob) throw new Error('Не удалось создать карточку трека');
            shareBlob = {blob,title:track.title};
            byId('musicShare').showModal();
        } catch(error) { ProjectNotice.error(error,{key:'music-share'}); }
        finally { button.disabled = false; }
    };
    byId('musicShareSave').onclick = () => {
        if(!shareBlob) return;
        const url = URL.createObjectURL(shareBlob.blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = shareBlob.title.replace(/[\\/:*?"<>|\u0000-\u001f]/g,'_') + ' — карточка.png';
        link.click(); setTimeout(() => URL.revokeObjectURL(url),30000);
    };
    flip(false);
    if(window.MusicCurrentTrack) receiveDetails(window.MusicCurrentTrack);
    if(window.MusicCurrentArtwork) renderArtwork(window.MusicCurrentArtwork);
})();
