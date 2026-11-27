'use strict';
const $=s=>document.getElementById(s);let data=null,chosen='',csrf='',pending=false,editing=false;
const labels={guitar:'Guitarra',audio:'Spatializer',body:'Weaver · HarMoCAP · Shaper',router:'Ruteos de Weaver'};
const params=new URLSearchParams(location.search);
const requestedService=params.get('service');
const stationService=Object.hasOwn(labels,requestedService)?requestedService:null;
const surfaceByService={body:'weaver',audio:'spatializer',guitar:'guitar',router:'router'};
const projection=params.get('projection');
const projectedSurface=projection===surfaceByService[stationService]||
 (stationService==='body'&&['shaper','rostro','harmocap'].includes(projection))?projection:null;
const stationLabel=({shaper:'Shaper',rostro:'Rostro',harmocap:'HarMoCAP'})[projectedSurface]??labels[stationService];
const readiness=({shaper:'shaperProjectionReady',rostro:'rostroProjectionReady',harmocap:'harmocapProjectionReady'})[projectedSurface]??'projectionReady';
const bodyCompanion=['rostro','harmocap'].includes(projectedSurface);
const showInstrument=stationService==='body'&&params.getAll('service').length===1&&
 params.getAll('view').length===1&&params.get('view')==='instrumento';
const inProgress=job=>['queued','starting'].includes(job?.phase);
const projectionSelected=h=>projectedSurface&&h?.projectionSurfaces?.includes(projectedSurface);
const readyForStation=(h,s)=>s?.status==='ready'&&
  (!projectionSelected(h)||s[readiness]===true);
const attemptedStations=new Set();
let refreshing=false,revealed=false;
if(projectedSurface){
 $('start-all').hidden=true;
 $('settings').hidden=true;
 document.querySelector('main > p').textContent='Prepará '+stationLabel+' para usarlo desde esta mesa.';
}
function stationFailed(h){
 const job=h?.job;
 return job?.services.includes(stationService)&&
  (job.phase==='failed'||job.results?.[stationService]?.status==='failed');
}
function canStartStation(h,s){
 return h?.online&&projectionSelected(h)&&s?.installed&&s.enabled&&!inProgress(h.job)&&
  (s.status==='stopped'||(projectedSurface==='spatializer'&&s.status==='ready'&&!readyForStation(h,s)));
}
function showStationState(h,s){
 if(!h?.online)return;
 if(!projectionSelected(h)){notice('Esta mesa todavía no está habilitada en '+h.label+'.');return;}
 if(readyForStation(h,s)){
  if(projectedSurface==='router'&&s.projectionMode)
   notice(s.projectionMode==='performance'?'Ruteos de la sesión en vivo.':'Ruteos disponibles para preparar la sesión.');
  else if(projectedSurface==='rostro')notice('Afinación lista. La cámara se activa desde el lector en el navegador del equipo.');
  else notice(stationLabel+' está listo.');
  return;
 }
 if(!s?.installed){notice('Este instrumento no está instalado en '+h.label+'.');return;}
 if(!s.enabled){notice('Este instrumento está desactivado en '+h.label+'.');return;}
 if(inProgress(h.job)){
  notice(h.job.services.includes(stationService)?'Preparando '+stationLabel+'…':'El equipo está preparando otro instrumento.');return;
 }
 if(stationFailed(h)){
  const audioFailure=h.job.results?.audio;
  if(projectedSurface==='spatializer'&&['input','output','microphone','profile','jack'].includes(audioFailure?.audioIssue)){
   notice(audioFailure.message);return;
  }
  if(projectedSurface==='spatializer'&&s.status==='ready'&&audioFailure?.projection==='failed'){
   notice('Spatializer está abierto, pero sus controles no están disponibles. Revisá el audio de esta estación y reintentá.');return;
  }
  notice('No se pudo preparar '+stationLabel+'. '+(canStartStation(h,s)?
   'Podés volver a intentar.':'Volvé a comprobar si sus controles están disponibles.'));return;
 }
 if(s.status==='ready'){
  notice('El instrumento está abierto. Sus controles todavía no están disponibles en esta mesa.');
  return;
 }
 if(s.status==='stopped')notice(stationLabel+' está detenido.');
}

function selected(){return data?.hosts.find(x=>x.id===chosen);}
function notice(s){$('notice').textContent=s;}
function publishProjection(){
 const h=selected(),s=h?.services.find(row=>row.id===stationService);
 if(!params.has('service')){
  document.dispatchEvent(new CustomEvent('lab:projection',{
   detail:h?.online&&csrf?{host:h.id,csrf,surface:'operator'}:null,
  }));
  return;
 }
 const session=projectedSurface==='router'?s?.projectionSession:undefined;
 const ready=projectionSelected(h)&&h.online&&readyForStation(h,s)&&csrf&&
  (projectedSurface!=='router'||/^[a-f0-9]{16}$/.test(session??''));
 document.dispatchEvent(new CustomEvent('lab:projection',{
  detail:ready?{host:h.id,csrf,surface:projectedSurface,session}:null,
 }));
}
document.addEventListener('lab:read-projection',publishProjection);
function render(){
 const h=selected();publishProjection();$('services').replaceChildren();$('start-all').disabled=pending||!h?.online||!h.services.some(s=>s.enabled&&s.installed);
 if(!h)return;
 if(!h.online)notice('No podemos conectar con '+h.label+'. Verificá que esté encendido y conectado.');
 for(const s of h.services){
  if(projectedSurface&&s.id!==stationService)continue;
  const card=document.createElement('article');card.className='card';
  const title=document.createElement('h2');title.textContent=bodyCompanion?stationLabel:s.label;card.append(title);
  const state=document.createElement('div');state.className='status'+(s.status==='ready'?' ready':'');
  const starting=h.job&&['queued','starting'].includes(h.job.phase)&&h.job.services.includes(s.id);
  state.textContent=s.status==='ready'?'En marcha':starting?'Iniciando…':!s.installed?'Sin instalar':!s.enabled?'No seleccionado':'Detenido';card.append(state);
  const info=document.createElement('p');info.textContent=({rostro:'Afinación compartida del lector facial.',harmocap:'Reproducción y calibración del video con seguimiento.'})[projectedSurface]??({guitar:'Control del mecanismo y ajustes guardados.',audio:'Entrada de guitarra, bandas y espacio sonoro.',body:'Captura corporal, ruteos y síntesis. La cámara se activa desde su interfaz.',router:'Escenas y rutas del motor independiente.'})[s.id];card.append(info);
  const result=h.job?.results?.[s.id];if(!stationService&&result?.status==='failed'){const error=document.createElement('p');error.textContent=result.message;card.append(error);}
  const controls=document.createElement('div');controls.className='controls';
  const start=document.createElement('button');
  const waitingForProjection=projectionSelected(h)&&s.status==='ready'&&!readyForStation(h,s);
  const checkOnly=waitingForProjection&&projectedSurface!=='spatializer';
  start.textContent=checkOnly?'Volver a comprobar':stationService&&stationFailed(h)?'Reintentar':
   waitingForProjection?'Preparar controles':'Iniciar';
  start.disabled=pending||!h.online||(projectedSurface?
   inProgress(h.job)||(!checkOnly&&!canStartStation(h,s)):
   (stationService&&inProgress(h.job))||starting||s.status==='ready'||!s.enabled||!s.installed);
  start.onclick=checkOnly?refresh:()=>begin(s.id);
  controls.append(start);
  const open=document.createElement('a');open.textContent=projectedSurface==='rostro'?'Abrir lector en este equipo':
   projectedSurface==='guitar'?'Abrir controlador en este equipo':'Abrir interfaz';open.target='_blank';open.rel='noopener';
  if(s.status==='ready'&&s.url&&(!bodyCompanion||(readyForStation(h,s)&&projectionSelected(h)))){
   try{
    const target=new URL(s.url,document.baseURI);
    if(target.protocol==='http:'||target.protocol==='https:'){
     if(s.id==='body'){
      if(projectedSurface==='rostro'){
       target.searchParams.set('mode','face');target.searchParams.set('a2ui','1');
      }else if(['weaver','shaper','harmocap'].includes(projectedSurface)&&projectionSelected(h)&&readyForStation(h,s)){
       target.searchParams.set('mode','a2ui');target.searchParams.set('surface',projectedSurface);
      }else if(showInstrument)target.searchParams.set('view','instrumento');
     }
     open.href=target.href;
    }
   }catch(error){
    if(!(error instanceof TypeError))throw error;
   }
  }
  if(!open.hasAttribute('href')){
   open.className='disabled';open.setAttribute('aria-disabled','true');
  }
  controls.append(open);
  if(projectedSurface&&h.online&&projectionSelected(h)&&!readyForStation(h,s)&&
     (stationFailed(h)||!s.enabled)){
   const setup=document.createElement('a');
   setup.href='./';setup.target='_blank';setup.rel='noopener';
   setup.textContent='Configurar el laboratorio';
   controls.append(setup);
  }
  card.append(controls);$('services').append(card);
  if(!projectedSurface&&s.id===stationService){
   card.style.borderColor='#8ddcd3';
   if(!revealed){
    revealed=true;title.tabIndex=-1;title.focus({preventScroll:true});card.scrollIntoView({block:'center'});
   }
  }
 }
 if(!editing&&h.online){
  $('enabled').replaceChildren();for(const id of Object.keys(labels)){const l=document.createElement('label'),c=document.createElement('input');c.type='checkbox';c.dataset.service=id;c.checked=h.profile.services?.[id]??h.services.find(x=>x.id===id)?.enabled??false;l.append(c,' '+labels[id]);$('enabled').append(l);}
  const e=h.profile.environment||{};
  const audioOff=$('backend').querySelector('option[value="disabled"]');
  audioOff.disabled=audioOff.hidden=h.bodyWithoutAudio!==true&&e.HARMONIC_LAB_AUDIO_BACKEND!=='disabled';
  $('backend').value=e.HARMONIC_LAB_AUDIO_BACKEND||'auto';$('device').value=e.HARMONIC_SHAPER_DEVICE||'';$('input-device').value=e.BEACON_INPUT_DEVICE||e.BEACON_INPUT_PORT||'';$('output-device').value=e.BEACON_OUTPUT_DEVICE||[e.BEACON_OUTPUT_LEFT,e.BEACON_OUTPUT_RIGHT].filter(Boolean).join(' | ');
 }
}
async function refresh(){
 if(refreshing)return;
 refreshing=true;
 let autoStart=false;
 try{
  const r=await fetch('api/status');
  if(!r.ok)throw Error('No se pudo consultar el laboratorio.');
  data=await r.json();csrf=data.csrf;
  const old=chosen;
  const requireSelection=projectedSurface&&data.hosts.length>1;
  chosen=data.hosts.some(h=>h.id===chosen)?chosen:requireSelection?'':data.hosts[0]?.id||'';
  const hosts=data.hosts.map(h=>new Option(h.label,h.id));
  if(requireSelection)hosts.unshift(new Option('Elegí un equipo',''));
  $('host').replaceChildren(...hosts);$('host').value=chosen;
  if(!old&&chosen)notice('');
  render();
  if(projectedSurface){
   const h=selected(),s=h?.services.find(entry=>entry.id===stationService);
   if(!h)notice(data.hosts.length?'Elegí el equipo donde querés usar este instrumento.':'Esta mesa todavía no tiene un equipo configurado.');
   showStationState(h,s);
   if(parent!==window&&h?.online&&readyForStation(h,s)&&projectionSelected(h)){
    parent.postMessage({type:'harmonic-lab-ready',surface:projectedSurface,host:h.id,csrf,
     ...(projectedSurface==='router'&&s.projectionSession?{session:s.projectionSession}:{})},location.origin);
   }
   autoStart=!pending&&canStartStation(h,s)&&!stationFailed(h)&&!attemptedStations.has(h.id);
  }
 }catch(e){notice(e.message);$('start-all').disabled=true;}
 finally{refreshing=false;}
 if(autoStart)void begin(stationService);
}
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Lab-CSRF':csrf},body:JSON.stringify(body)});const result=await r.json();if(!r.ok)throw Error(result.error);return result;}
async function begin(service){
 if(pending)return;
 if(projectedSurface){
  const h=selected();
  if(!canStartStation(h,h?.services.find(entry=>entry.id===service)))return;
  attemptedStations.add(h.id);
 }
 pending=true;render();notice('Solicitando inicio…');try{
 const request={host:chosen,service,id:crypto.randomUUID()};
 if(service==='audio'&&projectedSurface==='spatializer'&&projectionSelected(selected()))request.projection=projectedSurface;
 const {job}=await post('api/start',request);
 const accepted=job?.id===request.id&&(service==='all'||job.services?.includes(service));
 if(chosen===request.host){
  if(accepted)notice(projectedSurface?'Preparando '+stationLabel+'…':'Inicio solicitado. El estado se actualizará cuando cada interfaz esté lista.');
  else if(job?.id!==request.id&&inProgress(job))notice('Este equipo está preparando otro instrumento.');
  else notice('Inicio sin confirmar. Revisá el estado del equipo.');
 }
 await refresh();
 }catch(e){notice(stationService?'No se pudo confirmar el inicio. Consultá el estado antes de volver a intentar.':e.message+' No se repitió la acción.');}finally{pending=false;render();}}
$('start-all').onclick=()=>begin('all');$('refresh').onclick=refresh;
$('host').onchange=()=>{
 chosen=$('host').value;editing=false;notice('');render();
 if(projectedSurface&&parent!==window)
  parent.postMessage({type:'harmonic-lab-host-changed',surface:projectedSurface},location.origin);
 if(stationService)void refresh();
};
$('profile').oninput=()=>{editing=true;};
$('profile').onsubmit=async e=>{e.preventDefault();const h=selected();if(!h)return;const profile=structuredClone(h.profile),env=profile.environment||{};profile.services=Object.fromEntries([...document.querySelectorAll('[data-service]')].map(x=>[x.dataset.service,x.checked]));env.HARMONIC_LAB_AUDIO_BACKEND=$('backend').value;env.HARMONIC_SHAPER_DEVICE=$('device').value;
 const input=$('input-device').value,output=$('output-device').value;
 if(h.profile.environment?.BEACON_INPUT_DEVICE!==undefined){env.BEACON_INPUT_DEVICE=input;env.BEACON_OUTPUT_DEVICE=output;}
 else{if(input)env.BEACON_INPUT_PORT=input;const pair=output.split(' | ');if(output&&pair.length!==2){notice('La salida JACK necesita dos puertos separados por |.');return;}if(output){env.BEACON_OUTPUT_LEFT=pair[0];env.BEACON_OUTPUT_RIGHT=pair[1];}}
 profile.environment=env;try{await post('api/configure',{host:chosen,profile});editing=false;notice('Configuración guardada para los próximos inicios.');await refresh();}catch(e){notice(e.message);}};
refresh();setInterval(()=>{if(!pending&&!document.hidden)refresh();},4000);
