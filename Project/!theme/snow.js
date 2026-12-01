(function () {
  'use strict';
  const parts = window.HubChristmasParts = window.HubChristmasParts || {};
  class Snow {
    constructor(canvas) { this.canvas=canvas; this.ctx=canvas.getContext('2d'); this.flakes=[]; }
    resize(w,h,dpr) { this.w=w; this.h=h; this.dpr=dpr; this.canvas.width=Math.round(w*dpr); this.canvas.height=Math.round(h*dpr); this.flakes=[]; }
    create(initial) {
      const depth=Math.random();
      return { x:Math.random()*this.w, y:initial?Math.random()*this.h:-15, depth,
        r:0.65+depth*1.75, velocity:19+depth*38, phase:Math.random()*Math.PI*2,
        drift:(Math.random()-.4)*8, opacity:.25+depth*.65 };
    }
    draw(time,delta,config,still) {
      const c=this.ctx; c.setTransform(this.dpr,0,0,this.dpr,0,0); c.clearRect(0,0,this.w,this.h);
      if(!config.enabled)return;
      const count=Math.min(300,Math.round(config.amount*Math.min(2,this.w*this.h/1200000)));
      while(this.flakes.length<count)this.flakes.push(this.create(true));
      if(this.flakes.length>count)this.flakes.length=count;
      for(let i=0;i<this.flakes.length;i++) {
        let f=this.flakes[i];
        if(!still) {
          f.y+=f.velocity*config.speed*delta;
          f.x+=(Math.sin(time*.00055+f.phase)*9+f.drift)*delta*config.speed;
          if(f.y>this.h+12)f=this.flakes[i]=this.create(false);
          if(f.x< -12)f.x=this.w+10; if(f.x>this.w+12)f.x=-10;
        }
        c.fillStyle=`rgba(235,245,255,${f.opacity*config.opacity})`;
        c.beginPath(); c.arc(f.x,f.y,f.r*config.size,0,Math.PI*2); c.fill();
        if(f.depth>.88){c.fillStyle=`rgba(225,241,255,${.055*config.opacity})`;c.beginPath();c.arc(f.x,f.y,f.r*config.size*2.4,0,Math.PI*2);c.fill();}
      }
    }
  }
  parts.Snow=Snow;
})();
