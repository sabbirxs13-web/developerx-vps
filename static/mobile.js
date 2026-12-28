/* DeveloperX mobile + Remote Desktop touchpad — lightweight, no timers except rAF on resize. */
(function(){
'use strict';
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const params=new URLSearchParams(location.search);
const inFrame=window.parent!==window;
/* Files iframe-eo big upload/download bar */
function fileBar(){
  const view=$('#viewFiles'); if(!view||$('#dxFileMobileBar'))return;
  const bar=document.createElement('div'); bar.id='dxFileMobileBar';
  bar.innerHTML='<button class="up" type="button">⬆ Upload</button><button class="down" type="button">⬇ Download</button>';
  view.insertBefore(bar,view.firstChild);
  bar.querySelector('.up').onclick=()=>{const i=$('#fileInput'); if(i)i.click();};
  bar.querySelector('.down').onclick=()=>{
    let rel=null;
    try{ if(typeof multiSelected!=='undefined'&&multiSelected.size===1)rel=[...multiSelected][0]; }catch(e){}
    try{ if(!rel&&typeof selectedFile!=='undefined')rel=selectedFile; }catch(e){}
    if(!rel){ if(window.Toast)Toast.fire({icon:'info',title:'Age ekta file select koro, tarpor Download'}); return; }
    location.href='/download/'+encodeURI(rel);
  };
  const sync=()=>document.body.classList.toggle('dx-file-mobile',innerWidth<=1024&&!view.classList.contains('hidden'));
  new MutationObserver(sync).observe(view,{attributes:true,attributeFilter:['class']});
  addEventListener('resize',sync,{passive:true}); sync();
}
document.addEventListener('DOMContentLoaded',fileBar);
if(inFrame||params.get('view'))return; /* shell shudhu top window-te */

const APPS=[['pc','Desktop','fa-desktop'],['files','Files','fa-folder-open'],['console','Terminal','fa-terminal'],['vpc','Browser','fa-globe'],['processes','Process','fa-microchip'],['profile','Settings','fa-gear'],['github','GitHub','fa-code-branch'],['agent','Agent','fa-robot']];
let pref='auto'; try{pref=localStorage.getItem('dxMobileModePref')||'auto';}catch(e){}
let mode='pc', scale=1, cursor={x:innerWidth/2,y:innerHeight/2}, ctrlSticky=false, dragLock=false;

const modeBar=document.createElement('div'); modeBar.id='dxModeBar';
modeBar.innerHTML=['auto','pc','mobile'].map(m=>'<button type="button" data-m="'+m+'">'+(m==='pc'?'PC':m==='mobile'?'Mobile':'Auto')+'</button>').join('');
const remoteBtn=document.createElement('button'); remoteBtn.id='dxRemoteBtn'; remoteBtn.type='button'; remoteBtn.textContent='🖱'; remoteBtn.title='Remote Desktop touchpad'; remoteBtn.setAttribute('aria-label','Remote Desktop touchpad');
const cursorEl=document.createElement('div'); cursorEl.id='dxCursor';
cursorEl.innerHTML='<svg viewBox="0 0 22 30" width="22" height="30"><path d="M2 1 L20 16 L12 17 L16 27 L12 29 L8 19 L2 24 Z" fill="#fff" stroke="#0f172a" stroke-width="1.6"/></svg>';
const pad=document.createElement('div'); pad.id='dxTouchpad';
pad.innerHTML='<div id="dxPadArea">Remote touchpad — drag = mouse move · tap = click<br>double-tap = double click · 2-finger tap = right click · 2-finger drag = scroll · long-press = drag</div>'+
 '<div id="dxPadBtns"><button type="button" data-b="left">Left click</button><button type="button" data-b="right">Right click</button><button type="button" data-b="drag">Drag lock</button><button type="button" data-b="hide">Hide</button></div>'+
 '<div id="dxKeyBar">'+['Ctrl','Tab','Esc','←','↑','↓','→','|','/','-','_','~'].map(k=>'<button type="button" data-k="'+k+'">'+k+'</button>').join('')+'</div>';
const switcher=document.createElement('nav'); switcher.id='dxMobileSwitch'; switcher.setAttribute('aria-label','Mobile app switcher');
switcher.innerHTML=APPS.map(a=>'<button type="button" data-app="'+a[0]+'"><i class="fas '+a[2]+'"></i>'+a[1]+'</button>').join('');

function isSmall(){return innerWidth<=1024||matchMedia('(pointer:coarse)').matches;}
function resolveMode(){
  if(pref==='pc'||pref==='mobile')return pref;
  return innerWidth>=innerHeight?'pc':'mobile'; /* landscape=PC, portrait=mobile */
}
function layoutPc(){
  const view=$('#viewPc'); if(!view)return;
  scale=Math.min(innerWidth/1152,innerHeight/648);
  const left=Math.max(0,(innerWidth-1152*scale)/2), top=Math.max(0,(innerHeight-648*scale)/2);
  view.style.transform='scale('+scale+')'; view.style.left=left+'px'; view.style.top=top+'px';
  const bar=$('#macMenuBar'); if(bar){bar.style.transform='scale('+scale+')';bar.style.left=left+'px';bar.style.top=top+'px';}
  document.body.dataset.dxScale=scale;
}
function clearPc(){
  const view=$('#viewPc'); if(view){view.style.transform='';view.style.left='';view.style.top='';}
  const bar=$('#macMenuBar'); if(bar){bar.style.transform='';bar.style.left='';bar.style.top='';}
  scale=1;
}
function mobileActive(){
  const wins=$$('.pc-window,.run-window').filter(w=>w.style.display!=='none');
  let act=wins.find(w=>w.classList.contains('focused'))||wins[wins.length-1];
  $$('.pc-window,.run-window').forEach(w=>w.classList.toggle('dx-mobile-active',w===act));
  const cur=act&&act.id?act.id.replace('win-',''):null;
  $$('#dxMobileSwitch button').forEach(b=>b.classList.toggle('on',b.dataset.app===cur||(!cur&&b.dataset.app==='pc'&&document.body.classList.contains('pc-mode'))));
}
function apply(){
  mode=isSmall()?resolveMode():'pc';
  document.body.classList.toggle('dx-mobile-pc',isSmall()&&mode==='pc');
  document.body.classList.toggle('dx-mobile-mode',isSmall()&&mode==='mobile');
  $$('#dxModeBar button').forEach(b=>b.classList.toggle('on',b.dataset.m===pref));
  if(document.body.classList.contains('dx-mobile-pc')){ if(typeof showTab==='function'&&$('#viewPc').classList.contains('hidden'))showTab('pc'); layoutPc(); }
  else clearPc();
  mobileActive(); placeCursor();
}
let raf=0;
function schedule(){ if(raf)return; raf=requestAnimationFrame(()=>{raf=0;apply();}); }
modeBar.addEventListener('click',e=>{const b=e.target.closest('button'); if(!b)return; pref=b.dataset.m; try{localStorage.setItem('dxMobileModePref',pref);}catch(err){} apply();});
switcher.addEventListener('click',e=>{
  const b=e.target.closest('button'); if(!b)return; const id=b.dataset.app;
  if(id==='pc'){ if(typeof showTab==='function')showTab('pc'); }
  else if(document.body.classList.contains('pc-mode')&&typeof openApp==='function'&&id!=='github'&&id!=='agent'){ openApp(id); }
  else if(typeof showTab==='function')showTab(id);
  setTimeout(mobileActive,60);
});
/* openApp/pcFocus wrap: mobile-e single active window */
function wrap(){
  ['openApp','pcFocus','closeWin','minWin','focusWin'].forEach(n=>{
    const orig=window[n]; if(typeof orig!=='function'||orig.__dxMobile)return;
    const fn=function(){const r=orig.apply(this,arguments); setTimeout(mobileActive,30); return r;};
    fn.__dxMobile=1; window[n]=fn;
  });
}
/* run-window scaled desktop-er vitore nao */
function adoptRun(){
  if(!document.body.classList.contains('dx-mobile-pc'))return;
  const desk=$('#pcDesktop'); if(!desk)return;
  $$('body > .run-window').forEach(w=>desk.appendChild(w));
}
/* ---- Remote cursor / synthetic mouse ---- */
function placeCursor(){cursorEl.style.left=cursor.x+'px';cursorEl.style.top=cursor.y+'px';}
function targetAt(){
  cursorEl.style.display='none';
  const padWas=pad.style.pointerEvents; pad.style.pointerEvents='none';
  const el=document.elementFromPoint(cursor.x,cursor.y);
  pad.style.pointerEvents=padWas; cursorEl.style.display='';
  if(!el)return null;
  if(el.tagName==='IFRAME'){
    try{
      const r=el.getBoundingClientRect(), doc=el.contentDocument;
      const x=(cursor.x-r.left)/scale, y=(cursor.y-r.top)/scale;
      const inner=doc.elementFromPoint(x,y);
      return inner?{el:inner,doc:doc,x:x,y:y,frame:el}:null;
    }catch(e){return {el:el,doc:document,x:cursor.x,y:cursor.y};}
  }
  return {el:el,doc:document,x:cursor.x,y:cursor.y};
}
function fire(type,button,detail){
  const t=targetAt(); if(!t)return;
  const W=t.doc.defaultView||window;
  const opts={bubbles:true,cancelable:true,composed:true,clientX:t.x,clientY:t.y,button:button||0,buttons:type==='mousedown'||type==='pointerdown'?(button===2?2:1):0,detail:detail||1,pointerId:1,pointerType:'mouse',isPrimary:true,view:W};
  try{t.el.dispatchEvent(new W.PointerEvent(type.replace('mouse','pointer'),opts));}catch(e){}
  try{t.el.dispatchEvent(new W.MouseEvent(type,opts));}catch(e){}
  if(type==='mousedown'&&t.el.focus&&/INPUT|TEXTAREA|SELECT/.test(t.el.tagName))try{t.el.focus();}catch(e){}
}
function clickAt(button,detail){
  fire('mousedown',button,detail); fire('mouseup',button,detail);
  const t=targetAt(); if(!t)return;
  const W=t.doc.defaultView||window;
  const ev=button===2?'contextmenu':'click';
  try{t.el.dispatchEvent(new W.MouseEvent(ev,{bubbles:true,cancelable:true,clientX:t.x,clientY:t.y,button:button,detail:detail||1,view:W}));}catch(e){}
  if(button===0&&detail===2){try{t.el.dispatchEvent(new W.MouseEvent('dblclick',{bubbles:true,cancelable:true,clientX:t.x,clientY:t.y,detail:2,view:W}));}catch(e){}}
}
function scrollAt(dx,dy){
  const t=targetAt(); if(!t)return;
  let el=t.el;
  while(el&&el!==t.doc.body){ if(el.scrollHeight>el.clientHeight||el.scrollWidth>el.clientWidth){el.scrollTop+=dy;el.scrollLeft+=dx;return;} el=el.parentElement; }
  if(t.doc.scrollingElement){t.doc.scrollingElement.scrollTop+=dy;t.doc.scrollingElement.scrollLeft+=dx;}
}
function sendKey(k){
  if(k==='Ctrl'){ctrlSticky=!ctrlSticky; const b=$('#dxKeyBar [data-k="Ctrl"]'); if(b)b.classList.toggle('on',ctrlSticky); return;}
  const map={'Esc':'Escape','←':'ArrowLeft','↑':'ArrowUp','↓':'ArrowDown','→':'ArrowRight'};
  const key=map[k]||k;
  let doc=document, el=document.activeElement;
  const fr=$$('iframe').find(f=>{try{return f.contentDocument&&f.contentDocument.activeElement&&f.contentDocument.activeElement!==f.contentDocument.body;}catch(e){return false;}});
  if(fr){doc=fr.contentDocument; el=doc.activeElement;}
  if(!el||el===doc.body){const t=targetAt(); if(t){doc=t.doc;el=t.el;}}
  const W=doc.defaultView||window;
  const opts={bubbles:true,cancelable:true,key:key,code:key.length===1?'Key'+key.toUpperCase():key,ctrlKey:ctrlSticky};
  try{el.dispatchEvent(new W.KeyboardEvent('keydown',opts));}catch(e){}
  if(key.length===1&&!ctrlSticky){
    if(/INPUT|TEXTAREA/.test(el.tagName)&&el.setRangeText){const s=el.selectionStart??el.value.length; el.setRangeText(key,s,el.selectionEnd??s,'end'); el.dispatchEvent(new W.Event('input',{bubbles:true}));}
    else try{el.dispatchEvent(new W.InputEvent('beforeinput',{bubbles:true,cancelable:true,data:key,inputType:'insertText'}));}catch(e){}
  }
  try{el.dispatchEvent(new W.KeyboardEvent('keyup',opts));}catch(e){}
  if(ctrlSticky){ctrlSticky=false; const b=$('#dxKeyBar [data-k="Ctrl"]'); if(b)b.classList.remove('on');}
}
/* touchpad gestures */
function gestures(){
  const area=$('#dxPadArea'); let pts=new Map(),lastTap=0,moved=0,startT=0,longT=0,dragging=false,twoTap=false;
  area.addEventListener('pointerdown',e=>{
    area.setPointerCapture(e.pointerId); pts.set(e.pointerId,{x:e.clientX,y:e.clientY});
    if(pts.size===1){moved=0;startT=Date.now();twoTap=false;
      longT=setTimeout(()=>{if(moved<8&&pts.size===1){dragging=true;fire('mousedown',0,1);area.textContent='Dragging… chharle drop hobe';}},450);}
    if(pts.size===2){twoTap=true;clearTimeout(longT);}
    e.preventDefault();
  });
  area.addEventListener('pointermove',e=>{
    const p=pts.get(e.pointerId); if(!p)return;
    const dx=e.clientX-p.x, dy=e.clientY-p.y; p.x=e.clientX;p.y=e.clientY;
    moved+=Math.abs(dx)+Math.abs(dy);
    if(pts.size===1){
      cursor.x=Math.max(0,Math.min(innerWidth-4,cursor.x+dx*1.7));
      cursor.y=Math.max(0,Math.min(innerHeight-4,cursor.y+dy*1.7));
      placeCursor(); fire('mousemove',0,0);
    }else if(pts.size===2){ scrollAt(-dx*2,-dy*2); }
    e.preventDefault();
  });
  const up=e=>{
    const was=pts.size; pts.delete(e.pointerId); clearTimeout(longT);
    if(dragging&&pts.size===0){dragging=false;fire('mouseup',0,1);area.innerHTML='Remote touchpad — drag = mouse move · tap = click<br>double-tap = double click · 2-finger tap = right click · 2-finger drag = scroll · long-press = drag';return;}
    if(Date.now()-startT<300&&moved<10){
      if(twoTap&&was>=1&&pts.size===0){clickAt(2,1);twoTap=false;}
      else if(was===1){const now=Date.now(); if(now-lastTap<350){clickAt(0,2);lastTap=0;}else{clickAt(0,1);lastTap=now;}}
    }
  };
  area.addEventListener('pointerup',up); area.addEventListener('pointercancel',up);
  $('#dxPadBtns').addEventListener('click',e=>{
    const b=e.target.closest('button'); if(!b)return;
    if(b.dataset.b==='left')clickAt(0,1);
    else if(b.dataset.b==='right')clickAt(2,1);
    else if(b.dataset.b==='hide')document.body.classList.remove('dx-remote-on');
    else if(b.dataset.b==='drag'){dragLock=!dragLock;b.classList.toggle('on',dragLock);fire(dragLock?'mousedown':'mouseup',0,1);}
  });
  $('#dxKeyBar').addEventListener('click',e=>{const b=e.target.closest('button'); if(b)sendKey(b.dataset.k);});
}
remoteBtn.onclick=()=>{document.body.classList.toggle('dx-remote-on'); placeCursor();};
/* scaled mode-e window title drag (openApp mobile-e drag handler dey na) */
document.addEventListener('pointerdown',e=>{
  if(!document.body.classList.contains('dx-mobile-pc'))return;
  const title=e.target.closest&&e.target.closest('.pc-win-title'); if(!title||e.target.closest('button'))return;
  const w=title.closest('.pc-window'); if(!w)return;
  const sx=e.clientX,sy=e.clientY,ox=w.offsetLeft,oy=w.offsetTop;
  const mv=ev=>{w.style.left=Math.max(0,Math.min(1072,ox+(ev.clientX-sx)/scale))+'px';w.style.top=Math.max(30,Math.min(608,oy+(ev.clientY-sy)/scale))+'px';};
  const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);};
  addEventListener('pointermove',mv); addEventListener('pointerup',up);
},true);

document.addEventListener('DOMContentLoaded',()=>{
  document.body.append(modeBar,remoteBtn,cursorEl,pad,switcher);
  wrap(); gestures(); apply();
  new MutationObserver(()=>{adoptRun(); if(document.body.classList.contains('dx-mobile-mode'))mobileActive();})
    .observe(document.body,{childList:true,subtree:false});
  addEventListener('resize',schedule,{passive:true});
  addEventListener('orientationchange',()=>setTimeout(apply,120));
});
window.dxMobileApply=apply;
})();
