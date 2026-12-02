(() => {
    'use strict';
    const paths = {
        scenarios:'<path d="m13 2-9 12h7l-1 8 10-13h-7z"/>',
        bulb:'<path d="M9 18h6m-5 3h4M8.5 14.5a6 6 0 1 1 7 0c-.9.7-1 1.4-1 2.5h-5c0-1.1-.1-1.8-1-2.5Z"/>',lamp:'<path d="M4 13h16L16 3H8zM12 13v8m-4 0h8M6 13v3"/>',strip:'<path d="M3 6h14a4 4 0 0 1 0 8H7a4 4 0 0 0 0 8h14M6 6v3m5-3v3m5-3v3M8 14v3m5-3v3m5-3v3"/>',plug:'<path d="M8 2v5m8-5v5M6 7h12v4a6 6 0 0 1-12 0zm6 10v5"/>',switch:'<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M12 7v5m-4.5-2a5 5 0 1 0 9 0"/>',thermo:'<path d="M9 14.5V5a3 3 0 0 1 6 0v9.5a5 5 0 1 1-6 0Z"/><path d="M12 9v9"/><circle cx="12" cy="18" r="1.5"/>',drop:'<path d="M12 2s7 8 7 13a7 7 0 0 1-14 0c0-5 7-13 7-13Z"/><path d="M8 15a4 4 0 0 0 3 3"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',motion:'<circle cx="12" cy="5" r="2"/><path d="m8 12 3-4 4 2 3 1M11 8l2 7 4 6m-4-6-5 6M3 4a10 10 0 0 0 0 10M5 6a6 6 0 0 0 0 6"/>',door:'<path d="M4 21V3h16v18M8 21V6l9-2v17M2 21h20m-8-8h.01"/>',air:'<path d="M3 8h12a3 3 0 1 0-3-3M2 12h17a3 3 0 1 1-3 3M4 16h5a3 3 0 1 1-3 3"/>',curtain:'<path d="M3 3h18M4 3v17l6-3V3m4 0v14l6 3V3M6 7v7m12-7v7M10 17l-5 2m9-2 5 2"/>',tv:'<rect x="2" y="5" width="20" height="13" rx="2"/><path d="M8 22h8m-4-4v4"/>',moon:'<path d="M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z"/>',home:'<path d="m3 10 9-7 9 7v10H4V10m5 10v-7h6v7"/>',leave:'<path d="M10 3H4v18h6m3-14 5 5-5 5m-5-5h13"/>',film:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="m3 5 4-3m3 3 4-3m3 3 4-3M3 10h18m-11 4 5 2-5 2z"/>',bed:'<path d="M3 18v3m18-3v3M3 11h18v7H3zM5 11V5h14v6M8 8h2m4 0h2"/>',water:'<path d="M3 18q3-3 6 0t6 0 6 0M3 22q3-3 6 0t6 0 6 0M12 2s5 6 5 9a5 5 0 0 1-10 0c0-3 5-9 5-9Z"/>',fan:'<circle cx="12" cy="12" r="2"/><path d="M11 10C3 11 4 3 9 3c4 0 4 5 3 7m2 1c-1-8 7-7 7-2 0 4-5 4-7 3m-1 2c8-1 7 7 2 7-4 0-4-5-3-7m-2-1c1 8-7 7-7 2 0-4 5-4 7-3"/>'
    };
    function icon(name, className = '') {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('aria-hidden', 'true');
        if (className) svg.setAttribute('class', className);
        svg.innerHTML = paths[name] || paths.switch;
        return svg;
    }
    const themes = {
      dawn: {sky:['#303650','#7a6884','#e6a58b'],glow:'#ffc491',
        far:['#707087','#93819a','#625d7a'],mid:['#414b64','#606382','#4f506d','#515d77'],
        bank:['#263a46','#374952','#40515b','#253640'],water:['#596775','#243849','#122531'],trees:['#23323f','#344754','#152a34']},
      day: {sky:['#355c7a','#77a3b3','#cfdbc6'],glow:'#f5e7ad',
        far:['#899eaa','#acc3c3','#7793a2'],mid:['#587d88','#86a7a4','#6f9099','#4b6a7d'],
        bank:['#315358','#446765','#5a7770','#294751'],water:['#819d9b','#3c6575','#244857'],trees:['#23474c','#3c6261','#1d3b43']},
      dusk: {sky:['#232c49','#58627f','#dc9c80'],glow:'#ffbd88',
        far:['#77748b','#9d8496','#645f80'],mid:['#434d69','#665f81','#566284','#414963'],
        bank:['#263743','#394a56','#465565','#25333e'],water:['#7c6b7c','#384b64','#1b2e45'],trees:['#223444','#3c4b5d','#182837']},
      night: {sky:['#0c1528','#192942','#42536a'],glow:'#9ebdea',
        far:['#40516b','#546782','#33445e'],mid:['#253752','#3a5070','#30425f','#22344d'],
        bank:['#192a3b','#263b4b','#324657','#152637'],water:['#435a72','#24384f','#121f32'],trees:['#142b3c','#294455','#0e2131']}
    };
    const canvas=document.querySelector('#scenery'),ctx=canvas?.getContext('2d',{alpha:false});
    const photoSun=document.querySelector('#photo-sun');
    const celestial=document.querySelector('#celestial-layer');
    let hour=0, frame=0;
    const sunrise=8, sunset=18, dayLength=sunset-sunrise;
    const colorStops=[[0,'night'],[6,'night'],[8,'dawn'],[10,'day'],[14.5,'day'],
      [17,'dusk'],[18.5,'dusk'],[21.5,'night'],[24,'night']];
    const clamp=value=>Math.max(0,Math.min(1,value));
    function mixHex(a,b,t){
      return '#'+[1,3,5].map(i=>Math.round(parseInt(a.slice(i,i+2),16)*(1-t)
        +parseInt(b.slice(i,i+2),16)*t).toString(16).padStart(2,'0')).join('');
    }
    function paletteAt(hour){
      const index=colorStops.findIndex(([time])=>time>hour);
      const [begin,left]=colorStops[index-1], [end,right]=colorStops[index];
      const amount=(hour-begin)/(end-begin), a=themes[left], b=themes[right];
      const result={glow:mixHex(a.glow,b.glow,amount)};
      for(const group of ['sky','far','mid','bank','water','trees']){
        result[group]=a[group].map((color,i)=>mixHex(color,b[group][i],amount));
      }
      return result;
    }
    const ridges = [
      [[-.14,.57],[.01,.49],[.10,.53],[.23,.413],[.32,.49],[.42,.466],[.52,.385],[.63,.429],[.72,.338],[.815,.426],[.91,.39],[1.04,.51],[1.15,.47]],
      [[-.16,.57],[.02,.53],[.13,.55],[.23,.50],[.32,.54],[.455,.479],[.52,.44],[.62,.499],[.69,.451],[.825,.538],[.89,.468],[1.03,.537],[1.17,.49]]
    ];
    function ridgeHeight(ridge,u){
      for(let i=1;i<ridge.length;i++){
        const [ax,ay]=ridge[i-1], [bx,by]=ridge[i];
        if(u<=bx)return ay+(by-ay)*clamp((u-ax)/(bx-ax));
      }
      return ridge.at(-1)[1];
    }
    function clipToSky(camera){
      if(celestial.dataset.camera===String(camera))return;
      celestial.dataset.camera=String(camera);
      const skyline=Array.from({length:121},(_,i)=>{
        const viewportX=i/120, worldX=(viewportX-.5)/camera+.55;
        const height=Math.min(...ridges.map(ridge=>ridgeHeight(ridge,worldX)));
        return (viewportX*100).toFixed(3)+'% '+(height*100).toFixed(3)+'%';
      });
      celestial.style.clipPath='polygon(0 0,100% 0,'+skyline.reverse().join(',')+')';
    }
    function gradient(y0,y1,stops){
      const g=ctx.createLinearGradient(0,y0,0,y1);
      stops.forEach(([pos,color])=>g.addColorStop(pos,color));return g;
    }
    function drawScene(){
      frame=0;
      const {width:w,height:h}=canvas.getBoundingClientRect();
      if(!w||!h)return;
      const dpr=Math.min(devicePixelRatio||1,2),aspect=w/h;
      const width=Math.ceil(w*dpr), height=Math.ceil(h*dpr);
      if(canvas.width!==width)canvas.width=width;
      if(canvas.height!==height)canvas.height=height;
      ctx.setTransform(dpr,0,0,dpr,0,0);
      const portrait=aspect<.85;
      const camera=portrait ? 1.24 : 1;
      const x=u=>(.5+(u-.55)*camera)*w;
      const y=v=>v*h;
      const daylight=hour>=sunrise&&hour<=sunset;
      const progress=clamp((hour-sunrise)/dayLength);
      const palette=paletteAt(hour);
      const triangle=(points,paint)=>{
        ctx.beginPath();
        points.forEach(([u,v],i)=>i?ctx.lineTo(x(u),y(v)):ctx.moveTo(x(u),y(v)));
        ctx.closePath();ctx.fillStyle=paint;ctx.fill();
      };
      ctx.fillStyle=gradient(0,h*.72,[[0,palette.sky[0]],[.54,palette.sky[1]],[1,palette.sky[2]]]);
      ctx.fillRect(0,0,w,h);
      const disk=Math.min(Math.max(19,Math.min(w,h)*.040),w*.071);
      const arc=Math.sin(progress*Math.PI);
      const skyX=w*(.12+progress*.76+(portrait?arc*.115:0));
      const zenith=portrait?Math.min(h*.092,75):h*.12;
      const skyY=h*.53-arc*(h*.53-zenith);
      const moonProgress=clamp(((hour<sunrise?hour+24:hour)-sunset)/(24-dayLength));
      const moonX=w*(.19+.62*moonProgress), moonY=h*(.23-.10*Math.sin(moonProgress*Math.PI));
      const worldX=(skyX/w-.5)/camera+.55;
      const horizon=h*Math.min(...ridges.map(ridge=>ridgeHeight(ridge,worldX)));
      const depthBelowRidge=skyY-disk-horizon;
      const night=daylight?(hour>sunset-2?clamp(depthBelowRidge/(h*.04)):0)
        :hour<sunrise?clamp((sunrise-hour)/.75):1;
      clipToSky(camera);
      photoSun.hidden=!daylight;
      photoSun.style.setProperty('--sun-radius',disk+'px');
      photoSun.style.setProperty('--sun-left',skyX+'px');
      photoSun.style.setProperty('--sun-top',skyY+'px');
      const lightX=daylight?skyX+(moonX-skyX)*night:moonX;
      const lightY=daylight?skyY+(moonY-skyY)*night:moonY;
      const radius=Math.min(w,h)*.46;
      const glow=ctx.createRadialGradient(lightX,lightY,0,lightX,lightY,radius);
      glow.addColorStop(0,palette.glow+(daylight?'78':'2d'));
      glow.addColorStop(1,palette.glow+'00');
      ctx.fillStyle=glow;ctx.fillRect(0,0,w,h*.65);
      if(night>0){
        ctx.fillStyle='#d8e7ff';
        for(let i=0;i<36;i++){
          const px=((i*137.51+23)%360)/360*w, py=((i*87.91+17)%300)/770*h;
          ctx.globalAlpha=night*(.18+(i%5)*.10);
          ctx.fillRect(px,py,i%7===0?2:1,i%7===0?2:1);
        }
        ctx.globalAlpha=night;
        ctx.beginPath();
        ctx.arc(moonX,moonY,Math.max(12,Math.min(w,h)*.031),0,2*Math.PI);
        ctx.fillStyle='#d8e3f4';ctx.fill();
        ctx.globalAlpha=1;
      }
      // Вода начинается за подножиями обеих гор, поэтому слои сходятся при любом соотношении сторон.
      ctx.fillStyle=gradient(y(.57),h,[[0,palette.water[0]],[.45,palette.water[1]],[1,palette.water[2]]]);
      ctx.fillRect(0,y(.57),w,h-y(.57));
      ridges.forEach((ridge,layer)=>{
        const bottom=layer===0 ? .632 : .65;
        const colors=layer===0?palette.far:palette.mid;
        triangle([...ridge,[ridge.at(-1)[0],bottom],[ridge[0][0],bottom]],colors[0]);
        for(let i=0;i<ridge.length-1;i++){
          const a=ridge[i],b=ridge[i+1];
          const baseA=[a[0]+(i%2 ? .025 : .04),bottom], baseB=[b[0]+(i%2 ? .04 : .025),bottom];
          const foot=[(a[0]+b[0])*.5,.59+(i%3)*.014];
          triangle([a,b,foot],colors[(i+1)%colors.length]);
          triangle([a,foot,baseA],colors[(i+2)%colors.length]);
          triangle([foot,b,baseB,baseA],colors[i%colors.length]);
        }
      });
      // Блики рисуем горизонтальными плоскостями. Градиент неба остаётся за пределами озера.
      const glint=(lightX/w-.5)/camera+.55;
      for(let i=0;i<15;i++){
        const row=.657+i*.022, spread=.025+i*.014;
        const offset=((i*7)%11-5)*.013;
        triangle([[glint-spread+offset,row],[glint+spread+offset,row+.003],
          [glint+spread*.69+offset,row+.014],[glint-spread*.45+offset,row+.01]],
          palette.glow+(!daylight?'0e':(i%3===0?'2a':'1d')));
      }
      for(let i=0;i<24;i++){
        const u=(i*83%101)/100, row=.668+(i*13%29)/100;
        const span=.03+(i%6)*.018+(row-.65)*.25;
        triangle([[u-span,row],[u+span,row-.004],[u+span*.18,row+.013],[u-span*.72,row+.01]],
          (i%2?palette.glow:palette.bank[3])+(i%2?'12':'27'));
      }
      // Передние склоны состоят из плоскостей с общими точками береговой линии.
      const shores=[
        [[-.16,.62],[.06,.667],[.18,.706],[.13,.752],[.33,.807],[.40,.89],[.54,1.03],[-.16,1.03]],
        [[1.18,.615],[.985,.662],[.94,.70],[.83,.756],[.89,.816],[.76,.875],[.67,1.03],[1.18,1.03]]
      ];
      shores.forEach((shore,index)=>{
        const base=[index ? 1.18 : -.16,1.04],joint=[index ? .97 : .065,.84];
        triangle(shore,palette.bank[0]);
        for(let i=0;i<shore.length-1;i++)triangle([shore[i],shore[i+1],joint],palette.bank[(i+index)%4]);
        triangle([base,joint,shore.at(-2)],palette.bank[3]);
      });
      const trees=[
        [-.02,.73,.12],[.044,.733,.103],[.101,.752,.071],[.139,.776,.058],[.19,.806,.051],
        [.024,.847,.153],[.084,.836,.106],[.144,.86,.093],[.196,.891,.071],[-.027,.96,.221],
        [.933,.733,.099],[.983,.726,.133],[.881,.764,.063],[.917,.814,.093],[.977,.835,.155],
        [.864,.870,.086],[.957,.947,.173],[1.012,.96,.221]
      ];
      trees.sort((a,b)=>a[1]-b[1]);
      for(const [u,v,size] of trees){
        const half=size*.28*h/(w*camera);
        triangle([[u-half*.10,v-.23*size],[u+half*.10,v-.23*size],[u+half*.10,v],[u-half*.10,v]],palette.trees[2]);
        for(let i=2;i>=0;i--){
          const top=v-size*(1-i*.22), base=top+size*(.43+i*.055), spread=half*(.49+i*.255);
          triangle([[u,top],[u-spread,base],[u,base+.018*size]],palette.trees[1]);
          triangle([[u,top],[u,base+.018*size],[u+spread,base]],palette.trees[0]);
        }
      }
      ctx.fillStyle=gradient(0,h,[[0,'#080f2328'],[.35,'#0b17261a'],[.67,'#101a2400'],[1,'#07101a54']]);
      ctx.fillRect(0,0,w,h);
    }
    function redraw(){
      if(ctx&&!frame)frame=requestAnimationFrame(drawScene);
    }
    function paint(time){
      if(!Number.isFinite(time)||time<0||time>=24||time===hour)return;
      hour=time;
      redraw();
    }
    if(canvas&&ctx){
      if(typeof ResizeObserver==='function')new ResizeObserver(redraw).observe(canvas);
      else window.addEventListener('resize',redraw);
      redraw();
    }
    window.HomeDashboardVisuals = {icon, paint};
})();
