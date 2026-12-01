(function () {
  'use strict';
  const parts=window.HubChristmasParts=window.HubChristmasParts||{};
  const colors=[[245,67,81],[246,179,59],[64,213,143],[80,147,246],[196,109,241]];
  const clamp=x=>Math.max(0,Math.min(1,x));
  const random=n=>{const x=Math.sin(n*127.1+311.7)*43758.5453;return x-Math.floor(x);};
  const ease=x=>x*x*(3-2*x);
  class Garland {
    constructor(canvas){this.canvas=canvas;this.ctx=canvas.getContext('2d');}
    resize(w,h,dpr){this.w=w;this.h=h;this.dpr=dpr;this.canvas.width=Math.round(w*dpr);this.canvas.height=Math.round(h*dpr);this.signature='';}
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
    color(index,time,config,still){
      if(config.mode!=='flow'||still)return colors[index%colors.length];
      const p=(index/colors.length+time*.00012*config.speed)%colors.length,n=Math.floor(p),t=ease(p-n),a=colors[n],b=colors[(n+1)%colors.length];return a.map((x,k)=>Math.round(x*(1-t)+b[k]*t));
    }
    draw(time,delta,config,still){
      const c=this.ctx;c.setTransform(this.dpr,0,0,this.dpr,0,0);c.clearRect(0,0,this.w,this.h);if(!config.enabled)return;
      this.geometry(config);
      c.beginPath();for(let d=0;d<=this.total;d+=3){const p=this.wirePoint(d);d===0?c.moveTo(p[0],p[1]):c.lineTo(p[0],p[1]);}if(this.closed)c.closePath();
      c.lineWidth=3.4;c.strokeStyle='rgba(0,0,0,.65)';c.stroke();c.lineWidth=1.45;c.strokeStyle='#253b32';c.stroke();c.lineWidth=.45;c.strokeStyle='rgba(151,175,147,.45)';c.stroke();
      for(let index=0;index<this.count;index++){
        const p=this.wirePoint((index+.35)*this.step),[r,g,b]=this.color(index,time,config,still),level=clamp(this.level(index,time,config,still))*config.brightness;
        const color=(alpha)=>`rgba(${r},${g},${b},${alpha})`;
        c.save();c.translate(p[0],p[1]);c.rotate(Math.atan2(p[3],p[2])-Math.PI/2);
        c.strokeStyle='#1a2c22';c.lineWidth=1.6;c.beginPath();c.moveTo(0,0);c.quadraticCurveTo(2,3,0,6);c.stroke();
        const glow=c.createRadialGradient(0,16,1,0,16,28);glow.addColorStop(0,color(level*.5));glow.addColorStop(.3,color(level*.18));glow.addColorStop(1,color(0));c.fillStyle=glow;c.fillRect(-29,-13,58,58);
        c.fillStyle='#18251e';c.fillRect(-3.8,5,7.6,6);c.fillStyle='rgba(158,167,138,.38)';c.fillRect(-3,6,6,1);
        const glass=c.createLinearGradient(-4,0,5,0);glass.addColorStop(0,color(.35+level*.25));glass.addColorStop(.4,color(.55+level*.45));glass.addColorStop(1,color(.25+level*.25));
        c.beginPath();c.moveTo(-3.3,10);c.bezierCurveTo(-6,15,-5,22,0,24);c.bezierCurveTo(5,22,6,15,3.3,10);c.closePath();c.fillStyle=glass;c.fill();
        c.strokeStyle=color(.25);c.lineWidth=.5;c.stroke();
        c.fillStyle=`rgba(255,249,225,${.1+level*.62})`;c.beginPath();c.ellipse(-1,16,1.2,3.7,-.12,0,Math.PI*2);c.fill();c.restore();
      }
    }
  }
  parts.Garland=Garland;
})();
