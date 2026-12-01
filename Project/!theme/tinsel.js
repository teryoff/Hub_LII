(function(){
  'use strict';
  const parts=window.HubChristmasParts=window.HubChristmasParts||{};
  const dark=['#063c1a','#075322','#0b6429','#155d25','#174e20'];
  const green=['#187b2e','#23983a','#36a545','#4db449','#288837','#66bf56','#3e9b36'];
  const rand=n=>{const x=Math.sin(n*37.51+12.82)*18324.2;return x-Math.floor(x);};
  class Tinsel{
    constructor(canvas){this.canvas=canvas;this.ctx=canvas.getContext('2d');}
    resize(w,h,dpr){this.w=w;this.h=h;this.dpr=dpr;this.canvas.width=Math.round(w*dpr);this.canvas.height=Math.round(h*dpr);}
    draw(config){
      const c=this.ctx;c.setTransform(this.dpr,0,0,this.dpr,0,0);c.clearRect(0,0,this.w,this.h);if(!config.enabled)return;
      c.globalAlpha=config.opacity;
      const width=config.thickness,center=width*.45;
      const edges=[[this.w,(d,n)=>[d,n]],[this.h,(d,n)=>[this.w-n,d]],...(config.bottomEdge?[[this.w,(d,n)=>[this.w-d,this.h-n]]]:[]),[this.h,(d,n)=>[n,this.h-d]]];
      let seed=0;
      for(const[length,point]of edges){
        const axis=d=>center+Math.sin(d*.045)*1.6+Math.sin(d*.11)*.7;
        // Плотная тёмная сердцевина соединяет ворс в одну объёмную ленту.
        c.beginPath();for(let d=-8;d<=length+8;d+=3){const p=point(d,axis(d));d===-8?c.moveTo(...p):c.lineTo(...p);}
        c.strokeStyle='#0a4620';c.lineWidth=width*.59;c.lineCap='round';c.stroke();
        for(let layer=0;layer<2;layer++){
          const palette=layer?green:dark,step=(layer?1.9:1.5)/config.density;
          for(let d=-width;d<length+width;d+=step,seed++)for(const side of [-1,1]){
            const id=seed*7+(side+1)*19+layer*1301;
            const reach=width*(.21+rand(id+1)*.33),start=point(d,axis(d)+(rand(id+2)-.5)*width*.24);
            const end=point(d+(rand(id+3)-.5)*width*.75,axis(d)+side*reach);
            const control=point(d+(rand(id+4)-.5)*width*.35,axis(d)+side*reach*.48);
            const blade=(layer?1.1:1.5)+rand(id+5)*1.4;
            c.fillStyle=palette[Math.floor(rand(id+6)*palette.length)];
            c.beginPath();c.moveTo(...start);c.quadraticCurveTo(...control,...end);
            const tip=point(d+(rand(id+3)-.5)*width*.75+blade,axis(d)+side*reach);
            c.lineTo(...tip);c.quadraticCurveTo(control[0]+(tip[0]-end[0]),control[1]+(tip[1]-end[1]),start[0],start[1]);c.fill();
            if(layer&&rand(id+8)>.7){
              c.strokeStyle=rand(id+9)>.7?'#a2d977':'#75c65d';c.lineWidth=.42;
              c.beginPath();c.moveTo(...control);c.lineTo(...end);c.stroke();
            }
          }
        }
      }
      c.lineCap='butt';
      c.globalAlpha=1;
    }
  }
  parts.Tinsel=Tinsel;
})();
