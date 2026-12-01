'use strict';
// Wheel scrolls the thumbnail strip, without changing the open media file.
document.getElementById('filmstrip').addEventListener('wheel',event=>{
    const strip=event.currentTarget;
    if(event.ctrlKey||!matchMedia('(min-width:701px)').matches||strip.scrollWidth<=strip.clientWidth)return;
    const delta=Math.abs(event.deltaX)>Math.abs(event.deltaY)?event.deltaX:event.deltaY;
    if(!delta)return;
    const unit=event.deltaMode===1?40:event.deltaMode===2?strip.clientWidth:1;
    event.preventDefault();strip.scrollLeft+=delta*unit;
},{passive:false});
