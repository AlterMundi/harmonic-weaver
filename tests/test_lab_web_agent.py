import importlib.util
from io import BytesIO
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lab_web_agent',Path(__file__).resolve().parents[1]/'laboratory-control/backend/agent.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
class AgentTests(unittest.TestCase):
    def test_projection_ready_checks_version_and_surface(self):
        for status, version, surface, ready in (
            (200, '1.0', 'weaver', True),
            (404, '1.0', 'weaver', False),
            (200, '0.9', 'weaver', False),
            (200, '1.0', 'rostro', False),
        ):
            response = {'status':status,'payload':[{'version':version,'createSurface':{'surfaceId':surface}}]}
            with patch.object(a,'project',return_value=response):
                self.assertEqual(a.projection_ready('weaver'),ready)

    def test_unqualified_launcher_cannot_save_the_disabled_output_mode(self):
        request = {'op':'configure','profile':{'environment':{'HARMONIC_LAB_AUDIO_BACKEND':'disabled'}}}
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)),patch.object(a,'launcher',return_value=types.SimpleNamespace()),patch.object(a,'atomic') as save:
            with self.assertRaisesRegex(ValueError,'no puede iniciar Weaver sin audio'):
                a.dispatch(request)
            save.assert_not_called()

    def test_unknown_operations_and_services_never_spawn(self):
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)),patch.object(a.subprocess,'Popen') as start:
            for request in ({'op':'shell'},{'op':'start','service':'../motor','id':'x'},{'op':'start','service':'body','id':'bad/id'}):
                with self.assertRaises(ValueError):a.dispatch(request)
            start.assert_not_called()
    def test_duplicate_request_does_not_spawn_again(self):
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)),patch.object(a,'snapshot',return_value={'job':{'id':'same'}}),patch.object(a.subprocess,'Popen') as start:
            (Path(td)/'job.json').write_text(json.dumps({'id':'same','phase':'finished'}))
            a.dispatch({'op':'start','service':'all','id':'same'});start.assert_not_called()
    def test_failed_optional_audio_does_not_block_other_services(self):
        def ensure(name):
            if name=='audio':raise RuntimeError('Selected input missing')
            return 'started'
        m=types.SimpleNamespace(configuration=lambda _:dict(guitar=False,audio=True,body=True),ensure_component=ensure)
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)),patch.object(a,'launcher',return_value=m):
            a.worker('request',['guitar','audio','body'])
            job=json.loads((Path(td)/'job.json').read_text())
            self.assertEqual(job['results']['guitar']['status'],'not-selected')
            self.assertEqual(job['results']['audio']['status'],'failed')
            self.assertEqual(job['results']['body']['status'],'started')
    def test_configuration_cannot_change_transport_or_paths(self):
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)):
            for profile in ({'environment':{'PATH':'/arbitrary'}},{'services':{'shell':True}},{'command':'id'},{'environment':{'HARMONIC_SHAPER_DEVICE':'a\nb'}}):
                with self.assertRaises(ValueError):a.dispatch({'op':'configure','profile':profile})

    def test_spatializer_projection_reuses_audio_without_other_services(self):
        ensure = unittest.mock.Mock(return_value='reused')
        project = unittest.mock.Mock(return_value='started')
        module = types.SimpleNamespace(configuration=lambda _:dict(guitar=True,audio=True,body=True),
                                       ensure_component=ensure,ensure_spatializer_projection=project)
        with tempfile.TemporaryDirectory() as td,patch.object(a,'STATE',Path(td)),patch.object(a,'launcher',return_value=module):
            a.worker('request',['audio'],'spatializer')
            job=json.loads((Path(td)/'job.json').read_text())
            ensure.assert_called_once_with('audio')
            project.assert_called_once_with()
            self.assertEqual(job['results'],{'audio':{'status':'reused','projection':'started'}})
            project.side_effect = RuntimeError('private diagnostic')
            a.worker('failed',['audio'],'spatializer')
            failure=json.loads((Path(td)/'job.json').read_text())['results']['audio']
            self.assertEqual(failure['projection'],'failed')
            self.assertNotIn('private diagnostic',failure['message'])

    def test_harmocap_preview_is_bound_to_exact_session_and_bounded_range(self):
        request = {'op':'preview-media', 'session':'1'*32, 'job':'2'*32, 'generation':'3'*32, 'first':2, 'last':4}
        output = BytesIO()
        headers = {'Content-Range':'bytes 2-4/8', 'Content-Type':'video/mp4'}
        response = types.SimpleNamespace(status=206, getheader=lambda name, default=None: headers.get(name, default),
                                         read=lambda _: b'abc')
        with patch.object(a, 'HTTPConnection') as connect, patch.object(a.sys, 'stdout', types.SimpleNamespace(buffer=output)):
            connect.return_value.getresponse.return_value = response
            for invalid in ({**request,'job':'../private'}, {**request,'last':512*1024**2},
                            {**request,'last':a.PREVIEW_RANGE_LIMIT+2}):
                with self.assertRaises(ValueError):
                    a.stream_preview(invalid)
            connect.assert_not_called()
            a.stream_preview(request)
            connection = connect.return_value
            connection.request.assert_called_once_with(
                'GET', '/api/a2ui/harmocap/preview/' + '/'.join(request[k] for k in ('session','job','generation')),
                headers={'Range':'bytes=2-4'})
            header, payload = output.getvalue().split(b'\n', 1)
            self.assertEqual(json.loads(header), {'status':206, 'mime':'video/mp4', 'first':2, 'last':4, 'total':8})
            self.assertEqual(payload, b'abc')
            headers['Content-Type'] = 'text/html'
            with self.assertRaises(ValueError):
                a.stream_preview(request)

    def test_projection_rejects_other_routes_and_surfaces(self):
        with tempfile.TemporaryDirectory() as td, patch.object(a, 'STATE', Path(td)), patch.object(a, 'HTTPConnection') as connect:
            for request in (
                {'op': 'projection-read', 'service': '../state'},
                {'op': 'projection-read', 'service': 'weaver', 'host': 'other'},
                {'op': 'projection-action', 'service': 'weaver',
                 'envelope': {'version': '1.0', 'action': {'surfaceId': 'rostro'}}},
            ):
                with self.assertRaises(ValueError):
                    a.dispatch(request)
            connect.assert_not_called()

    def test_weaver_route_read_remains_on_the_fixed_projection_port(self):
        request = {'op': 'projection-read', 'service': 'weaver', 'voiceRoute': 'zone-1-gain.31'}
        with patch.object(a, 'HTTPConnection') as connect:
            for invalid in (
                {**request, 'service': 'router'},
                {**request, 'service': 'shaper'},
                {**request, 'session': 'a' * 16},
                {**request, 'voiceRoute': 'zone-1-gain.32'},
                {**request, 'voiceRoute': 'route&host=other'},
                {**request, 'op': 'projection-action',
                 'envelope': {'version': '1.0', 'action': {'surfaceId': 'weaver'}}},
            ):
                with self.assertRaises(ValueError):
                    a.project(invalid)
            connect.assert_not_called()
            connect.return_value.getresponse.return_value = types.SimpleNamespace(
                status=200, read=lambda _: b'[]', getheader=lambda *_: "application/json")
            self.assertEqual(a.project(request)['status'], 200)
            connect.assert_called_once_with('127.0.0.1', a.SERVICES['body'][0], timeout=6)
            connect.return_value.request.assert_called_once_with(
                'GET', '/api/a2ui/weaver?voice_route=zone-1-gain.31', None, {})

    def test_projection_stream_rejects_explicit_address_and_unknown_surface(self):
        with patch.object(a, 'HTTPConnection') as connect:
            for request in (
                {'op': 'projection-events', 'service': 'weaver', 'port': 18879},
                {'op': 'projection-events', 'service': 'board'},
            ):
                with self.assertRaises(ValueError):
                    a.stream_projection(request)
            connect.assert_not_called()

    def test_guitar_projection_never_relays_device_actions(self):
        request = {'op':'projection-action','service':'guitar',
                   'envelope':{'version':'1.0','action':{'surfaceId':'guitar','name':'start'}}}
        with patch.object(a, 'HTTPConnection') as connect:
            self.assertEqual(a.project(request)['status'],403)
            connect.assert_not_called()

    def test_projection_relays_weaver_conflict_as_a_receipt(self):
        response = types.SimpleNamespace(
            status=409,
            getheader=lambda *_: 'application/json',
            read=lambda _: b'{"messages":[]}',
        )
        envelope = {'version': '1.0', 'action': {'surfaceId': 'weaver'}}
        with tempfile.TemporaryDirectory() as td, patch.object(a, 'STATE', Path(td)), patch.object(a, 'HTTPConnection') as connect:
            connection = connect.return_value
            connection.getresponse.return_value = response
            receipt = a.dispatch({'op': 'projection-action', 'service': 'weaver', 'envelope': envelope})
            connect.assert_called_once_with('127.0.0.1', 8765, timeout=6)
            method, path, body, headers = connection.request.call_args.args
            self.assertEqual((method, path), ('POST', '/api/a2ui/weaver/actions'))
            self.assertEqual(json.loads(body), envelope)
            self.assertEqual(headers, {'Content-Type': 'application/json'})
            self.assertEqual(receipt, {'status': 409, 'payload': {'messages': []}})
            connection.close.assert_called_once()

    def test_spatializer_take_download_has_fixed_port_and_edition(self):
        request = {"op": "spatializer-download", "take": "a"*32, "edition": "b"*64}
        output = BytesIO()
        with patch.object(a, "HTTPConnection") as connect, patch.object(a.sys, "stdout", types.SimpleNamespace(buffer=output)):
            content = BytesIO(b"wav")
            connect.return_value.getresponse.return_value = types.SimpleNamespace(
                status=200, getheader=lambda *_: "3", read=content.read)
            for change in ({"take": "../file"}, {"edition": "stale"}, {"port": 80}):
                with self.assertRaises(ValueError):
                    a.stream_spatializer_download(request | change)
            connect.assert_not_called()
            a.stream_spatializer_download(request)
            connect.assert_called_once_with("127.0.0.1", 5051, timeout=16)
            connect.return_value.request.assert_called_once_with(
                "GET", f"/api/a2ui/spatializer/takes/{request['take']}/{request['edition']}")
            self.assertEqual(output.getvalue().split(b"\n", 1)[1], b"wav")

    def test_failed_spatializer_preflight_is_retained_without_opening_the_projection(self):
        class AudioIssue(RuntimeError):
            audio_issue = "microphone"

        ensure = unittest.mock.Mock(side_effect=AudioIssue("Selected mic missing"))
        projection = unittest.mock.Mock()
        module = types.SimpleNamespace(configuration=lambda _: {"audio": True}, ensure_component=ensure,
                                       ensure_spatializer_projection=projection)
        with tempfile.TemporaryDirectory() as td, patch.object(a, "STATE", Path(td)), patch.object(a, "launcher", return_value=module):
            a.worker("test", ["audio"], "spatializer")
            job = json.loads((Path(td) / "job.json").read_text())
            self.assertEqual(job["phase"], "finished")
            self.assertEqual(job["results"]["audio"]["audioIssue"], "microphone")
            projection.assert_not_called()

    def test_only_audio_admits_spatializer_projection_worker(self):
        with tempfile.TemporaryDirectory() as td, patch.object(a, "STATE", Path(td)), patch.object(a.subprocess, "Popen") as spawn:
            for service in ("all", "guitar", "body", "router"):
                with self.assertRaises(ValueError):
                    a.dispatch({"op": "start", "service": service, "id": "fixture", "projection": "spatializer"})
            spawn.assert_not_called()
            self.assertFalse((Path(td) / "job.json").exists())
