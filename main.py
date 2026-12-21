"""Daily job: scrape the help center and upload only new or changed articles."""

import argparse
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from pipeline.scraper import save_articles, scrape
from pipeline.vector_store import VectorStore, sync

STORE_NAME = "support-articles"
ARTICLES_DIR = Path("articles")

log = logging.getLogger("pipeline.main")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="only process the first N articles")
    args = parser.parse_args()

    # Keep other libraries quiet, so the job log stays readable.
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pipeline").setLevel(logging.INFO)

    load_dotenv()
    api_key = os.getenv("API_KEY")
    if not api_key:
        log.error("API_KEY is not set. See .env.sample.")
        return 1

    articles = scrape(args.limit)
    save_articles(articles, ARTICLES_DIR)
    log.info("Scraped %d articles", len(articles))

    # File Search is documented under v1beta, while the SDK defaults to v1.
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 120_000})
    store = VectorStore(client, STORE_NAME)
    result = sync(articles, store, remove_missing=args.limit is None)

    log.info("Embedded %d files as about %d chunks", result.uploaded, result.chunks)
    log.info(
        "Done: added=%d updated=%d skipped=%d removed=%d failed=%d",
        result.added,
        result.updated,
        result.skipped,
        result.removed,
        result.failed,
    )
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
