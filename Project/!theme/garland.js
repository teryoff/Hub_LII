(function () {
  'use strict';
  const parts=window.HubChristmasParts=window.HubChristmasParts||{};
  const colors=[[255,196,104],[252,217,158],[231,119,63],[255,188,98],[205,85,57],[253,210,137]];
  const clamp=x=>Math.max(0,Math.min(1,x));
  const random=n=>{const x=Math.sin(n*127.1+311.7)*43758.5453;return x-Math.floor(x);};
  const ease=x=>x*x*(3-2*x);
  class Garland {
    constructor(canvas){this.canvas=canvas;this.ctx=canvas.getContext('2d');this.sprites=new Map();}
    resize(w,h,dpr){this.w=w;this.h=h;this.dpr=dpr;this.canvas.width=Math.round(w*dpr);this.canvas.height=Math.round(h*dpr);this.signature='';this.wireKey=null;}
    geometry(config){
      const signature=[this.w,this.h,config.inset,config.spacing,config.bottomEdge].join(':');if(signature===this.signature)return;
      this.signature=signature;const i=Math.min(config.inset,this.w/6,this.h/6),r=Math.min(30,(this.w-2*i)/4,(this.h-2*i)/4);
      const x=i+r,y=i+r,right=this.w-i-r,bottom=this.h-i-r,h=Math.max(0,right-x),v=Math.max(0,bottom-y),arc=Math.PI*r/2;
      this.closed=!!config.bottomEdge;
      const openV=this.h+16-y;
      const segments=this.closed?[
        [h,t=>[x+t,i,0,1]],
        [arc,t=>this.arc(right,y,r,-Math.PI/2+t/r)],
        [v,t=>[this.w-i,y+t,-1,0]],
        [arc,t=>this.arc(right,bottom,r,t/r)],
        [h,t=>[right-t,this.h-i,0,-1]],
        [arc,t=>this.arc(x,bottom,r,Math.PI/2+t/r)],
        [v,t=>[i,bottom-t,1,0]],
        [arc,t=>this.arc(x,y,r,Math.PI+t/r)]
      ]:[
        [openV,t=>[i,this.h+16-t,1,0]],
        [arc,t=>this.arc(x,y,r,Math.PI+t/r)],
        [h,t=>[x+t,i,0,1]],
        [arc,t=>this.arc(right,y,r,-Math.PI/2+t/r)],
        [openV,t=>[this.w-i,y+t,-1,0]]
      ];
      this.total=segments.reduce((sum,segment)=>sum+segment[0],0);
      this.point=d=>{let p;d=this.closed?((d%this.total)+this.total)%this.total:Math.max(0,Math.min(this.total-.000001,d));for(const [length,point]of segments){if(d<=length){p=point(d);break;}d-=length;}return p||segments[0][1](0);};
      this.count=Math.max(8,Math.round(this.total/config.spacing));this.step=this.total/this.count;
    }
    arc(x,y,r,a){return[x+Math.cos(a)*r,y+Math.sin(a)*r,-Math.cos(a),-Math.sin(a)];}
    wirePoint(d){const p=this.point(d),sway=Math.sin(d/this.step*Math.PI*2)*2.1;return[p[0]+p[2]*sway,p[1]+p[3]*sway,p[2],p[3]];}
    level(index,time,config,still){
      if(still||config.mode==='steady')return 1;
      const t=time*.001*config.speed;
      if(config.mode==='flow')return .82+.18*Math.sin(t*.75+index*.35);
      if(config.mode==='chase'){const phase=((index/this.count*3-t*.13)%1+1)%1;return .13+.87*Math.exp(-Math.pow(Math.min(phase,1-phase)/.15,2));}
      if(config.mode==='twinkle'){const v=t*(.35+random(index+7)*.3)+random(index+1)*8,step=Math.floor(v),k=ease(v-step);return .2+.8*(random(index*31+step)*(1-k)+random(index*31+step+1)*k);}
      if(config.mode==='blink'){
        // Каждая лампа меняет яркость не чаще раза за 0.7 с; нет белых полноэкранных вспышек.
        const interval=Math.max(.7,1.4/config.speed),group=Math.floor(time*.001/interval)%3;
        return index%3===group?1:.2;
      }
      return .2+.8*Math.pow((Math.sin(index*.31-t*1.1)+1)/2,1.7);
    }
    bulb(rgb,lit){
      const key=rgb.join(',')+':'+lit;
      if(this.sprites.has(key))return this.sprites.get(key);
      const sprite=document.createElement('canvas'),s=2;
      sprite.width=128; sprite.height=148;
      const c=sprite.getContext('2d');c.scale(s,s);c.translate(32,27);
      const [r,g,b]=rgb;
      const tint=(a)=>'rgba('+r+','+g+','+b+','+a+')';
      if(lit){
        const bloom=c.createRadialGradient(0,12,1,0,12,31);
        bloom.addColorStop(0,tint(.66));bloom.addColorStop(.24,tint(.28));
        bloom.addColorStop(.62,tint(.065));bloom.addColorStop(1,tint(0));
        c.fillStyle=bloom;c.fillRect(-32,-20,64,65);
      }
      // A crimped brass sleeve and a pressed-glass miniature incandescent bulb.
      const metal=c.createLinearGradient(-3.3,0,3.3,0);
      [[0,'#1c1b15'],[.24,'#71634c'],[.48,'#a29977'],[.69,'#544e3a'],[1,'#20231d']].forEach(([p,v])=>metal.addColorStop(p,v));
      c.fillStyle=metal;c.fillRect(-3.2,.3,6.4,6);
      c.fillStyle='#242219';for(let i=0;i<3;i++)c.fillRect(-3.3,1+i*1.6,6.6,.65);
      const glass=c.createLinearGradient(-4,0,4,0);
      glass.addColorStop(0,'#3a322a');glass.addColorStop(.18,lit?tint(.9):'#655d53');
      glass.addColorStop(.38,lit?'#fff5cd':'#aba599');glass.addColorStop(.60,lit?tint(.94):'#776c60');glass.addColorStop(1,lit?tint(.45):'#2b2926');
      c.beginPath();c.moveTo(-2.8,6);c.bezierCurveTo(-3.1,8,-4.4,10,-4,14);
      c.bezierCurveTo(-3.7,17.2,-1.7,20.2,0,21.1);c.bezierCurveTo(2.4,19.5,4.1,15.4,4,12.5);
      c.bezierCurveTo(4,9.3,2.7,7.8,2.8,6);c.closePath();c.fillStyle=glass;c.fill();
      c.strokeStyle=lit?'rgba(255,235,194,.73)':'rgba(220,210,191,.45)';c.lineWidth=.55;c.stroke();
      c.beginPath();c.moveTo(-1.3,6);c.lineTo(-.8,13.7);c.lineTo(.1,15);c.lineTo(1.4,12.8);c.lineTo(.9,6.4);
      c.strokeStyle=lit?'#fff8dd':'#654f38';c.lineWidth=.72;c.stroke();
      c.beginPath();c.moveTo(-2.5,8.2);c.quadraticCurveTo(-3.8,12,-2.5,14.4);c.strokeStyle='rgba(255,255,255,.82)';c.lineWidth=.65;c.stroke();
      this.sprites.set(key,sprite);return sprite;
    }
    draw(time,delta,config,still){
      const c=this.ctx;c.setTransform(this.dpr,0,0,this.dpr,0,0);c.clearRect(0,0,this.w,this.h);if(!config.enabled)return;
      this.geometry(config);
      if(this.wireKey!==this.signature){
        const wire=document.createElement('canvas');wire.width=this.canvas.width;wire.height=this.canvas.height;
        const w=wire.getContext('2d');w.scale(this.dpr,this.dpr);
        for(const [offset,width,color] of [[1.1,3.1,'rgba(6,7,5,.65)'],[0,2.3,'#211e16'],[-.45,.65,'#72654c']]){
          w.beginPath();for(let d=0;d<=this.total;d+=2){
            const [x,y,nx,ny]=this.wirePoint(d),twist=offset+.36*Math.sin(d*.95);
            if(d)w.lineTo(x+nx*twist,y+ny*twist);else w.moveTo(x+nx*twist,y+ny*twist);
          }
          if(this.closed)w.closePath();w.lineWidth=width;w.strokeStyle=color;w.stroke();
        }
        this.wire=wire;this.wireKey=this.signature;
      }
      c.drawImage(this.wire,0,0,this.w,this.h);
      const flow=time*.00010*config.speed;
      for(let index=0;index<this.count;index++){
        const d=(index+.24+.18*random(index+9))*this.step,[x,y,nx,ny]=this.wirePoint(d);
        const angle=Math.atan2(ny,nx)-Math.PI/2+(random(index+12)-.5)*.8;
        const scale=.77+.28*random(index+38);
        const rgb=colors[index%colors.length],level=clamp(this.level(index,time,config,still))*config.brightness;
        c.save();c.translate(x,y);c.rotate(angle);c.scale(scale,scale);
        c.drawImage(this.bulb(rgb,false),-32,-27,64,74);
        c.globalAlpha=level;
        if(config.mode==='flow'&&!still){
          const phase=index+flow,step=Math.floor(phase),mix=ease(phase-step);
          c.globalAlpha=level*(1-mix);c.drawImage(this.bulb(colors[step%colors.length],true),-32,-27,64,74);
          c.globalAlpha=level*mix;c.drawImage(this.bulb(colors[(step+1)%colors.length],true),-32,-27,64,74);
        }else c.drawImage(this.bulb(rgb,true),-32,-27,64,74);
        c.restore();
      }
    }
  }
  parts.Garland=Garland;
})();
