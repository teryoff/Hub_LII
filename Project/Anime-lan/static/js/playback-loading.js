/* Отложенная анимация загрузки основного видео. Воспроизведение выполняет браузер. */
(() => {
    "use strict";
    const video = document.getElementById("videoPlayer");
    const wrapper = document.getElementById("playerWrapper");
    const view = document.getElementById("watchView");
    const playbackButton = document.getElementById("togglePlayback");
    const audioButton = document.getElementById("audioTracks");
    if(!video || !wrapper || !view || !playbackButton) return;

    const frames = ["⠙","⠸","⠴","⠦","⠇","⠋"];
    const indicator = document.createElement("span");
    indicator.className = "video-loading-indicator";
    indicator.setAttribute("aria-hidden","true");
    indicator.hidden = true;
    indicator.textContent = frames[0];
    playbackButton.appendChild(indicator);

    let delay = 0, animation = 0, frame = 0, waiting = false;
    const audioPending = () => audioButton?.getAttribute("aria-busy") === "true";
    const active = () => !wrapper.ownerDocument.hidden && !view.hidden && view.classList.contains("is-open") &&
        (audioPending() || Boolean(video.getAttribute("src")) && !video.error && !video.ended);
    const needed = () => audioPending() || video.seeking || video.readyState < 3;

    function reset(){
        clearTimeout(delay);
        clearInterval(animation);
        delay = animation = frame = 0;
        waiting = false;
        playbackButton.removeAttribute("aria-busy");
        indicator.hidden = true;
        indicator.textContent = frames[0];
    }
    function start(){
        if(!active()){reset();return;}
        if(waiting) return;
        waiting = true;
        delay = setTimeout(() => {
            delay = 0;
            if(!active() || !needed()){reset();return;}
            playbackButton.setAttribute("aria-busy","true");
            indicator.hidden = false;
            animation = setInterval(() => {
                if(!active()){reset();return;}
                frame = (frame + 1) % frames.length;
                indicator.textContent = frames[frame];
            },130);
        },400);
    }
    function available(){
        if(audioPending()) start();
        else if(!video.seeking && video.readyState >= 3) reset();
    }

    video.addEventListener("loadstart",() => {reset();start();});
    for(const event of ["waiting","seeking"]) video.addEventListener(event,start);
    for(const event of ["playing","canplay","timeupdate"]) video.addEventListener(event,available);
    video.addEventListener("play",() => {if(video.readyState < 3) start();});
    video.addEventListener("loadeddata",() => {
        if(!audioPending() && !video.seeking && (video.paused || video.readyState >= 3)) reset();
    });
    video.addEventListener("seeked",() => {if(!audioPending() && video.readyState >= 2) reset();else start();});
    video.addEventListener("stalled",() => {
        if(video.readyState < 3 && (!video.paused || video.readyState < 2)) start();
    });
    for(const event of ["pause","ended","error","abort","emptied"]) video.addEventListener(event,() => {
        reset();
        if(audioPending()) start();
    });
    new MutationObserver(() => {
        reset();
        if(active() && (audioPending() || video.readyState < 2)) start();
    }).observe(video,{attributes:true,attributeFilter:["src"]});
    new MutationObserver(() => {
        if(!active()) reset();
        else if(audioPending() || video.readyState < 2) start();
    }).observe(view,{attributes:true,attributeFilter:["hidden","class"]});
    if(audioButton) new MutationObserver(() => {
        if(audioPending()) start();
        else {
            reset();
            if(active() && !video.paused && needed()) start();
        }
    }).observe(audioButton,{attributes:true,attributeFilter:["aria-busy"]});
    window.addEventListener("pagehide",reset);
    document.addEventListener("visibilitychange",() => {
        if(wrapper.ownerDocument.hidden) reset();
        else if(active() && (audioPending() || !video.paused && video.readyState < 3)) start();
    });
    if(active() && (audioPending() || video.readyState < 2)) start();
})();
