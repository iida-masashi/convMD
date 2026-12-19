import asyncio
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


async def _upload(notebook_id: str, file_path: Path) -> str:
    """Upload ``file_path`` as a file source and return the new source id."""
    from notebooklm import NotebookLMClient  # type: ignore[import-not-found]

    # from_storage() loads the login saved by `notebooklm login`.
    async with NotebookLMClient.from_storage() as client:
        source = await client.sources.add_file(notebook_id, file_path)
    return str(source.id)


def upload_to_notebooklm(notebook_id: str, file_path: Path) -> None:
    """
    notebooklm-pyを利用して指定されたMarkdownファイルをNotebookLMにアップロードする。
    """
    try:
        import notebooklm  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        logger.error(
            "notebooklm-py is not installed. Please install it using 'uv add notebooklm-py'"
        )
        return

    try:
        # ※事前の認証が必要です: `notebooklm login`
        logger.info(f"Uploading {file_path.name} to NotebookLM (Notebook ID: {notebook_id})...")
        source_id = asyncio.run(_upload(notebook_id, file_path))
        logger.info(f"Successfully uploaded to NotebookLM. Source ID: {source_id}")
    except Exception as e:
        logger.error(f"Failed to upload to NotebookLM: {e}")
        logger.error(
            "Please ensure you have authenticated by running: notebooklm login"
        )
