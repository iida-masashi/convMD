from unittest.mock import ANY, MagicMock, patch

from convmd.core.iiif import process_iiif_manifest


@patch("convmd.core.iiif.get_response")
@patch("convmd.core.iiif.download_image")
@patch("convmd.core.iiif.transcribe_image_with_gemini")
@patch.dict("os.environ", {"GEMINI_API_KEY": "fake_key"})
def test_process_iiif_manifest_success(mock_transcribe, mock_download, mock_get, tmp_path):
    # Setup mock HTTP response for manifest
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "sequences": [
            {"canvases": [{"images": [{"resource": {"@id": "http://example.com/img1.jpg"}}]}]}
        ]
    }
    mock_get.return_value = mock_response

    # Setup mock OCR
    mock_transcribe.return_value = "Mocked OCR text"

    image_dir = tmp_path / "images"
    manifest_url = "http://example.com/manifest.json"

    markdown_result = process_iiif_manifest(
        manifest_url, image_dir, ocr_prompt="Transcribe text", ocr_engine="gemini"
    )

    assert "![[images/page_0001.jpg]]" in markdown_result
    assert "> Mocked OCR text" in markdown_result

    mock_get.assert_called_once_with(manifest_url, timeout=60.0)
    mock_download.assert_called_once_with(
        "http://example.com/img1.jpg", image_dir / "page_0001.jpg", ANY
    )
    mock_transcribe.assert_called_once()


@patch("convmd.core.iiif.get_response")
@patch("convmd.core.iiif.download_image")
@patch("convmd.core.iiif.transcribe_image_with_gemini")
@patch.dict("os.environ", {"GEMINI_API_KEY": "fake_key"})
def test_process_iiif_manifest_skips_ocr_when_ocr_prompt_is_none(
    mock_transcribe, mock_download, mock_get, tmp_path
):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "sequences": [
            {"canvases": [{"images": [{"resource": {"@id": "http://example.com/img1.jpg"}}]}]}
        ]
    }
    mock_get.return_value = mock_response

    image_dir = tmp_path / "images"
    markdown_result = process_iiif_manifest(
        "http://example.com/manifest.json", image_dir, ocr_prompt=None
    )

    assert "![[images/page_0001.jpg]]" in markdown_result
    mock_download.assert_called_once()
    mock_transcribe.assert_not_called()


@patch("convmd.core.iiif.get_response")
def test_process_iiif_manifest_http_error(mock_get, tmp_path):
    # Setup mock HTTP exception
    mock_get.side_effect = Exception("Network Error")

    image_dir = tmp_path / "images"
    manifest_url = "http://example.com/manifest.json"

    markdown_result = process_iiif_manifest(manifest_url, image_dir)

    assert markdown_result == ""


@patch("convmd.core.iiif.get_response")
@patch("convmd.core.iiif.download_image")
@patch("convmd.core.iiif.transcribe_image_with_gemini")
@patch.dict("os.environ", {"GEMINI_API_KEY": "fake_key"})
def test_process_iiif_manifest_preserves_page_order_in_parallel(
    mock_transcribe, mock_download, mock_get, tmp_path
):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "sequences": [
            {
                "canvases": [
                    {"images": [{"resource": {"@id": "http://example.com/img1.jpg"}}]},
                    {"images": [{"resource": {"@id": "http://example.com/img2.jpg"}}]},
                    {"images": [{"resource": {"@id": "http://example.com/img3.jpg"}}]},
                ]
            }
        ]
    }
    mock_get.return_value = mock_response
    mock_transcribe.side_effect = lambda path, prompt=None: f"OCR for {path.name}"

    image_dir = tmp_path / "images"
    markdown_result = process_iiif_manifest(
        "http://example.com/manifest.json",
        image_dir,
        ocr_prompt="Transcribe text",
        max_workers=3, ocr_engine="gemini",
    )

    p1 = markdown_result.index("![[images/page_0001.jpg]]")
    p2 = markdown_result.index("![[images/page_0002.jpg]]")
    p3 = markdown_result.index("![[images/page_0003.jpg]]")
    assert p1 < p2 < p3
    assert "> OCR for page_0001.jpg" in markdown_result
    assert "> OCR for page_0002.jpg" in markdown_result
    assert "> OCR for page_0003.jpg" in markdown_result




@patch("convmd.core.iiif.get_response")
@patch("convmd.core.iiif.download_image")
@patch("convmd.core.honkoku.transcribe_image_honkoku", return_value="翻刻本文")
def test_process_iiif_manifest_honkoku(mock_honkoku, mock_download, mock_get, tmp_path):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "sequences": [
            {"canvases": [{"images": [{"resource": {"@id": "http://example.com/img1.jpg"}}]}]}
        ]
    }
    mock_get.return_value = mock_response

    image_dir = tmp_path / "images"
    markdown_result = process_iiif_manifest(
        "http://example.com/manifest.json",
        image_dir,
        ocr_prompt="Transcribe text",
        ocr_engine="honkoku",
    )

    assert "![[images/page_0001.jpg]]" in markdown_result
    assert "> 翻刻本文" in markdown_result
    mock_honkoku.assert_called_once_with(image_dir / "page_0001.jpg")
