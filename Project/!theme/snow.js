(function(){
  'use strict';
  const parts=window.HubChristmasParts=window.HubChristmasParts||{};
  function flakeTexture(type){
    const bitmap=document.createElement('canvas');bitmap.width=bitmap.height=36;
    const c=bitmap.getContext('2d');c.translate(18,18);
    if(type===2){
      const soft=c.createRadialGradient(0,0,0,0,0,16);
      soft.addColorStop(0,'rgba(248,245,232,.72)');soft.addColorStop(.38,'rgba(230,235,237,.40)');soft.addColorStop(1,'rgba(205,217,225,0)');
      c.fillStyle=soft;c.fillRect(-18,-18,36,36);
    }else{
      c.strokeStyle=type?'#eef2ed':'#cad4d5';c.lineWidth=type?2.1:2.6;c.lineCap='round';
      for(let n=0;n<6;n++){c.rotate(Math.PI/3);c.beginPath();c.moveTo(0,1);c.lineTo(0,-12);
        c.moveTo(-3,-8);c.lineTo(0,-5);c.lineTo(3,-8);c.stroke();}
    }
    return bitmap;
  }
  class Snow{
    constructor(canvas){this.canvas=canvas;this.ctx=canvas.getContext('2d');this.flakes=[];this.sprites=[0,1,2].map(flakeTexture);}
    resize(w,h,dpr){this.w=w;this.h=h;this.dpr=dpr;this.canvas.width=Math.round(w*dpr);this.canvas.height=Math.round(h*dpr);this.flakes=[];}
    create(initial){
      const z=Math.random(),type=z>.92?2:(z>.56?1:0);
      return {x:Math.random()*this.w,y:initial?Math.random()*this.h:-12,
        z,type,angle:Math.random()*6.28,phase:Math.random()*6.28,spin:Math.random()*.7-.35};
    }
    draw(time,delta,config,still){
      const c=this.ctx;c.setTransform(this.dpr,0,0,this.dpr,0,0);c.clearRect(0,0,this.w,this.h);
      if(!config.enabled)return;
      const count=Math.min(300,Math.round(config.amount*Math.min(2,this.w*this.h/1200000)));
      while(this.flakes.length<count)this.flakes.push(this.create(true));this.flakes.length=count;
      for(let i=0;i<count;i++){
        let f=this.flakes[i];
        if(!still){
          const dt=delta*config.speed;
          f.y+=(16+42*f.z)*dt;f.x+=(4+10*f.z+8*Math.sin(time*.00038+f.phase))*dt;
          f.angle+=f.spin*dt;
          if(f.y>this.h+10)f=this.flakes[i]=this.create(false);
          if(f.x>this.w+10)f.x=-9;
        }
        const size=(f.type===2?7+f.z*5:1.9+f.z*4.2)*config.size;
        c.save();c.translate(f.x,f.y);c.rotate(f.angle);
        c.globalAlpha=config.opacity*(f.type===2?.33:.38+.57*f.z);
        c.drawImage(this.sprites[f.type],-size*.5,-size*.5,size,size);c.restore();
      }
    }
  }
  parts.Snow=Snow;
})();