#!/usr/bin/python3
"""Fixed per-computer service operations. Never opens a board or camera."""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException

HOME=Path.home()
STATE=HOME/'.local/state/harmonic-lab/web-control'
LAUNCHER=HOME/'Projects/harmonic-weaver/scripts/open-harmonic-lab.py'
SERVICES={'guitar':(18879,'Guitarra'),'audio':(5050,'Spatializer'),'body':(8765,'Weaver · HarMoCAP · Shaper'),'router':(8767,'Ruteos de Weaver')}
PROJECTION_SURFACES = frozenset({'weaver', 'shaper', 'rostro', 'harmocap', 'spatializer', 'guitar', 'router'})
PROJECTION_LIMIT = 120 * 1024
WEAVER_PROJECTION_LIMIT = 224 * 1024
PREVIEW_RANGE_LIMIT = 4 * 1024**2
TAKE_DOWNLOAD_LIMIT = 512 * 1024**2
PRESET_FILE_LIMIT = 256 * 1024


def router_session(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{16}', value) is not None


def router_target(session=None):
    for kind, mode in (('body', 'performance'), ('router', 'preparation')):
        port = SERVICES[kind][0]
        connection = HTTPConnection('127.0.0.1', port, timeout=.8)
        try:
            connection.request('GET', '/health')
            response = connection.getresponse()
            if response.status != 200:
                continue
            state = json.loads(response.read(2048))
            identity = state.get('server_stream_id') if isinstance(state, dict) else None
            if router_session(identity) and state.get('status') == 'ok' and state.get('runtime_mode') == mode:
                if session is None or session == identity:
                    return port, identity, mode
        except (OSError, ValueError, HTTPException):
            pass
        finally:
            connection.close()
    return None


def projection_receiver(request, surface, timeout, *, action=None):
    if 'session' in request and 'voiceRoute' in request:
        raise ValueError('La vista pertenece a otro instrumento')
    session = request.get('session')
    if 'session' in request and (surface != 'router' or not router_session(session)):
        raise ValueError('Sesión de ruteos inválida')
    route = request.get('voiceRoute')
    if 'voiceRoute' in request and (surface != 'weaver' or action is not None or not isinstance(route, str)
            or re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,79}(?:\.(?:[0-9]|[12][0-9]|3[01]))?', route) is None):
        raise ValueError('Conexión de Weaver inválida')
    if surface == 'router':
        if action is not None:
            context = action.get('context')
            identity = context.get('sessionId') if isinstance(context, dict) else None
            if not router_session(identity) or (session is not None and session != identity):
                raise ValueError('La acción pertenece a otra sesión de ruteos')
            session = identity
        target = router_target(session)
        if target is None:
            return None, ''
        port, identity, _ = target
        return HTTPConnection('127.0.0.1', port, timeout=timeout), '?session=' + identity
    port = {'spatializer': 5051, 'guitar': SERVICES['guitar'][0]}.get(surface, SERVICES['body'][0])
    return HTTPConnection('127.0.0.1', port, timeout=timeout), '?voice_route=' + route if route else ''


def stream_projection(request):
    surface = request.get('service')
    if (set(request) - {'session', 'voiceRoute'} != {'op', 'service'} or not isinstance(surface, str)
            or surface not in PROJECTION_SURFACES):
        raise ValueError('Superficie del laboratorio no admitida')
    connection, query = projection_receiver(request, surface, 12)
    limit = WEAVER_PROJECTION_LIMIT if surface == 'weaver' else PROJECTION_LIMIT
    if connection is None:
        raise ValueError('Esta sesión de Ruteos ya no está disponible')
    try:
        connection.request('GET', f'/api/a2ui/{surface}/events{query}')
        response = connection.getresponse()
        if (response.status != 200
                or response.getheader('Content-Type', '').split(';', 1)[0] != 'text/event-stream'):
            raise ValueError('La proyección del instrumento no está disponible')
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            line = response.readline(limit + 1)
            if not line:
                return
            if len(line) > limit or not line.endswith(b'\n'):
                raise ValueError('Actualización del instrumento inválida')
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
    finally:
        connection.close()


def stream_preview(request):
    fields = {'op', 'session', 'job', 'generation', 'first', 'last'}
    if set(request) != fields or any(
        not isinstance(request[key], str) or not re.fullmatch(r'[a-f0-9]{32}', request[key])
        for key in ('session', 'job', 'generation')
    ):
        raise ValueError('Vista previa inválida')
    first, last = request['first'], request['last']
    if type(first) is not int or type(last) is not int or not 0 <= first <= last < 512 * 1024**2:
        raise ValueError('Rango inválido')
    if last - first >= PREVIEW_RANGE_LIMIT:
        raise ValueError('Rango demasiado grande')

    path = '/api/a2ui/harmocap/preview/' + '/'.join(request[key] for key in ('session', 'job', 'generation'))
    connection = HTTPConnection('127.0.0.1', SERVICES['body'][0], timeout=8)
    try:
        connection.request('GET', path, headers={'Range': f'bytes={first}-{last}'})
        response = connection.getresponse()
        output = sys.stdout.buffer
        if response.status in (404, 416):
            header = {'status': response.status}
            if response.status == 416:
                unsatisfied = re.fullmatch(r'(?:bytes )?\*/([0-9]+)', response.getheader('Content-Range', ''))
                if unsatisfied is not None:
                    header['range'] = 'bytes */' + unsatisfied[1]
            output.write(json.dumps(header).encode() + b'\n')
            return
        mime = response.getheader('Content-Type')
        region = re.fullmatch(r'bytes ([0-9]+)-([0-9]+)/([0-9]+)', response.getheader('Content-Range', ''))
        if response.status != 206 or mime not in ('video/mp4', 'video/webm') or region is None:
            raise ValueError('Vista previa no disponible')
        start, end, total = map(int, region.groups())
        length = end - start + 1
        if start != first or not start <= end == min(last, total - 1) or total > 512 * 1024**2:
            raise ValueError('Respuesta de video fuera de rango')
        content = response.read(length + 1)
        if len(content) != length:
            raise ValueError('Respuesta de video incompleta')
        header = {'status': 206, 'mime': mime, 'first': first, 'last': end, 'total': total}
        output.write(json.dumps(header).encode() + b'\n')
        output.write(content)
    finally:
        connection.close()


def stream_take_download(request):
    fields = {'op', 'session', 'export', 'generation', 'format'}
    if set(request) != fields or request['format'] not in ('mp4', 'mkv') or any(
        not isinstance(request[key], str) or not re.fullmatch(r'[a-f0-9]{32}', request[key])
        for key in ('session', 'export', 'generation')
    ):
        raise ValueError('Descarga de toma inválida')
    path = '/api/a2ui/harmocap/take/' + '/'.join(request[key] for key in ('session', 'export', 'generation', 'format'))
    stream_artifact(path, TAKE_DOWNLOAD_LIMIT, (404,))


def stream_spatializer_download(request):
    if set(request) != {'op', 'take', 'edition'} or not all(
        isinstance(request[key], str) and re.fullmatch(pattern, request[key])
        for key, pattern in (('take', r'[a-f0-9]{32}'), ('edition', r'[a-f0-9]{64}'))
    ):
        raise ValueError('Toma de Spatializer inválida')
    stream_artifact(f"/api/a2ui/spatializer/takes/{request['take']}/{request['edition']}",
                    192 * 1024**2, (404,), port=5051)


def stream_preset_download(request):
    if set(request) != {'op', 'preset', 'version'} or not all(
        isinstance(request[key], str) and re.fullmatch(pattern, request[key])
        for key, pattern in (('preset', r'[a-z0-9][a-z0-9_-]{0,79}'), ('version', r'[a-f0-9]{64}'))
    ):
        raise ValueError('Descarga de preset inválida')
    stream_artifact(f"/api/a2ui/weaver/preset-file/{request['preset']}/{request['version']}",
                    PRESET_FILE_LIMIT, (404, 409))


def import_preset_file(request, payload):
    if set(request) != {'op', 'session'} or not isinstance(request['session'], str) or not re.fullmatch(
        r'[a-f0-9]{32}', request['session']
    ):
        raise ValueError('Sesión de preset inválida')
    if not 0 < len(payload) <= PRESET_FILE_LIMIT:
        return {'status': 413}
    connection = HTTPConnection('127.0.0.1', SERVICES['body'][0], timeout=10)
    try:
        path = '/api/a2ui/weaver/preset-file?session_id=' + request['session']
        connection.request('POST', path, body=payload, headers={'Content-Type':'application/json'})
        response = connection.getresponse()
        if response.status not in (201, 409, 413, 422):
            raise ValueError('No se pudo confirmar la importación')
        body = response.read(4097)
        if len(body) > 4096:
            raise ValueError('Respuesta de importación inválida')
        return {'status': response.status, 'payload': json.loads(body)}
    finally:
        connection.close()


def stream_artifact(path, limit, missing, *, port=None):
    connection = HTTPConnection('127.0.0.1', port if port is not None else SERVICES['body'][0], timeout=16)
    output = sys.stdout.buffer
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        if response.status in missing:
            output.write(json.dumps({'status': response.status}).encode() + b'\n')
            return
        length = response.getheader('Content-Length', '')
        if response.status != 200 or not re.fullmatch(r'[1-9][0-9]{0,11}', length):
            raise ValueError('No se pudo abrir la toma')
        remaining = int(length)
        if remaining > limit:
            output.write(b'{"status":413}\n')
            return
        output.write(json.dumps({'status': 200, 'size': remaining}).encode() + b'\n')
        output.flush()
        while remaining:
            chunk = response.read(min(128 * 1024, remaining))
            if not chunk:
                raise ValueError('La toma no se recibió completa')
            output.write(chunk)
            output.flush()
            remaining -= len(chunk)
    finally:
        connection.close()


def project(request, *, timeout=6):
    operation = request['op']
    surface = request.get('service')
    write = operation == 'projection-action'
    fields = {'op', 'service', 'envelope'} if write else {'op', 'service'}
    if set(request) - {'session', 'voiceRoute'} != fields or not isinstance(surface, str) or surface not in PROJECTION_SURFACES:
        raise ValueError('Superficie del laboratorio no admitida')
    if write and surface == 'guitar':
        return {'status': 403, 'payload': {'message': 'Usá el controlador local para operar la guitarra.'}}
    path = f'/api/a2ui/{surface}'
    body = action = None
    if write:
        envelope = request['envelope']
        action = envelope.get('action') if isinstance(envelope, dict) else None
        if (not isinstance(action, dict) or envelope.get('version') != '1.0'
                or action.get('surfaceId') != surface):
            raise ValueError('Acción de otra superficie del laboratorio')
        path += '/actions'
        body = json.dumps(envelope, allow_nan=False).encode()
        if len(body) > 15 * 1024:
            raise ValueError('Acción del laboratorio demasiado grande')
    connection, query = projection_receiver(request, surface, timeout, action=action)
    if connection is None:
        status = 409 if write or 'session' in request else 503
        return {'status': status, 'payload': {'message': 'Esta sesión de Ruteos ya no está disponible.'}}
    try:
        connection.request('POST' if write else 'GET', path + query, body,
                           {'Content-Type': 'application/json'} if write else {})
        response = connection.getresponse()
        if response.status not in {200, 409}:
            status = response.status if response.status in {403, 422, 503} else 503
            return {'status': status, 'payload': {'message': 'El instrumento no pudo responder.'}}
        limit = WEAVER_PROJECTION_LIMIT if surface == 'weaver' else PROJECTION_LIMIT
        content = response.read(limit + 1)
        if (len(content) > limit
                or response.getheader('Content-Type', '').split(';', 1)[0] != 'application/json'):
            raise ValueError('Respuesta del instrumento inválida')
        return {'status': response.status, 'payload': json.loads(content)}
    finally:
        connection.close()

def atomic(path,data):
    pending=path.with_suffix('.pending');pending.write_text(json.dumps(data,ensure_ascii=False)+'\n');os.replace(pending,path)

def launcher():
    spec=importlib.util.spec_from_file_location('lab_launcher',LAUNCHER)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def projection_ready(surface, **binding):
    try:
        projection=project({'op':'projection-read','service':surface,**binding},timeout=1.5)
        if projection['status']!=200:
            return False
        initial=projection['payload'][0]
        return initial['version']=='1.0' and initial['createSurface']['surfaceId']==surface
    except (OSError,ValueError,IndexError,KeyError,TypeError):
        return False

def snapshot(module=None):
    module=module or launcher()
    panel=HOME/'.local/share/hbg-cyberbrick/panel'
    enabled=module.configuration(panel)
    rows=[]
    for name,(port,label) in SERVICES.items():
        installed=(panel/'run-panel.sh').is_file() if name=='guitar' else (HOME/'Projects/harmonic-weaver/scripts/start-laboratory.sh').is_file()
        if name=='audio':installed=installed and (HOME/'Projects/beacon-spatial/start-beacon.sh').is_file()
        if name=='router':
            target=router_target()
            installed=(HOME/'Projects/harmonic-weaver/scripts/router-session.py').is_file()
            row=dict(id=name,label=label,enabled=enabled.get(name,False),installed=installed,
                     status='stopped' if installed else 'unavailable',url=None,projectionReady=False)
            if target:
                stage_port,identity,mode=target
                row.update(status='ready',url=f'http://localhost:{stage_port}/patchbay',
                           projectionSession=identity,projectionMode=mode,
                           projectionReady=projection_ready('router',session=identity))
            rows.append(row)
            continue
        title={'audio':'Spatializer','body':'Weaver'}.get(name)
        ready=module.ready() if name=='guitar' else module.component_ready(port,title)
        row=dict(id=name,label=label,enabled=enabled.get(name,False),installed=installed,status='ready' if ready else 'stopped' if installed else 'unavailable',url=f'http://localhost:{port}/' if ready else None)
        if name=='audio':
            row['projectionReady']=ready and getattr(module,'spatializer_projection_ready',lambda:False)()
        if name in ('guitar','body'):
            row['projectionReady']=ready and projection_ready('weaver' if name=='body' else name)
        if name=='body':
            row['shaperProjectionReady']=ready and projection_ready('shaper')
            row['rostroProjectionReady']=ready and projection_ready('rostro')
            row['harmocapProjectionReady']=ready and projection_ready('harmocap')
        rows.append(row)
    profile=HOME/'.config/harmonic-lab/launch.json'
    config=json.loads(profile.read_text()) if profile.is_file() else {'services':enabled,'environment':{}}
    job=None
    try:job=json.loads((STATE/'job.json').read_text())
    except (OSError,ValueError):pass
    if job and job.get('phase') in ('queued','starting') and time.time()-job.get('started',0)>300:
        job=dict(job,phase='failed',message='El inicio no terminó dentro del tiempo previsto.')
    return dict(services=rows,profile=config,job=job,
                bodyWithoutAudio=getattr(module,'BODY_WITHOUT_AUDIO',False))

def worker(ident,names,projection=None):
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        m=launcher();panel=HOME/'.local/share/hbg-cyberbrick/panel';enabled=m.configuration(panel)
        job=dict(id=ident,phase='starting',services=names,results={},started=time.time(),pid=os.getpid())
        atomic(STATE/'job.json',job)
        for name in names:
            try:
                if name=='router' and router_target():result={'status':'reused'}
                elif not enabled.get(name,False):result={'status':'not-selected'}
                else:
                    result={'status':m.ensure_panel(panel) if name=='guitar' else m.ensure_component(name)}
                    if projection=='spatializer':
                        try:
                            result['projection'] = m.ensure_spatializer_projection()
                        except (RuntimeError, OSError):
                            result = {
                                'status': 'failed', 'projection': 'failed',
                                'message': 'Spatializer está abierto, pero no pudimos preparar sus controles.',
                            }
            except Exception as exc:
                result = {'status':'failed','message':str(exc)[:300]}
                issue = getattr(exc, 'audio_issue', None)
                if name == 'audio' and issue in ('input', 'output', 'microphone', 'profile', 'jack'):
                    result['audioIssue'] = issue
            job['results'][name]=result;atomic(STATE/'job.json',job)
        job.update(phase='finished',finished=time.time());atomic(STATE/'job.json',job)

def dispatch(request):
    STATE.mkdir(parents=True,exist_ok=True)
    if not isinstance(request,dict):raise ValueError('Solicitud inválida')
    op=request.get('op')
    if op in ('projection-read', 'projection-action'):
        return project(request)
    if set(request)-{'op','service','id','profile','projection'}:raise ValueError('Solicitud inválida')
    if 'projection' in request and (op!='start' or request.get('service')!='audio'
                                    or request['projection']!='spatializer'):
        raise ValueError('Proyección de inicio no admitida')
    if op=='status':return snapshot()
    if op=='configure':
        profile=request.get('profile')
        if not isinstance(profile,dict) or set(profile)-{'services','environment'}:raise ValueError('Configuración inválida')
        services=profile.get('services',{});environment=profile.get('environment',{})
        if not isinstance(services,dict) or set(services)-set(SERVICES) or any(type(v)is not bool for v in services.values()):raise ValueError('Instrumentos inválidos')
        allowed={'HARMONIC_LAB_AUDIO_BACKEND','HARMONIC_SHAPER_DEVICE','HARMONIC_LAB_TRACKING_DEVICE','BEACON_OUTPUT_TARGET','BEACON_INPUT_DEVICE','BEACON_OUTPUT_DEVICE','BEACON_INPUT_PORT','BEACON_VOICE_INPUT_PORT','BEACON_OUTPUT_LEFT','BEACON_OUTPUT_RIGHT'}
        if not isinstance(environment,dict) or set(environment)-allowed or any(not isinstance(v,str) or len(v)>512 or any(c in v for c in ('\0','\n','\r')) for v in environment.values()):raise ValueError('Audio inválido')
        if environment.get('HARMONIC_LAB_AUDIO_BACKEND','auto') not in ('auto','native','jack','disabled'):raise ValueError('Backend inválido')
        if environment.get('BEACON_OUTPUT_TARGET','r24') not in ('r24','internal','both'):
            raise ValueError('La selección de salidas de Spatializer no es válida.')
        if environment.get('HARMONIC_LAB_AUDIO_BACKEND')=='disabled' and not getattr(launcher(),'BODY_WITHOUT_AUDIO',False):
            raise ValueError('Este equipo todavía no puede iniciar Weaver sin audio.')
        path=HOME/'.config/harmonic-lab/launch.json';path.parent.mkdir(parents=True,exist_ok=True)
        atomic(path,profile);path.chmod(0o600)
        return snapshot()
    if op!='start':raise ValueError('Operación no admitida')
    name=request.get('service');ident=request.get('id')
    if name not in (*SERVICES,'all') or not isinstance(ident,str) or not 1<=len(ident)<=64 or not all(c.isalnum() or c in '-_' for c in ident):raise ValueError('Inicio inválido')
    names=list(SERVICES) if name=='all' else [name]
    projection=request.get('projection')
    with (STATE/'request.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        ledger_path=STATE/'requests.json'
        try:ledger=json.loads(ledger_path.read_text())
        except (OSError,ValueError):ledger=[]
        previous=next((item for item in ledger if item['id']==ident),None)
        if previous:
            if previous['services']!=names or previous.get('projection')!=projection:raise ValueError('Identificador reutilizado con otros instrumentos')
            return snapshot()
        old=None
        try:old=json.loads((STATE/'job.json').read_text())
        except (OSError,ValueError):pass
        if old and old.get('id')==ident:return snapshot()
        if old and old.get('phase') in ('queued','starting') and time.time()-old.get('started',0)<300:
            return snapshot()
        atomic(STATE/'job.json',dict(id=ident,phase='queued',services=names,results={},started=time.time()))
        ledger.append(dict(id=ident,services=names,projection=projection));atomic(ledger_path,ledger[-32:])
        command=[sys.executable,str(Path(__file__).resolve()),'--worker',ident,*names]
        if projection:command+=['--projection',projection]
        subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    return snapshot()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--worker',nargs='+');parser.add_argument('--projection',choices=['spatializer']);args=parser.parse_args()
    if args.worker:
        ident,*names=args.worker
        if not names or any(n not in SERVICES for n in names) or (args.projection and names!=['audio']):raise SystemExit(2)
        worker(ident,names,args.projection)
    else:
        try:
            raw=sys.stdin.buffer.readline(16385)
            if raw == b'weaver-preset-file-v1\n':
                header = sys.stdin.buffer.readline(1025)
                if len(header)>1024 or not header.endswith(b'\n'):
                    raise ValueError('Archivo de preset ausente')
                request = json.loads(header)
                if not isinstance(request, dict) or request.get('op')!='preset-import':
                    raise ValueError('Operación de archivo inválida')
                payload = sys.stdin.buffer.read(PRESET_FILE_LIMIT + 1)
                result = import_preset_file(request, payload)
                print(json.dumps({'ok': True, 'data': result}, ensure_ascii=False))
                raise SystemExit(0)
            raw+=sys.stdin.buffer.read(16385-len(raw))
            if len(raw)>16384:raise ValueError('Solicitud demasiado grande')
            request=json.loads(raw)
            if isinstance(request,dict) and request.get('op')=='projection-events':
                stream_projection(request)
            elif isinstance(request, dict) and request.get('op') == 'preview-media':
                stream_preview(request)
            elif isinstance(request, dict) and request.get('op') in ('take-download', 'preset-download', 'spatializer-download'):
                try:
                    downloads = {'take-download': stream_take_download, 'preset-download': stream_preset_download,
                                 'spatializer-download': stream_spatializer_download}
                    downloads[request['op']](request)
                except (OSError, ValueError, HTTPException):
                    raise SystemExit(1)
            else:
                print(json.dumps({'ok':True,'data':dispatch(request)},ensure_ascii=False))
        except Exception as exc:print(json.dumps({'ok':False,'error':str(exc)[:300]},ensure_ascii=False));raise SystemExit(1)
