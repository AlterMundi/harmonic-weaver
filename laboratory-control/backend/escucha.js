'use strict';
// Listening tests (reso-net E4/E7) served beside the Lab: static pages under escucha/ and one append-only results
// endpoint. The gateway already enforces this service's audience on every request; the submitter's actor is read
// from Home's /access/identity with the forwarded session cookie and stored with a server timestamp. Results stay in
// STATE_DIR (readable by the service owner only); there is no read-back route.
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const HOME_HOST='compaii.dmn.homes',ORIGIN=process.env.ESCUCHA_TEST_ORIGIN||'https://'+HOME_HOST,IDENTITY={host:'127.0.0.1',port:8820,path:'/access/identity'};
const BODY_LIMIT=2*1024*1024,STORE_LIMIT=8*1024*1024,WAV_LIMIT=1536*1024,VOZ_LIMIT=18*1024*1024;
const TYPES={'.html':'text/html; charset=utf-8','.js':'application/javascript; charset=utf-8','.json':'application/json'};
const CSP="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'";
function send(res,code,data){res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(data));}
function identity(cookie){return new Promise(resolve=>{
 if(!cookie)return resolve({error:'no_session_cookie'});
 const req=http.request({...IDENTITY,method:'GET',headers:{Host:HOME_HOST,Cookie:cookie,Accept:'application/json'},timeout:4000},r=>{
  let s='';r.setEncoding('utf8');
  r.on('data',d=>{s+=d;if(s.length>16384)r.destroy();});
  r.on('end',()=>{try{const j=JSON.parse(s);resolve(r.statusCode===200&&j.actor?{actor:{ref:j.actor.ref,kind:j.actor.kind,name:j.actor.name},contract:j.contract}:{error:'identity_'+r.statusCode});}catch{resolve({error:'identity_unreadable'});}});
 });
 req.on('timeout',()=>req.destroy());req.on('error',()=>resolve({error:'identity_unavailable'}));req.end();
});}
function body(req,limit=BODY_LIMIT){return new Promise((resolve,reject)=>{const chunks=[];let n=0;
 req.on('data',b=>{n+=b.length;if(n>limit){reject(Object.assign(Error('Resultado demasiado grande'),{code:413}));req.destroy();}else chunks.push(b);});
 req.on('end',()=>resolve(Buffer.concat(chunks)));req.on('error',reject);});}
function store(state){const dir=path.join(state,'escucha');fs.mkdirSync(dir,{recursive:true,mode:0o700});return path.join(dir,'resultados.jsonl');}
async function submit(req,res,state){
 if(req.headers['x-escucha']!=='1')return send(res,403,{message:'Solicitud no válida.'});
 const origin=req.headers.origin;if(origin&&origin!==ORIGIN)return send(res,403,{message:'Origen no válido.'});
 if(!/^application\/json\b/.test(req.headers['content-type']||''))return send(res,415,{message:'Se espera JSON.'});
 let raw;try{raw=await body(req);}catch(e){return send(res,e.code||400,{message:e.message});}
 let doc;try{doc=JSON.parse(raw.toString('utf8'));}catch{return send(res,400,{message:'JSON inválido.'});}
 if(!doc||typeof doc!=='object'||typeof doc.schema!=='string'||!/^reso-net\.[a-z0-9.-]{1,64}\/v[0-9]{1,3}$/.test(doc.schema)||!Array.isArray(doc.trials)||doc.trials.length>5000)
  return send(res,422,{message:'No es un resultado de escucha de reso-net.'});
 const file=store(state);
 let size=0;try{size=fs.statSync(file).size;}catch{}
 if(size+raw.length>STORE_LIMIT)return send(res,507,{message:'El almacén de resultados está lleno; avisá a CompAII.'});
 const id=crypto.createHash('sha256').update(raw).digest('hex');
 if(size&&fs.readFileSync(file,'utf8').includes('"id":"'+id+'"'))return send(res,200,{ok:true,id,duplicate:true,received_at:null});
 const who=await identity(req.headers.cookie);
 const received_at=new Date().toISOString();
 const rec={schema:'compaii.escucha-resultado/v1',id,received_at,identity:who.actor||null,identity_error:who.error||null,
  audience_enforced_by:'home gateway (service audience)',user_agent:String(req.headers['user-agent']||'').slice(0,300),result:doc};
 fs.appendFileSync(file,JSON.stringify(rec)+'\n',{mode:0o600});
 return send(res,201,{ok:true,id,received_at,actor:who.actor?who.actor.name||who.actor.ref:null});
}
// Voice takes (mobile recorder): one mono 16-bit PCM WAV per request, metadata in the query string.
function slug(s){return String(s||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'').slice(0,32);}
function dirBytes(d){let n=0;try{for(const e of fs.readdirSync(d,{withFileTypes:true})){const p=path.join(d,e.name);n+=e.isDirectory()?dirBytes(p):fs.statSync(p).size;}}catch{}return n;}
function num3(q,keys){const o={};let any=false;for(const k of keys){const v=Number(q.get(k));if(q.get(k)!==null&&Number.isFinite(v)){o[k]=v;any=true;}}return any?o:null;}
function wavInfo(b){
 if(b.length<44||b.toString('ascii',0,4)!=='RIFF'||b.toString('ascii',8,12)!=='WAVE'||b.toString('ascii',12,16)!=='fmt ')return null;
 const fmt=b.readUInt16LE(20),ch=b.readUInt16LE(22),sr=b.readUInt32LE(24),bits=b.readUInt16LE(34);
 if(b.toString('ascii',36,40)!=='data')return null;
 const n=b.readUInt32LE(40);
 if(fmt!==1||ch!==1||bits!==16||sr<8000||sr>48000||n+44!==b.length)return null;
 const seconds=n/2/sr;return seconds>0.3&&seconds<=15?{sample_rate:sr,seconds:Math.round(seconds*1000)/1000,bytes:b.length}:null;
}
async function voz(req,res,u,state){
 if(req.headers['x-escucha']!=='1')return send(res,403,{message:'Solicitud no válida.'});
 const origin=req.headers.origin;if(origin&&origin!==ORIGIN)return send(res,403,{message:'Origen no válido.'});
 if(!/^audio\/(wav|x-wav|wave)\b/.test(req.headers['content-type']||''))return send(res,415,{message:'Se espera audio WAV.'});
 const q=u.searchParams,person=slug(q.get('person')),take=q.get('take')||'',attempt=Number(q.get('attempt')||1);
 if(!person)return send(res,422,{message:'Falta quién graba.'});
 if(!/^(vocal-[aeiou]-[1-9]|frase-[1-9]|dom-[a-z0-9]{1,16}(?:-[a-z0-9]{1,16}){0,3})$/.test(take)||!Number.isInteger(attempt)||attempt<1||attempt>99)return send(res,422,{message:'Toma no válida.'});
 let raw;try{raw=await body(req,WAV_LIMIT);}catch(e){return send(res,e.code||400,{message:e.message});}
 const info=wavInfo(raw);if(!info)return send(res,422,{message:'El audio no es un WAV mono de 16 bits válido.'});
 const root=path.join(state,'escucha','voz');
 if(dirBytes(root)+raw.length>VOZ_LIMIT)return send(res,507,{message:'El espacio para grabaciones está lleno; avisá a CompAII.'});
 const dir=path.join(root,person);fs.mkdirSync(dir,{recursive:true,mode:0o700});
 const who=await identity(req.headers.cookie);
 const received_at=new Date().toISOString(),stamp=received_at.replace(/[-:]/g,'').replace(/\.\d+Z$/,'Z');
 const name=stamp+'-'+take+'-a'+attempt+'.wav',sha=crypto.createHash('sha256').update(raw).digest('hex');
 fs.writeFileSync(path.join(dir,name),raw,{mode:0o600,flag:'wx'});
 const meta={schema:'compaii.escucha-voz/v1',file:name,sha256:sha,received_at,person:String(q.get('person')).slice(0,64),person_dir:person,take,attempt,
  target:String(q.get('target')||'').slice(0,16),text:q.get('text')?String(q.get('text')).slice(0,200):null,session:String(q.get('session')||'').slice(0,64),
  client_time:String(q.get('client_time')||'').slice(0,40),declared_sample_rate:Number(q.get('sample_rate'))||null,native_sample_rate:Number(q.get('native_sample_rate'))||null,
  peak:Number(q.get('peak'))||null,
  protocol:/^[a-z0-9-]{1,32}$/.test(q.get('protocol')||'')?q.get('protocol'):null,step:/^[0-9]{1,3}$/.test(q.get('step')||'')?Number(q.get('step')):null,
  label:q.get('label')?String(q.get('label')).slice(0,120):null,client_f0:num3(q,['f0_lo','f0_med','f0_hi','voiced']),wav:info,identity:who.actor||null,identity_error:who.error||null,user_agent:String(req.headers['user-agent']||'').slice(0,300)};
 fs.appendFileSync(path.join(dir,'tomas.jsonl'),JSON.stringify(meta)+'\n',{mode:0o600});
 return send(res,201,{ok:true,file:name,received_at,actor:who.actor?who.actor.name||who.actor.ref:null});
}
function page(res,root,route){
 let rel=route.replace(/^\/escucha\/?/,'');
 if(rel===''||rel.endsWith('/'))rel+='index.html';
 if(!/^(?:[a-z0-9][a-z0-9-]{0,31}\/)?[a-z0-9][a-z0-9.-]{0,63}$/.test(rel)||rel.includes('..'))return send(res,404,{error:'No encontrado'});
 const file=path.join(root,'escucha',rel),type=TYPES[path.extname(file)];
 if(!type||!fs.existsSync(file))return send(res,404,{error:'No encontrado'});
 res.writeHead(200,{'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':CSP,'Referrer-Policy':'same-origin','Permissions-Policy':'microphone=(self)'});
 res.end(fs.readFileSync(file));
}
async function handle(req,res,route,root,state){
 if(route==='/escucha'){res.writeHead(308,{Location:'escucha/'});return res.end();}
 if(route==='/escucha/api/resultados'){if(req.method!=='POST')return send(res,405,{message:'Solo POST.'});return submit(req,res,state);}
 if(route==='/escucha/api/voz'){if(req.method!=='POST')return send(res,405,{message:'Solo POST.'});return voz(req,res,new URL(req.url,'http://local'),state);}
 if(req.method!=='GET'&&req.method!=='HEAD')return send(res,405,{message:'Método no permitido.'});
 return page(res,root,route);
}
module.exports={handle};
