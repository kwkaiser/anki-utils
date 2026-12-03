import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

API_URL = "https://openrouter.ai/api/v1/chat/completions"
API_KEY_ENV = "OPENROUTER_API_KEY"

SYSTEM_PROMPT = """You write practice problems for spaced-repetition flashcards.

You are given a subject and an example problem. Write one new problem that exercises the same \
concept and difficulty as the example, but with different specifics so it cannot be answered \
from memory of the example. Then write a concise, correct answer that shows the key steps.

Respond with only a JSON object of the form {"problem": "...", "answer": "..."}.
Format both fields with a small subset of Markdown: wrap identifiers, literal values, numbers \
from examples, arrays and short expressions in `backticks`; put multi-line code in fenced \
blocks (```python ... ```); use **bold** for short labels. Do not use headings, tables or \
links. Use \\( ... \\) for inline math and \\[ ... \\] for display math."""


class GenerationError(Exception):
    pass


@dataclass
class Generated:
    problem: str
    answer: str


def generate(subject: str, example: str, model: str, timeout: float) -> Generated:
    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        raise GenerationError(f"{API_KEY_ENV} is not set. Launch Anki with `sanki`.")

    body = {
        "model": model,
        "temperature": 1.0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Subject: {subject}\n\nExample:\n{example}"},
        ],
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "Anki Dynamic LLM",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        raise GenerationError(f"OpenRouter returned HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise GenerationError(f"Could not reach OpenRouter: {e}") from e

    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise GenerationError(f"Unexpected OpenRouter response: {payload}") from e

    return parse_content(content)


def parse_content(content: str) -> Generated:
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise GenerationError(f"Model did not return JSON: {content}")
    try:
        data = json.loads(match.group(0))
        return Generated(problem=str(data["problem"]), answer=str(data["answer"]))
    except (json.JSONDecodeError, KeyError) as e:
        raise GenerationError(f"Could not parse model output: {content}") from e
