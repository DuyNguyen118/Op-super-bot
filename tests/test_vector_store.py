import pytest

from pipeline import vector_store
from pipeline.scraper import Article
from pipeline.vector_store import (
    StoredDocument,
    SyncResult,
    content_hash,
    estimate_chunks,
    prepare_for_upload,
    sync,
)


def make_article(id_, body="Hello"):
    url = f"https://h.example/articles/{id_}-Title"
    return Article(id=id_, title="Title", url=url, markdown=f"# Title\n\nArticle URL: {url}\n\n{body}\n")


def stored(article, name="doc", **changes):
    fields = {"content_hash": content_hash(prepare_for_upload(article)), **changes}
    return StoredDocument(name=name, article_id=str(article.id), **fields)


class FakeStore:
    def __init__(self, *documents, failing=()):
        self.documents = list(documents)
        self.failing = failing
        self.events = []

    def list_documents(self):
        return self.documents

    def upload(self, article, text):
        if article.id in self.failing:
            raise RuntimeError("quota")
        self.events.append(("upload", article.id))

    def delete(self, document):
        self.events.append(("delete", document.name))


def test_new_article_is_added():
    store = FakeStore()
    assert sync([make_article(1)], store) == SyncResult(added=1, chunks=1)
    assert store.events == [("upload", 1)]


def test_unchanged_article_is_skipped():
    article = make_article(1)
    store = FakeStore(stored(article))
    assert sync([article], store) == SyncResult(skipped=1)
    assert store.events == []


def test_changed_article_is_uploaded_before_the_old_version_is_deleted():
    store = FakeStore(stored(make_article(1, "Old"), name="old"))
    assert sync([make_article(1, "New")], store) == SyncResult(updated=1, chunks=1)
    assert store.events == [("upload", 1), ("delete", "old")]


def test_document_that_failed_indexing_is_uploaded_again():
    article = make_article(1)
    store = FakeStore(stored(article, name="broken", failed=True))
    assert sync([article], store).updated == 1
    assert store.events == [("upload", 1), ("delete", "broken")]


def test_duplicate_documents_are_cleaned_up():
    article = make_article(1)
    store = FakeStore(stored(article, name="a"), stored(article, name="b"))
    assert sync([article], store).skipped == 1
    assert store.events == [("delete", "b")]


@pytest.mark.parametrize("remove_missing, removed", [(True, 1), (False, 0)])
def test_missing_article_is_removed_only_on_a_full_run(remove_missing, removed):
    store = FakeStore(stored(make_article(1), name="gone"))
    assert sync([], store, remove_missing).removed == removed
    assert store.events == [("delete", "gone")] * removed


def test_failed_upload_keeps_the_old_version():
    store = FakeStore(stored(make_article(1, "Old")), failing={1})
    result = sync([make_article(1, "New"), make_article(2)], store)
    assert (result.failed, result.added, result.updated) == (1, 1, 0)
    assert store.events == [("upload", 2)]


def test_sync_stops_after_too_many_failures():
    articles = [make_article(i) for i in range(50)]
    result = sync(articles, FakeStore(failing=set(range(50))))
    assert result.failed == vector_store.MAX_FAILURES


def test_upload_text_drops_image_links_and_anchors():
    article = make_article(1, '<a id="x"></a>\n\n![A button](https://h.example/1.png)\n\n![](https://h.example/2.png)')
    text = prepare_for_upload(article)
    assert "[Image: A button]" in text
    assert ".png" not in text and "<a id" not in text


def test_every_chunk_of_a_long_article_contains_the_url():
    article = make_article(1, "\n\n".join(["word " * 90] * 20))
    words = prepare_for_upload(article).split()
    step = vector_store.CHUNK_WORDS - vector_store.OVERLAP_WORDS
    chunks = [words[i : i + vector_store.CHUNK_WORDS] for i in range(0, len(words), step)]
    assert len(chunks) > 3
    assert all(article.url in chunk for chunk in chunks)


def test_url_is_never_inserted_inside_a_code_block():
    paragraph = "word " * 150
    article = make_article(1, f"```\n{paragraph}\n\n{paragraph}\n\n{paragraph}\n```\n\n{paragraph}")
    code = prepare_for_upload(article).split("```")[1]
    assert "Article URL" not in code


@pytest.mark.parametrize("words, chunks", [(1, 1), (400, 1), (401, 2), (740, 2), (741, 3)])
def test_chunk_estimate(words, chunks):
    assert estimate_chunks("word " * words) == chunks
