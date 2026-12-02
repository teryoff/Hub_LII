(() => {
  'use strict';
  const button = document.getElementById('musicSpectrumButton');
  const card = document.getElementById('musicArtCard');
  const overlay = document.getElementById('musicPlayerOverlay');
  const fullscreen = document.getElementById('musicFullscreenLayer');
  const audio = document.getElementById('audioPlayer');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const storageKey = 'musiclan.coverSpectrum';
  let enabled = false;
  let output, stop;
  try { enabled = localStorage.getItem(storageKey) === 'true'; } catch {}

  function renderState() {
    button.setAttribute('aria-pressed', String(enabled));
    fullscreen.classList.toggle('has-cover-spectrum', enabled);
  }
  renderState();

  function startSpectrum() {
    const analyser = output.context.createAnalyser();
    analyser.fftSize = 4096;
    analyser.smoothingTimeConstant = 0.35;
    output.connect(analyser);
    const data = new Float32Array(analyser.frequencyBinCount);

    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('music-cover-spectrum');
    card.append(svg);
    const paths = Array.from({length:8}, (_, i) => {
      const path = document.createElementNS(ns, 'path');
      path.setAttribute('fill', 'none');
      path.setAttribute('stroke', 'currentColor');
      path.setAttribute('opacity', i ? String(.27 - i * .026) : '.95');
      path.setAttribute('stroke-width', i ? '.75' : '1.45');
      path.setAttribute('stroke-linejoin', 'round');
      svg.prepend(path);
      return path;
    });
    // Читаем только текущую обложку. MusicLAN заранее подгружает следующую отдельно.
    const ring = card.querySelector('#coverRing');
    const neutral = '#c7c7c7';
    svg.style.color = neutral;
    function updateColor() {
      const image = ring?.querySelector('#musicCardCover:not(.is-standby)');
      if (!image) { svg.style.color = neutral; return; }
      if (!image.complete) return;
      if (!image.naturalWidth) { svg.style.color = neutral; return; }
      const sample = document.createElement('canvas');
      sample.width = sample.height = 32;
      const ctx = sample.getContext('2d', {willReadFrequently:true});
      try {
        // Карточка использует object-fit: cover в квадратной области.
        const side = Math.min(image.naturalWidth, image.naturalHeight);
        ctx.drawImage(image, (image.naturalWidth-side)/2, (image.naturalHeight-side)/2,
                      side, side, 0, 0, 32, 32);
        const pixels = ctx.getImageData(0,0,32,32).data;
        const buckets = new Map();
        let opaque = 0;
        for (let i=0; i<pixels.length; i+=4) {
          const [r,g,b,alpha] = pixels.subarray(i,i+4);
          if (alpha < 128) continue;
          opaque++;
          const hi = Math.max(r,g,b), lo = Math.min(r,g,b), chroma = hi-lo;
          if (chroma < 15 || hi < 26) continue;
          let hue;
          if (hi===r) hue=(g-b)/chroma;
          else if (hi===g) hue=(b-r)/chroma+2;
          else hue=(r-g)/chroma+4;
          const key = (Math.round(hue*4)+24)%24;
          const bin = buckets.get(key) || {weight:0,r:0,g:0,b:0};
          const w = (chroma/255)**.7 * alpha/255;
          bin.weight+=w; bin.r+=r*w; bin.g+=g*w; bin.b+=b*w;
          buckets.set(key,bin);
        }
        const best = [...buckets.values()].sort((a,b)=>b.weight-a.weight)[0];
        if (!best || best.weight < opaque*.008) { svg.style.color=neutral; return; }
        const rgb = [best.r,best.g,best.b].map(v=>v/best.weight);
        const lift = Math.max(0, (190-Math.max(...rgb))/190);
        svg.style.color = 'rgb('+rgb.map(v=>Math.round(v+(255-v)*lift)).join(',')+')';
      } catch { svg.style.color = neutral; }
    }
    const coverObserver = new MutationObserver(updateColor);
    if (ring) {
      coverObserver.observe(ring, {subtree:true,childList:true,attributes:true,
        attributeFilter:['src','srcset','id','class','data-cover-source']});
      ring.addEventListener('load',updateColor,true);
      ring.addEventListener('error',updateColor,true);
    }
    updateColor();
    const count = 256;
    let points = [], width = 0, height = 0, frame, last = 0, stamp = 0;
    const history = paths.map(() => new Float32Array(count));
    function layout(w, h) {
      const guide = document.createElementNS(ns, 'rect');
      guide.setAttribute('width', w); guide.setAttribute('height', h);
      guide.setAttribute('rx', Math.min(16, w / 2, h / 2));
      guide.setAttribute('visibility', 'hidden'); svg.append(guide);
      const length = guide.getTotalLength();
      const at = s => guide.getPointAtLength((s + length) % length);
      points = Array.from({length:count}, (_, i) => {
        const s = i * length / count, p = at(s), a = at(s - .5), b = at(s + .5);
        const dx = b.x - a.x, dy = b.y - a.y, scale = Math.hypot(dx, dy) || 1;
        const octave = .5 - .5 * Math.cos(i * 4 * Math.PI / count);
        const bin = Math.min(data.length-1, Math.round(38 * (15500/38)**octave * analyser.fftSize / output.context.sampleRate));
        return {x:p.x, y:p.y, nx:dy/scale, ny:-dx/scale, bin};
      });
      guide.remove();
    }
    function draw(now) {
      frame = requestAnimationFrame(draw);
      if (document.hidden || !card.offsetWidth || now - last < (reduced.matches ? 120 : 32)) return;
      const step = Math.min(.1, (now-last)/1000);
      last = now;
      if (width !== card.clientWidth || height !== card.clientHeight) {
        width = card.clientWidth; height = card.clientHeight;
        layout(width, height);
      }
      analyser.getFloatFrequencyData(data);
      if (now - stamp > 55) {
        for (let j=history.length-1; j>0; j--) history[j].set(history[j-1]);
        stamp = now;
      }
      points.forEach(({bin}, i) => {
        const peak = Math.max(data[bin], data[Math.min(data.length-1, bin+1)]);
        const target = audio.paused || audio.muted ? 0 : Math.max(0, Math.min(1, (peak+70)/66));
        const value = history[0][i];
        history[0][i] += (target-value)*(1-Math.exp(-step*(target>value?35:12)));
      });
      paths.forEach((path, j) => {
        const d = points.map((p, i) => {
          const distance = 2+j*1.6+history[j][i]*Math.min(width*.077,33)*(1-j*.06);
          return (i?'L':'M')+(p.x+p.nx*distance).toFixed(1)+' '+(p.y+p.ny*distance).toFixed(1);
        });
        path.setAttribute('d', d.join('')+'Z');
      });
    }
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      coverObserver.disconnect();
      ring.removeEventListener('load', updateColor, true);
      ring.removeEventListener('error', updateColor, true);
      output.disconnect(analyser);
      svg.remove();
    };
  }

  function sync() {
    const visible = output && enabled && !overlay.hidden && !document.hidden;
    if (visible && !stop) stop = startSpectrum();
    if (!visible && stop) { stop(); stop = null; }
  }
  button.addEventListener('click', () => {
    enabled = !enabled;
    renderState();
    try { localStorage.setItem(storageKey, String(enabled)); } catch {}
    if (enabled && overlay.hidden) window.MusicPlayerView.setOpen(true);
    sync();
  });
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('musiclan:player-view-change', sync);
  window.MusicCoverSpectrum = {
    setAudioOutput(node) {
      if (stop) { stop(); stop = null; }
      output = node;
      button.disabled = !node;
      sync();
    }
  };
})();
