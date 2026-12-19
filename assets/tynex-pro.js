/* TYNEX PRO — zoom lock + WebView scroll safety */
(function(){
  var d=document;
  // no pinch zoom (iOS gestures + multi-touch)
  ['gesturestart','gesturechange','gestureend'].forEach(function(e){d.addEventListener(e,function(ev){ev.preventDefault()},{passive:false})});
  d.addEventListener('touchmove',function(ev){if(ev.touches&&ev.touches.length>1)ev.preventDefault()},{passive:false});
  // no double-tap zoom
  var last=0;
  d.addEventListener('touchend',function(ev){var n=Date.now();if(n-last<300&&!/INPUT|TEXTAREA|SELECT/.test((ev.target||{}).tagName||''))ev.preventDefault();last=n},{passive:false});
  // ctrl+wheel / ctrl +/- zoom on desktop
  d.addEventListener('wheel',function(ev){if(ev.ctrlKey)ev.preventDefault()},{passive:false});
  d.addEventListener('keydown',function(ev){if((ev.ctrlKey||ev.metaKey)&&['+','-','=','0'].indexOf(ev.key)>-1)ev.preventDefault()});
  // lock page scroll while a modal/sheet is open, restore after
  function anyOpen(){return !!d.querySelector('.modal-bg.open,.modal-bg.show,.modal-bg.active,.premium-load.active,.notice-modal-bg.open,.notice-modal-bg.show,.notice-modal-bg.active,#admin-modal.open')}
  var locked=false;
  new MutationObserver(function(){var o=anyOpen();if(o!==locked){locked=o;d.documentElement.style.overflowY=o?'hidden':''}}).observe(d.documentElement,{subtree:true,attributes:true,attributeFilter:['class','style']});
})();
