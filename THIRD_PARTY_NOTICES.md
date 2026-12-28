# Third-Party Notices

ConvMD itself is MIT-licensed (see [LICENSE](LICENSE)). Optional OCR
engines and models are downloaded or installed separately and remain under
their own licenses. Attribution for the principal ones:

| Component | Use in ConvMD | License / terms |
|---|---|---|
| [NDLOCR-Lite](https://github.com/ndl-lab/ndlocr-lite) (National Diet Library) | Default local OCR for modern Japanese (`convmd-cli[ndlocr]`, `--ocr-engine ndlocr-lite`) | CC BY 4.0. When using the bundled trained model, the project also asks users to comply with the [DINOv3 license](https://ai.meta.com/resources/models-and-libraries/dino-downloads/) (the layout-model backbone is a distilled ViT-Tiny). Models (~157 MB) are downloaded and SHA-256 verified by ndlocr-lite on first OCR run. |
| [honkoku-ocr](https://github.com/ndl-lab/honkoku-ocr) / honkoku-ocr-py | Local kuzushiji OCR option (`convmd-cli[honkoku]`, `--ocr-engine honkoku`) | Model CC BY 4.0 (approx. 289 MB, downloaded on first use). See the upstream repository for code/model terms. |
| [NDL古典籍OCR-Lite](https://github.com/ndl-lab/ndlkotenocr-lite) | Local classical-Japanese OCR (`convmd-cli[ndl-koten]`, `--ocr-engine ndl-koten`) | CC BY 4.0. The upstream app and models (~77 MB) are downloaded on first use into `~/.cache/convmd/`. |
| [Kraken](https://github.com/mittagessen/kraken) | Local OCR for medieval Latin / Fraktur (`convmd-cli[kraken]`, `--ocr-engine kraken`) | Apache-2.0 (code). Recognition models (e.g. `catmus-medieval`, `german_print`, Zenodo-hosted models) carry their own licenses — check each model's record before redistribution or commercial use. Models are downloaded on first use only. |

Other runtime dependencies (trafilatura, MarkItDown, firecrawl-anydoc,
chromadb, etc.) are installed from PyPI under their respective licenses;
see each package's metadata. External services (Gemini, Parallel,
Firecrawl, xAI) are used only on explicit opt-in and are subject to their
providers' terms.
