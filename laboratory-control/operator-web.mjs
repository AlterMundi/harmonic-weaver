import '@a2ui/lit';
import {MessageProcessor} from '@a2ui/web_core/processing';
import {basicCatalog} from '@a2ui/web_core/catalogs/basic/v1';

const stationMode=new URLSearchParams(location.search).has('service');
const mount=document.getElementById('operator-a2ui');
if(!stationMode&&mount){
 const select=document.getElementById('host');
 const feedback=document.getElementById('operator-feedback');
 let generation=0,stream,view,processor,submitting=false,csrf,selected;
 const url=(host,suffix='')=>'api/a2ui/operator'+suffix+'?'+new URLSearchParams({host});
 async function send(message,visit,host){
  if(visit!==generation||submitting||message.action?.surfaceId!=='operator')return;
  submitting=true;
  feedback.textContent='Confirmando la operación…';
  try{
   const response=await fetch(url(host,'/actions'),{method:'POST',credentials:'same-origin',
    signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json','X-Lab-CSRF':csrf},
    body:JSON.stringify(message)});
   const receipt=await response.json();
   if(visit!==generation)return;
   feedback.textContent=response.ok?(message.action.name==='saveProfile'?'Configuración guardada.':'Inicio solicitado.'):
    receipt.message||'No se pudo confirmar la operación. Revisá el estado.';
  }catch{
   if(visit===generation)feedback.textContent='No se pudo confirmar la operación. Revisá el estado.';
  }finally{
   if(visit===generation)submitting=false;
  }
 }
 function disconnect(){
  stream?.close();
  stream=null;
  view.remove();
  view=null;
  processor=null;
 }
 function open(host){
  if(!host||(host===selected&&stream))return;
  const visit=++generation;
  submitting=false;
  selected=host;
  stream?.close();
  view?.remove();
  view=null;
  processor=new MessageProcessor([basicCatalog],undefined,{
   unifiedOutbound:true,
   validationConfig:{targetVersion:'1.0',allowOrphanComponents:true,allowDanglingReferences:true,allowMissingRoot:true},
   outboundListener:message=>void send(message,visit,host),
  });
  const connection=new EventSource(url(host,'/events'));
  stream=connection;
  connection.onmessage=event=>{
   if(visit!==generation)return;
   try{
    const messages=JSON.parse(event.data);
    if(view&&messages[0]?.createSurface?.surfaceId==='operator'){
     view.remove();
     view=null;
     processor.processMessages({version:'1.0',deleteSurface:{surfaceId:'operator'}});
    }
    const errors=processor.processMessagesWithErrors(messages);
    if(errors.length)throw Error('Invalid operator document');
    if(!view){
     const surface=processor.getSurface('operator');
     if(!surface)return;
     view=document.createElement('a2ui-surface');
     mount.append(view);
     view.surface=surface;
     document.body.classList.add('operator-active');
     feedback.textContent='';
    }
   }catch{
    if(view){view.inert=true;feedback.textContent='La configuración del equipo no se pudo actualizar.';}
    connection.close();
    stream=null;
   }
  };
  connection.onerror=()=>{
   if(visit!==generation||!document.body.classList.contains('operator-active'))return;
   if(view)view.inert=true;
   feedback.textContent='Se perdió la conexión con el equipo. Actualizá el estado para reintentar.';
  };
 }
 fetch('api/status',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(18000)})
  .then(response=>response.ok?response.json():null).then(status=>{
   if(!status?.hosts?.length||!status.csrf)return;
   csrf=status.csrf;
   select.addEventListener('change',()=>open(select.value));
   document.getElementById('refresh').addEventListener('click',()=>{
    if(view)disconnect();
    open(select.value||selected);
   });
   open(select.value||status.hosts[0].id);
  }).catch(()=>{});
 window.addEventListener('pagehide',()=>{generation++;stream?.close();},{once:true});
}
