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

from .openrouter import FORMAT_INSTRUCTIONS, GenerationError, request_json

SOLUTION_FILE = "solution.py"
TEST_FILE = "test_solution.py"
PYRIGHT_CONFIG_FILE = "pyrightconfig.json"
HERDR_TIMEOUT_SECONDS = 15
CLAUDE_CONFIG_FILE = ".claude.json"

SYSTEM_PROMPT = f"""You write up well-known LeetCode problems for coding-interview practice.

You are given a subject, instructions, and either a specific LeetCode problem or a request to \
choose one. Use the real LeetCode problem: its official title, number, statement, examples and \
constraints, reproduced as faithfully as you can. Never invent a problem or change its \
specifics. When asked to choose, pick a problem from well-known lists such as Blind 75, NeetCode \
150, Grind 75 or LeetCode 75 that fits the subject and the instructions. Then write a reference \
answer, a Python starter file and a Python test file.

Respond with only a JSON object with these string keys:
- "title": the LeetCode number and title, e.g. "977. Squares of a Sorted Array".
- "problem": the full problem as shown to the solver: difficulty, statement, 1-2 examples with \
input and output, and constraints.
- "answer": the reference answer.
- "stub": the contents of {SOLUTION_FILE}: any helper classes the problem needs (such as \
ListNode or TreeNode) and the function or class signature to implement, with a body of `...`. \
Do not include the problem statement or any solution logic.
- "tests": the contents of {TEST_FILE}: a self-contained pytest module that imports what it \
needs from `solution` and from the standard library plus `pytest`. Put 8-15 cases covering the \
examples, edge cases (empty input, single element, duplicates, negatives, extremes allowed by \
the constraints) and a few larger inputs in one or a few `@pytest.mark.parametrize` tests, each \
case wrapped in `pytest.param(..., id="...")` with a short descriptive id such as "example-1" or \
"empty" (never the raw input). Each test deep-copies its inputs before calling the solution and \
ends with a plain `assert actual == expected, f"input: ..."` whose message shows the original \
input arguments by name, so a failure displays the input, the actual and the expected value. \
Expected values must be correct; derive larger expected values with a simple brute-force helper \
inside the test file rather than by hand. For problems that modify input in place, assert on the \
modified input. Do not capture or redirect stdout, and do not add a `__main__` block.

{FORMAT_INSTRUCTIONS} Do not use LaTeX."""


@dataclass
class LeetcodeProblem:
    title: str
    problem: str
    answer: str
    stub: str
    tests: str


def generate_leetcode(
    subject: str,
    example: str,
    problem: str,
    model: str,
    timeout: float,
) -> LeetcodeProblem:
    choice = f"Write up this problem: {problem}" if problem else "Choose a well-known problem."
    data = request_json(
        SYSTEM_PROMPT,
        f"Subject: {subject}\n\nInstructions:\n{example}\n\n{choice}",
        model,
        timeout,
        ("title", "problem", "answer", "stub", "tests"),
    )
    return LeetcodeProblem(**data)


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
    return directory


def trust_claude_directory(config_dir: Path, directory: Path) -> None:
    path = (config_dir / CLAUDE_CONFIG_FILE).resolve()
    try:
        config = json.loads(path.read_text())
    except FileNotFoundError:
        config = {}
    except (OSError, json.JSONDecodeError) as e:
        raise GenerationError(f"Could not read {path}: {e}") from e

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
        raise GenerationError(f"Could not write {path}: {e}") from e


def _herdr(herdr: str, *args: str) -> dict:
    try:
        result = subprocess.run(
            [herdr, *args],
            capture_output=True,
            text=True,
            timeout=HERDR_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GenerationError(f"herdr {args[0]} {args[1]} failed: {e}") from e
    if result.returncode != 0:
        raise GenerationError(f"herdr {args[0]} {args[1]} failed: {result.stderr.strip()}")
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except json.JSONDecodeError:
        return {}


def _created_ids(response: dict) -> tuple[str, str]:
    try:
        result = response["result"]
        return result["tab"]["tab_id"], result["root_pane"]["pane_id"]
    except (KeyError, TypeError) as e:
        raise GenerationError(f"Unexpected herdr response: {response}") from e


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
        raise GenerationError(f"Could not find `{herdr_command}` on PATH.")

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
