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
