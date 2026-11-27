import os


class ClipEncoder:
    """Local CLIP inference. Only model weights are downloaded, never photos."""
    def __init__(self, config):
        self.config = config
        self.model_key = config.model_key
        self._model = None

    def _load(self):
        if self._model is None:
            os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
            os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
            os.environ.setdefault('HF_ENDPOINT', self.config.model_download_endpoint)
            os.environ.setdefault('HF_HUB_ETAG_TIMEOUT', '60')
            os.environ.setdefault('HF_HUB_DOWNLOAD_TIMEOUT', '120')
            import torch
            from sentence_transformers import SentenceTransformer
            torch.set_num_threads(self.config.cpu_threads)
            snapshot = (self.config.data_dir / 'models' /
                        ('models--' + self.config.model_name.replace('/', '--')) /
                        'snapshots' / self.config.model_revision)
            required = ['modules.json', 'config_sentence_transformers.json',
                        '0_CLIPModel/config.json', '0_CLIPModel/pytorch_model.bin',
                        '0_CLIPModel/preprocessor_config.json', '0_CLIPModel/merges.txt',
                        '0_CLIPModel/vocab.json', '0_CLIPModel/tokenizer_config.json',
                        '0_CLIPModel/special_tokens_map.json']
            cached = all((snapshot / name).is_file() for name in required)
            self._model = SentenceTransformer(
                self.config.model_name, revision=self.config.model_revision,
                device='cpu', cache_folder=str(self.config.data_dir / 'models'),
                local_files_only=self.config.offline or cached,
                trust_remote_code=False,
            )
        return self._model

    def encode(self, paths):
        from PIL import Image
        images = []
        try:
            for path in paths:
                with Image.open(path) as image:
                    images.append(image.convert('RGB'))
            return self._load().encode(images, batch_size=self.config.batch_size,
                                      normalize_embeddings=True, convert_to_numpy=True,
                                      show_progress_bar=False)
        finally:
            for image in images:
                image.close()
