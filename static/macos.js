/* DeveloperX macOS-like shell — lightweight layer over existing features */
(function(){
'use strict';
const topWin = window.parent===window;
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const APPS=[
 ['files','Files','fa-folder-open','dock-finder'],['console','Terminal','fa-terminal','dock-terminal'],
 ['vpc','Browser','fa-globe','dock-browser'],['processes','Processes','fa-microchip','dock-processes'],
 ['agent','Agent','fa-robot','dock-agent'],['profile','Settings','fa-gear','dock-settings'],['tunnel','Tunnel','fa-globe','dock-tunnel'],['winclean','WinClean','fa-broom','dock-winclean'],['github','GitHub','fa-code-branch','dock-github'],['activity','Activity','fa-clock-rotate-left','dock-activity'],['requirements','Requirements','fa-cubes','dock-requirements'],['calc','Calculator','fa-calculator','dock-calc'],['clock','Clock','fa-clock','dock-clock'],['paint','Paint','fa-palette','dock-paint'],['notepad','Notepad','fa-note-sticky','dock-notepad'],['charmap','Character Map','fa-font','dock-charmap'],['sticky','Sticky Notes','fa-sticky-note','dock-sticky'],['calendar','Calendar','fa-calendar-days','dock-calendar'],['recorder','Voice Recorder','fa-microphone','dock-recorder'],['camera','Camera','fa-camera','dock-camera'],['trash','Trash','fa-trash','dock-trash']];
const NAMES={pc:'DeveloperX',files:'Files',console:'Terminal',vpc:'Browser',processes:'Processes',agent:'Agent',profile:'Settings',tunnel:'Tunnel',winclean:'WinClean',github:'GitHub',activity:'Activity',requirements:'Requirements',calc:'Calculator',clock:'Clock',paint:'Paint',notepad:'Notepad',charmap:'Character Map',sticky:'Sticky Notes',calendar:'Calendar',recorder:'Voice Recorder',camera:'Camera',trash:'Trash'};
let activeApp='DeveloperX', batteryTxt='';
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function openMacApp(id){ if(id==='tunnel'){window.dxTunnel&&dxTunnel();setActive('Tunnel');return;} if(id==='winclean'){window.runFile&&runFile('WinClean.bat');setActive('WinClean');return;} if(id==='calc'){window.dxCalculator&&dxCalculator();setActive('Calculator');return;} if(id==='clock'){window.dxClock&&dxClock();setActive('Clock');return;} if(id==='paint'){window.dxPaint&&dxPaint();setActive('Paint');return;} if(id==='notepad'){window.dxNotepad&&dxNotepad();setActive('Notepad');return;} if(id==='charmap'){window.dxCharMap&&dxCharMap();setActive('Character Map');return;} if(id==='sticky'){window.dxStickyNotes&&dxStickyNotes();setActive('Sticky Notes');return;} if(id==='calendar'){window.dxCalendar&&dxCalendar();setActive('Calendar');return;} if(id==='recorder'){window.dxVoiceRecorder&&dxVoiceRecorder();setActive('Voice Recorder');return;} if(id==='camera'){window.dxCamera&&dxCamera();setActive('Camera');return;} if(id==='trash'){openMacApp('files');setTimeout(()=>{try{$$('iframe').forEach(f=>{try{f.contentWindow.loadFiles('.recycle_bin')}catch(e){}})}catch(e){}},700);return;} if(typeof openApp==='function' && document.body.classList.contains('pc-mode')) openApp(id); else if(typeof showTab==='function') showTab(id); setActive(NAMES[id]||id); }
function setActive(n){activeApp=n;const e=$('#macActiveApp');if(e)e.textContent=n;document.title=n+' — DeveloperX';}
function toast(t){ if(window.Toast) Toast.fire({icon:'info',title:t}); }
function closePops(){ $$('.mac-menu-pop,.mac-side-panel').forEach(e=>e.remove()); $$('#macMenuBar button.open').forEach(e=>e.classList.remove('open')); }
function activeWindow(){ return $('.pc-window.focused')||$('.run-window.focused')||$$('.pc-window,.run-window').filter(e=>e.style.display!=='none').pop(); }
function winAction(a){ const w=activeWindow(); if(!w)return toast('Kono window open nai');
 if(w.classList.contains('pc-window')){const id=w.id.replace('win-',''); if(a==='close')closeWin(id); else if(a==='min')minWin(id); else if(a==='max')maxWin(id);}
 else { const b=w.querySelector('[data-a="'+a+'"]'); if(b)b.click(); } }
function about(){ if(window.Swal) Swal.fire({title:'DeveloperX',html:'<small>Python · Node.js · Terminal · Files · Browser</small>',background:'#2c2c34',color:'#fff',confirmButtonColor:'#0a84ff'}); }
function shortcuts(){ if(window.Swal) Swal.fire({title:'Keyboard Shortcuts',html:'<div style="text-align:left;font-size:13px;line-height:2">Ctrl+Esc — Start menu<br>Esc — Close menu / launcher<br>Ctrl+Shift+Esc — Task Manager (Processes)<br>Ctrl/Cmd+K — Search<br>Ctrl+L — Files path (Files open thakle)<br>F2 Rename · F5 Refresh · Ctrl+C/X/V Copy/Cut/Paste<br>Ctrl+` — Switch window<br><small>Win/Alt shortcut browser/OS intercept korte pare, tai guaranteed na.</small></div>',background:'#2c2c34',color:'#fff',confirmButtonColor:'#0a84ff'}); }
const MENUS={
 file:[['New Files Window','⌘N',()=>openMacApp('files')],['New Terminal Window','',()=>openMacApp('console')],['sep'],['Close Window','⌘W',()=>winAction('close')]],
 edit:[['Copy Path','',()=>window.copyCurrentPath?copyCurrentPath():toast('Files open kore path copy koro')],['Paste','⌘V',()=>window.pasteFiles&&pasteFiles()],['Select All','⌘A',()=>window.selectAllFiles&&selectAllFiles()]],
 view:[['Launchpad','',launchpad],['Start / Search','Ctrl+Esc',startMenu],['Wallpaper…','',()=>window.dxWallpaper&&dxWallpaper()],['Show Desktop','',()=>window.dxShowDesktop&&dxShowDesktop()]],
 window:[['Minimize','⌘M',()=>winAction('min')],['Zoom','',()=>winAction('max')],['Close','⌘W',()=>winAction('close')],['sep'],...APPS.map(a=>[a[1],'',()=>openMacApp(a[0])])],
 help:[['Keyboard Shortcuts','',shortcuts],['About DeveloperX','',about]]
};
function menuPop(btn,key){ const old=$('.mac-menu-pop'); const was=old&&old.dataset.key===key; closePops(); if(was)return;
 btn.classList.add('open'); const m=document.createElement('div');m.className='mac-menu-pop';m.dataset.key=key;
 m.innerHTML=MENUS[key].map((it,i)=>it[0]==='sep'?'<div class="sep"></div>':'<button data-i="'+i+'"><span>'+esc(it[0])+'</span>'+(it[1]?'<small>'+esc(it[1])+'</small>':'')+'</button>').join('');
 document.body.appendChild(m); const r=btn.getBoundingClientRect(); m.style.left=Math.max(4,Math.min(r.left,innerWidth-m.offsetWidth-6))+'px';
 m.querySelectorAll('button').forEach(b=>b.onclick=()=>{closePops();MENUS[key][+b.dataset.i][2]();});
 m.addEventListener('keydown',e=>{const bs=$$('button',m);const i=bs.indexOf(document.activeElement);
  if(e.key==='Escape'){e.preventDefault();closePops();try{btn.focus();}catch(err){}}
  else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();bs[(i+(e.key==='ArrowDown'?1:-1)+bs.length)%bs.length].focus();}
  else if(e.key==='Tab'){e.preventDefault();bs[(i+(e.shiftKey?-1:1)+bs.length)%bs.length].focus();}});
 const first=m.querySelector('button'); if(first)first.focus(); }
function clockTxt(){const d=new Date();return d.toLocaleDateString([], {weekday:'short',day:'numeric',month:'short'})+'  '+d.toLocaleTimeString([], {hour:'numeric',minute:'2-digit'});}
function buildMenuBar(){ if($('#macMenuBar'))return; const bar=document.createElement('div');bar.id='macMenuBar';
 bar.innerHTML='<button id="macActiveApp">DeveloperX</button>'+
  ['File','Edit','View','Window','Help'].map(n=>'<button class="mac-menu-name" data-menu="'+n.toLowerCase()+'">'+n+'</button>').join('')+
  '<span class="spacer"></span><button id="macWifi" title="Wi-Fi" aria-label="Wi-Fi status"><i class="fas fa-wifi"></i></button><button id="macBattery" title="Battery" aria-label="Battery status"><i class="fas fa-battery-three-quarters"></i></button>'+
  '<button id="macControlBtn" title="Control Center" aria-label="Control Center"><i class="fas fa-sliders"></i></button><button id="macSpotBtn" title="Search (Ctrl/Cmd+K)" aria-label="Search"><i class="fas fa-magnifying-glass"></i></button>'+
  '<button id="macMenuClock" title="Notification Center" aria-label="Notification Center"></button>';
 document.body.appendChild(bar);
 bar.querySelectorAll('[data-menu]').forEach(b=>b.onclick=e=>{e.stopPropagation();menuPop(b,b.dataset.menu);});
 $('#macActiveApp').onclick=e=>{e.stopPropagation();menuPop(e.currentTarget,'window');};
 $('#macSpotBtn').onclick=startMenu; $('#macControlBtn').onclick=controlCenter; $('#macMenuClock').onclick=notificationCenter;
 $('#macWifi').onclick=()=>toast(navigator.onLine?'Wi-Fi: Online':'Wi-Fi: Offline');
 $('#macBattery').onclick=()=>toast(batteryTxt||'Battery info paoa jayni');
 const tick=()=>{const c=$('#macMenuClock');if(c)c.textContent=clockTxt();const w=$('#macWifi i');if(w)w.style.opacity=navigator.onLine?1:.35;};
 tick(); let _tickN=0; setInterval(()=>{if(document.hidden)return;tick(); if(++_tickN%2===0&&window.__dxProcBadge)window.__dxProcBadge();},15000); // consolidated wake
 if(navigator.getBattery)navigator.getBattery().then(b=>{const u=()=>batteryTxt='Battery '+Math.round(b.level*100)+'%'+(b.charging?' · Charging':'');u();b.onlevelchange=u;b.onchargingchange=u;}).catch(()=>{});
 document.addEventListener('click',e=>{if(!e.target.closest('.mac-menu-pop,.mac-side-panel,#macMenuBar'))closePops();});
}

const DOCK_DEFAULT=['files','console','vpc','processes','agent','profile','tunnel','winclean','calc','clock','paint','notepad','charmap','sticky','calendar','recorder','camera'];
function dockPins(){ try{let v=JSON.parse(localStorage.getItem('dxDockPinsV3')||'null');
 if(!Array.isArray(v)){v=JSON.parse(localStorage.getItem('dxDockPinsV2')||'null');
  if(Array.isArray(v)){v=v.filter(id=>APPS.some(a=>a[0]===id));['calc','clock','paint','notepad','charmap','sticky','calendar','recorder','camera'].forEach(id=>{if(!v.includes(id))v.push(id);});savePins(v);try{localStorage.setItem('dxNotepadPinAdded','1');localStorage.setItem('dxCharMapPinAdded','1');localStorage.setItem('dxStickyPinAdded','1');localStorage.setItem('dxCalendarPinAdded','1');localStorage.setItem('dxRecorderPinAdded','1');localStorage.setItem('dxCameraPinAdded','1');}catch(e){}return v;}}
 if(Array.isArray(v)){v=v.filter(id=>APPS.some(a=>a[0]===id));try{let ch=false;if(!localStorage.getItem('dxNotepadPinAdded')){if(!v.includes('notepad'))v.push('notepad');localStorage.setItem('dxNotepadPinAdded','1');ch=true;}if(!localStorage.getItem('dxCharMapPinAdded')){if(!v.includes('charmap'))v.push('charmap');localStorage.setItem('dxCharMapPinAdded','1');ch=true;}if(!localStorage.getItem('dxStickyPinAdded')){if(!v.includes('sticky'))v.push('sticky');localStorage.setItem('dxStickyPinAdded','1');ch=true;}if(!localStorage.getItem('dxCalendarPinAdded')){if(!v.includes('calendar'))v.push('calendar');localStorage.setItem('dxCalendarPinAdded','1');ch=true;}if(!localStorage.getItem('dxRecorderPinAdded')){if(!v.includes('recorder'))v.push('recorder');localStorage.setItem('dxRecorderPinAdded','1');ch=true;}if(!localStorage.getItem('dxCameraPinAdded')){if(!v.includes('camera'))v.push('camera');localStorage.setItem('dxCameraPinAdded','1');ch=true;}if(ch)savePins(v);}catch(e){}return v;}}catch(e){} return [...DOCK_DEFAULT]; }
function savePins(v){localStorage.setItem('dxDockPinsV3',JSON.stringify(v));}
function buildDock(){ const bar=$('#pcTaskbar'); if(!bar)return;
 try{PC_APPS.github=['GitHub','fa-github'];PC_APPS.activity=['Activity','fa-clock-rotate-left'];PC_APPS.requirements=['Requirements','fa-cubes'];}catch(e){}
 const start=$('#pcStartBtn'); if(start){start.innerHTML='<i class="fas fa-border-all"></i>';start.title='Start (Ctrl+Esc)';start.dataset.label='Start';start.setAttribute('aria-label','Start');start.onclick=()=>startMenu();}
 let pin=$('#macDockPinned'); if(!pin){pin=document.createElement('div');pin.id='macDockPinned';bar.insertBefore(pin,$('#pcTaskApps'));}
 const clock=$('#pcClock'); if(clock)clock.remove(); $$('#pcTaskbar > .pc-task-btn').forEach(b=>b.remove());
 function render(){
  const _fa=document.activeElement, _focusApp=_fa&&pin.contains(_fa)?_fa.dataset.app:null;
  const pins=dockPins(); const running=APPS.map(a=>a[0]).filter(id=>document.getElementById('win-'+id));
  if($('#dxTunnelWin.open'))running.push('tunnel');
  const ids=[...pins]; // default Start+8=9; shudhu user-pinned extra append hobe, undefined/running tile na
  pin.innerHTML=ids.map(id=>{const a=APPS.find(x=>x[0]===id);if(!a)return '';
   return '<button class="mac-dock-item '+a[3]+(running.includes(id)?' running':'')+'" data-app="'+id+'" data-label="'+a[1]+'" aria-label="'+a[1]+'"><i class="fas '+a[2]+'"></i><span class="mac-dock-badge" data-badge="'+id+'"></span><span class="dot"></span></button>';}).join('')+
   ''; // Trash dock-e na, desktop rail-e
  pin.querySelectorAll('[data-app]').forEach(b=>{const id=b.dataset.app;
   b.onclick=()=>{ if(id==='calc'||id==='clock'||id==='paint'||id==='notepad'||id==='charmap'||id==='sticky'||id==='calendar'||id==='recorder'||id==='camera'||id==='winclean'||id==='tunnel'){openMacApp(id);setTimeout(render,60);return;}
     const w=document.getElementById('win-'+id);
     if(w){ if(w.style.display==='none'||!w.classList.contains('focused'))focusWin(id); else minWin(id); }
     else openMacApp(id); setTimeout(render,60); };
   b.oncontextmenu=e=>{e.preventDefault();const pinned=dockPins().includes(id);const w=document.getElementById('win-'+id);
     const items=[['open','fa-arrow-up-right-from-square','Open',()=>b.click()],
       ['show','fa-window-restore','Show Windows',()=>{if(w)focusWin(id);else b.click();}],
       [pinned?'unpin':'pin','fa-thumbtack',pinned?'Unpin from Dock':'Pin to Dock',()=>{let v=dockPins();v=pinned?v.filter(x=>x!==id):[...v,id];savePins(v);render();toast((pinned?'Unpinned: ':'Pinned: ')+b.dataset.label);}],
       ['sep'],
       ['tl','fa-arrow-up-left','Snap Top-Left',()=>{if(w&&window.dxSnapApply)dxSnapApply(w,'tl');}],
       ['tr','fa-arrow-up-right','Snap Top-Right',()=>{if(w&&window.dxSnapApply)dxSnapApply(w,'tr');}],
       ['bl','fa-arrow-down-left','Snap Bottom-Left',()=>{if(w&&window.dxSnapApply)dxSnapApply(w,'bl');}],
       ['br','fa-arrow-down-right','Snap Bottom-Right',()=>{if(w&&window.dxSnapApply)dxSnapApply(w,'br');}],
       ['sep'],['close','fa-xmark','Close',()=>{if(w)closeWin(id);setTimeout(render,60);} ]];
     if(window.dxCtxMenu)dxCtxMenu(e.clientX,e.clientY,items);};});
  const tr=pin.querySelector('[data-trash]'); if(tr)tr.onclick=()=>{openMacApp('files');setTimeout(()=>{try{$$('iframe').forEach(f=>{try{f.contentWindow.loadFiles('.recycle_bin')}catch(e){}})}catch(e){}},700);};
  updateProcBadge(); requestAnimationFrame(fitDock);
  /* Round17: dock re-render-e focused tile destroy hoye focus body-te porto */
  if(_focusApp){const nb=pin.querySelector('button[data-app="'+_focusApp+'"]'); if(nb&&document.activeElement!==nb){try{nb.focus({preventScroll:true});}catch(e){}}}
 }
 /* Dock overflow: jayga na thakle shesh item gula lukiye +N chip, click-e menu */
 function fitDock(){
  const items=$$('#macDockPinned .mac-dock-item'); if(!items.length)return;
  items.forEach(b=>b.classList.remove('dx-dock-hidden'));
  let chip=$('#dxDockMore'); if(chip)chip.remove();
  const avail=Math.min(innerWidth-34, 980); // taskbar max-width-er kachakachi
  const startW=($('#pcStartBtn')?$('#pcStartBtn').offsetWidth:44)+14;
  const itemW=(items[0].offsetWidth||44)+7;
  const fit=Math.max(1,Math.floor((avail-startW)/itemW));
  if(items.length<=fit)return;
  const hidden=items.slice(Math.max(1,fit-1)); // chip-er jayga rekhe
  hidden.forEach(b=>b.classList.add('dx-dock-hidden'));
  chip=document.createElement('button'); chip.id='dxDockMore'; chip.className='mac-dock-item dx-dock-more';
  chip.textContent='+'+hidden.length; chip.title=hidden.length+' more app';
  chip.setAttribute('aria-label',hidden.length+' more apps');
  chip.onclick=e=>{ const r=chip.getBoundingClientRect();
   const menu=hidden.map(b=>[b.dataset.app,'fa-arrow-up-right-from-square',b.dataset.label+(b.classList.contains('running')?' ●':''),()=>{b.classList.remove('dx-dock-hidden');b.click();}]);
   if(window.dxCtxMenu)dxCtxMenu(r.left,r.top-8,menu); };
  pin.appendChild(chip);
 }
 let _dockFitT=null; addEventListener('resize',()=>{clearTimeout(_dockFitT);_dockFitT=setTimeout(fitDock,120);});
 window.__dxFitDock=fitDock;
 function updateProcBadge(){ const badge=pin.querySelector('[data-badge="processes"]'); if(!badge||document.hidden)return;
  // CPU-first: badge-er jonno alada fetch na; Files/Processes poll-er running state reuse
  const n=(typeof runningFiles!=='undefined'&&runningFiles)?runningFiles.size:0;
  badge.textContent=n;badge.classList.toggle('show',n>0);badge.title=n+' running process'; }
 render(); window.__macDockRender=render;
 new MutationObserver(()=>render()).observe($('#pcWindows')||document.body,{childList:true});
 window.__dxProcBadge=updateProcBadge; // menu-bar 15s tick theke 30s por por
}

function transformWindow(w){ if(w.dataset.macDone)return; const title=w.querySelector('.pc-win-title,.run-win-title'); if(!title)return; w.dataset.macDone='1';
 const name=title.querySelector('span');
 w.addEventListener('pointerdown',()=>{const n=name?name.textContent.trim():'';if(n)setActive(n.replace(/ —.*/,''));},true);
}
function genieMinimize(w,appId){ if(!w||w.style.display==='none'||w.dataset.dxMinimizing)return;
 const target=document.querySelector('#macDockPinned [data-app="'+appId+'"]')||$('#pcStartBtn');
 const finish=()=>{w.style.display='none';w.classList.remove('dx-genie');delete w.dataset.dxMinimizing;if(window.dxFocusNextVisible)dxFocusNextVisible(w);if(window.dxWinPersist)dxWinPersist();};
 if(!target||!w.animate||localStorage.getItem('dxReduceMotion')==='1'){finish();return;}
 w.dataset.dxMinimizing='1'; const r=w.getBoundingClientRect(),t=target.getBoundingClientRect();
 const dx=(t.left+t.width/2)-(r.left+r.width/2), dy=(t.top+t.height/2)-(r.top+r.height/2);
 w.classList.add('dx-genie');
 const anim=w.animate([
  {transform:'translate(0,0) scale(1,1)',opacity:1,borderRadius:'12px'},
  {transform:'translate('+(dx*.55)+'px,'+(dy*.62)+'px) scale(.55,.42) skewX(-4deg)',opacity:.92,borderRadius:'18px',offset:.55},
  {transform:'translate('+dx+'px,'+dy+'px) scale(.10,.06) skewX(-8deg)',opacity:.25,borderRadius:'24px'}
 ],{duration:430,easing:'cubic-bezier(.45,-0.05,.25,1)'});
 anim.onfinish=finish; anim.oncancel=finish; setTimeout(()=>{if(w.dataset.dxMinimizing)finish();},650);
}
function restorePop(w){ if(!w||!w.animate||localStorage.getItem('dxReduceMotion')==='1')return;
 w.animate([{transform:'translateY(46px) scale(.86)',opacity:.35},{transform:'translateY(0) scale(1)',opacity:1}],
  {duration:300,easing:'cubic-bezier(.2,.9,.3,1.15)'}); }
function installMinimizeEffect(){
 const origMin=window.minWin;
 if(typeof origMin==='function'&&!origMin.__dxGenie){ const wrapped=function(id){const w=document.getElementById('win-'+id);
   if(w)genieMinimize(w,id); else origMin(id);}; wrapped.__dxGenie=1; window.minWin=wrapped; }
 const origFocus=window.focusWin;
 if(typeof origFocus==='function'&&!origFocus.__dxPop){ const wrapped=function(id){const w=document.getElementById('win-'+id);
   const wasHidden=w&&w.style.display==='none'; origFocus(id); if(wasHidden)restorePop(w);};
  wrapped.__dxPop=1; window.focusWin=wrapped; }
 document.addEventListener('click',e=>{const b=e.target.closest('.run-win-title [data-a="min"]'); if(!b)return;
  const w=b.closest('.run-window'); if(w){e.preventDefault();e.stopPropagation();genieMinimize(w,'console');}},true);
}
function watchWindows(){ $$('.pc-window,.run-window').forEach(transformWindow);
 new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(n=>{if(n.nodeType===1){if(n.matches('.pc-window,.run-window'))transformWindow(n);$$('.pc-window,.run-window',n).forEach(transformWindow);}}))).observe(document.body,{childList:true,subtree:true}); }
function overlay(id,html){ closeOverlay(); const o=document.createElement('div');o.id=id;o.className='mac-overlay';o.innerHTML=html;document.body.appendChild(o);
 o.addEventListener('click',e=>{if(e.target===o)closeOverlay();});
 /* Round15: focus trap — Tab overlay-r baire desktop-e jabe na */
 o.addEventListener('keydown',e=>{ if(e.key!=='Tab')return;
  const f=$$('input,button:not(:disabled),[tabindex]',o).filter(el=>el.offsetParent!==null);
  if(!f.length)return; const i=f.indexOf(document.activeElement);
  e.preventDefault(); f[(i+(e.shiftKey?-1:1)+f.length)%f.length].focus(); });
 return o; }
function closeOverlay(){ const had=$$('.mac-overlay').length; $$('.mac-overlay').forEach(e=>e.remove()); document.body.classList.remove('dx-launcher-open'); if(had){let t=launcherReturnFocus; if(!t||t===document.body||!document.contains(t))t=$('#macSpotBtn')||$('#pcStartBtn'); if(t){try{t.focus({preventScroll:true});}catch(e){}}} if(had)launcherReturnFocus=null; }
function launchpad(){ launcherReturnFocus=document.activeElement; const extra=[['wall','Wallpaper','fa-image','dock-agent']];
 const o=overlay('macLaunchpad','<input id="macLaunchSearch" placeholder="Search" autocomplete="off" aria-label="Search apps"><div class="mac-launch-grid" id="macLaunchGrid"></div>');
 const all=[...APPS,...extra]; const grid=$('#macLaunchGrid',o);
 const render=q=>{grid.innerHTML=all.filter(a=>a[1].toLowerCase().includes(q)).map(a=>'<button class="mac-launch-app" data-id="'+a[0]+'"><span class="ico '+a[3]+'"><i class="fas '+a[2]+'"></i></span>'+a[1]+'</button>').join('');
  grid.querySelectorAll('button').forEach(b=>b.onclick=()=>{closeOverlay();const id=b.dataset.id;
   if(id==='calc'&&window.dxCalculator)dxCalculator(); else if(id==='clock'&&window.dxClock)dxClock(); else if(id==='wall'&&window.dxWallpaper)dxWallpaper();
   else openMacApp(id);});};
 render(''); beautifyIcons(); const inp=$('#macLaunchSearch',o); inp.oninput=()=>render(inp.value.toLowerCase()); setTimeout(()=>inp.focus(),30); }
function openSettingsCategory(cat){ openMacApp('profile');
 const apply=()=>{ try{ if(window.dxOpenSettingsCategory)window.dxOpenSettingsCategory(cat); }catch(e){}
  try{ const f=$('#win-profile iframe'); if(f&&f.contentWindow&&f.contentWindow.dxOpenSettingsCategory)
   f.contentWindow.dxOpenSettingsCategory(cat); }catch(e){} };
 apply(); setTimeout(apply,250); setTimeout(apply,800); }
function toggleLowRam(){ try{
  if(typeof DXS!=='undefined'&&window.dxSet){dxSet('lowRam',!DXS.lowRam);}
  else {const v=localStorage.getItem('dxLowRam')==='0';localStorage.setItem('dxLowRam',v?'1':'0');}
  localStorage.setItem('dxLowRam',(typeof DXS!=='undefined'&&DXS.lowRam)?'1':'0'); applyPrefs();
  toast('Low RAM '+(((typeof DXS!=='undefined'&&DXS.lowRam)||localStorage.getItem('dxLowRam')!=='0')?'ON':'OFF'));
 }catch(e){toast('Low RAM toggle fail');} }
function tunnelStartStop(){ setActive('Tunnel');
 if(window.dxTunnelToggle){window.dxTunnelToggle();return;}
 window.__dxTunnelPending='toggle'; if(window.dxTunnel)dxTunnel(); }
const LAUNCHER_ITEMS=[
 ...APPS.map(a=>({label:a[1],hint:'App',icon:a[2],cls:a[3],keywords:a[0]+' app open',fn:()=>openMacApp(a[0])})),
 {label:'Toggle Low RAM',hint:'Action',icon:'fa-leaf',cls:'dock-processes',keywords:'lowram ram performance battery saver',fn:toggleLowRam},
 {label:'Tunnel Start / Stop',hint:'Action',icon:'fa-globe',cls:'dock-tunnel',keywords:'tunnel cloudflare public url start stop',fn:tunnelStartStop},
 {label:'Settings: System & RAM',hint:'Settings',icon:'fa-gear',cls:'dock-settings',keywords:'settings system ram storage ephemeral about',fn:()=>openSettingsCategory('system')},
 {label:'Settings: Appearance',hint:'Settings',icon:'fa-gear',cls:'dock-agent',keywords:'settings appearance theme wallpaper accent blur',fn:()=>openSettingsCategory('appearance')}
];
let launcherReturnFocus=null;
function launcherResults(box,inp){
 let shown=LAUNCHER_ITEMS;
 const render=q=>{const needle=q.trim().toLowerCase();
  shown=LAUNCHER_ITEMS.filter(x=>!needle||(x.label+' '+x.hint+' '+x.keywords).toLowerCase().includes(needle));
  box.innerHTML=shown.map((x,i)=>'<button data-i="'+i+'" class="'+(i===0?'sel':'')+'"><span class="mac-spot-ico '+x.cls+'"><i class="fas '+x.icon+'"></i></span><span class="mac-spot-label">'+esc(x.label)+'</span><small>'+esc(x.hint)+'</small></button>').join('')||'<div style="padding:14px;color:#a1a1aa">No results</div>';
  box.querySelectorAll('button').forEach(btn=>btn.onclick=()=>{const item=shown[+btn.dataset.i];closeOverlay();item.fn();});};
 render(''); inp.oninput=()=>render(inp.value);
 inp.onkeydown=e=>{
  if(e.key==='Enter'){const btn=box.querySelector('button.sel')||box.querySelector('button');if(btn)btn.click();}
  else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();const btns=$$('button',box);if(!btns.length)return;
   let i=btns.findIndex(x=>x.classList.contains('sel')); i=(i+(e.key==='ArrowDown'?1:-1)+btns.length)%btns.length;
   btns.forEach((x,j)=>x.classList.toggle('sel',j===i)); btns[i].scrollIntoView({block:'nearest'});}
 };
 return render;
}
function spotlight(){ launcherReturnFocus=document.activeElement;
 const o=overlay('macSpotlight','<div class="mac-spot-box" role="dialog" aria-label="Search launcher"><input id="macSpotInput" placeholder="Search apps & actions" autocomplete="off" aria-label="Search apps and actions"><div class="mac-spot-results" id="macSpotResults"></div></div>');
 document.body.classList.add('dx-launcher-open');
 launcherResults($('#macSpotResults',o),$('#macSpotInput',o));
 setTimeout(()=>$('#macSpotInput',o)?.focus(),30); }
function startMenu(){ if($('#macStartMenu')){closeOverlay();return;}
 launcherReturnFocus=document.activeElement;
 const pinned=['files','console','vpc','processes','agent','profile','tunnel','winclean','calc','clock','paint','notepad','charmap','sticky','calendar','recorder','camera','trash'].map(id=>APPS.find(a=>a[0]===id)).filter(Boolean);
 const o=overlay('macStartMenu','<div class="dx-start-box" role="dialog" aria-label="Start menu">'+
  '<input id="dxStartInput" placeholder="Search apps & actions" autocomplete="off" aria-label="Search apps and actions">'+
  '<div class="dx-start-head">Pinned</div><div class="dx-start-pinned">'+
  pinned.map(a=>'<button data-app="'+a[0]+'"><span class="ico '+a[3]+'"><i class="fas '+a[2]+'"></i></span>'+a[1]+'</button>').join('')+'</div>'+
  '<div class="mac-spot-results dx-start-results" id="dxStartResults"></div>'+
  '<div class="dx-start-footer"><button data-act="low"><i class="fas fa-leaf"></i>Low RAM</button><button data-act="wall"><i class="fas fa-image"></i>Wallpaper</button><button data-act="lock"><i class="fas fa-lock"></i>Lock</button><button data-act="out"><i class="fas fa-right-from-bracket"></i>Sign out</button></div></div>');
 document.body.classList.add('dx-launcher-open'); beautifyIcons();
 o.querySelectorAll('.dx-start-pinned [data-app]').forEach(btn=>btn.onclick=()=>{closeOverlay();openMacApp(btn.dataset.app);});
 o.querySelectorAll('[data-act]').forEach(btn=>btn.onclick=()=>{const a=btn.dataset.act;closeOverlay();
  if(a==='low')toggleLowRam(); else if(a==='wall')window.dxWallpaper&&dxWallpaper();
  else if(a==='lock')window.dxLock&&dxLock(); else if(a==='out')location.href='/logout';});
 launcherResults($('#dxStartResults',o),$('#dxStartInput',o));
 setTimeout(()=>$('#dxStartInput',o)?.focus(),30); }
function sidePanel(id,html){ const old=document.getElementById(id); const was=!!old; closePops(); if(was)return null;
 const p=document.createElement('div');p.id=id;p.className='mac-side-panel';p.innerHTML=html;document.body.appendChild(p); return p; }
function controlCenter(){ const low=localStorage.getItem('dxLowRam')!=='0', motion=localStorage.getItem('dxReduceMotion')==='1';
 const p=sidePanel('macControl','<h3>Control Center</h3><div class="mac-toggle-grid">'+
  '<button class="mac-toggle '+(navigator.onLine?'on':'')+'" data-t="wifi"><i class="fas fa-wifi"></i>Wi-Fi<br><small>'+(navigator.onLine?'Online':'Offline')+'</small></button>'+
  '<button class="mac-toggle on" data-t="dark"><i class="fas fa-moon"></i>Dark Mode<br><small>On</small></button>'+
  '<button class="mac-toggle '+(low?'on':'')+'" data-t="low"><i class="fas fa-leaf"></i>Low RAM<br><small>'+(low?'On':'Off')+'</small></button>'+
  '<button class="mac-toggle '+(motion?'on':'')+'" data-t="motion"><i class="fas fa-person-running"></i>Reduce Motion<br><small>'+(motion?'On':'Off')+'</small></button></div>'+
  '<div class="mac-widget" style="margin-top:10px"><b>System</b><div style="color:#a1a1aa;font-size:12px;margin-top:6px">CPU '+esc($('#sb-cpu')?.textContent||'—')+' · RAM '+esc($('#sb-ram')?.textContent||'—')+'<br>'+esc(batteryTxt||'Battery —')+'</div></div>'+
  '<button class="mac-toggle" data-t="wall" style="width:100%"><i class="fas fa-image"></i>Wallpaper…</button>');
 if(!p)return; p.querySelectorAll('[data-t]').forEach(b=>b.onclick=()=>{const t=b.dataset.t;
  if(t==='low'){const v=localStorage.getItem('dxLowRam')==='0';localStorage.setItem('dxLowRam',v?'1':'0');try{if(typeof DXS!=='undefined'){DXS.lowRam=v;localStorage.setItem('dxSettings',JSON.stringify(DXS));if(window.dxApplySettings)dxApplySettings();}}catch(e){}applyPrefs();controlCenter();controlCenter();}
  else if(t==='motion'){const v=localStorage.getItem('dxReduceMotion')!=='1';localStorage.setItem('dxReduceMotion',v?'1':'0');applyPrefs();controlCenter();controlCenter();}
  else if(t==='wall'){closePops();window.dxWallpaper&&dxWallpaper();}
  else if(t==='wifi')toast(navigator.onLine?'Wi-Fi Online':'Wi-Fi Offline'); else toast('Dark Mode on ache');}); }
function notificationCenter(){ const now=new Date(), first=(new Date(now.getFullYear(),now.getMonth(),1).getDay()+6)%7, days=new Date(now.getFullYear(),now.getMonth()+1,0).getDate();
 let cells='';for(let i=0;i<first;i++)cells+='<span></span>';for(let d=1;d<=days;d++)cells+='<span class="'+(d===now.getDate()?'today':'')+'">'+d+'</span>';
 sidePanel('macNotify','<div style="font-size:30px;font-weight:700">'+now.toLocaleTimeString([], {hour:'numeric',minute:'2-digit'})+'</div><div style="color:#a1a1aa;margin-bottom:12px">'+now.toLocaleDateString([], {weekday:'long',day:'numeric',month:'long'})+'</div>'+
 '<div class="mac-widget"><div class="mac-cal">'+cells+'</div></div>'+
 '<div class="mac-widget"><b>System</b><div style="color:#a1a1aa;font-size:12px;margin-top:6px">CPU '+esc($('#sb-cpu')?.textContent||'—')+' · RAM '+esc($('#sb-ram')?.textContent||'—')+'<br>'+esc($('#sb-detail')?.textContent||'')+'</div></div>'+
 '<div class="mac-widget"><b>Notifications</b><div style="color:#a1a1aa;font-size:12px;margin-top:6px">Notun notification nai</div></div>'); }
function settingsNav(){ const v=$('#viewProfile'); if(!v||$('#macSettingsNav'))return; const wrap=v.firstElementChild; if(!wrap)return;
 const nav=document.createElement('div');nav.id='macSettingsNav';
 nav.innerHTML=[['Account','fa-user'],['Wallpaper','fa-image'],['System','fa-microchip'],['Support','fa-life-ring']].map((x,i)=>'<button data-i="'+i+'"><i class="fas '+x[1]+'"></i> '+x[0]+'</button>').join('');
 wrap.insertBefore(nav,wrap.firstChild);
 nav.querySelectorAll('button').forEach(b=>b.onclick=()=>{const panels=$$(':scope > .panel, :scope > .grid',wrap);const t=panels[+b.dataset.i]||panels[panels.length-1];if(t)t.scrollIntoView({behavior:'smooth',block:'start'});}); }
function applyPrefs(){ const low=localStorage.getItem('dxLowRam')!=='0', red=localStorage.getItem('dxReduceMotion')==='1';
 document.body.classList.toggle('mac-low-ram',low); document.documentElement.classList.toggle('mac-low-ram',low); document.documentElement.classList.toggle('dx-low-ram',low);
 document.body.classList.toggle('mac-reduce-motion',red); document.documentElement.classList.toggle('mac-reduce-motion',red); }
function renameDesktop(){ const map={vpc:'Browser',console:'Terminal',files:'Files',processes:'Processes',agent:'Agent',profile:'Settings'};
 $$('.pc-icon').forEach(ic=>{const s=ic.querySelector('span');if(s&&map[ic.dataset.app])s.textContent=map[ic.dataset.app];});
 try{PC_APPS.files[0]='Files';PC_APPS.processes[0]='Processes';PC_APPS.profile[0]='Settings';}catch(e){} }
document.addEventListener('keydown',e=>{ if(document.getElementById('dxLock'))return; const mod=e.metaKey||e.ctrlKey;
 if(e.shiftKey&&e.key==='F10'){const d=$('#pcDesktop');const view=$('#viewPc');if(d&&view&&!view.classList.contains('hidden')&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){e.preventDefault();const f=document.activeElement.closest&&document.activeElement.closest('.pc-icon');const r=f?f.getBoundingClientRect():d.getBoundingClientRect();window.dxDesktopMenu&&dxDesktopMenu(f?r.left:r.left+r.width/2,f?r.bottom:r.top+80);}return;}
 if(e.ctrlKey&&!e.shiftKey&&e.key==='Escape'){e.preventDefault();startMenu();return;}
 if(mod&&(e.code==='Space'||e.key.toLowerCase()==='k')){e.preventDefault();spotlight();}
 else if(e.key==='Escape'){closeOverlay();closePops();}
 else if(mod&&e.key.toLowerCase()==='w'&&document.body.classList.contains('pc-mode')){e.preventDefault();winAction('close');}
 else if(mod&&e.key.toLowerCase()==='m'&&document.body.classList.contains('pc-mode')){e.preventDefault();winAction('min');}
 else if(mod&&e.key===','){e.preventDefault();openMacApp('profile');}
});

function finderDecor(){ /* File Manager/Terminal ager design-i thakbe — mac sidebar/tags na */ }

/* ── Desktop icons: drag reposition (persist), rubber-band select, right-click ── */
function appProperties(id,label){
 const w=document.getElementById('win-'+id);
 const pinned=dockPins().includes(id);
 if(window.Swal)Swal.fire({title:'Properties',background:'#12141c',color:'#fff',confirmButtonColor:'#1a4fcc',
  html:'<div style="text-align:left;font-size:13px;line-height:2"><b>'+esc(label)+'</b><br>Type: Application'+
  '<br>Status: '+(w?(w.style.display==='none'?'Minimized':'Running'):'Not running')+
  '<br>Dock: '+(pinned?'Pinned':'Not pinned')+'</div>'});
}
function desktopIcons(){
 const desk=$('#pcDesktop'), wrap=$('#pcIcons'); if(!desk||!wrap||desk.dataset.dxIcons)return; desk.dataset.dxIcons='1';
 const GW=92, GH=98, TOP=46;
 const loadPos=()=>{try{return JSON.parse(localStorage.getItem('dxIconPos')||'{}')}catch(e){return{}}};
 const savePos=p=>localStorage.setItem('dxIconPos',JSON.stringify(p));
 const RAIL=['trash','calc','clock','paint','notepad','files','console','charmap','sticky','calendar','recorder','camera'];
 $$('.pc-icon',wrap).forEach(ic=>{ic.style.display=RAIL.includes(ic.dataset.app)?'':'none';});
 RAIL.forEach(id=>{const ic=wrap.querySelector('[data-app="'+id+'"]');if(ic)wrap.appendChild(ic);});
 const icons=()=>RAIL.map(id=>wrap.querySelector('[data-app="'+id+'"]')).filter(Boolean);
 function defaultPos(i){const col=i%2,row=Math.floor(i/2);
  return [Math.max(8,desk.clientWidth-188+col*92),TOP+row*GH];}
 function place(ic,i){const p=loadPos()[ic.dataset.app]||defaultPos(i);
  ic.style.left=Math.max(4,Math.min(p[0],desk.clientWidth-84))+'px';
  ic.style.top=Math.max(TOP,Math.min(p[1],desk.clientHeight-120))+'px';}
 function placeAll(){icons().forEach(place);}
 placeAll();
 new MutationObserver(()=>placeAll()).observe(wrap,{childList:true});
 let resizeT; addEventListener('resize',()=>{clearTimeout(resizeT);resizeT=setTimeout(placeAll,150);});
 const snapOn=()=>localStorage.getItem('dxSnapIcons')!=='0';
 function persist(){const p=loadPos();icons().forEach(ic=>p[ic.dataset.app]=[ic.offsetLeft,ic.offsetTop]);savePos(p);}
 function cleanUp(sortByName){localStorage.removeItem('dxIconPos');
  const list=icons(); if(sortByName)list.sort((a,b)=>a.textContent.trim().localeCompare(b.textContent.trim()));
  list.forEach((ic,i)=>{const p=defaultPos(i);ic.style.left=p[0]+'px';ic.style.top=p[1]+'px';});persist();}
 // Drag icons (selected group eksathe move)
 wrap.addEventListener('pointerdown',e=>{
  const ic=e.target.closest('.pc-icon'); if(!ic||e.button!==0)return;
  if(!ic.classList.contains('selected')&&!e.metaKey&&!e.ctrlKey)icons().forEach(x=>x.classList.toggle('selected',x===ic));
  else ic.classList.add('selected');
  const group=icons().filter(x=>x.classList.contains('selected'));
  const sx=e.clientX,sy=e.clientY,orig=group.map(x=>[x,x.offsetLeft,x.offsetTop]);let moved=false;
  const mv=ev=>{const dx=ev.clientX-sx,dy=ev.clientY-sy;
   if(!moved&&Math.hypot(dx,dy)<5)return; moved=true;
   group.forEach(x=>x.classList.add('dx-dragging'));
   orig.forEach(([x,ox,oy])=>{x.style.left=Math.max(4,Math.min(ox+dx,desk.clientWidth-84))+'px';
    x.style.top=Math.max(TOP,Math.min(oy+dy,desk.clientHeight-120))+'px';});};
  const up=(cancelled)=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);removeEventListener('pointercancel',cancel);
   group.forEach(x=>x.classList.remove('dx-dragging'));
   if(cancelled===true){orig.forEach(([x,ox,oy])=>{x.style.left=ox+'px';x.style.top=oy+'px';});return;}
   if(moved){ if(snapOn())group.forEach(x=>{x.style.left=Math.round(x.offsetLeft/GW)*GW+8+'px';
      x.style.top=TOP+Math.round((x.offsetTop-TOP)/GH)*GH+'px';});
    if(group.length===1){const x=group[0],o=orig[0];
     const hit=icons().find(y=>y!==x&&Math.abs(y.offsetLeft-x.offsetLeft)<GW/2&&
       Math.abs(y.offsetTop-x.offsetTop)<GH/2);
     if(hit){hit.style.left=o[1]+'px';hit.style.top=o[2]+'px';}}
    persist(); desk.dataset.dxSuppressClick='1'; setTimeout(()=>delete desk.dataset.dxSuppressClick,250);} };
  const cancel=()=>up(true);
  addEventListener('pointermove',mv); addEventListener('pointerup',up); addEventListener('pointercancel',cancel);
 });
 // Rubber-band select on empty desktop,e=>{if(desk.dataset.dxSuppressClick){e.stopPropagation();e.preventDefault();}},true);
 // Rubber-band select on empty desktop
 desk.addEventListener('pointerdown',e=>{
  if(e.button!==0||e.target.closest('.pc-icon,.pc-window,.run-window,#pcTaskbar'))return;
  const r=desk.getBoundingClientRect(),sx=e.clientX-r.left,sy=e.clientY-r.top;let band=null;
  const mv=ev=>{const x=ev.clientX-r.left,y=ev.clientY-r.top;
   if(!band&&Math.hypot(x-sx,y-sy)<5)return;
   if(!band){band=document.createElement('div');band.id='dxRubberBand';desk.appendChild(band);
    if(!ev.metaKey&&!ev.ctrlKey)icons().forEach(i=>i.classList.remove('selected'));}
   const l=Math.min(sx,x),t=Math.min(sy,y),w=Math.abs(x-sx),h=Math.abs(y-sy);
   band.style.cssText='left:'+l+'px;top:'+t+'px;width:'+w+'px;height:'+h+'px';
   icons().forEach(ic=>{const ix=ic.offsetLeft,iy=ic.offsetTop;
    ic.classList.toggle('selected',ix+ic.offsetWidth>l&&ix<l+w&&iy+ic.offsetHeight>t&&iy<t+h);});};
  const up=(ev)=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);removeEventListener('pointercancel',up);
   if(band)band.remove(); else if(ev&&ev.type!=='pointercancel')icons().forEach(i=>i.classList.remove('selected'));};
  addEventListener('pointermove',mv); addEventListener('pointerup',up); addEventListener('pointercancel',up);
 });
 // Rail icon right-click: Open / Pin-Unpin Dock / Close
 wrap.addEventListener('contextmenu',e=>{
  const ic=e.target.closest('.pc-icon'); if(!ic)return;
  e.preventDefault(); e.stopPropagation();
  const id=ic.dataset.app, label=(ic.querySelector('span')||{}).textContent||id;
  const pinned=dockPins().includes(id), w=document.getElementById('win-'+id);
  const items=[
   ['open','fa-arrow-up-right-from-square','Open '+label,()=>openMacApp(id)],
   [pinned?'unpin':'pin','fa-thumbtack',pinned?'Unpin from Dock':'Pin to Dock',()=>{
     let v=dockPins(); v=pinned?v.filter(x=>x!==id):[...v,id];
     savePins(v); if(window.__macDockRender)window.__macDockRender();
     toast((pinned?'Unpinned: ':'Pinned: ')+label);}],
   ['sep'],
   ['props','fa-circle-info','Properties',()=>appProperties(id,label)],
   ['close','fa-xmark','Close',()=>{if(w)closeWin(id);
     if(window.__macDockRender)setTimeout(window.__macDockRender,60);} ]];
  if(window.dxCtxMenu)dxCtxMenu(e.clientX,e.clientY,items);
 });
 // Desktop wallpaper menu exact; native context menu everywhere else
 function desktopMenu(x,y){
  const low=localStorage.getItem('dxLowRam')!=='0';
  const newInHome=type=>{openMacApp('files'); if(window.loadFiles){window.curPath='';loadFiles('');}
   setTimeout(()=>window.actionPrompt&&actionPrompt(type),350);};
  const items=[
   ['newfile','fa-file-circle-plus','New File',()=>newInHome('file')],
   ['newfolder','fa-folder-plus','New Folder',()=>newInHome('folder')],
   ['refresh','fa-rotate','Refresh',()=>{placeAll();beautifyIcons();if(window.loadFiles)loadFiles(window.curPath||'');
     if(window.__macDockRender)window.__macDockRender();toast('Desktop refreshed');}],
   ['sep'],
   ['files','fa-folder-open','Open Files',()=>openMacApp('files')],
   ['wall','fa-image','Change Wallpaper',()=>window.dxWallpaper&&dxWallpaper()],
   ['low','fa-leaf','Toggle Low RAM'+(low?' (ON)':' (OFF)'),()=>toggleLowRam()],
   ['term','fa-terminal','Open Terminal',()=>openMacApp('console')],
   ['settings','fa-gear','Settings',()=>openMacApp('profile')],
   ['sep'],
   ['props','fa-circle-info','Properties',()=>{ if(window.showProperties)showProperties('',true); }]];
  if(window.dxCtxMenu)dxCtxMenu(x,y,items);
 }
 window.dxDesktopMenu=desktopMenu;
 const wallpaperTarget=e=>!e.target.closest('.pc-icon,.pc-window,.run-window,#pcTaskbar,#macMenuBar,button,input,textarea,select,a');
 desk.addEventListener('contextmenu',e=>{
  if(!wallpaperTarget(e))return; // native elsewhere
  e.preventDefault();desktopMenu(e.clientX,e.clientY);
 });
 let lpTimer=null,lpStart=null;
 desk.addEventListener('pointerdown',e=>{
  if(e.pointerType==='mouse'||!wallpaperTarget(e))return;
  lpStart=[e.clientX,e.clientY];
  lpTimer=setTimeout(()=>{desktopMenu(lpStart[0],lpStart[1]);desk.dataset.dxSuppressClick='1';
   setTimeout(()=>delete desk.dataset.dxSuppressClick,350);},550);
 });
 const cancelLp=()=>{clearTimeout(lpTimer);lpTimer=null;};
 desk.addEventListener('pointermove',e=>{if(lpStart&&Math.hypot(e.clientX-lpStart[0],e.clientY-lpStart[1])>10)cancelLp();});
 desk.addEventListener('pointerup',cancelLp);desk.addEventListener('pointercancel',cancelLp);
 // saved custom icon names
 try{const m=JSON.parse(localStorage.getItem('dxIconNames')||'{}');
  icons().forEach(ic=>{if(m[ic.dataset.app]){const s=ic.querySelector('span');if(s)s.textContent=m[ic.dataset.app];}});}catch(e){}
}

/* ── Detailed SVG icon glyphs (inline, low RAM) ── */
/* SVG sprite: saturated flat Fluent tiles, white glyph, no pastel/glow */
const DX_SPRITE = '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>' +
'<symbol id="dx-i-files" viewBox="0 0 48 48"><path d="M5 13a4 4 0 0 1 4-4h9l5 6h16a4 4 0 0 1 4 4v18a4 4 0 0 1-4 4H9a4 4 0 0 1-4-4z" fill="#fff"/></symbol>' +
'<symbol id="dx-i-console" viewBox="0 0 48 48"><path d="M11 13l13 11-13 11" stroke="#fff" stroke-width="6" fill="none" stroke-linecap="round" stroke-linejoin="round"/><path d="M27 37h12" stroke="#fff" stroke-width="6" stroke-linecap="round"/></symbol>' +
'<symbol id="dx-i-vpc" viewBox="0 0 48 48"><circle cx="24" cy="24" r="18" fill="none" stroke="#fff" stroke-width="4"/><ellipse cx="24" cy="24" rx="8" ry="18" fill="none" stroke="#fff" stroke-width="3.4"/><path d="M6 19h36M6 29h36" stroke="#fff" stroke-width="3.4"/></symbol>' +
'<symbol id="dx-i-processes" viewBox="0 0 48 48"><path d="M5 29h10l5-17 7 25 5-13h11" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></symbol>' +
'<symbol id="dx-i-agent" viewBox="0 0 48 48"><path d="M24 4l5 15 15 5-15 5-5 15-5-15-15-5 15-5z" fill="#fff"/></symbol>' +
'<symbol id="dx-i-profile" viewBox="0 0 48 48"><g fill="#fff"><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(0 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(45 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(90 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(135 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(180 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(225 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(270 24 24)"/><rect x="19.5" y="2" width="9" height="15" rx="2.5" transform="rotate(315 24 24)"/><circle cx="24" cy="24" r="11"/></g><circle cx="24" cy="24" r="5.5" fill="#475569"/></symbol>' +
'<symbol id="dx-i-winclean" viewBox="0 0 48 48"><path d="M32 4l7 7-14 16-7-7z" fill="#fff"/><path d="M18 20L7 39c8 4 18 2 24-6l-6-8z" fill="#fff"/></symbol>' +
'<symbol id="dx-i-tunnel" viewBox="0 0 48 48"><g stroke="#fff" fill="none" stroke-linecap="round"><path d="M4 42V26a20 20 0 0 1 40 0v16" stroke-width="4.5"/><path d="M12 42V28a12 12 0 0 1 24 0v14" stroke-width="4"/><path d="M19 42V31a5 5 0 0 1 10 0v11" stroke-width="3.6"/></g><circle cx="24" cy="38" r="2.6" fill="#fff"/></symbol>' +
'<symbol id="dx-i-trash" viewBox="0 0 48 48"><path d="M12 14h24l-2 28H14z" fill="#fff"/><path d="M7 14h34M19 14V7h10v7" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round"/></symbol>' +
'<symbol id="dx-i-calc" viewBox="0 0 48 48"><rect x="11" y="5" width="26" height="38" rx="4" fill="#fff"/><rect x="16" y="11" width="16" height="7" fill="#0D9488"/><g fill="#0D9488"><circle cx="17" cy="26" r="2.6"/><circle cx="24" cy="26" r="2.6"/><circle cx="31" cy="26" r="2.6"/><circle cx="17" cy="35" r="2.6"/><circle cx="24" cy="35" r="2.6"/><circle cx="31" cy="35" r="2.6"/></g></symbol>' +
'<symbol id="dx-i-clock" viewBox="0 0 48 48"><circle cx="24" cy="24" r="19" fill="#fff"/><path d="M24 13v11l8 5" stroke="#0369A1" stroke-width="4.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></symbol>' +
'<symbol id="dx-i-paint" viewBox="0 0 48 48"><path d="M24 5a19 19 0 1 0 0 38c3 0 4-2 4-4s-1-3 1-5 4-1 7-1a9 9 0 0 0 8-9C44 13 35 5 24 5z" fill="#fff"/><g><circle cx="15" cy="17" r="4" fill="#DB2777"/><circle cx="27" cy="13" r="4" fill="#F59E0B"/><circle cx="36" cy="21" r="4" fill="#0284C7"/><circle cx="14" cy="29" r="4" fill="#059669"/></g></symbol>' +
'<symbol id="dx-i-notepad" viewBox="0 0 48 48"><path d="M13 4h16l8 8v32H13z" fill="#fff"/><path d="M29 4v8h8" fill="#CA8A04"/><g stroke="#CA8A04" stroke-width="3.4" stroke-linecap="round"><path d="M19 20h12M19 27h12M19 34h8"/></g></symbol>' +
'<symbol id="dx-i-charmap" viewBox="0 0 48 48"><path d="M24 5a15 15 0 1 0 9.5 26.7L38 42h-9l-2.2-5.5H21.2L19 42h-9l4.5-10.3A15 15 0 0 1 24 5z" fill="#fff"/></symbol>' +
'<symbol id="dx-i-sticky" viewBox="0 0 48 48"><path d="M8 5h32v27L29 43H8z" fill="#fff"/><path d="M40 32H29v11z" fill="#A16207"/><g stroke="#A16207" stroke-width="3.4" stroke-linecap="round"><path d="M15 15h18M15 22h18M15 29h10"/></g></symbol>' +
'<symbol id="dx-i-calendar" viewBox="0 0 48 48"><rect x="7" y="9" width="34" height="34" rx="5" fill="#fff"/><path d="M7 14a5 5 0 0 1 5-5h24a5 5 0 0 1 5 5v6H7z" fill="#DC2626"/><g stroke="#fff" stroke-width="4" stroke-linecap="round"><path d="M16 5v8M32 5v8"/></g><g fill="#DC2626"><circle cx="16" cy="28" r="2.6"/><circle cx="24" cy="28" r="2.6"/><circle cx="32" cy="28" r="2.6"/><circle cx="16" cy="36" r="2.6"/><circle cx="24" cy="36" r="2.6"/></g></symbol>' +
'<symbol id="dx-i-recorder" viewBox="0 0 48 48"><rect x="19" y="4" width="10" height="22" rx="5" fill="#fff"/><path d="M13 20a11 11 0 0 0 22 0" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M24 31v8M16 43h16" stroke="#fff" stroke-width="4" stroke-linecap="round"/></symbol>' +
'<symbol id="dx-i-camera" viewBox="0 0 48 48"><rect x="5" y="13" width="38" height="28" rx="5" fill="#fff"/><path d="M16 13l4-6h8l4 6z" fill="#fff"/><circle cx="24" cy="27" r="8" fill="#2563EB"/><circle cx="24" cy="27" r="4" fill="#fff"/><circle cx="38" cy="19" r="2.2" fill="#2563EB"/></symbol>' +
'<symbol id="dx-i-launchpad" viewBox="0 0 48 48"><g fill="#fff"><rect x="6" y="6" width="15" height="15" rx="3"/><rect x="27" y="6" width="15" height="15" rx="3"/><rect x="6" y="27" width="15" height="15" rx="3"/><rect x="27" y="27" width="15" height="15" rx="3"/></g></symbol>' +
'<symbol id="dx-i-github" viewBox="0 0 48 48"><g stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round"><path d="M15 12v24M15 24c0 7 6 8 12 8h4M33 12v12"/></g><g fill="#fff"><circle cx="15" cy="10" r="5"/><circle cx="15" cy="38" r="5"/><circle cx="33" cy="10" r="5"/><circle cx="33" cy="32" r="5"/></g></symbol>' +
'<symbol id="dx-i-activity" viewBox="0 0 48 48"><path d="M8 15a18 18 0 1 1-2 14" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round"/><path d="M5 7v10h10M24 14v11l8 5" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></symbol>' +
'<symbol id="dx-i-requirements" viewBox="0 0 48 48"><path d="M24 5l17 9v20l-17 9-17-9V14z" fill="#fff"/><path d="M7 14l17 9 17-9M24 23v20" stroke="#7C2D12" stroke-width="3.5" fill="none"/></symbol>' +
'</defs></svg>';
function dxSprite(){ if(!document.getElementById('dxIconSprite')){const d=document.createElement('div');d.id='dxIconSprite';d.innerHTML=DX_SPRITE;document.body.appendChild(d);} }
const GLYPH={}; ['files','console','vpc','processes','agent','profile','winclean','tunnel','trash','calc','clock','paint','notepad','charmap','sticky','calendar','recorder','camera','launchpad','github','activity','requirements'].forEach(id=>GLYPH[id]='<svg aria-hidden="true"><use href="#dx-i-'+id+'"></use></svg>');
function beautifyIcons(){ dxSprite();
 $$('#pcIcons .pc-icon').forEach(ic=>{const g=GLYPH[ic.dataset.app];const box=ic.querySelector('.pc-ico');
  if(g&&box&&!box.dataset.svg){box.dataset.svg='1';box.innerHTML=g;}});
 $$('#macDockPinned [data-app],#macDockPinned [data-trash]').forEach(b=>{
  const id=b.dataset.trash?'trash':b.dataset.app;const g=GLYPH[id];
  if(g&&!b.dataset.svg){b.dataset.svg='1';const dot=b.querySelector('.dot'),badge=b.querySelector('.mac-dock-badge');
   b.innerHTML=g;if(badge)b.appendChild(badge);if(dot)b.appendChild(dot);}});
 const start=$('#pcStartBtn'); if(start&&!start.dataset.svg){start.dataset.svg='1';start.innerHTML=GLYPH.launchpad;}
 $$('.mac-launch-app,.dx-start-pinned button').forEach(b=>{const g=GLYPH[b.dataset.id||b.dataset.app]||((b.dataset.id||b.dataset.app)==='trash'?GLYPH.trash:null);
  const ico=b.querySelector('.ico');if(g&&ico&&!ico.dataset.svg){ico.dataset.svg='1';ico.innerHTML=g;}});
}

document.addEventListener('DOMContentLoaded',()=>{ finderDecor();
 applyPrefs();
 if(!topWin)return; // iframe app windows: shudhu styling, shell na
 buildMenuBar(); buildDock(); watchWindows(); installMinimizeEffect(); renameDesktop(); desktopIcons(); beautifyIcons();
 const dockEl=$('#macDockPinned'); if(dockEl)new MutationObserver(()=>beautifyIcons()).observe(dockEl,{childList:true});
 const iconsEl=$('#pcIcons'); if(iconsEl)new MutationObserver(()=>beautifyIcons()).observe(iconsEl,{childList:true});
 window.pcStartMenu=startMenu; window.macSpotlight=spotlight; window.macLaunchpad=launchpad; window.dxStartMenu=startMenu;
 const params=new URLSearchParams(location.search);
 if(!params.get('view') && typeof showTab==='function') showTab('pc');
 setActive('DeveloperX');
});
})();
