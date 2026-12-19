/* TYNEX FX — particle constellation backdrop + 3D tilt */
(function(){
  var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  function mountBackdrop(){
    if(document.getElementById('tx-bg')) return;
    var wrap = document.createElement('div');
    wrap.innerHTML = '<div class="tx-aurora"></div><canvas id="tx-bg"></canvas><div class="tx-floor"></div><div class="tx-vignette"></div>';
    while(wrap.firstChild) document.body.insertBefore(wrap.firstChild, document.body.firstChild);
    var c = document.getElementById('tx-bg'), ctx = c.getContext('2d');
    var W=0,H=0,dpr=Math.min(window.devicePixelRatio||1,2), pts=[], mx=.5,my=.5, tmx=.5,tmy=.5;
    function size(){
      W=innerWidth;H=innerHeight;c.width=W*dpr;c.height=H*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);
      var n=Math.round((('ontouchstart' in window)?Math.min(26,Math.max(14,W*H/30000)):Math.min(60,Math.max(26,W*H/22000))));
      pts=[];for(var i=0;i<n;i++)pts.push({x:Math.random()*W,y:Math.random()*H,z:Math.random()*.8+.2,vx:(Math.random()-.5)*.25,vy:(Math.random()-.5)*.25,g:Math.random()<.65});
    }
    size();addEventListener('resize',size);
    addEventListener('pointermove',function(e){tmx=e.clientX/W;tmy=e.clientY/H;},{passive:true});
    function frame(){
      if(document.hidden){requestAnimationFrame(frame);return;}
      mx+=(tmx-mx)*.05;my+=(tmy-my)*.05;
      ctx.clearRect(0,0,W,H);
      var ox=(mx-.5)*40, oy=(my-.5)*40, i,j,p,q,dx,dy,d;
      for(i=0;i<pts.length;i++){
        p=pts[i];p.x+=p.vx;p.y+=p.vy;
        if(p.x<-10)p.x=W+10;if(p.x>W+10)p.x=-10;if(p.y<-10)p.y=H+10;if(p.y>H+10)p.y=-10;
        p._x=p.x+ox*p.z;p._y=p.y+oy*p.z;
      }
      for(i=0;i<pts.length;i++){
        p=pts[i];
        for(j=i+1;j<pts.length;j++){
          q=pts[j];dx=p._x-q._x;dy=p._y-q._y;d=dx*dx+dy*dy;
          if(d<17000){ctx.strokeStyle='rgba(34,211,238,'+(0.14*(1-d/17000))+')';ctx.lineWidth=.6;ctx.beginPath();ctx.moveTo(p._x,p._y);ctx.lineTo(q._x,q._y);ctx.stroke();}
        }
      }
      for(i=0;i<pts.length;i++){
        p=pts[i];ctx.beginPath();ctx.arc(p._x,p._y,p.z*1.9,0,6.283);
        ctx.fillStyle=p.g?'rgba(255,214,120,'+(.35+p.z*.5)+')':'rgba(150,120,255,'+(.3+p.z*.5)+')';
        ctx.fill();
      }
      ctx.shadowBlur=0;
      requestAnimationFrame(frame);
    }
    if(reduce){frame=function(){};}
    requestAnimationFrame(frame);
  }
  /* 3D tilt: elements with [data-tilt] follow the pointer */
  function tilt(el, max){
    max = max||8;
    var raf=0;
    function move(e){
      var r=el.getBoundingClientRect(), x=((e.clientX-r.left)/r.width-.5), y=((e.clientY-r.top)/r.height-.5);
      cancelAnimationFrame(raf);
      raf=requestAnimationFrame(function(){el.style.transform='perspective(1100px) rotateY('+(x*max)+'deg) rotateX('+(-y*max)+'deg) translateZ(0)';});
    }
    function leave(){cancelAnimationFrame(raf);el.style.transform='perspective(1100px) rotateY(0) rotateX(0)';}
    el.style.transition='transform .35s cubic-bezier(.2,.8,.2,1)';el.style.willChange='transform';
    el.addEventListener('pointermove',function(e){if(e.pointerType==='touch')return;el.style.transition='transform .08s linear';move(e);});
    el.addEventListener('pointerleave',function(){el.style.transition='transform .5s cubic-bezier(.2,.8,.2,1)';leave();});
  }
  window.TXFX={tilt:tilt,mount:mountBackdrop};
  function boot(){mountBackdrop();if(!reduce)document.querySelectorAll('[data-tilt]').forEach(function(el){tilt(el,parseFloat(el.getAttribute('data-tilt'))||8);});}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
})();
