import json
import random
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anki.cards import Card
from anki.notes import Note
from anki.utils import strip_html
from aqt import gui_hooks, mw
from aqt.webview import AnkiWebView

from .notetype import (
    ANSWER_ID,
    FIELD_EXAMPLE,
    FIELD_MODEL,
    FIELD_PROBLEMS,
    FIELD_SUBJECT,
    PROBLEM_ID,
    ensure_notetype,
    is_dynamic_llm,
    is_leetcode,
)
from .leetcode import generate_leetcode, open_in_herdr, trust_claude_directory, write_workspace
from .openrouter import GenerationError, generate

MESSAGE_PREFIX = "dynamic-llm:"
MAX_ENTRIES = 50
DEFAULT_WORKSPACE_DIR = "/tmp/lc-practice"
DEFAULT_GRADER_COMMAND = "ccpm"
DEFAULT_CLAUDE_CONFIG_DIR = "~/.claude-personal"
DEFAULT_EDITOR_COMMAND = "nvim"
DEFAULT_TEST_COMMAND = "ls *.py | entr -cc uvx pytest -q --no-header --tb=short -p no:cacheprovider test_solution.py"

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


def _render_script(template: str, **values: Any) -> str:
    script = template
    for key, value in values.items():
        script = script.replace(f"__{key.upper()}__", json.dumps(value))
    return script


def _field_text(note: Note, field_name: str) -> str:
    html = re.sub(r"(?i)<br\s*/?>|</div>|</p>", "\n", note[field_name])
    return strip_html(html).strip()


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


def _generate_dynamic(subject: str, example: str, model: str, timeout: float) -> dict[str, str]:
    result = generate(subject, example, model, timeout)
    return {"problem": result.problem, "answer": result.answer}


def _choose_problem(note: Note) -> str:
    if FIELD_PROBLEMS not in note:
        return ""
    lines = (line.strip().lstrip("-*").strip() for line in _field_text(note, FIELD_PROBLEMS).splitlines())
    problems = [line for line in lines if line]
    return random.choice(problems) if problems else ""


def _generate_leetcode(
    subject: str,
    example: str,
    problem: str,
    model: str,
    timeout: float,
    config: dict,
    open_workspace: bool,
) -> dict[str, str]:
    result = generate_leetcode(subject, example, problem, model, timeout)
    sections = [f"**{result.title}**", result.problem]

    if open_workspace:
        root = Path(config.get("workspace_dir", DEFAULT_WORKSPACE_DIR)).expanduser()
        try:
            directory = write_workspace(root, result)
        except OSError as e:
            sections.append(f"**Workspace:** could not write files: {e}")
        else:
            sections.append(f"**Workspace:** `{directory}`")
            claude_config_dir = config.get("claude_config_dir", DEFAULT_CLAUDE_CONFIG_DIR)
            if claude_config_dir:
                try:
                    trust_claude_directory(Path(claude_config_dir).expanduser(), root)
                except GenerationError as e:
                    sections.append(f"**Claude trust:** {e}")
            try:
                open_in_herdr(
                    config.get("herdr_command", "herdr"),
                    directory,
                    result.title,
                    config.get("grader_command", DEFAULT_GRADER_COMMAND),
                    config.get("editor_command", DEFAULT_EDITOR_COMMAND),
                    config.get("test_command", DEFAULT_TEST_COMMAND),
                )
            except GenerationError as e:
                sections.append(f"**Herdr:** {e}")

    return {"problem": "\n\n".join(sections), "answer": result.answer}


def _start_generation(card: Card, open_workspace: bool) -> None:
    note = card.note()
    leetcode = is_leetcode(card.note_type())
    problem = _choose_problem(note) if leetcode else ""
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
            if leetcode:
                generated = _generate_leetcode(
                    subject, example, problem, model, timeout, config, open_workspace
                )
            else:
                generated = _generate_dynamic(subject, example, model, timeout)
            update = {"status": "done", **generated}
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
    if not is_dynamic_llm(card.note_type()):
        return text

    ids = {"problem_id": PROBLEM_ID, "answer_id": ANSWER_ID}
    if kind.startswith("clayout"):
        return text + _render_script(LAYOUT_SCRIPT, **ids)

    side = "question" if kind.endswith("Question") else "answer"
    with _lock:
        has_entry = card.id in _entries
    if side == "question" or not has_entry:
        _start_generation(card, open_workspace=kind == "reviewQuestion")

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
