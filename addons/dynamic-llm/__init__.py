import json
import re
import threading
from dataclasses import asdict, dataclass
from typing import Any

from anki.cards import Card
from anki.notes import Note
from anki.utils import strip_html
from aqt import gui_hooks, mw

from .notetype import (
    ANSWER_ID,
    FIELD_EXAMPLE,
    FIELD_MODEL,
    FIELD_SUBJECT,
    PROBLEM_ID,
    ensure_notetype,
    is_dynamic_llm,
)
from .openrouter import GenerationError, generate

MESSAGE_PREFIX = "dynamic-llm:"
MAX_ENTRIES = 50

POLL_SCRIPT = """<script>
(() => {
  const cardId = __CARD_ID__;
  const side = __SIDE__;
  const problemEl = document.getElementById(__PROBLEM_ID__);
  const answerEl = document.getElementById(__ANSWER_ID__);
  if (!problemEl) return;
  problemEl.textContent = "Generating…";
  if (answerEl) answerEl.textContent = "";
  clearInterval(window.dynamicLlmTimer);

  const render = (r) => {
    if (r.status === "error") {
      problemEl.classList.add("dynamic-llm-error");
      problemEl.textContent = r.error;
      return;
    }
    problemEl.textContent = r.problem;
    const els = [problemEl];
    if (side === "answer" && answerEl) {
      answerEl.textContent = r.answer;
      els.push(answerEl);
    }
    window.MathJax?.typesetPromise?.(els);
  };

  const poll = () => {
    if (!problemEl.isConnected) {
      clearInterval(window.dynamicLlmTimer);
      return;
    }
    pycmd(__MESSAGE_PREFIX__ + cardId, (r) => {
      if (!problemEl.isConnected || r.status === "pending") return;
      clearInterval(window.dynamicLlmTimer);
      render(r);
    });
  };

  window.dynamicLlmTimer = setInterval(poll, 300);
  poll();
})();
</script>"""

LAYOUT_SCRIPT = """<script>
(() => {
  const problemEl = document.getElementById(__PROBLEM_ID__);
  if (problemEl) problemEl.textContent = "Problem is generated when the card is shown.";
  const answerEl = document.getElementById(__ANSWER_ID__);
  if (answerEl) answerEl.textContent = "Answer is generated when the card is shown.";
})();
</script>"""


@dataclass
class Entry:
    status: str = "pending"
    problem: str = ""
    answer: str = ""
    error: str = ""


_entries: dict[int, Entry] = {}
_lock = threading.Lock()


def _render_script(template: str, **values: Any) -> str:
    script = template
    for key, value in values.items():
        script = script.replace(f"__{key.upper()}__", json.dumps(value))
    return script


def _field_text(note: Note, field: str) -> str:
    html = re.sub(r"(?i)<br\s*/?>|</div>|</p>", "\n", note[field])
    return strip_html(html).strip()


def _config() -> dict:
    return mw.addonManager.getConfig(__name__) or {}


def _start_generation(card: Card) -> None:
    note = card.note()
    config = _config()
    subject = _field_text(note, FIELD_SUBJECT)
    example = _field_text(note, FIELD_EXAMPLE)
    model = _field_text(note, FIELD_MODEL) or config.get("default_model", "")
    timeout = float(config.get("timeout_seconds", 60))

    entry = Entry()
    with _lock:
        _entries.pop(card.id, None)
        _entries[card.id] = entry
        while len(_entries) > MAX_ENTRIES:
            _entries.pop(next(iter(_entries)))

    def run() -> None:
        try:
            result = generate(subject, example, model, timeout)
            update = {"status": "done", "problem": result.problem, "answer": result.answer}
        except GenerationError as e:
            update = {"status": "error", "error": str(e)}
        except Exception as e:
            update = {"status": "error", "error": f"Unexpected error: {e!r}"}
        with _lock:
            for key, value in update.items():
                setattr(entry, key, value)

    threading.Thread(target=run, daemon=True).start()


def on_card_will_show(text: str, card: Card, kind: str) -> str:
    if not is_dynamic_llm(card.note_type()):
        return text

    ids = {"problem_id": PROBLEM_ID, "answer_id": ANSWER_ID}
    if kind.startswith("clayout"):
        return text + _render_script(LAYOUT_SCRIPT, **ids)

    side = "question" if kind.endswith("Question") else "answer"
    with _lock:
        has_entry = card.id in _entries
    if side == "question" or not has_entry:
        _start_generation(card)

    return text + _render_script(
        POLL_SCRIPT,
        card_id=card.id,
        side=side,
        message_prefix=MESSAGE_PREFIX,
        **ids,
    )


def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(MESSAGE_PREFIX):
        return handled

    card_id = int(message[len(MESSAGE_PREFIX):])
    with _lock:
        entry = _entries.get(card_id)
        if entry is None:
            return (True, asdict(Entry(status="error", error="No generation found for this card.")))
        return (True, asdict(entry))


def on_profile_did_open() -> None:
    ensure_notetype(mw.col)


gui_hooks.profile_did_open.append(on_profile_did_open)
gui_hooks.card_will_show.append(on_card_will_show)
gui_hooks.webview_did_receive_js_message.append(on_js_message)
