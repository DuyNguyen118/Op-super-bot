import pytest

from pipeline.scraper import fetch_articles, save_articles, to_article


def raw(id_, title="My Title"):
    slug = f"{id_}-{title.replace(' ', '-')}"
    return {"id": id_, "title": title, "html_url": f"https://h.example/articles/{slug}", "body": "<p>Hi</p>"}


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, *pages):
        self.pages = list(pages)

    def get(self, url, **kwargs):
        return FakeResponse(self.pages.pop(0))


def test_follows_pagination():
    session = FakeSession(
        {"count": 2, "articles": [raw(1)], "next_page": "https://h.example/2"},
        {"count": 2, "articles": [raw(2)], "next_page": None},
    )
    assert [a["id"] for a in fetch_articles(session)] == [1, 2]


def test_limit_stops_early():
    session = FakeSession({"count": 9, "articles": [raw(1), raw(2)], "next_page": "https://h.example/2"})
    assert len(fetch_articles(session, limit=1)) == 1


def test_incomplete_result_is_an_error():
    session = FakeSession({"count": 2, "articles": [raw(1)], "next_page": None})
    with pytest.raises(RuntimeError, match="Expected 2"):
        fetch_articles(session)


def test_article_has_title_url_and_slug_filename():
    article = to_article(raw(1))
    assert article.filename == "1-my-title.md"
    assert article.markdown == "# My Title\n\nArticle URL: https://h.example/articles/1-My-Title\n\nHi\n"


def test_renamed_article_replaces_only_its_old_file(tmp_path):
    save_articles([to_article(raw(1, "Old")), to_article(raw(2))], tmp_path)
    (tmp_path / "notes.md").write_text("mine")
    save_articles([to_article(raw(1, "New"))], tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"1-new.md", "2-my-title.md", "notes.md"}
