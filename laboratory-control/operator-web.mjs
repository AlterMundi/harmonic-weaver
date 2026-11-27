import '@a2ui/lit';
import {MessageProcessor} from '@a2ui/web_core/processing';
import {basicCatalog} from '@a2ui/web_core/catalogs/basic/v1';

const stationMode=new URLSearchParams(location.search).has('service');
const mount=document.getElementById(stationMode?'projection-a2ui':'operator-a2ui');
const feedback=document.getElementById(stationMode?'projection-feedback':'operator-feedback');
const refresh=document.getElementById('refresh');
const mediaId=value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value);
const routeId=value=>typeof value==='string'&&/^[a-z0-9][a-z0-9_-]{0,79}(?:\.(?:[0-9]|[12][0-9]|3[01]))?$/.test(value);
const presetEdition=/^([a-z0-9][a-z0-9_-]{0,79}):([a-f0-9]{64})$/;
const presetFileLimit=256*1024;

if(mount){
 let current,stream,processor,view,action,identity,voiceRoute='',failed=false;
 let video,videoTarget,reviewedTake,takeDownloads,downloadKey;
 let presetControls,presetSession;

 function endpoint(suffix, {route=false}={}){
  const query=new URLSearchParams({host:current.host});
  if(current.session)query.set('session',current.session);
  if(route&&voiceRoute)query.set('voice_route',voiceRoute);
  return 'api/a2ui/'+current.surface+suffix+'?'+query;
 }
 function clearVideo(){
  if(!video)return;
  video.pause();
  video.removeAttribute('src');
  video.load();
  video.remove();
  video=videoTarget=reviewedTake=null;
 }
 function syncPlayback(){
  const target=videoTarget;
  if(!target||!video||video.readyState<1)return;
  if(!target.playing)video.pause();
  const tolerance=target.playing?1:.05;
  if(!video.seeking&&Math.abs(video.currentTime-target.position)>tolerance)
   video.currentTime=Math.max(0,Math.min(target.position,video.duration));
  if(target.playing&&video.paused)void video.play().catch(()=>{});
 }
 function showVideo(suffix,target,review){
  videoTarget=target;
  if(!video){
   video=document.createElement('video');
   video.playsInline=true;
   video.preload='metadata';
   video.setAttribute('aria-label','Video de HarMoCAP');
   video.onloadedmetadata=syncPlayback;
   video.onseeked=syncPlayback;
   video.onerror=()=>{if(video?.error)feedback.textContent='El video no está disponible en esta mesa.';};
   mount.prepend(video);
  }
  video.controls=review;
  video.muted=!review;
  const url=new URL(endpoint(suffix),document.baseURI).href;
  if(video.src!==url)video.src=url;
  if(review)void video.play().catch(()=>{});
  else syncPlayback();
 }
 const read=path=>processor.getSurface(current.surface)?.dataModel.get(path);
 function followVideo(){
  const take=read('/preparedTake');
  showTakeDownloads(take);
  if(reviewedTake&&reviewedTake===takePath(take))return;
  reviewedTake=null;
  const target=read('/videoPreview');
  if(!target||![target.sessionId,target.jobId,target.generation].every(mediaId)||
     typeof target.playing!=='boolean'||!Number.isFinite(target.position)){clearVideo();return;}
  showVideo('/preview/'+[target.sessionId,target.jobId,target.generation].join('/'),target,false);
 }
 function takePath(take,format='mp4'){
  return take&&[take.sessionId,take.exportId,take[format]].every(mediaId)?
   [take.sessionId,take.exportId,take[format]].join('/'):'';
 }
 function showTakeDownloads(take){
  const files=['mp4','mkv'].map(format=>[format,takePath(take,format)]).filter(([,path])=>path);
  const key=JSON.stringify(files);
  if(downloadKey===key)return;
  downloadKey=key;
  takeDownloads?.remove();
  takeDownloads=null;
  if(!files.length)return;
  takeDownloads=document.createElement('p');
  takeDownloads.className='controls';
  for(const [format,path] of files){
   const link=document.createElement('a');
   link.href=endpoint('/take/'+path+'/'+format);
   link.download='';
   link.textContent='Descargar '+format.toUpperCase();
   takeDownloads.append(link);
  }
  mount.append(takeDownloads);
 }
 function download(suffix){
  const link=document.createElement('a');
  link.href=endpoint(suffix);
  link.download='';
  document.body.append(link);
  link.click();
  link.remove();
 }
 function clearPresetControls(){
  presetControls?.remove();
  presetControls=presetSession=null;
 }
 function syncPresetControls(){
  const session=read('/sessionId');
  if(voiceRoute||!mediaId(session)){clearPresetControls();return;}
  if(presetSession!==session){
   clearPresetControls();
   presetSession=session;
   presetControls=document.createElement('fieldset');
   const title=document.createElement('legend');
   title.textContent='Archivos de presets';
   const saveFile=document.createElement('button');
   saveFile.type='button';
   saveFile.textContent='Descargar preset seleccionado';
   saveFile.onclick=()=>{
    if(failed||action||presetSession!==read('/sessionId'))return;
    const selection=read('/presetSelection');
    const edition=Array.isArray(selection)&&selection.length===1&&typeof selection[0]==='string'?
     presetEdition.exec(selection[0]):null;
    if(edition)download('/preset-file/'+edition[1]+'/'+edition[2]);
    else feedback.textContent='Elegí un preset guardado para descargarlo.';
   };
   const label=document.createElement('label');
   label.textContent='Archivo JSON de Weaver';
   const input=document.createElement('input');
   input.type='file';
   input.accept='.json,application/json';
   label.append(document.createElement('br'),input);
   const upload=document.createElement('button');
   upload.type='button';
   upload.textContent='Guardar preset nuevo';
   upload.disabled=true;
   input.onchange=()=>{
    const file=input.files[0];
    const valid=file&&/\.json$/i.test(file.name)&&file.size>0&&file.size<=presetFileLimit;
    upload.disabled=!valid;
    if(file&&!valid){
     input.value='';
     feedback.textContent='Elegí un JSON de Weaver de hasta 256 KiB.';
    }
   };
   upload.onclick=()=>{
    const file=input.files[0];
    if(!file||!presetControls?.isConnected||presetSession!==read('/sessionId')||failed||action)return;
    input.value='';
    upload.disabled=true;
    void importPreset(file,session,stream);
   };
   presetControls.append(title,saveFile,label,upload);
  }
  if(!presetControls?.isConnected)mount.append(presetControls);
 }
 async function importPreset(file,session,owner){
  const controller=new AbortController();
  action=controller;
  feedback.textContent='Guardando preset…';
  try{
   const url=new URL(endpoint('/preset-file'),document.baseURI);
   url.searchParams.set('session_id',session);
   const response=await fetch(url,{method:'POST',credentials:'same-origin',body:file,
    headers:{'Content-Type':'application/json','X-Lab-CSRF':current.csrf},
    signal:AbortSignal.any([controller.signal,AbortSignal.timeout(20000)])});
   if(stream!==owner||failed)return;
   const receipt=await response.json();
   feedback.textContent=response.status===201&&typeof receipt.name==='string'?'Preset guardado · '+receipt.name:
    typeof receipt.message==='string'?receipt.message:'No se pudo confirmar el guardado. Revisá la lista antes de reintentar.';
  }catch{
   if(stream===owner&&!failed)feedback.textContent='No se pudo confirmar el guardado. Revisá la lista antes de reintentar.';
  }finally{
   if(action===controller)action=null;
  }
 }
 function close(){
  stream?.close();
  stream=null;
  action?.abort();
  action=null;
  processor=null;
  view?.remove();
  view=null;
  clearVideo();
  showTakeDownloads(null);
  clearPresetControls();
  document.body.classList.remove('operator-active');
 }
 function localAction(message){
  const {name,sourceComponentId,context={}}=message.action;
  if(current.surface==='weaver'&&name==='showVoiceRoute'){
   const selection=context.selection;
   if(Array.isArray(selection)&&selection.length===1&&routeId(selection[0])){
    voiceRoute=selection[0];
   }else if(sourceComponentId==='return_to_weaver'&&Array.isArray(selection)&&selection.length===0){
    voiceRoute='';
   }else{
    feedback.textContent='Elegí una conexión para editar.';
    return true;
   }
   connect();
   return true;
  }
  if(current.surface==='spatializer'&&name==='downloadSpatializerTake'){
   const {take,edition}=context;
   if(mediaId(take)&&typeof edition==='string'&&/^[a-f0-9]{64}$/.test(edition)&&read('/takes')?.[take]?.edition===edition)
    download('/takes/'+take+'/'+edition);
   return true;
  }
  if(current.surface==='harmocap'&&name==='reviewPreparedTake'){
   const path=takePath(context.take);
   if(path&&path===takePath(read('/preparedTake'))){
    if(reviewedTake===path)followVideoAfterReview();
    else{
     reviewedTake=path;
     showVideo('/preview/'+path,null,true);
    }
   }
   return true;
  }
  return false;
 }
 function followVideoAfterReview(){
  reviewedTake=null;
  followVideo();
 }
 async function send(message,owner){
  if(stream!==owner||failed||action||!view||message.action?.surfaceId!==current.surface||
     current.surface==='guitar')return;
  if(localAction(message))return;
  const controller=new AbortController();
  action=controller;
  feedback.textContent='Confirmando la operación…';
  try{
   const response=await fetch(endpoint('/actions'),{method:'POST',credentials:'same-origin',
    signal:AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]),
    headers:{'Content-Type':'application/json','X-Lab-CSRF':current.csrf},body:JSON.stringify(message)});
   if(stream!==owner)return;
   if(response.ok){
    feedback.textContent=current.surface==='operator'?
     (message.action.name==='saveProfile'?'Configuración guardada.':'Inicio solicitado.'):'';
   }else{
    const result=await response.json();
    const detail=result.message??result.detail;
    feedback.textContent=typeof detail==='string'?detail:'No se pudo aplicar el cambio. Revisá el estado.';
   }
  }catch{
   if(stream===owner)feedback.textContent='No se pudo confirmar la operación. Revisá el estado.';
  }finally{
   if(action===controller)action=null;
  }
 }
 function connect(){
  close();
  failed=false;
  feedback.textContent='Cargando controles…';
  const {surface}=current;
  const owner=new EventSource(endpoint('/events',{route:true}));
  stream=owner;
  processor=new MessageProcessor([basicCatalog],undefined,{
   unifiedOutbound:true,
   validationConfig:{targetVersion:'1.0',allowOrphanComponents:true,allowDanglingReferences:true,allowMissingRoot:true},
   outboundListener:message=>void send(message,owner),
  });
  function offline({terminal=false}={}){
   if(stream!==owner||failed&&!terminal)return;
   failed=true;
   if(terminal)owner.close();
   action?.abort();
   if(view)view.inert=true;
   clearVideo();
   showTakeDownloads(null);
   clearPresetControls();
   feedback.textContent=terminal?'No se pudieron leer los controles. Actualizá el estado para reintentar.':
    'Se perdió la conexión con el instrumento.';
  }
  owner.onmessage=event=>{
   if(stream!==owner)return;
   try{
    const messages=JSON.parse(event.data);
    if(failed&&!messages[0]?.createSurface)return;
    if(!Array.isArray(messages)||!messages.length||!messages.every(message=>{
     const document=message.createSurface??message.updateComponents??message.updateDataModel;
     return message.version==='1.0'&&document?.surfaceId===surface;
    }))throw Error();
    if(view&&messages[0]?.createSurface){
     view.remove();
     view=null;
     processor.processMessages({version:'1.0',deleteSurface:{surfaceId:surface}});
    }
    if(processor.processMessagesWithErrors(messages).length)throw Error();
    if(!view){
     const live=processor.getSurface(surface);
     if(!live)return;
     view=document.createElement('a2ui-surface');
     mount.append(view);
     view.surface=live;
     if(surface==='operator')document.body.classList.add('operator-active');
     feedback.textContent=surface==='guitar'?'Los ajustes y la prueba se hacen en el controlador del equipo.':'';
    }
    failed=false;
    if(surface==='harmocap')followVideo();
    if(surface==='weaver')syncPresetControls();
   }catch{offline({terminal:true});}
  };
  owner.onerror=()=>offline();
 }
 function select(next){
  const key=next?JSON.stringify([next.host,next.surface,next.session]):null;
  if(identity===key){
   current=next;
   return;
  }
  identity=key;
  current=next;
  voiceRoute='';
  close();
  if(current)connect();
  else feedback.textContent='';
 }

 document.addEventListener('lab:projection',event=>select(event.detail));
 document.dispatchEvent(new Event('lab:read-projection'));
 refresh.addEventListener('click',()=>{
  if(current&&failed)connect();
 });
 window.addEventListener('pagehide',close);
 window.addEventListener('pageshow',event=>{if(event.persisted&&current)connect();});
}
