import html
import re
import threading
from pathlib import Path

from anki.cards import Card
from aqt import gui_hooks, mw
from aqt.operations import CollectionOp
from aqt.reviewer import Reviewer
from aqt.utils import tooltip

from .gating import Rules, gate, gate_after_answer
from .notetype import (
    FIELD_PROBLEM,
    FIELD_STUB,
    FIELD_TESTS,
    FIELD_TITLE,
    ensure_notetype,
    is_leetcode,
)
from .workspace import (
    LeetcodeProblem,
    WorkspaceError,
    open_in_herdr,
    remove_workspaces,
    trust_claude_directory,
    write_workspace,
)

DEFAULT_WORKSPACE_DIR = "/tmp/lc-practice"
DEFAULT_GRADER_COMMAND = "agent"
DEFAULT_CLAUDE_CONFIG_DIR = "~/.claude-personal"
DEFAULT_EDITOR_COMMAND = "nvim"
DEFAULT_TEST_COMMAND = "ls *.py | entr -cc uvx --with pytest-timeout pytest --timeout=5 -q --no-header --tb=short -p no:cacheprovider test_solution.py"

_last_workspace_card: int | None = None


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


def _rules() -> Rules:
    config = _config()
    return Rules(
        prerequisites=config.get("category_prerequisites", {}),
        medium_fraction=config.get("prerequisite_medium_fraction", 0.5),
    )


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


def on_card_will_show(text: str, card: Card, kind: str) -> str:
    if kind == "reviewQuestion" and is_leetcode(card.note_type()):
        _start_workspace(card)
    return text


def on_profile_did_open() -> None:
    ensure_notetype(mw.col)


def on_profile_will_close() -> None:
    root = Path(_config().get("workspace_dir", DEFAULT_WORKSPACE_DIR)).expanduser()
    remove_workspaces(root)


def on_state_did_change(new_state: str, old_state: str) -> None:
    if new_state in ("deckBrowser", "overview"):
        rules = _rules()
        CollectionOp(parent=mw, op=lambda col: gate(col, rules)).run_in_background()


def on_answer_card(reviewer: Reviewer, card: Card, ease: int) -> None:
    if is_leetcode(card.note_type()):
        gate_after_answer(mw.col, _rules())


gui_hooks.profile_did_open.append(on_profile_did_open)
gui_hooks.profile_will_close.append(on_profile_will_close)
gui_hooks.card_will_show.append(on_card_will_show)
gui_hooks.state_did_change.append(on_state_did_change)
gui_hooks.reviewer_did_answer_card.append(on_answer_card)
