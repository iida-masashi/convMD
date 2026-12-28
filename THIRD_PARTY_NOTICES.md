# Third-Party Notices

ConvMD itself is MIT-licensed (see [LICENSE](LICENSE)). Optional OCR
engines and models are downloaded or installed separately and remain under
their own licenses. Attribution for the principal ones:

| Component | Use in ConvMD | License / terms |
|---|---|---|
| [NDLOCR-Lite](https://github.com/ndl-lab/ndlocr-lite) (National Diet Library) | Default local OCR for modern Japanese (`convmd-cli[ndlocr]`, `--ocr-engine ndlocr-lite`) | CC BY 4.0. When using the bundled trained model, the project also asks users to comply with the [DINOv3 license](https://ai.meta.com/resources/models-and-libraries/dino-downloads/) (the layout-model backbone is a distilled ViT-Tiny). Models (~157 MB) are downloaded and SHA-256 verified by ndlocr-lite on first OCR run. |
| [honkoku-ocr](https://github.com/ndl-lab/honkoku-ocr) / honkoku-ocr-py | Local kuzushiji OCR option for PDFs, images, and IIIF canvases (`convmd-cli[honkoku]`, `--ocr-engine honkoku`) | Code MIT (honkoku-ocr-py package metadata). Model CC BY 4.0 (approx. 289 MB, downloaded on first use). See the upstream repository for details. |
| [NDL古典籍OCR-Lite](https://github.com/ndl-lab/ndlkotenocr-lite) | Local classical-Japanese OCR (`convmd-cli[ndl-koten]`, `--ocr-engine ndl-koten`) | CC BY 4.0. The upstream app and models (~77 MB) are downloaded on first use into `~/.cache/convmd/`. |
| [Kraken](https://github.com/mittagessen/kraken) | Local OCR for medieval Latin / Fraktur (`convmd-cli[kraken]`, `--ocr-engine kraken`) | Apache-2.0 (code, per package metadata). Recognition models are downloaded on first use only and carry their own licenses (below). |
| CATMuS Medieval 1.6.0 (`--ocr-model catmus-medieval`) | Kraken recognition model for medieval Latin-script manuscripts | CC BY 4.0. Zenodo record: [10.5281/zenodo.15030337](https://doi.org/10.5281/zenodo.15030337) (rightsList checked via DataCite, 2026-12-29). Attribution required on redistribution. |
| german_print (`--ocr-model german_print`) | Kraken recognition model for printed German/Latin incl. Fraktur (UB Mannheim) | CC0 1.0 Universal. Zenodo record: [10.5281/zenodo.10519596](https://doi.org/10.5281/zenodo.10519596) (rightsList checked via DataCite, 2026-12-29). |
| Other Kraken models (user-specified Zenodo DOI / `.mlmodel` path) | Optional recognition models chosen by the user | License not verified by ConvMD — check each model's record before redistribution or commercial use. |

Other runtime dependencies (trafilatura, MarkItDown, firecrawl-anydoc,
chromadb, etc.) are installed from PyPI under their respective licenses;
see each package's metadata. External services (Gemini, Parallel,
Firecrawl, xAI) are used only on explicit opt-in and are subject to their
providers' terms.
