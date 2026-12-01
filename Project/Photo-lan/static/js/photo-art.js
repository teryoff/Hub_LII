'use strict';
// CSS backgrounds keep the browser's image action overlays off visible media.
window.PhotoArt={
    set(element,url){element.style.backgroundImage=`url(${JSON.stringify(url)})`;},
    create(url,label='',scope='library',covers){const element=document.createElement('span');element.className='media-art';element.setAttribute('role','img');element.setAttribute('aria-label',label);PhotoCoverQueue.observe(element,url,scope,covers?.get(url));return element;}
};
