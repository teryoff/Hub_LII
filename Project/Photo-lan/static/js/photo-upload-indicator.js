'use strict';
window.PhotoUploadIndicator=(()=>{
    const frames=['⠙','⠸','⠴','⠦','⠇','⠋'];
    let button,spinner,timer=0,pending=0,index=0;
    function init(target,icon){
        button=target;button.innerHTML=icon;button.setAttribute('aria-label','Добавить файлы');button.title='Добавить файлы';
        spinner=document.createElement('span');spinner.className='upload-spinner';spinner.hidden=true;spinner.setAttribute('aria-hidden','true');button.append(spinner);
    }
    function start(){
        if(pending++===0){
            index=0;spinner.textContent=frames[index];spinner.hidden=false;button.setAttribute('aria-busy','true');
            timer=setInterval(()=>{index=(index+1)%frames.length;spinner.textContent=frames[index];},130);
        }
        let stopped=false;
        return ()=>{
            if(stopped)return;stopped=true;
            if(--pending===0){clearInterval(timer);timer=0;spinner.hidden=true;spinner.textContent='';button.removeAttribute('aria-busy');}
        };
    }
    return {init,start,active:()=>pending>0};
})();
