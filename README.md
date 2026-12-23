# Op-super-bot

A small support bot. A daily job scrapes a help center to Markdown and syncs new or changed articles to a Gemini File Search store. The assistant answers only from those articles and cites them.

**Daily job logs:** [latest run](https://github.com/DuyNguyen118/Op-super-bot/blob/job-logs/latest.log) · [all logs](https://github.com/DuyNguyen118/Op-super-bot/tree/job-logs) · [GitHub Actions runs](https://github.com/DuyNguyen118/Op-super-bot/actions/workflows/daily-job.yml)

## Setup

Requires Python 3.11+ and a free Gemini API key from [AI Studio](https://aistudio.google.com).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements-dev.txt
cp .env.sample .env              # then set API_KEY to your Gemini key
```

## Run locally

```bash
python main.py --limit 5         # try 5 articles; leave out --limit to sync all
python ask.py "How do I add a YouTube video?"
python -m pytest

docker build -t main.py .
docker run -e API_KEY=... main.py
```

## How it works

- **Scrape** (`pipeline/scraper.py`, `pipeline/html_to_markdown.py`): reads every article from the Zendesk API and saves it as `articles/<slug>.md`. Headings, code blocks, tables and links are kept. "Related Articles" lists (navigation) and the closing promotional sentence (advert) are removed.
- **Sync** (`pipeline/vector_store.py`): each stored document carries its article ID and a content hash. The job compares hashes, uploads only the difference, and logs `added`, `updated` and `skipped`. The store holds this state, so no database is needed.
- **Chunking:** 400 words with a 60-word overlap, which is below Gemini's 512-word limit and keeps steps that cross a boundary. `Article URL:` is repeated about every 200 words, so nearly every chunk can be cited. I found no chunk count in the API, so the logged number is calculated from these settings.
- **Schedule:** GitHub Actions builds the Docker image and runs it every day at 03:23 UTC. I chose it because it is free and its logs are public.

## Results

| Run | added | updated | skipped | failed |
|---|---|---|---|---|
| First full load (399 articles, about 1,144 chunks) | 399 | 0 | 0 | 0 |
| No changes | 0 | 0 | 399 | 0 |
| After removing the advert from 110 articles | 0 | 110 | 289 | 0 |

The first load ran as a 5-article test and then the remaining 394.

## Sample answer

![The assistant answers "How do I add a YouTube video?" and cites the article](images/answer.png)

## Sample unrelated question

![The assistant declines "What is the capital of VietNam" because the docs do not cover it](images/unrelated-question.png)

## Trade-offs and what I cut

- **Gemini instead of OpenAI:** I had no OpenAI credit, and Gemini's free tier covers File Search.
- **Tested through the API, not AI Studio:** AI Studio's Tools menu had no File Search option, so `ask.py` asks the questions with the required system prompt, word for word.
- **Busy models:** the free models sometimes return 503, so `ask.py` falls back to the next one. The lighter model does not always write the `Article URL:` line.
- **Schedule timing:** GitHub may start scheduled runs late. The job can also be started with the **Run workflow** button.
