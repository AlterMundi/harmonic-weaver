'use strict';
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process'),crypto=require('node:crypto');
const root=__dirname,state=process.env.STATE_DIR;
const assets=fs.existsSync(path.join(root,'index.html'))?root:path.dirname(root);
const csrf=crypto.randomBytes(24).toString('hex');
const pending=new Map();
const projectionReads=new Map();
const projectionStreams=new Set();
const previewReads=new Set();
const previewRangeLimit=4*1024*1024;
const previewFileLimit=512*1024*1024;
const projectionSurfaces=new Set(['weaver','shaper','rostro','harmocap','spatializer','guitar','router']);
function config(){const x=JSON.parse(fs.readFileSync(path.join(state,'control.json'),'utf8'));if(!Array.isArray(x.hosts)||x.hosts.length>8)throw Error('Invalid receiving configuration');return x;}
function host(id){return config().hosts.find(x=>x.id===id);}
function connectReceiver(h,request){
 const args=['-T','-i',path.join(state,h.key),'-o','BatchMode=yes','-o','ConnectTimeout=5','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+path.join(state,h.knownHosts),h.user+'@'+h.address,'lab-control-v1'];
 const child=spawn('/usr/bin/ssh',args,{stdio:['pipe','pipe','ignore']});
 child.stdin.on('error',()=>{}); // A receiver may exit before consuming the request.
 child.stdin.end(JSON.stringify(request));
 return child;
}
function invoke(h,request){return new Promise((resolve,reject)=>{
 const child=connectReceiver(h,request);let out='';
 const timer=setTimeout(()=>{child.kill('SIGTERM');reject(Error('No se pudo confirmar la respuesta del equipo. No se repitió la acción.'));},16000);
 child.stdout.on('data',b=>{out+=b;if(out.length>131072){child.kill();reject(Error('Respuesta inválida del equipo'));}});
 child.on('error',e=>{clearTimeout(timer);reject(e)});
 child.on('close',code=>{clearTimeout(timer);try{const r=JSON.parse(out);if(!r.ok)throw Error(r.error);resolve(r.data);}catch(e){reject(Error(code?'No se puede conectar con este equipo.':e.message));}});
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
   if(initial.length>131072){child.kill('SIGTERM');return;}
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

async function sendProjection(req,res,u,surface,kind){
 const h=host(u.searchParams.get('host'));
 if(!h||!Array.isArray(h.projectionSurfaces)||!h.projectionSurfaces.includes(surface))
  return json(res,404,{message:'Esta mesa no tiene ese instrumento disponible.'});
 const session=u.searchParams.getAll('session');
 if(session.length&&(surface!=='router'||session.length!==1||!(/^[0-9a-f]{16}$/).test(session[0])))
  return json(res,422,{message:'La sesión de Ruteos no es válida.'});
 const binding=session.length?{session:session[0]}:{};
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
 }else if(surface==='router'){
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

const server=http.createServer(async(req,res)=>{
 const u=new URL(req.url,'http://local');
 const route=u.pathname.replace(/^\/taller-[a-z0-9-]{1,32}(?=\/)/,'');
 if(route==='/health'){res.end('{"ok":true}');return;}
 try{
  const preview=/^\/api\/a2ui\/harmocap\/preview\/([a-f0-9]{32})\/([a-f0-9]{32})\/([a-f0-9]{32})$/.exec(route);
  if(preview&&req.method==='GET')return await sendPreview(req,res,u,...preview.slice(1));
  const [,surface,kind]=/^\/api\/a2ui\/([a-z]+)(\/(?:actions|events))?$/.exec(route)||[];
  if(projectionSurfaces.has(surface)&&(kind==='/actions'?req.method==='POST':req.method==='GET')){
   try{return await sendProjection(req,res,u,surface,kind);}
   catch{return json(res,503,{message:'No se pudo confirmar la respuesta del instrumento.'});}
  }
  if(req.method==='GET'&&route==='/api/status'){
   const hosts=await Promise.all(config().hosts.map(async h=>{try{
    const available=Array.isArray(h.projectionSurfaces)?h.projectionSurfaces.filter(surface=>projectionSurfaces.has(surface)):[];
    return {id:h.id,label:h.label,online:true,...await invoke(h,{op:'status'}),projectionSurfaces:available};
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
   try{return json(res,202,{id:h.id,...await action});}finally{pending.delete(h.id)}
  }
  const names={'/':'index.html','/index.html':'index.html','/app.js':'app.js'};
  const file=names[route];if(req.method!=='GET'||!file)return json(res,404,{error:'No encontrado'});
  res.writeHead(200,{'Content-Type':file.endsWith('.js')?'application/javascript; charset=utf-8':'text/html; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'self'"});res.end(fs.readFileSync(path.join(assets,file)));
 }catch(e){json(res,503,{error:e.message||'No se pudo completar la acción.'});}
});
server.listen(Number(process.env.PORT),process.env.HOST);
