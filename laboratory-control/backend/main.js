'use strict';
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process'),crypto=require('node:crypto');
const {once}=require('node:events');
const escucha=require('./escucha.js');
const root=__dirname,state=process.env.STATE_DIR;
const assets=fs.existsSync(path.join(root,'index.html'))?root:path.dirname(root);
const csrf=crypto.randomBytes(24).toString('hex');
const pending=new Map();
const projectionReads=new Map();
const projectionStreams=new Set();
const previewReads=new Set();
const takeDownloads=new Set();
const presetImports=new Set();
const presetFileLimit=256*1024;
const previewRangeLimit=4*1024*1024;
const previewFileLimit=512*1024*1024;
const projectionSurfaces=new Set(['weaver','shaper','rostro','harmocap','spatializer','guitar','router']);
const responseLimit=128*1024;
const weaverResponseLimit=256*1024;
function config(){const x=JSON.parse(fs.readFileSync(path.join(state,'control.json'),'utf8'));if(!Array.isArray(x.hosts)||x.hosts.length>8)throw Error('Invalid receiving configuration');return x;}
function host(id){return config().hosts.find(x=>x.id===id);}
function connectReceiver(h,request,attachment){
 const args=['-T','-i',path.join(state,h.key),'-o','BatchMode=yes','-o','ConnectTimeout=5','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+path.join(state,h.knownHosts),h.user+'@'+h.address,'lab-control-v1'];
 const child=spawn('/usr/bin/ssh',args,{stdio:['pipe','pipe','ignore']});
 child.stdin.on('error',()=>{}); // A receiver may exit before consuming the request.
 if(attachment){
  child.stdin.write('weaver-preset-file-v1\n'+JSON.stringify(request)+'\n');
  child.stdin.end(attachment);
 }else child.stdin.end(JSON.stringify(request));
 return child;
}
function invoke(h,request,attachment){return new Promise((resolve,reject)=>{
 const child=connectReceiver(h,request,attachment),chunks=[];
 const limit=request.service==='weaver'&&['projection-read','projection-action'].includes(request.op)
   ? weaverResponseLimit : responseLimit;
 let size=0;
 const timer=setTimeout(()=>{child.kill('SIGTERM');reject(Error('No se pudo confirmar la respuesta del equipo. No se repitió la acción.'));},16000);
 child.stdout.on('data',chunk=>{
  size+=chunk.length;
  if(size>limit){child.kill();reject(Error('Respuesta inválida del equipo'));return;}
  chunks.push(chunk);
 });
 child.on('error',e=>{clearTimeout(timer);reject(e)});
 child.on('close',code=>{clearTimeout(timer);try{const r=JSON.parse(Buffer.concat(chunks).toString('utf8'));if(!r.ok)throw Error(r.error);resolve(r.data);}catch(e){reject(Error(code?'No se puede conectar con este equipo.':e.message));}});
 });}
function json(res,code,data){res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(data));}
function rawBody(req){return new Promise((resolve,reject)=>{let s='';req.on('data',b=>{s+=b;if(s.length>16384){reject(Error('Solicitud demasiado grande'));req.destroy();}});req.on('end',()=>{try{resolve(JSON.parse(s||'{}'))}catch{reject(Error('Solicitud inválida'))}});});}

function streamProjection(res,h,surface,binding){
 const key=JSON.stringify([h.id,surface]);
 const count=[...projectionStreams].filter(stream=>stream.key===key).length;
 if(count>=4||projectionStreams.size>=12)
  return json(res,503,{message:'El laboratorio está atendiendo otras vistas.'});
 const child=connectReceiver(h,{op:'projection-events',service:surface,...binding});
 const stream={key};
 projectionStreams.add(stream);
 let initial=Buffer.alloc(0);
 const first=setTimeout(()=>child.kill('SIGTERM'),16000);
 const lease=setTimeout(()=>child.kill('SIGTERM'),310000);
 res.once('close',()=>child.kill('SIGTERM'));
 function finish(){
  clearTimeout(first);
  clearTimeout(lease);
  projectionStreams.delete(stream);
  if(res.destroyed||res.writableEnded)return;
  if(res.headersSent)res.end();
  else json(res,503,{message:'La vista del instrumento todavía no está disponible.'});
 }
 child.on('error',finish);
 child.on('close',finish);
 child.stdout.on('data',chunk=>{
  if(res.destroyed)return;
  if(!res.headersSent){
   initial=Buffer.concat([initial,chunk]);
   if(initial.length>(surface==='weaver'?weaverResponseLimit:responseLimit)){child.kill('SIGTERM');return;}
   if(initial.length<7)return;
   if(!initial.subarray(0,7).equals(Buffer.from('data: ['))){child.kill('SIGTERM');return;}
   clearTimeout(first);
   res.writeHead(200,{
    'Content-Type':'text/event-stream; charset=utf-8',
    'Cache-Control':'no-store, no-transform',
    'X-Accel-Buffering':'no',
    'X-Content-Type-Options':'nosniff',
   });
   chunk=initial;
   initial=null;
  }
  if(!res.write(chunk)){
   child.stdout.pause();
   res.once('drain',()=>child.stdout.resume());
  }
 });
}

function receivePreview(h,request,res){return new Promise((resolve,reject)=>{
 const child=connectReceiver(h,request);
 const data=[];
 let size=0;
 const timer=setTimeout(()=>child.kill('SIGTERM'),16000);
 const disconnect=()=>child.kill('SIGTERM');
 res.once('close',disconnect);
 const cleanup=()=>{
  clearTimeout(timer);
  res.removeListener('close',disconnect);
 };
 child.stdout.on('data',chunk=>{
  size+=chunk.length;
  if(size>previewRangeLimit+1024){child.kill('SIGTERM');return;}
  data.push(chunk);
 });
 child.on('error',error=>{cleanup();reject(error);});
 child.on('close',code=>{
  cleanup();
  try{
   if(code||size>previewRangeLimit+1024)throw Error('Invalid video response');
   const buffer=Buffer.concat(data);
   const boundary=buffer.indexOf(10);
   if(boundary<0||boundary>1023)throw Error('Invalid video header');
   resolve([JSON.parse(buffer.subarray(0,boundary).toString('utf8')),buffer.subarray(boundary+1)]);
  }catch(error){reject(error);}
 });
});}

async function sendPreview(req,res,u,session,job,generation){
 const h=host(u.searchParams.get('host'));
 if(!h||!Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes('harmocap'))
  return json(res,404,{message:'Video no disponible en este equipo.'});
 const range=/^bytes=([0-9]{1,12})-([0-9]{0,12})$/.exec(req.headers.range??'bytes=0-');
 if(!range)return json(res,416,{message:'El rango de video no es válido.'});
 const first=Number(range[1]);
 const last=Math.min(range[2]?Number(range[2]):Infinity,first+previewRangeLimit-1,previewFileLimit-1);
 if(first>last)return json(res,416,{message:'El rango de video no es válido.'});
 if(previewReads.size>=2)return json(res,503,{message:'El laboratorio está atendiendo otras vistas.'});
 const read=receivePreview(h,{op:'preview-media',session,job,generation,first,last},res);
 previewReads.add(read);
 try{
  const [header,body]=await read;
  if(res.destroyed)return;
  if(header.status===404)return json(res,404,{message:'La vista previa ya no está disponible.'});
  if(header.status===416){
   const unsatisfied=/^bytes \*\/([0-9]{1,9})$/.exec(header.range);
   if(unsatisfied&&Number(unsatisfied[1])<=previewFileLimit)res.setHeader('Content-Range',header.range);
   return json(res,416,{message:'El rango está fuera del video.'});
  }
  if(header.status!==206||!['video/mp4','video/webm'].includes(header.mime)||
     !Number.isInteger(header.total)||header.total>previewFileLimit||
     header.first!==first||header.last!==Math.min(last,header.total-1)||
     !body.length||body.length!==header.last-first+1)
   throw Error('Invalid video range');
  res.writeHead(206,{'Content-Type':header.mime,'Accept-Ranges':'bytes',
   'Content-Range':`bytes ${first}-${header.last}/${header.total}`,'Content-Length':body.length,
   'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'});
  res.end(body);
 }catch{
  if(!res.destroyed)json(res,503,{message:'El video todavía no está disponible.'});
 }finally{previewReads.delete(read);}
}

async function sendTakeDownload(res,u,session,exportId,generation,format){
 return sendDownload(res,u,{
  surface:'harmocap', request:{op:'take-download',session,export:exportId,generation,format},
  mime:format==='mp4'?'video/mp4':'video/x-matroska', filename:`HarmoCap-${exportId.slice(0,8)}.${format}`,
  limit:previewFileLimit, timeout:180000, unavailable:'La toma preparada ya no está disponible.',
 });
}
async function sendSpatializerDownload(res,u,take,edition){
 return sendDownload(res,u,{
  surface:'spatializer',request:{op:'spatializer-download',take,edition},
  mime:'audio/wav',filename:`Spatializer-${take.slice(0,8)}.wav`,limit:192*1024**2,timeout:180000,
  unavailable:'La toma de Spatializer ya no está disponible.',
 });
}
async function sendPresetDownload(res,u,preset,version){
 return sendDownload(res,u,{
  surface:'weaver', request:{op:'preset-download',preset,version}, mime:'application/json',
  filename:`Weaver-${preset}.json`, limit:presetFileLimit, timeout:16000,
  unavailable:'Cambió el preset guardado. Volvé a elegirlo antes de descargarlo.',
 });
}

async function sendPresetImport(req,res,u){
 if(req.headers['x-lab-csrf']!==csrf)return json(res,403,{message:'Volvé a abrir la mesa para importar el preset.'});
 const h=host(u.searchParams.get('host'));
 if(!h||!Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes('weaver'))
  return json(res,404,{message:'Weaver no está disponible en este equipo.'});
 const sessions=u.searchParams.getAll('session_id');
 if(sessions.length!==1||!/^[a-f0-9]{32}$/.test(sessions[0]))
  return json(res,422,{message:'La sesión de Weaver no es válida.'});
 if(req.headers['content-type']!=='application/json')
  return json(res,415,{message:'Elegí un archivo JSON de Weaver.'});
 const declared=req.headers['content-length'];
 if(declared!==undefined&&(!/^\d+$/.test(declared)||Number(declared)>presetFileLimit))
  return json(res,413,{message:'El archivo supera los 256 KiB.'});
 if(presetImports.has(h.id)||presetImports.size>=2)
  return json(res,503,{message:'Ya hay una importación en curso.'});
 presetImports.add(h.id);
 const timer=setTimeout(()=>req.destroy(),16000);
 try{
  const chunks=[];
  let length=0;
  // Keep the request socket open long enough to return a useful 413 on an oversized body.
  for await(const chunk of req.iterator({destroyOnReturn:false})){
   length+=chunk.length;
   if(length>presetFileLimit){
    res.setHeader('Connection','close');
    req.resume();
    return json(res,413,{message:'El archivo supera los 256 KiB.'});
   }
   chunks.push(chunk);
  }
  clearTimeout(timer);
  if(!length)return json(res,422,{message:'Elegí un archivo JSON de Weaver.'});
  if(res.destroyed)return;
  const answer=await invoke(h,{op:'preset-import',session:sessions[0]},Buffer.concat(chunks,length));
  if(res.destroyed)return;
  const details=answer.payload??{};
  if(answer.status===201&&typeof details.name==='string'&&details.name.length<=100)
   return json(res,201,{name:details.name});
  if(answer.status===409)return json(res,409,{message:'Cambió la sesión. Volvé a elegir el archivo.'});
  if(answer.status===413)return json(res,413,{message:'El archivo supera los 256 KiB.'});
  if(answer.status===422)return json(res,422,{message:typeof details.detail==='string'
   ?details.detail.slice(0,240):'El archivo no contiene un preset válido de Weaver.'});
  throw Error('Unconfirmed import');
 }catch{
  if(!res.destroyed)json(res,503,{message:'No se pudo confirmar si se guardó. Revisá la lista antes de volver a intentar.'});
 }finally{
  clearTimeout(timer);
  presetImports.delete(h.id);
 }
}

async function sendDownload(res,u,{surface,request,mime,filename,limit,timeout,unavailable}){
 const h=host(u.searchParams.get('host'));
 if(!h||!Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes(surface))
  return json(res,404,{message:surface==='weaver'?'Preset no disponible en este equipo.':'Toma no disponible en este equipo.'});
 if(takeDownloads.has(h.id)||takeDownloads.size>=2)
  return json(res,503,{message:'Ya hay una descarga en curso. Volvé a intentar cuando termine.'});
 const lifetime=new AbortController();
 const child=connectReceiver(h,request);
 const exited=new Promise(resolve=>child.once('close',resolve));
 const stop=()=>{lifetime.abort();child.kill('SIGTERM');};
 child.once('error',stop);
 res.once('close',stop);
 const deadline=setTimeout(stop,timeout);
 takeDownloads.add(h.id);
 let initial=Buffer.alloc(0),length=0,written=0,lastChunk;
 try{
  for await(let chunk of child.stdout){
   if(lifetime.signal.aborted)throw Error('Download disconnected');
   if(initial!==null){
    const prefix=Buffer.concat([initial,chunk]), end=prefix.indexOf(10);
    if(end<0&&prefix.length<=1024){initial=prefix;continue;}
    if(end<0||end>1023)throw Error('Invalid download header');
    const header=JSON.parse(prefix.subarray(0,end).toString('utf8'));
    if(header.status===404||(header.status===409&&surface==='weaver'))return json(res,header.status,{message:unavailable});
    if(header.status===413)return json(res,413,{message:'El archivo es demasiado grande. Descargalo desde el laboratorio del equipo.'});
    length=header.size;
    if(header.status!==200||!Number.isSafeInteger(length)||length<1||length>limit)
     throw Error('Invalid download length');
    res.writeHead(200,{'Content-Type':mime,
     'Content-Length':length,'Content-Disposition':`attachment; filename="${filename}"`,
     'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Accept-Ranges':'none'});
    initial=null;
    chunk=prefix.subarray(end+1);
   }
   written+=chunk.length;
   if(written>length)throw Error('Download exceeded declared size');
   if(!chunk.length)continue;
   if(written===length)lastChunk=chunk;
   else if(!res.write(chunk))await once(res,'drain',{signal:lifetime.signal});
  }
  if(await exited!==0||lifetime.signal.aborted||initial!==null||written!==length)throw Error('Incomplete download');
  res.end(lastChunk);
 }catch{
  if(!res.destroyed){
   if(res.headersSent)res.destroy();
   else json(res,503,{message:'No se pudo descargar el archivo. Revisá el estado del equipo.'});
  }
 }finally{
  clearTimeout(deadline);
  res.removeListener('close',stop);
  stop();
  takeDownloads.delete(h.id);
 }
}

async function sendProjection(req,res,u,surface,kind){
 const h=host(u.searchParams.get('host'));
 if(!h||!Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes(surface))
  return json(res,404,{message:'Esta mesa no tiene ese instrumento disponible.'});
 const session=u.searchParams.getAll('session');
 if(session.length&&(surface!=='router'||session.length!==1||!(/^[0-9a-f]{16}$/).test(session[0])))
  return json(res,422,{message:'La sesión de Ruteos no es válida.'});
 const voiceRoute=u.searchParams.getAll('voice_route');
 if(voiceRoute.length&&(surface!=='weaver'||req.method!=='GET'||voiceRoute.length!==1||
    !/^[a-z0-9][a-z0-9_-]{0,79}(?:\.(?:[0-9]|[12][0-9]|3[01]))?$/.test(voiceRoute[0])))
  return json(res,422,{message:'Elegí una conexión válida de Weaver.'});
 const binding=session.length?{session:session[0]}:voiceRoute.length?{voiceRoute:voiceRoute[0]}:{};
 if(kind==='/events')return streamProjection(res,h,surface,binding);
 const write=req.method==='POST';
 if(write&&surface==='guitar')
  return json(res,403,{message:'Usá el controlador local para operar la guitarra.'});
 const op=write?'projection-action':'projection-read';
 const key=JSON.stringify([h.id,surface]);
 let result;
 if(write){
  if(req.headers['x-lab-csrf']!==csrf)return json(res,403,{message:'Volvé a abrir la mesa para continuar.'});
  const envelope=await rawBody(req);
  if(envelope?.version!=='1.0'||envelope.action?.surfaceId!==surface)
   return json(res,422,{message:'La acción pertenece a otro instrumento.'});
  if(pending.has(h.id))return json(res,409,{message:'El equipo está atendiendo otra solicitud.'});
  const action=invoke(h,{op,service:surface,envelope,...binding});
  pending.set(h.id,action);
  try{result=await action;}finally{
   pending.delete(h.id);
   const entry=projectionReads.get(key);
   if(entry)entry.invalidated=true;
  }
 }else if(surface==='router'||voiceRoute.length){
  result=await invoke(h,{op,service:surface,...binding});
 }else{
  let entry=projectionReads.get(key);
  if(entry?.active&&entry.invalidated){
   await entry.read.catch(()=>{});
   entry=projectionReads.get(key);
  }
  if(!entry||(!entry.active&&(entry.invalidated||Date.now()>=entry.expires))){
   entry={active:true,expires:0};
   const expire=()=>{if(projectionReads.get(key)===entry)projectionReads.delete(key);};
   entry.read=invoke(h,{op,service:surface}).then(value=>{
    entry.active=false;
    entry.expires=Date.now()+1000;
    setTimeout(expire,1000).unref();
    return value;
   },error=>{
    expire();
    throw error;
   });
   projectionReads.set(key,entry);
  }
  result=await entry.read;
 }
 if(![200,403,409,422,503].includes(result?.status))
  return json(res,503,{message:'El instrumento todavía no está disponible.'});
 return json(res,result.status,result.payload);
}

const operatorSurface='operator';
const operatorServices=['guitar','audio','body','router'];
const operatorAudio={
 HARMONIC_LAB_AUDIO_BACKEND:'Salida de Weaver y Shaper',
 HARMONIC_SHAPER_DEVICE:'Dispositivo de salida',
 BEACON_INPUT_DEVICE:'Spatializer · entrada CoreAudio',
 BEACON_OUTPUT_DEVICE:'Spatializer · salida CoreAudio',
 BEACON_OUTPUT_TARGET:'Spatializer · salidas predefinidas',
 BEACON_INPUT_PORT:'Spatializer · entrada JACK',
 BEACON_VOICE_INPUT_PORT:'Spatializer · micrófono directo (JACK)',
 BEACON_OUTPUT_LEFT:'Spatializer · salida izquierda JACK',
 BEACON_OUTPUT_RIGHT:'Spatializer · salida derecha JACK',
};
const spatializerOutputs=[
 {label:'Zoom R24',value:'r24'},{label:'Audio interno',value:'internal'},{label:'R24 y audio interno',value:'both'},
];
const operatorBackends=[
 {label:'Automática',value:'auto'},{label:'Nativa',value:'native'},
 {label:'JACK / PipeWire',value:'jack'},{label:'Sin audio',value:'disabled'},
];
const operatorStatusReads=new Map();
const operatorStreams=new Set();
const hash=value=>crypto.createHash('sha256').update(JSON.stringify(value)).digest('hex');
const at=pointer=>({'@path':pointer});
const spatializerAudioIssues=Object.freeze({
 input:'La entrada de audio seleccionada no está disponible. Revisá su conexión y reintentá.',
 output:'La salida de audio seleccionada no está disponible. Revisá su conexión y reintentá.',
 microphone:'El micrófono seleccionado no está disponible. Revisá su conexión y reintentá.',
 profile:'Completá la selección de entrada y salidas de audio en esta estación.',
 jack:'El sistema de audio de esta estación no está disponible. Revisalo y reintentá.',
});
function spatializerAudioIssue(result){
 const issue=result?.audioIssue;
 return Object.hasOwn(spatializerAudioIssues,issue)?spatializerAudioIssues[issue]:undefined;
}
function presentOperatorStatus(state){
 const audio=state.job?.results?.audio;
 const detail=spatializerAudioIssue(audio);
 if(!detail)return state;
 return {...state,job:{...state.job,results:{...state.job.results,audio:{...audio,message:detail}}}};
}
function supportsSpatializer(h){
 return Array.isArray(h.projectionSurfaces)&&h.projectionSurfaces.includes('spatializer');
}
function spatializerProjectionMissing(h,service){
 return service?.id==='audio'&&service.status==='ready'&&!service.projectionReady&&supportsSpatializer(h);
}
function canPrepareService(h,service){
 return service?.installed&&service.enabled&&(service.status==='stopped'||spatializerProjectionMissing(h,service));
}
function readOperator(h){
 let entry=operatorStatusReads.get(h.id);
 if(entry)return entry;
 entry=invoke(h,{op:'status'}).then(presentOperatorStatus);
 operatorStatusReads.set(h.id,entry);
 const expire=()=>setTimeout(()=>{
  if(operatorStatusReads.get(h.id)===entry)operatorStatusReads.delete(h.id);
 },1200).unref();
 void entry.then(expire,expire);
 return entry;
}
function operatorDocument(h,state){
 const {services,profile,job}=state;
 const confirmed=Object.fromEntries(operatorServices.map(id=>[id,Boolean(profile.services?.[id]??services.find(s=>s.id===id)?.enabled)]));
 const environment=profile.environment??{};
 const audio=Object.fromEntries(Object.keys(operatorAudio).map(key=>[key,environment[key]??'']));
 audio.HARMONIC_LAB_AUDIO_BACKEND=[audio.HARMONIC_LAB_AUDIO_BACKEND||'auto'];
 audio.BEACON_OUTPUT_TARGET=[audio.BEACON_OUTPUT_TARGET||'r24'];
 const model={host:h.id,profileVersion:hash(profile),enabled:confirmed,audio};
 const controls=[],status=[],settings=[];
 const busy=['queued','starting'].includes(job?.phase);
 const canStart=s=>canPrepareService(h,s)&&!busy;
 function text(children,id,label){
  controls.push({id,component:'Text',text:label});
  children.push(id);
 }
 function button(children,id,label,name,context){
  text([],id+'_label',label);
  controls.push({id,component:'Button',child:id+'_label',
    action:{event:{name,context:{host:at('/host'),...context}}}});
  children.push(id);
 }
 text(status,'machine',h.label);
 if(busy)text(status,'busy','El equipo está preparando instrumentos…');
 if(services.some(s=>s.status==='stopped'&&canStart(s)))button(status,'start_all','Iniciar todos','startServices',{service:'all'});
 for(const service of services.filter(item=>operatorServices.includes(item.id))){
  const {id,label}=service;
  const projectionMissing=spatializerProjectionMissing(h,service);
  const running=service.status==='ready'&&!projectionMissing,starting=busy&&job.services?.includes(id);
  const state=starting?'Iniciando…':running?'En marcha':projectionMissing?'Controles pendientes':
   !service.installed?'Sin instalar':!service.enabled?'Desactivado':'Detenido';
  text(status,'state_'+id,label+' · '+state);
  const failure=job?.results?.[id];
  if(!running&&!starting&&failure?.status==='failed')
   text(status,'failed_'+id,(id==='audio'&&spatializerAudioIssue(failure))||
    (projectionMissing&&failure.projection==='failed'?'Spatializer está abierto, pero sus controles no están disponibles.':
     'Revisá la configuración de '+label+' antes de reintentar.'));
  if(canStart(service)){
   const actionLabel=failure?.status==='failed'?'Reintentar '+label:projectionMissing?'Preparar controles de '+label:'Iniciar '+label;
   button(status,'start_'+id,actionLabel,'startServices',{service:id});
  }
  controls.push({id:'enable_'+id,component:'CheckBox',label,value:at('/enabled/'+id)});
  settings.push('enable_'+id);
 }
 text(settings,'profile_help','Los cambios se aplican en los próximos inicios.');
 for(const [key,label] of Object.entries(operatorAudio)){
  const id='audio_'+key,value=at('/audio/'+key);
  if(key==='HARMONIC_LAB_AUDIO_BACKEND'){
   const options=operatorBackends.filter(item=>item.value!=='disabled'||state.bodyWithoutAudio||environment[key]==='disabled');
   controls.push({id,component:'ChoicePicker',variant:'mutuallyExclusive',label,value,options});
  }else if(key==='BEACON_OUTPUT_TARGET'){
   if(environment.BEACON_INPUT_DEVICE!==undefined)continue;
   controls.push({id,component:'ChoicePicker',variant:'mutuallyExclusive',label,value,options:spatializerOutputs});
  }else{
   const native=environment.BEACON_INPUT_DEVICE!==undefined;
   if(key.startsWith('BEACON_')&&key.endsWith('_DEVICE')!==native)continue;
   controls.push({id,component:'TextField',label,value});
  }
  settings.push(id);
 }
 button(settings,'save_profile','Guardar configuración','saveProfile',{
  profileVersion:at('/profileVersion'),enabled:at('/enabled'),audio:at('/audio'),
 });
 const components=[
  {id:'root',component:'Column',children:['views']},
  {id:'views',component:'Tabs',tabs:[{title:'Instrumentos',child:'status'},{title:'Configuración',child:'settings'}]},
  {id:'status',component:'Column',children:status},{id:'settings',component:'Column',children:settings},...controls,
 ];
 return [{version:'1.0',createSurface:{surfaceId:operatorSurface,
   catalogId:'https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json',dataModel:model,components}}];
}
function operatorProfile(current,context,allowDisabled){
 const {enabled,audio}=context;
 if(!enabled||Array.isArray(enabled)||Object.keys(enabled).some(id=>!operatorServices.includes(id))||
    Object.values(enabled).some(value=>typeof value!=='boolean')||!audio||Array.isArray(audio)||
    Object.keys(audio).some(key=>!Object.hasOwn(operatorAudio,key)))return null;
 const environment={...current.environment};
 const native=environment.BEACON_INPUT_DEVICE!==undefined;
 for(const [key,value] of Object.entries(audio)){
  if(key==='HARMONIC_LAB_AUDIO_BACKEND'){
   if(!Array.isArray(value)||value.length!==1||!operatorBackends.some(item=>item.value===value[0])||
      (value[0]==='disabled'&&!allowDisabled&&environment[key]!=='disabled'))return null;
   environment[key]=value[0];
  }else if(key==='BEACON_OUTPUT_TARGET'){
   if(!Array.isArray(value)||value.length!==1||!spatializerOutputs.some(item=>item.value===value[0]))return null;
   if(!native)environment[key]=value[0];
  }else{
   if(typeof value!=='string'||value.length>512||/[\x00\r\n]/.test(value))return null;
   if(key.startsWith('BEACON_')&&key.endsWith('_DEVICE')!==native){if(value!=='')return null;continue;}
   if(value!==''||Object.hasOwn(environment,key)||!key.startsWith('BEACON_'))environment[key]=value;
  }
 }
 return {services:{...current.services,...enabled},environment};
}
async function operatorAction(req,res,h){
 if(req.headers['x-lab-csrf']!==csrf)return json(res,403,{message:'Volvé a abrir el laboratorio para continuar.'});
 const envelope=await rawBody(req),action=envelope?.action,context=action?.context;
 if(envelope?.version!=='1.0'||action?.surfaceId!==operatorSurface||context?.host!==h.id||
    typeof action.timestamp!=='string'||!Number.isFinite(Date.parse(action.timestamp)))
  return json(res,422,{message:'La acción pertenece a otro equipo.'});
 if(pending.has(h.id))return json(res,409,{message:'El equipo está atendiendo otra solicitud.'});
 const execute=async()=>{
  const state=await invoke(h,{op:'status'});
  if(action.name==='startServices'){
   const {service}=context;
   if(![...operatorServices,'all'].includes(service)||action.sourceComponentId!=='start_'+service)
    return [422,{message:'El instrumento no está disponible.'}];
   if(!state.services.some(row=>canPrepareService(h,row)&&(service==='all'?row.status==='stopped':row.id===service))||
      ['queued','starting'].includes(state.job?.phase))
    return [409,{message:'Cambió el estado del equipo. Revisá los instrumentos.'}];
   const id='a2ui_'+hash([h.id,service,action.timestamp]).slice(0,48);
   const projection=service==='audio'&&supportsSpatializer(h)?{projection:'spatializer'}:{};
   return [202,await invoke(h,{op:'start',service,id,...projection})];
  }
  if(action.name==='saveProfile'&&action.sourceComponentId==='save_profile'){
   if(context.profileVersion!==hash(state.profile))
    return [409,{message:'Cambió la configuración. Revisá los ajustes antes de guardar.'}];
   const profile=operatorProfile(state.profile,context,state.bodyWithoutAudio===true);
   if(!profile)return [422,{message:'Revisá los ajustes de este equipo.'}];
   return [200,await invoke(h,{op:'configure',profile})];
  }
  return [422,{message:'La acción no está disponible.'}];
 };
 const effect=execute();
 pending.set(h.id,effect);
 try{
  const [status,result]=await effect;
  if(status>=400)return json(res,status,result);
  return json(res,status,operatorDocument(h,result));
 }finally{
  pending.delete(h.id);
  operatorStatusReads.delete(h.id);
 }
}
async function operatorEvents(res,h){
 if(operatorStreams.size>=12||[...operatorStreams].filter(stream=>stream.host===h.id).length>=4)
  return json(res,503,{message:'El laboratorio está atendiendo otras vistas.'});
 const stream={host:h.id};
 operatorStreams.add(stream);
 let timer,lease,current=null,closed=false;
 function close(){
  closed=true;
  clearTimeout(timer);
  clearTimeout(lease);
  operatorStreams.delete(stream);
 }
 res.once('close',close);
 lease=setTimeout(()=>res.end(),310000);
 async function tick(){
  try{
   const [initial]=operatorDocument(h,await readOperator(h));
   if(closed)return;
   const data=initial.createSurface;
   if(!current){
    res.writeHead(200,{
     'Content-Type':'text/event-stream; charset=utf-8','Cache-Control':'no-store, no-transform',
     'X-Accel-Buffering':'no','X-Content-Type-Options':'nosniff',
    });
    if(!res.write('data: '+JSON.stringify([initial])+'\n\n')){res.end();return;}
   }else{
    const update=[];
    if(JSON.stringify(data.dataModel)!==JSON.stringify(current.dataModel))update.push({version:'1.0',
     updateDataModel:{surfaceId:operatorSurface,path:'/',value:data.dataModel}});
    if(JSON.stringify(data.components)!==JSON.stringify(current.components))update.push({version:'1.0',
     updateComponents:{surfaceId:operatorSurface,components:data.components}});
    if(!res.write(update.length?'data: '+JSON.stringify(update)+'\n\n':': actual\n\n')){res.end();return;}
   }
   current=data;
   timer=setTimeout(tick,4000);
  }catch{
   if(closed)return;
   if(res.headersSent)res.end();
   else json(res,503,{message:'No podemos consultar este equipo.'});
  }
 }
 await tick();
}

const server=http.createServer(async(req,res)=>{
 const u=new URL(req.url,'http://local');
 const route=u.pathname.replace(/^\/taller-[a-z0-9-]{1,32}(?=\/)/,'');
 if(route==='/health'){res.end('{"ok":true}');return;}
 try{
  if(route==='/escucha'||route.startsWith('/escucha/'))return await escucha.handle(req,res,route,assets,state);
  const preview=/^\/api\/a2ui\/harmocap\/preview\/([a-f0-9]{32})\/([a-f0-9]{32})\/([a-f0-9]{32})$/.exec(route);
  if(preview&&req.method==='GET')return await sendPreview(req,res,u,...preview.slice(1));
  const take=/^\/api\/a2ui\/harmocap\/take\/([a-f0-9]{32})\/([a-f0-9]{32})\/([a-f0-9]{32})\/(mp4|mkv)$/.exec(route);
  if(take&&req.method==='GET')return await sendTakeDownload(res,u,...take.slice(1));
  const audioTake=/^\/api\/a2ui\/spatializer\/takes\/([a-f0-9]{32})\/([a-f0-9]{64})$/.exec(route);
  if(audioTake&&req.method==='GET')return await sendSpatializerDownload(res,u,...audioTake.slice(1));
  const preset=/^\/api\/a2ui\/weaver\/preset-file\/([a-z0-9][a-z0-9_-]{0,79})\/([a-f0-9]{64})$/.exec(route);
  if(preset&&req.method==='GET')return await sendPresetDownload(res,u,...preset.slice(1));
  if(route==='/api/a2ui/weaver/preset-file'&&req.method==='POST')return await sendPresetImport(req,res,u);
  const [,surface,kind]=/^\/api\/a2ui\/([a-z]+)(\/(?:actions|events))?$/.exec(route)||[];
  if(surface===operatorSurface&&(kind==='/actions'?req.method==='POST':req.method==='GET')){
   const h=host(u.searchParams.get('host'));
   if(!h)return json(res,404,{message:'Equipo no configurado para este panel.'});
   if(kind==='/actions')return await operatorAction(req,res,h);
   if(kind==='/events')return await operatorEvents(res,h);
   return json(res,200,operatorDocument(h,await readOperator(h)));
  }
  if(projectionSurfaces.has(surface)&&(kind==='/actions'?req.method==='POST':req.method==='GET')){
   try{return await sendProjection(req,res,u,surface,kind);}
   catch{return json(res,503,{message:'No se pudo confirmar la respuesta del instrumento.'});}
  }
  if(req.method==='GET'&&route==='/api/status'){
   const hosts=await Promise.all(config().hosts.map(async h=>{try{
    const available=Array.isArray(h.projectionSurfaces)?h.projectionSurfaces.filter(surface=>projectionSurfaces.has(surface)):[];
    return {id:h.id,label:h.label,online:true,...await readOperator(h),projectionSurfaces:available};
   }catch(e){return {id:h.id,label:h.label,online:false,message:e.message,services:[]}}}));
   return json(res,200,{hosts,csrf});
  }
  if(req.method==='POST'&&['/api/start','/api/configure'].includes(route)){
   if(req.headers['x-lab-csrf']!==csrf)return json(res,403,{error:'Actualizá el panel antes de continuar.'});
   const body=await rawBody(req),h=host(body.host);if(!h)return json(res,404,{error:'Equipo no configurado para este panel.'});
   if(pending.has(h.id))return json(res,409,{error:'Este equipo está respondiendo a otra solicitud.'});
   const request=route==='/api/start'?{op:'start',service:body.service,id:body.id}:{op:'configure',profile:body.profile};
   if(request.op==='start'&&body.projection!==undefined){
    if(body.projection!=='spatializer'||request.service!=='audio'||
       !Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes('spatializer'))
     return json(res,403,{error:'Este equipo no tiene habilitada la proyección de Spatializer.'});
    request.projection='spatializer';
   }
   const action=invoke(h,request);pending.set(h.id,action);
   try{return json(res,202,{id:h.id,...await action});}finally{pending.delete(h.id);operatorStatusReads.delete(h.id)}
  }
  const names={'/':'index.html','/index.html':'index.html','/app.js':'app.js','/operator.js':'operator.js'};
  const file=names[route];if(req.method!=='GET'||!file||!fs.existsSync(path.join(assets,file)))return json(res,404,{error:'No encontrado'});
  res.writeHead(200,{'Content-Type':file.endsWith('.js')?'application/javascript; charset=utf-8':'text/html; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'self'"});res.end(fs.readFileSync(path.join(assets,file)));
 }catch(e){json(res,503,{error:e.message||'No se pudo completar la acción.'});}
});
server.listen(Number(process.env.PORT),process.env.HOST);
