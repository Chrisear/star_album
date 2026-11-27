"""No model downloads/inference: verify the public-sample processing contract."""
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from app.library.config import LibraryConfig

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('sample_processor', ROOT / 'scripts/process_sample_library.py')
processor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(processor)


class SampleProcessingTests(unittest.TestCase):
    def test_encoder_is_lazy_and_partial_batch_is_padded_then_trimmed(self):
        config = SimpleNamespace(model_key='test-model', batch_size=4, cpu_threads=8)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'photo.png'
            Image.new('RGB', (320, 180), (255, 0, 0)).save(source)
            seen=[]
            model=Mock()
            core=Mock()
            core.read_model.return_value=model
            def infer(inputs):
                seen.append(inputs[0])
                return {0: np.tile(np.arange(1, 769, dtype=np.float32), (4, 1))}
            core.compile_model.return_value=infer
            ov=SimpleNamespace(Core=Mock(return_value=core))
            encoder=processor.SiglipEncoder(config,root,224,'CPU')
            self.assertIsNone(encoder.compiled)
            self.assertEqual(encoder.compile_seconds,0)
            with patch.dict('sys.modules', {'openvino':ov}), patch.object(processor,'ROOT',root):
                self.assertEqual(encoder.encode([]).shape,(0,768))
                ov.Core.assert_not_called()
                vectors=encoder.encode([source,source])
                self.assertEqual(vectors.shape,(2,768))
                self.assertTrue(np.isfinite(vectors).all())
                np.testing.assert_allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-6)
                self.assertEqual(seen[0].shape,(4,3,224,224))
                self.assertEqual(seen[0].dtype,np.float32)
                np.testing.assert_allclose(seen[0][0,0],1)
                np.testing.assert_allclose(seen[0][0,1:],-1)
                encoder.encode([source])
                self.assertEqual(core.compile_model.call_count,1)
                settings=core.compile_model.call_args.args[2]
                self.assertEqual(settings['INFERENCE_PRECISION_HINT'],'f32')
                self.assertEqual(settings['NUM_STREAMS'],1)
                model.reshape.assert_called_once_with([4,3,224,224])

    def test_maximum_profile_requires_verified_fp32_marker(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            folder=root/'data/models/siglip2/giant-opt-patch16-384'
            (folder/'openvino').mkdir(parents=True)
            (folder/'openvino/image.xml').write_text('fake unit fixture')
            (folder/'deployment.json').write_text(json.dumps({'repo':'google/siglip2-giant-opt-patch16-384','revision':'a'*40,'embedding_dim':1536}))
            choice=root/'choice.json'
            choice.write_text(json.dumps({'siglip_size':384,'siglip_variant':'giant-opt','siglip_ir_precision':'fp32','siglip_device':'GPU','siglip_batch':1}))
            args=SimpleNamespace(device='AUTO',batch=None)
            with patch.object(processor,'ROOT',root),patch.object(processor,'CHOICE',choice):
                with self.assertRaises(processor.ModelNotReady): processor.choose(args)
                marker=folder/'openvino/export.json'
                marker.write_text(json.dumps({'status':'ok','storage_precision':'FP16','embedding_dim':1536}))
                with self.assertRaises(processor.ModelNotReady): processor.choose(args)
                marker.write_text(json.dumps({'status':'ok','storage_precision':'FP32','embedding_dim':1536}))
                size,device,batch,_,meta=processor.choose(args)
                self.assertEqual((size,device,batch,meta['embedding_dim'],meta['requested_ir_dtype']),(384,'GPU',1,1536,'FP32'))

    def test_maximum_encoder_verifies_export_and_keeps_gpu_fp32(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/'photo.png'
            Image.new('RGB',(40,40),'green').save(source)
            core=Mock()
            core.compile_model.return_value=lambda inputs:{0:np.ones((1,1536),dtype=np.float32)}
            validator=Mock()
            modules={'openvino':SimpleNamespace(Core=lambda:core),'benchmark_siglip_max':SimpleNamespace(validate_export=validator)}
            config=SimpleNamespace(model_key='maximum-test',batch_size=1,cpu_threads=8)
            with patch.dict('sys.modules',modules),patch.object(processor,'ROOT',root):
                encoder=processor.SiglipEncoder(config,root,384,'GPU',dimension=1536,precision='FP32')
                vectors=encoder.encode([source])
                self.assertEqual(vectors.shape,(1,1536))
                validator.assert_called_once_with(root)
                self.assertEqual(core.compile_model.call_args.args[2]['INFERENCE_PRECISION_HINT'],'f32')
                np.testing.assert_allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-6)

    def test_recipe_preserves_legacy_key_and_tracks_preview_size(self):
        config=LibraryConfig(source_id='test',source_root=Path('source'),data_dir=Path('output'))
        self.assertTrue(config.model_key.endswith('|rgb-preview-v1:1600'))
        siglip=replace(config,embedding_recipe='siglip2-fixres224-bilinear-l2-v1')
        self.assertTrue(siglip.model_key.endswith('|siglip2-fixres224-bilinear-l2-v1:p1600'))
        self.assertNotEqual(siglip.model_key,replace(siglip,preview_size=1440).model_key)

    def test_missing_explicit_config_returns_before_model_access(self):
        with TemporaryDirectory() as temp, patch.object(processor,'choose') as model:
            self.assertEqual(processor.main(['--config',str(Path(temp)/'missing.json')]),3)
            model.assert_not_called()

    def test_unexpected_image_in_public_folder_is_rejected(self):
        from hashlib import sha256
        with TemporaryDirectory() as temp:
            root=Path(temp)
            sources=root/'sources'
            sources.mkdir()
            allowed=sources/'allowed.jpg'
            extra=sources/'not-authorized.jpg'
            Image.new('RGB',(20,20),'blue').save(allowed)
            Image.new('RGB',(20,20),'red').save(extra)
            manifest=root/'manifest.json'
            manifest.write_text(json.dumps([{'filename':'sources/allowed.jpg','sha256':sha256(allowed.read_bytes()).hexdigest()}]))
            with patch.object(processor,'SAMPLE_MANIFEST',manifest),patch.object(processor,'choose') as model:
                self.assertEqual(processor.main([]),3)
                model.assert_not_called()


if __name__ == '__main__':
    unittest.main()
