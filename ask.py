"""Ask the assistant one question:  python ask.py "How do I add a YouTube video?" """

import os
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import errors

from main import STORE_NAME
from pipeline.vector_store import VectorStore

# Free-tier models that support File Search. The next one is used if one is overloaded.
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
RETRY = {"attempts": 3, "initial_delay": 2, "http_status_codes": [500, 502, 503, 504]}
DEFAULT_QUESTION = "How do I add a YouTube video?"
SYSTEM_PROMPT = """\
You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""


def ask(client: genai.Client, store_name: str, question: str):
    """Return the model's response, trying each model until one is available."""
    for model in MODELS:
        try:
            return client.models.generate_content(
                model=model,
                contents=question,
                config={
                    "system_instruction": SYSTEM_PROMPT,
                    "tools": [{"file_search": {"file_search_store_names": [store_name]}}],
                },
            )
        except errors.ServerError as error:
            print(f"{model} is unavailable ({error.code})", file=sys.stderr)
    raise SystemExit("All models are busy. Please try again in a few minutes.")


def main() -> int:
    load_dotenv()
    api_key = os.getenv("API_KEY")
    if not api_key:
        print("API_KEY is not set. See .env.sample.", file=sys.stderr)
        return 1

    question = " ".join(sys.argv[1:]) or DEFAULT_QUESTION
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "retry_options": RETRY})
    store = VectorStore(client, STORE_NAME)
    response = ask(client, store.name, question)
    print(f"You: {question}\n\nOptiBot:\n{response.text}")

    # Show which documents were retrieved, to check the answer against them.
    grounding = response.candidates[0].grounding_metadata if response.candidates else None
    chunks = (grounding.grounding_chunks if grounding else None) or []
    titles = {c.retrieved_context.title for c in chunks if c.retrieved_context}
    print("\nRetrieved documents:", *sorted(filter(None, titles)), sep="\n- ")
    return 0


if __name__ == "__main__":
    sys.exit(main())