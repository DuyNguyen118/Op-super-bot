"""Keep a Gemini File Search store in sync with the scraped articles.

The store itself remembers what was uploaded: every document carries its article ID
and a content hash as metadata. The job therefore needs no database or local state.
"""

import hashlib
import io
import logging
import math
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from google import genai
from google.genai import errors, types

from pipeline.scraper import Article

# Gemini counts "tokens" as words separated by whitespace, with a limit of 512 per chunk.
CHUNK_WORDS = 400
OVERLAP_WORDS = 60
# Repeating the URL more often than once per chunk lets nearly every chunk be cited.
WORDS_BETWEEN_URLS = 200

UPLOAD_WORKERS = 4
UPLOAD_ATTEMPTS = 5
UPLOAD_TIMEOUT_SECONDS = 300
MAX_FAILURES = 5
RETRYABLE_CODES = {429, 500, 502, 503, 504}

log = logging.getLogger(__name__)


class UploadError(RuntimeError):
    """Gemini accepted a file but could not index it."""


@dataclass(frozen=True)
class StoredDocument:
    name: str
    article_id: str
    content_hash: str
    failed: bool = False


@dataclass
class SyncResult:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    removed: int = 0
    failed: int = 0
    chunks: int = 0

    @property
    def uploaded(self) -> int:
        return self.added + self.updated


def prepare_for_upload(article: Article) -> str:
    """Return the text to embed: no image links or anchors, and a regularly repeated URL."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", lambda m: f"[Image: {m[1]}]" if m[1] else "", article.markdown)
    text = re.sub(r'<a id="[^"]*"></a>', "", text)

    blocks, words, in_code = [], 0, False
    url_line = f"Article URL: {article.url}"
    for block in re.split(r"\n\s*\n", text.strip()):
        block_words = len(block.split())
        if words and words + block_words >= WORDS_BETWEEN_URLS and not in_code:
            blocks.append(url_line)
            words = 0
        blocks.append(block)
        words += block_words
        if block.count("```") % 2:
            in_code = not in_code
    if len(text.split()) > CHUNK_WORDS:
        blocks.append(url_line)  # covers a short last chunk
    return "\n\n".join(blocks) + "\n"


def content_hash(text: str) -> str:
    """Hash the text and chunk settings, so changing either one triggers an upload."""
    return hashlib.sha256(f"{CHUNK_WORDS}/{OVERLAP_WORDS}\n{text}".encode()).hexdigest()


def estimate_chunks(text: str) -> int:
    """Gemini does not report chunk counts, so derive them from the chunk settings."""
    extra_words = max(0, len(text.split()) - CHUNK_WORDS)
    return 1 + math.ceil(extra_words / (CHUNK_WORDS - OVERLAP_WORDS))


class VectorStore:
    """The few File Search operations that the sync needs."""

    def __init__(self, client: genai.Client, display_name: str):
        self._client = client
        self._stores = client.file_search_stores
        self.name = self._find_or_create(display_name)

    def _find_or_create(self, display_name: str) -> str:
        for store in self._stores.list():
            if store.display_name == display_name:
                return store.name
        log.info("Creating store %r", display_name)
        return self._stores.create(config={"display_name": display_name}).name

    def list_documents(self) -> list[StoredDocument]:
        documents = []
        for document in self._stores.documents.list(parent=self.name, config={"page_size": 20}):
            metadata = {item.key: item.string_value for item in document.custom_metadata or []}
            documents.append(
                StoredDocument(
                    name=document.name,
                    article_id=metadata.get("article_id") or "",
                    content_hash=metadata.get("content_hash") or "",
                    failed=document.state == types.DocumentState.STATE_FAILED,
                )
            )
        return documents

    def upload(self, article: Article, text: str) -> None:
        """Upload one article, waiting longer after each temporary error."""
        for attempt in range(1, UPLOAD_ATTEMPTS + 1):
            try:
                return self._upload_once(article, text)
            except (errors.APIError, UploadError) as error:
                permanent = isinstance(error, errors.APIError) and error.code not in RETRYABLE_CODES
                if permanent or attempt == UPLOAD_ATTEMPTS:
                    raise
                delay = 5 * 2 ** (attempt - 1)
                log.warning("Retrying %s in %ds: %s", article.filename, delay, error)
                time.sleep(delay)

    def _upload_once(self, article: Article, text: str) -> None:
        operation = self._stores.upload_to_file_search_store(
            file_search_store_name=self.name,
            file=io.BytesIO(text.encode()),
            config={
                "display_name": article.filename,
                "mime_type": "text/markdown",
                "custom_metadata": [
                    {"key": "article_id", "string_value": str(article.id)},
                    {"key": "content_hash", "string_value": content_hash(text)},
                ],
                "chunking_config": {
                    "white_space_config": {
                        "max_tokens_per_chunk": CHUNK_WORDS,
                        "max_overlap_tokens": OVERLAP_WORDS,
                    }
                },
            },
        )
        deadline = time.monotonic() + UPLOAD_TIMEOUT_SECONDS
        while not operation.done:
            if time.monotonic() > deadline:
                raise UploadError("Indexing timed out")
            time.sleep(2)
            operation = self._client.operations.get(operation)
        if operation.error:
            raise UploadError(f"Indexing failed: {operation.error}")

    def delete(self, document: StoredDocument) -> None:
        self._stores.documents.delete(name=document.name, config={"force": True})


def sync(articles: list[Article], store: VectorStore, remove_missing: bool = True) -> SyncResult:
    """Upload new and changed articles only, and drop outdated documents."""
    result = SyncResult()
    stored = defaultdict(list)
    for document in store.list_documents():
        stored[document.article_id].append(document)

    changed = []
    for article in articles:
        text = prepare_for_upload(article)
        old = stored.pop(str(article.id), [])
        current = [d for d in old if d.content_hash == content_hash(text) and not d.failed]
        if current:
            result.skipped += 1
            for document in old:
                if document != current[0]:  # left over from an interrupted run
                    store.delete(document)
        else:
            changed.append((article, text, old))

    _upload_changed(changed, store, result)

    if remove_missing:
        for documents in stored.values():
            for document in documents:
                store.delete(document)
            result.removed += 1
    return result


def _upload_changed(changed: list, store: VectorStore, result: SyncResult) -> None:
    def replace(article, text, old):
        # Upload first, so the article never disappears from the store.
        store.upload(article, text)
        for document in old:
            store.delete(document)

    with ThreadPoolExecutor(UPLOAD_WORKERS) as pool:
        futures = {pool.submit(replace, *item): item for item in changed}
        for done, future in enumerate(as_completed(futures), start=1):
            article, text, old = futures[future]
            try:
                future.result()
            except Exception as error:
                result.failed += 1
                log.error("Could not sync %s: %s", article.filename, error)
                if result.failed >= MAX_FAILURES:
                    # Probably a quota or outage. The next run continues from here.
                    pool.shutdown(wait=False, cancel_futures=True)
                    log.error("Stopping early after %d failures", result.failed)
                    break
                continue
            if old:
                result.updated += 1
            else:
                result.added += 1
            result.chunks += estimate_chunks(text)
            if done % 25 == 0:
                log.info("Processed %d of %d changed articles", done, len(changed))
