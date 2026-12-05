import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SOLUTION_FILE = "solution.py"
TEST_FILE = "test_solution.py"
PYRIGHT_CONFIG_FILE = "pyrightconfig.json"
CONFTEST_FILE = "conftest.py"
HERDR_TIMEOUT_SECONDS = 15
CLAUDE_CONFIG_FILE = ".claude.json"
WORKSPACE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-.+")


CONFTEST = '''import pytest

MAX_CAPTURED_LINES = 30
MAX_LINE_CHARS = 200
MAX_INPUT_CHARS = 200


def _clip(line):
    if len(line) <= MAX_LINE_CHARS:
        return line
    return f"{line[:MAX_LINE_CHARS]}... ({len(line)} chars)"


def _tail(content):
    lines = content.splitlines()
    kept = [_clip(line) for line in lines[-MAX_CAPTURED_LINES:]]
    if len(lines) > MAX_CAPTURED_LINES:
        kept.insert(0, f"... {len(lines) - MAX_CAPTURED_LINES} earlier lines omitted ...")
    return "\\n".join(kept) + "\\n" if kept else content


def _show(value):
    text = repr(value)
    if len(text) <= MAX_INPUT_CHARS:
        return text
    size = f" (len {len(value)})" if hasattr(value, "__len__") else ""
    return f"{text[:MAX_INPUT_CHARS]}...{size}"


def _inputs(item):
    callspec = getattr(item, "callspec", None)
    if callspec is None or not callspec.params:
        return None
    return "".join(f"{name} = {_show(value)}\\n" for name, value in callspec.params.items())


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.sections = [(name, _tail(content)) for name, content in report.sections]
    if report.failed and call.when == "call":
        inputs = _inputs(item)
        if inputs:
            report.sections.append(("inputs", inputs))
    if report.failed and "Timeout (>" in str(report.longrepr):
        item.session.shouldstop = "a test timed out; fix it and save to rerun the rest"
'''


class WorkspaceError(Exception):
    pass


@dataclass
class LeetcodeProblem:
    title: str
    problem: str
    stub: str
    tests: str


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:60].rstrip("-") or "problem"


def write_workspace(root: Path, problem: LeetcodeProblem) -> Path:
    base = f"{date.today().isoformat()}-{slugify(problem.title)}"
    directory = root / base
    suffix = 2
    while directory.exists():
        directory = root / f"{base}-{suffix}"
        suffix += 1
    directory.mkdir(parents=True)

    docstring = f"{problem.title}\n\n{problem.problem}".replace('"""', "'''").strip()
    (directory / SOLUTION_FILE).write_text(f'r"""\n{docstring}\n"""\n\n{problem.stub.strip()}\n')
    (directory / TEST_FILE).write_text(f"{problem.tests.strip()}\n")
    (directory / PYRIGHT_CONFIG_FILE).write_text("{}\n")
    (directory / CONFTEST_FILE).write_text(CONFTEST)
    return directory


def remove_workspaces(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    removed = []
    for directory in root.iterdir():
        if (
            directory.is_dir()
            and not directory.is_symlink()
            and WORKSPACE_PATTERN.match(directory.name)
            and (directory / SOLUTION_FILE).is_file()
        ):
            shutil.rmtree(directory, ignore_errors=True)
            removed.append(directory)
    return removed


def trust_claude_directory(config_dir: Path, directory: Path) -> None:
    path = (config_dir / CLAUDE_CONFIG_FILE).resolve()
    try:
        config = json.loads(path.read_text())
    except FileNotFoundError:
        config = {}
    except (OSError, json.JSONDecodeError) as e:
        raise WorkspaceError(f"Could not read {path}: {e}") from e

    projects = config.setdefault("projects", {})
    keys = {str(directory.absolute()), str(directory.resolve())}
    pending = [k for k in keys if projects.get(k, {}).get("hasTrustDialogAccepted") is not True]
    if not pending:
        return
    for key in pending:
        projects.setdefault(key, {})["hasTrustDialogAccepted"] = True

    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(config, indent=2, ensure_ascii=False))
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as e:
        raise WorkspaceError(f"Could not write {path}: {e}") from e


def _herdr(herdr: str, *args: str) -> dict:
    try:
        result = subprocess.run(
            [herdr, *args],
            capture_output=True,
            text=True,
            timeout=HERDR_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise WorkspaceError(f"herdr {args[0]} {args[1]} failed: {e}") from e
    if result.returncode != 0:
        raise WorkspaceError(f"herdr {args[0]} {args[1]} failed: {result.stderr.strip()}")
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except json.JSONDecodeError:
        return {}


def _created_ids(response: dict) -> tuple[str, str]:
    try:
        result = response["result"]
        return result["tab"]["tab_id"], result["root_pane"]["pane_id"]
    except (KeyError, TypeError) as e:
        raise WorkspaceError(f"Unexpected herdr response: {response}") from e


def open_in_herdr(
    herdr_command: str,
    directory: Path,
    label: str,
    grader_command: str,
    editor_command: str,
    test_command: str,
) -> None:
    herdr = shutil.which(herdr_command)
    if herdr is None:
        raise WorkspaceError(f"Could not find `{herdr_command}` on PATH.")

    cwd = str(directory)
    created = _herdr(herdr, "workspace", "create", "--cwd", cwd, "--label", label, "--no-focus")
    grader_tab, grader_pane = _created_ids(created)
    workspace_id = created["result"]["workspace"]["workspace_id"]
    _herdr(herdr, "tab", "rename", grader_tab, "1:grade")

    tabs = {}
    for name in ("2:editor", "3:tests"):
        response = _herdr(
            herdr, "tab", "create", "--workspace", workspace_id, "--cwd", cwd, "--label", name, "--no-focus"
        )
        tabs[name] = _created_ids(response)

    editor_tab, editor_pane = tabs["2:editor"]
    _, tests_pane = tabs["3:tests"]
    _herdr(herdr, "pane", "run", grader_pane, grader_command)
    _herdr(herdr, "pane", "run", editor_pane, f"{editor_command} {shlex.quote(SOLUTION_FILE)}")
    _herdr(herdr, "pane", "run", tests_pane, test_command)

    _herdr(herdr, "workspace", "focus", workspace_id)
    _herdr(herdr, "tab", "focus", editor_tab)
