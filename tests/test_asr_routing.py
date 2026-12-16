import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COHERE = 'http://cohere.whisper.svc.cluster.local:8080/v1/audio/transcriptions'
WHISPER = 'http://whisper-metrics.whisper.svc.cluster.local:8080/v1/audio/transcriptions'


def load(routes):
    boot = tempfile.mkdtemp()
    name = f'asr_routing_{len(sys.modules)}'
    spec = importlib.util.spec_from_file_location(name, ROOT / 'src/app_streaming.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, DB_PATH=str(Path(boot) / 'boot.db'), ASR_ROUTES=routes,
                    WHISPER_API_URL=WHISPER, WHISPER_MODEL_NAME='whisper',
                    ADMIN_TOKEN='admin-test-password',
                    TOURNAMENT_SECRET='routing-test-signing-secret-32-characters-x'):
        with patch('kubernetes.config.load_incluster_config', side_effect=RuntimeError('offline test')):
            spec.loader.exec_module(module)
    return module


class AsrRoutingTests(unittest.TestCase):
    def test_listed_languages_use_their_backend_and_others_use_whisper(self):
        module = load(json.dumps([{'url': COHERE, 'model': 'cohere', 'languages': ['en', 'ja']}]))
        self.assertEqual(module.asr_target('en'), (COHERE, 'cohere'))
        self.assertEqual(module.asr_target('ja'), (COHERE, 'cohere'))
        self.assertEqual(module.asr_target('sk'), (WHISPER, 'whisper'))

    def test_no_routes_keeps_single_whisper_backend(self):
        module = load('')
        self.assertEqual(module.asr_target('en'), (WHISPER, 'whisper'))

    def test_language_routed_twice_is_rejected(self):
        routes = json.dumps([{'url': COHERE, 'model': 'cohere', 'languages': ['en']},
                             {'url': WHISPER, 'model': 'whisper', 'languages': ['en']}])
        with self.assertRaisesRegex(ValueError, 'more than once'):
            load(routes)


if __name__ == '__main__':
    unittest.main()
