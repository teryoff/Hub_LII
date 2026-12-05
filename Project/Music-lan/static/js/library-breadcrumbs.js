'use strict';
window.MusicLibraryBreadcrumbs=(()=>{
    const nav=document.querySelector('.project-header .breadcrumb-nav');
    const hub=nav.querySelector('a').href;
    function render({section,label,folder='',folderLabel='',root='',query='',link}){
        nav.replaceChildren();
        function add(text,href){
            if(nav.childNodes.length){const separator=document.createElement('span');separator.className='breadcrumb-separator';separator.textContent='›';separator.setAttribute('aria-hidden','true');nav.append(separator);}
            const item=document.createElement(href?'a':'span');item.textContent=text;
            item.className=href?'breadcrumb-link':'breadcrumb-root';if(href)item.href=href;nav.append(item);
        }
        add('Hub_LII');add('Hub',hub);add('MUSICLAN','/');
        if(section) add(label,link(section,'',query));
        if(folder){
            const nested=root&&folder.toLocaleLowerCase().startsWith(root.toLocaleLowerCase()+'/');
            if(nested){
                let parent=root;
                for(const name of folder.slice(root.length+1).split('/')){parent+='/'+name;add(name,link(section,parent));}
            }else add(folderLabel || folder.split('/').pop(),link(section,folder));
        }
        const current=nav.lastElementChild;current.classList.add('breadcrumb-current');current.setAttribute('aria-current','page');
        requestAnimationFrame(()=>{nav.scrollLeft=nav.scrollWidth;});
    }
    return {render};
})();
