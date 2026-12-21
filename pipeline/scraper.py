"""Download every public help-center article and save it as Markdown.

Run on its own with:  python -m pipeline.scraper [--limit N] [--out DIR]
"""

import argparse
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pipeline.html_to_markdown import html_to_markdown

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json"
PAGE_SIZE = 100
TIMEOUT_SECONDS = 30

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    url: str
    markdown: str

    @property
    def filename(self) -> str:
        """The URL slug. It starts with the article ID, so it is always unique."""
        return self.url.rstrip("/").rsplit("/", 1)[-1].lower() + ".md"


def make_session() -> requests.Session:
    retry = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_articles(session: requests.Session, limit: int | None = None) -> list[dict]:
    """Return raw articles from the Zendesk API, following its pagination."""
    articles: dict[int, dict] = {}
    url, params = API_URL, {"per_page": PAGE_SIZE}
    expected = 0
    while url:
        response = session.get(url, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        page = response.json()
        expected = page["count"]
        articles.update((article["id"], article) for article in page["articles"])
        if limit and len(articles) >= limit:
            return list(articles.values())[:limit]
        url, params = page["next_page"], None  # next_page already has the parameters

    # A partial list must not look like articles were deleted.
    if len(articles) < expected:
        raise RuntimeError(f"Expected {expected} articles but received {len(articles)}")
    return list(articles.values())


def to_article(raw: dict) -> Article:
    title = " ".join(raw["title"].split())
    url = raw["html_url"]
    body = html_to_markdown(raw["body"] or "")
    markdown = f"# {title}\n\nArticle URL: {url}\n\n{body}\n"
    return Article(id=raw["id"], title=title, url=url, markdown=markdown)


def scrape(limit: int | None = None) -> list[Article]:
    with make_session() as session:
        raw_articles = fetch_articles(session, limit)
    published = [raw for raw in raw_articles if not raw.get("draft") and raw.get("body")]
    return [to_article(raw) for raw in published]


def save_articles(articles: list[Article], out_dir: Path) -> None:
    """Write one file per article, replacing files left by an older title."""
    out_dir.mkdir(parents=True, exist_ok=True)
    current = {str(article.id): article.filename for article in articles}
    for path in out_dir.glob("*.md"):
        match = re.match(r"(\d+)-", path.name)
        if match and current.get(match[1], path.name) != path.name:
            path.unlink()
    for article in articles:
        path = out_dir / article.filename
        path.write_text(article.markdown, encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, help="only fetch the first N articles")
    parser.add_argument("--out", type=Path, default=Path("articles"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    articles = scrape(args.limit)
    save_articles(articles, args.out)
    log.info("Saved %d articles to %s", len(articles), args.out)


if __name__ == "__main__":
    main()