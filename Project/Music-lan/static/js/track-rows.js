window.MusicAppendTrackRows = async function(items,append,isCurrent){
    for(let index = 0; index < items.length; index += 1){
        if(index) await new Promise(resolve => requestAnimationFrame(resolve));
        if(!isCurrent()) return;
        append(items[index],index);
    }
};
