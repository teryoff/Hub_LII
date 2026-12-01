(() => {
    'use strict';
    const button=document.getElementById('boardColorButton'),menu=document.getElementById('boardColorMenu');
    const grid=document.getElementById('boardColorGrid');
    const palette=['#F4F4F4','#BDBDBD','#808080','#444444','#222222','#000000',
        '#E36B73','#EF5350','#FF8A65','#FFCC00','#FFF176','#C5E1A5',
        '#4BB886','#26A69A','#4DD0E1','#5B8FD4','#42A5F5','#90CAF9',
        '#5C6BC0','#9575CD','#BA68C8','#F06292','#8D6E63','#FFCCBC'];
    function close(){menu.hidden=true;button.setAttribute('aria-expanded','false');}
    function position(){
        const anchor=button.getBoundingClientRect(),rect=menu.getBoundingClientRect();
        menu.style.left=Math.max(12,Math.min(innerWidth-rect.width-12,anchor.left+anchor.width/2-rect.width/2))+'px';
        menu.style.top=Math.max(12,anchor.top-rect.height-10)+'px';
    }
    function open(){
        const current=button.dataset.color||'#F4F4F4';
        for(const swatch of grid.children)swatch.setAttribute('aria-pressed',String(swatch.dataset.color===current));
        menu.hidden=false;button.setAttribute('aria-expanded','true');position();
    }
    for(const color of palette){
        const swatch=document.createElement('button');swatch.type='button';swatch.className='board-color-swatch';
        swatch.dataset.color=color;swatch.title='Выбрать цвет '+color;swatch.style.setProperty('--swatch',color);swatch.setAttribute('aria-label',color);
        swatch.onclick=()=>{document.dispatchEvent(new CustomEvent('board:color',{detail:{color}}));close();};grid.append(swatch);
    }
    button.onclick=()=>{if(menu.hidden)open();else close();};
    document.addEventListener('pointerdown',event=>{
        if(menu.hidden||menu.contains(event.target)||button.contains(event.target))return;
        close();if(event.target.closest('#drawingSurface')){event.preventDefault();event.stopPropagation();}
    },true);
    document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!menu.hidden){close();button.focus();event.preventDefault();}});
    window.addEventListener('resize',()=>{if(!menu.hidden)position();});
})();
