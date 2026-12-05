import html
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anki.cards import Card
from anki.notes import Note
from anki.utils import strip_html
from aqt import gui_hooks, mw
from aqt.utils import tooltip
from aqt.webview import AnkiWebView

from .notetype import (
    ANSWER_ID,
    FIELD_EXAMPLE,
    FIELD_MODEL,
    FIELD_PROBLEM,
    FIELD_STUB,
    FIELD_SUBJECT,
    FIELD_TESTS,
    FIELD_TITLE,
    PROBLEM_ID,
    ensure_notetype,
    is_dynamic_llm,
    is_leetcode,
)
from .leetcode import (
    LeetcodeProblem,
    WorkspaceError,
    open_in_herdr,
    trust_claude_directory,
    write_workspace,
)
from .openrouter import GenerationError, generate

MESSAGE_PREFIX = "dynamic-llm:"
MAX_ENTRIES = 50
DEFAULT_WORKSPACE_DIR = "/tmp/lc-practice"
DEFAULT_GRADER_COMMAND = "ccpm"
DEFAULT_CLAUDE_CONFIG_DIR = "~/.claude-personal"
DEFAULT_EDITOR_COMMAND = "nvim"
DEFAULT_TEST_COMMAND = "ls *.py | entr -cc uvx --with pytest-timeout pytest --timeout=5 -q --no-header --tb=short -p no:cacheprovider test_solution.py"

CARD_SCRIPT = r"""<script>
(() => {
  const cardId = __CARD_ID__;
  const side = __SIDE__;
  const problemEl = document.getElementById(__PROBLEM_ID__);
  const answerEl = document.getElementById(__ANSWER_ID__);
  if (!problemEl) return;
  problemEl.textContent = "Generating…";
  if (answerEl) answerEl.textContent = "";

  const escapeHtml = (s) =>
    s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  const renderInline = (s) =>
    s
      .split(/(`[^`\n]+`)/)
      .map((part, i) =>
        i % 2
          ? `<code>${escapeHtml(part.slice(1, -1))}</code>`
          : escapeHtml(part).replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>"),
      )
      .join("");

  const renderMarkdown = (s) => {
    const parts = s.split(/```[^\n]*\n([\s\S]*?)\n?```/);
    return parts
      .map((part, i) => {
        if (i % 2) return `<pre><code>${escapeHtml(part)}</code></pre>`;
        let text = part;
        if (i > 0) text = text.replace(/^\n/, "");
        if (i < parts.length - 1) text = text.replace(/\n$/, "");
        return renderInline(text);
      })
      .join("");
  };

  window.dynamicLlmRender = (id, r) => {
    if (id !== cardId || !problemEl.isConnected) return;
    if (r.status === "error") {
      problemEl.classList.add("dynamic-llm-error");
      problemEl.textContent = r.error;
      return;
    }
    problemEl.innerHTML = renderMarkdown(r.problem);
    const els = [problemEl];
    if (side === "answer" && answerEl) {
      answerEl.innerHTML = renderMarkdown(r.answer);
      els.push(answerEl);
    }
    window.MathJax?.typesetPromise?.(els);
  };

  pycmd(__MESSAGE_PREFIX__ + cardId);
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
    card_id: int
    status: str = "pending"
    problem: str = ""
    answer: str = ""
    error: str = ""
    subscribers: list[AnkiWebView] = field(default_factory=list)

    def payload(self) -> dict[str, str]:
        return {
            "status": self.status,
            "problem": self.problem,
            "answer": self.answer,
            "error": self.error,
        }


_entries: dict[int, Entry] = {}
_lock = threading.Lock()
_last_workspace_card: int | None = None


def _render_script(template: str, **values: Any) -> str:
    script = template
    for key, value in values.items():
        script = script.replace(f"__{key.upper()}__", json.dumps(value))
    return script


def _field_text(note: Note, field_name: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>|</div>|</p>", "\n", note[field_name])
    return strip_html(text).strip()


def _code_text(value: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>|</div>", "\n", value)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).replace("\xa0", " ").strip("\n")


def _plain_text(value: str) -> str:
    text = re.sub(r"(?i)</p>|</pre>|</ul>|</ol>", "\n\n", value)
    text = re.sub(r"(?i)</li>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    return re.sub(r"\n{3,}", "\n\n", _code_text(text)).strip()


def _config() -> dict:
    return mw.addonManager.getConfig(__name__) or {}


def _push(entry: Entry) -> None:
    with _lock:
        if entry.status == "pending":
            return
        payload = entry.payload()
        subscribers = list(entry.subscribers)
        entry.subscribers.clear()

    script = f"window.dynamicLlmRender?.({json.dumps(entry.card_id)}, {json.dumps(payload)});"
    for web in subscribers:
        try:
            web.eval(script)
        except RuntimeError:
            pass


def _open_workspace(problem: LeetcodeProblem, config: dict) -> None:
    root = Path(config.get("workspace_dir", DEFAULT_WORKSPACE_DIR)).expanduser()
    try:
        directory = write_workspace(root, problem)
    except OSError as e:
        raise WorkspaceError(f"Could not write workspace files: {e}") from e
    claude_config_dir = config.get("claude_config_dir", DEFAULT_CLAUDE_CONFIG_DIR)
    if claude_config_dir:
        trust_claude_directory(Path(claude_config_dir).expanduser(), root)
    open_in_herdr(
        config.get("herdr_command", "herdr"),
        directory,
        problem.title,
        config.get("grader_command", DEFAULT_GRADER_COMMAND),
        config.get("editor_command", DEFAULT_EDITOR_COMMAND),
        config.get("test_command", DEFAULT_TEST_COMMAND),
    )


def _start_workspace(card: Card) -> None:
    global _last_workspace_card
    if card.id == _last_workspace_card:
        return
    _last_workspace_card = card.id

    note = card.note()
    problem = LeetcodeProblem(
        title=_plain_text(note[FIELD_TITLE]),
        problem=_plain_text(note[FIELD_PROBLEM]),
        stub=_code_text(note[FIELD_STUB]),
        tests=_code_text(note[FIELD_TESTS]),
    )
    config = _config()

    def run() -> None:
        try:
            _open_workspace(problem, config)
        except Exception as e:
            message = str(e) if isinstance(e, WorkspaceError) else f"Unexpected error: {e!r}"
            mw.taskman.run_on_main(lambda: tooltip(f"LeetCode workspace: {message}", period=8000))

    threading.Thread(target=run, daemon=True).start()


def _start_generation(card: Card) -> None:
    note = card.note()
    config = _config()
    subject = _field_text(note, FIELD_SUBJECT)
    example = _field_text(note, FIELD_EXAMPLE)
    model = _field_text(note, FIELD_MODEL) or config.get("default_model", "")
    timeout = float(config.get("timeout_seconds", 60))

    entry = Entry(card_id=card.id)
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
        mw.taskman.run_on_main(lambda: _push(entry))

    threading.Thread(target=run, daemon=True).start()


def _webview_for(context: Any) -> AnkiWebView | None:
    for attr in ("web", "_web"):
        web = getattr(context, attr, None)
        if isinstance(web, AnkiWebView):
            return web
    return None


def on_card_will_show(text: str, card: Card, kind: str) -> str:
    notetype = card.note_type()
    if is_leetcode(notetype):
        if kind == "reviewQuestion":
            _start_workspace(card)
        return text
    if not is_dynamic_llm(notetype):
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
        CARD_SCRIPT,
        card_id=card.id,
        side=side,
        message_prefix=MESSAGE_PREFIX,
        **ids,
    )


def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(MESSAGE_PREFIX):
        return handled

    try:
        card_id = int(message[len(MESSAGE_PREFIX):])
        web = _webview_for(context)
        with _lock:
            entry = _entries.get(card_id)
            if entry is None or web is None:
                return (True, None)
            entry.subscribers.append(web)
        _push(entry)
    except Exception as e:
        print(f"dynamic-llm: failed to handle {message!r}: {e!r}")
    return (True, None)


def on_profile_did_open() -> None:
    ensure_notetype(mw.col)


gui_hooks.profile_did_open.append(on_profile_did_open)
gui_hooks.card_will_show.append(on_card_will_show)
gui_hooks.webview_did_receive_js_message.append(on_js_message)
