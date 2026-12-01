(function(){
  'use strict';
  if(window.HubChristmas?.version==='1.0'){window.HubChristmas.init();return;}
  const source=document.currentScript;
  const base=new URL('.',source.src);
  const demo=source.dataset.preview==='true'&&document.documentElement.dataset.christmasPreview==='true';
  if(window.self!==window.top&&!demo)return;
  const asset=name=>{const url=new URL(name,base);url.search=new URL(source.src).search;return url.href;};
  function stylesheet(){
    const href=asset('christmas.css');
    if([...document.querySelectorAll('link[rel="stylesheet"]')].some(link=>new URL(link.href).pathname===new URL(href).pathname&&new URL(link.href).origin===new URL(href).origin))return Promise.resolve();
    return new Promise((resolve,reject)=>{const link=document.createElement('link');link.rel='stylesheet';link.href=href;link.onload=resolve;link.onerror=()=>reject(Error('Не удалось загрузить christmas.css'));document.head.append(link);});
  }
  const modes=['steady','flow','chase','twinkle','blink','wave'];
  const motion=matchMedia('(prefers-reduced-motion: reduce)');
  const desktop=matchMedia('(min-width:701px) and (hover:hover) and (pointer:fine)');
  let config=null,defaults=null,runtime=null,frame=0,last=0,elapsed=0,ready=false,destroyed=false,hiddenByKey=false;
  const copy=value=>JSON.parse(JSON.stringify(value));
  const number=(value,fallback,min,max)=>typeof value==='number'&&Number.isFinite(value)?Math.max(min,Math.min(max,value)):fallback;
  const bool=(value,fallback)=>typeof value==='boolean'?value:fallback;
  const date=value=>typeof value==='string'&&/^\d{2}-\d{2}$/.test(value)&&(()=>{const[m,d]=value.split('-').map(Number);return m>=1&&m<=12&&d>=1&&d<=new Date(2024,m,0).getDate();})();
  function seasonal(when,start,end){
    const key=(when.getMonth()+1)*100+when.getDate(),a=Number(start.replace('-','')),b=Number(end.replace('-',''));
    return a<=b?key>=a&&key<=b:key>=a||key<=b;
  }
  function normalize(value){
    const d=defaults,s=value.snow||{},g=value.garland||{},t=value.tinsel||{},season=value.season||{};
    let mode=[...modes,'random'].includes(g.mode)?g.mode:d.garland.mode;
    if(mode==='random')mode=modes[Math.floor(Math.random()*modes.length)];
    return {
      enabled:bool(value.enabled,d.enabled),bottomEdge:bool(value.bottomEdge,d.bottomEdge),seasonOnly:bool(value.seasonOnly,d.seasonOnly),respectReducedMotion:bool(value.respectReducedMotion,d.respectReducedMotion),
      season:{start:date(season.start)?season.start:d.season.start,end:date(season.end)?season.end:d.season.end},
      snow:{enabled:bool(s.enabled,d.snow.enabled),amount:Math.round(number(s.amount,d.snow.amount,0,240)),speed:number(s.speed,d.snow.speed,.2,3),size:number(s.size,d.snow.size,.4,2.5),opacity:number(s.opacity,d.snow.opacity,0,1)},
      garland:{enabled:bool(g.enabled,d.garland.enabled),mode,speed:number(g.speed,d.garland.speed,.2,3),brightness:number(g.brightness,d.garland.brightness,0,1),spacing:number(g.spacing,d.garland.spacing,32,80),inset:number(g.inset,d.garland.inset,12,36)},
      tinsel:{enabled:bool(t.enabled,d.tinsel.enabled),opacity:number(t.opacity,d.tinsel.opacity,0,1),thickness:number(t.thickness,d.tinsel.thickness,18,64),density:number(t.density,d.tinsel.density,.5,2)}
    };
  }
  const active=()=>!destroyed&&!hiddenByKey&&desktop.matches&&config?.enabled&&(demo||!config.seasonOnly||seasonal(new Date(),config.season.start,config.season.end));
  const still=()=>config.respectReducedMotion&&motion.matches;
  function stop(){cancelAnimationFrame(frame);frame=0;last=0;}
  function notify(){document.dispatchEvent(new CustomEvent('hub-christmas:change',{detail:api.getState()}));}
  function size(){
    if(!runtime||!active())return;
    const w=Math.max(1,window.innerWidth),h=Math.max(1,window.innerHeight),dpr=Math.min(1.5,window.devicePixelRatio||1,Math.sqrt(4000000/(w*h)));
    for(const effect of runtime.effects)effect.resize(w,h,dpr);
    runtime.tinsel.draw({...config.tinsel,bottomEdge:config.bottomEdge});
  }
  function draw(time,delta){
    runtime.snow.draw(time,delta,config.snow,still());
    runtime.garland.draw(time,delta,{...config.garland,bottomEdge:config.bottomEdge},still());
  }
  function tick(time){
    frame=0;if(!active()||document.hidden)return;
    const passed=last?Math.min(1000,time-last):0,delta=Math.min(.06,passed/1000);last=time;elapsed+=passed;draw(elapsed,delta);
    if(!still()&&(config.snow.enabled&&config.snow.amount>0||config.garland.enabled&&config.garland.mode!=='steady'))frame=requestAnimationFrame(tick);
  }
  function apply(){
    stop();if(!ready||destroyed)return;
    if(!active()){if(runtime)runtime.host.hidden=true;notify();return;}
    if(!runtime){
      const host=document.createElement('hub-christmas-decor');host.setAttribute('aria-hidden','true');
      host.style.cssText='position:fixed;inset:0;pointer-events:none;z-index:2147483000;overflow:hidden;user-select:none;';
      const shadow=host.attachShadow({mode:'open'}),style=document.createElement('style');
      style.textContent=':host{pointer-events:none!important}*{box-sizing:border-box;pointer-events:none!important}canvas{position:absolute;inset:0;display:block;width:100%;height:100%;pointer-events:none!important}';shadow.append(style);
      const create=()=>{const canvas=document.createElement('canvas');canvas.width=canvas.height=1;shadow.append(canvas);return canvas;};
      const parts=window.HubChristmasParts,tinsel=new parts.Tinsel(create()),garland=new parts.Garland(create()),snow=new parts.Snow(create());
      runtime={host,tinsel,garland,snow,effects:[tinsel,garland,snow]};document.body.append(host);
    }
    runtime.host.hidden=!active();if(active()){size();if(!document.hidden)frame=requestAnimationFrame(tick);}notify();
  }
  const visibility=()=>{if(document.hidden)stop();else apply();};
  const resize=()=>{if(document.hidden)return;size();if(active()){stop();frame=requestAnimationFrame(tick);}};
  function hotkey(event){
    if(event.defaultPrevented||event.repeat||event.isComposing||event.ctrlKey||event.metaKey||event.altKey||!desktop.matches||!config?.enabled)return;
    if(event.target.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])'))return;
    if(event.code==='Backquote'||['ё','Ё','`','~'].includes(event.key)){hiddenByKey=!hiddenByKey;apply();}
  }
  function attach(){document.addEventListener('visibilitychange',visibility);window.addEventListener('resize',resize);motion.addEventListener('change',apply);desktop.addEventListener('change',apply);document.addEventListener('keydown',hotkey);}
  function detach(){document.removeEventListener('visibilitychange',visibility);window.removeEventListener('resize',resize);motion.removeEventListener('change',apply);desktop.removeEventListener('change',apply);document.removeEventListener('keydown',hotkey);}
  function update(patch){
    if(!config||!patch||typeof patch!=='object')return;
    config=normalize({...config,...patch,season:{...config.season,...patch.season},snow:{...config.snow,...patch.snow},garland:{...config.garland,...patch.garland},tinsel:{...config.tinsel,...patch.tinsel}});apply();return api.getConfig();
  }
  const api=window.HubChristmas={
    version:'1.0',modes:modes.slice(),
    init(){if(!ready)return api.ready;if(destroyed){destroyed=false;attach();}apply();return Promise.resolve(api);},
    update,
    reset(){if(ready){hiddenByKey=false;config=normalize(copy(defaults));apply();}return api.getConfig();},
    getConfig(){return config?copy(config):null;},
    getState(){return {ready,active:!!active(),desktop:desktop.matches,hiddenByKey,demo,mode:config?.garland.mode||null,reducedMotion:config?still():false,destroyed};},
    isInSeason(when=new Date()){return config?seasonal(when,config.season.start,config.season.end):false;},
    destroy(){stop();detach();runtime?.host.remove();runtime=null;destroyed=true;notify();}
  };
  function script(name,test){
    if(test())return Promise.resolve();
    return new Promise((resolve,reject)=>{const element=document.createElement('script');element.src=asset(name);element.onload=()=>test()?resolve():reject(Error('Не удалось загрузить '+name));element.onerror=()=>reject(Error('Не удалось загрузить '+name));document.head.append(element);});
  }
  api.ready=(async()=>{
    await Promise.all([
      stylesheet(),
      script('config.js',()=>!!window.HubChristmasDefaults),script('snow.js',()=>!!window.HubChristmasParts?.Snow),
      script('garland.js',()=>!!window.HubChristmasParts?.Garland),script('tinsel.js',()=>!!window.HubChristmasParts?.Tinsel)
    ]);
    if(!document.body)await new Promise(resolve=>document.addEventListener('DOMContentLoaded',resolve,{once:true}));
    defaults=copy(window.HubChristmasDefaults);config=normalize(copy(defaults));ready=true;
    if(!destroyed){attach();apply();}return api;
  })();
})();
