"""Local activation contracts without browser, camera, audio or motor access."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lab_desktop',Path(__file__).resolve().parents[1]/'scripts/open-harmonic-lab.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class LocalDesktopTests(unittest.TestCase):
    def test_missing_guitar_and_unselected_input_do_not_block_body(self):
        with tempfile.TemporaryDirectory() as td,patch.object(module.Path,'home',return_value=Path(td)),patch.object(module,'configuration',return_value={'guitar':False,'audio':False,'body':True}),patch.object(module,'ensure_panel') as panel,patch.object(module,'ensure_component',return_value='started') as start,patch('sys.argv',['launcher','--no-browser','harmonic-lab://all']):
            module.main();panel.assert_not_called();start.assert_called_once_with('body')
            record=json.loads((Path(td)/'.local/state/harmonic-lab/launch-current.json').read_text())
            self.assertEqual(record['components']['guitar']['status'],'not-selected')
            self.assertEqual(record['components']['body']['status'],'started')
    def test_failed_audio_still_attempts_selected_body_without_restarting_others(self):
        def component(name):
            if name=='audio':raise RuntimeError('Selected input missing')
            return 'reused'
        with tempfile.TemporaryDirectory() as td,patch.object(module.Path,'home',return_value=Path(td)),patch.object(module,'configuration',return_value={'guitar':False,'audio':True,'body':True}),patch.object(module,'ensure_component',side_effect=component),patch('sys.argv',['launcher','--no-browser','harmonic-lab://all']):
            with self.assertRaises(RuntimeError):module.main()
            record=json.loads((Path(td)/'.local/state/harmonic-lab/launch-current.json').read_text())
            self.assertEqual(record['components']['audio']['status'],'unavailable')
            self.assertEqual(record['components']['body']['status'],'reused')
    def test_spatializer_reuses_the_same_projection_when_engine_recovers(self):
        url = 'http://127.0.0.1:5051/health'
        unavailable = HTTPError(url, 503, 'Unavailable', {}, BytesIO(b'{"surface":"spatializer","ready":false}'))
        with patch.object(module, 'build_opener') as opener:
            opener.return_value.open.side_effect = unavailable
            self.assertIs(module.spatializer_projection_status(), False)

        with patch.object(module, 'spatializer_projection_status', side_effect=[False, None, True]), \
                patch.object(module.time, 'sleep'), patch.object(module, 'ensure_lab_session') as start:
            self.assertEqual(module.ensure_spatializer_projection(), 'reused')
            start.assert_not_called()

        with patch.object(module, 'spatializer_projection_status', return_value=False), \
                patch.object(module.time, 'monotonic', side_effect=[0, 5]), \
                patch.object(module, 'ensure_lab_session') as start:
            with self.assertRaisesRegex(RuntimeError, 'motor no confirma'):
                module.ensure_spatializer_projection()
            start.assert_not_called()

    def test_receiving_profile_accepts_selected_native_audio_only(self):
        with tempfile.TemporaryDirectory() as td,patch.object(module.Path,'home',return_value=Path(td)),patch.dict(module.os.environ,{}):
            root=Path(td);p=root/'.config/harmonic-lab/launch.json';p.parent.mkdir(parents=True)
            p.write_text(json.dumps({'services':{'guitar':False,'audio':False,'body':True},'environment':{'HARMONIC_LAB_AUDIO_BACKEND':'native','HARMONIC_SHAPER_DEVICE':'Headphones'}}))
            self.assertEqual(module.configuration(root)['guitar'],False)
            self.assertEqual(module.os.environ['HARMONIC_SHAPER_DEVICE'],'Headphones')
            p.write_text(json.dumps({'environment':{'PATH':'unsupported'}}))
            with self.assertRaises(ValueError):module.configuration(root)

    def test_audio_profile_is_inherited_by_a_new_tmux_session(self):
        import shlex
        from types import SimpleNamespace

        environment = {"BEACON_VOICE_INPUT_PORT": "R24 Analog:channel 2", "BEACON_OUTPUT_TARGET": "both",
                       "XDG_RUNTIME_DIR": "/run/user/1000", "UNRELATED_TOKEN": "fixture"}
        with tempfile.TemporaryDirectory() as td, patch.object(module.Path, "home", return_value=Path(td)), \
                patch.dict(module.os.environ, environment, clear=True), patch.object(module.socket, "socket") as socket, \
                patch.object(module.subprocess, "run", side_effect=[SimpleNamespace(returncode=1), None]) as run:
            entry = Path(td) / "Projects/harmonic-weaver/scripts/start-live-stack.sh"
            entry.parent.mkdir(parents=True)
            entry.touch()
            socket.return_value.__enter__.return_value.connect_ex.return_value = 111
            from unittest.mock import Mock
            ready = Mock(side_effect=[False, True])
            self.assertEqual(module.ensure_lab_session(5051, "lab-projection", ["--spatializer-projection-only"], 2, ready),
                             "started")
            argv = shlex.split(run.call_args.args[0][-1])
            self.assertEqual(argv, ["env", "BEACON_OUTPUT_TARGET=both",
                                    "BEACON_VOICE_INPUT_PORT=R24 Analog:channel 2", "XDG_RUNTIME_DIR=/run/user/1000",
                                    str(entry), "--guitar-lab", "--spatializer-projection-only"])

    def test_supported_preflight_distinguishes_missing_input_from_an_unavailable_probe(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as td, patch.object(module.Path, "home", return_value=Path(td)), \
                patch.object(module.platform, "system", return_value="Linux"), \
                patch.dict(module.os.environ, {"BEACON_OUTPUT_TARGET": "internal"}, clear=True):
            routes = Path(td) / "Projects/beacon-spatial/beacon_routes.py"
            routes.parent.mkdir(parents=True)
            routes.touch()
            with patch.object(module.subprocess, "run", return_value=SimpleNamespace(stdout='{"ready":false,"issue":"input"}')) as run:
                with self.assertRaises(module.SpatializerAudioError) as missing:
                    module.check_spatializer_audio()
                self.assertEqual(missing.exception.audio_issue, "input")
                self.assertEqual(run.call_args.args[0][-3:], ["--output", "internal", "--preflight"])
            with patch.object(module.subprocess, "run", side_effect=module.subprocess.TimeoutExpired("probe", 5)):
                with self.assertRaises(module.SpatializerAudioError) as unavailable:
                    module.check_spatializer_audio()
                self.assertEqual(unavailable.exception.audio_issue, "jack")
            with patch.object(module.subprocess, "run", side_effect=module.subprocess.CalledProcessError(
                2, "probe", stderr="beacon_routes.py: error: unrecognized arguments: --preflight",
            )):
                module.check_spatializer_audio()
