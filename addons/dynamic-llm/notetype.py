from dataclasses import dataclass

from anki.collection import Collection

NOTETYPE_NAME = "Dynamic LLM"
LEETCODE_NOTETYPE_NAME = "leetcode"
FIELD_SUBJECT = "Subject"
FIELD_MODEL = "Model"
FIELD_EXAMPLE = "Example"
FIELD_TITLE = "Title"
FIELD_PROBLEM = "Problem"
FIELD_SOLUTION = "Solution"
FIELD_STUB = "Stub"
FIELD_TESTS = "Tests"
PROBLEM_ID = "dynamic-llm-problem"
ANSWER_ID = "dynamic-llm-answer"

QUESTION_TEMPLATE = f"""<div class="dynamic-llm-subject">{{{{{FIELD_SUBJECT}}}}}</div>
<div id="{PROBLEM_ID}" class="dynamic-llm-body">Requires the Dynamic LLM desktop add-on.</div>"""

ANSWER_TEMPLATE = f"""{{{{FrontSide}}}}

<hr id="answer">

<div id="{ANSWER_ID}" class="dynamic-llm-body"></div>"""

CSS = """.card {
  font-family: arial;
  font-size: 20px;
  color: black;
  background-color: white;
}

.dynamic-llm-subject {
  font-size: 14px;
  opacity: 0.6;
  margin-bottom: 1em;
}

.dynamic-llm-body {
  text-align: left;
  white-space: pre-wrap;
}

.dynamic-llm-body code {
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 0.85em;
  background-color: rgba(127, 127, 127, 0.15);
  border-radius: 4px;
  padding: 0.1em 0.3em;
}

.dynamic-llm-body pre {
  background-color: rgba(127, 127, 127, 0.12);
  border-radius: 6px;
  padding: 0.75em 1em;
  margin: 0.75em 0;
  overflow-x: auto;
}

.dynamic-llm-body pre code {
  background: none;
  padding: 0;
  font-size: 0.8em;
}

.dynamic-llm-error {
  color: #c0392b;
}"""


LEETCODE_QUESTION_TEMPLATE = f"""{{{{Deck}}}}<br>
----<br>
<div class="lc-title">{{{{{FIELD_TITLE}}}}}</div>
<div class="lc-body">{{{{{FIELD_PROBLEM}}}}}</div>"""

LEETCODE_ANSWER_TEMPLATE = f"""{{{{FrontSide}}}}

<hr id="answer">

<div class="lc-body">{{{{{FIELD_SOLUTION}}}}}</div>"""

LEETCODE_CSS = """.card {
  font-family: arial;
  font-size: 18px;
  color: black;
  background-color: white;
}

.lc-title {
  font-size: 22px;
  font-weight: bold;
  margin-bottom: 0.75em;
}

.lc-body {
  text-align: left;
}

.lc-body code {
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 0.85em;
  background-color: rgba(127, 127, 127, 0.15);
  border-radius: 4px;
  padding: 0.1em 0.3em;
}

.lc-body pre {
  background-color: rgba(127, 127, 127, 0.12);
  border-radius: 6px;
  padding: 0.75em 1em;
  margin: 0.75em 0;
  overflow-x: auto;
}

.lc-body pre code {
  background: none;
  padding: 0;
  font-size: 0.8em;
}"""


@dataclass(frozen=True)
class NotetypeSpec:
    fields: tuple[str, ...]
    question: str
    answer: str
    css: str


SPECS = {
    NOTETYPE_NAME: NotetypeSpec(
        (FIELD_SUBJECT, FIELD_MODEL, FIELD_EXAMPLE), QUESTION_TEMPLATE, ANSWER_TEMPLATE, CSS
    ),
    LEETCODE_NOTETYPE_NAME: NotetypeSpec(
        (FIELD_TITLE, FIELD_PROBLEM, FIELD_SOLUTION, FIELD_STUB, FIELD_TESTS),
        LEETCODE_QUESTION_TEMPLATE,
        LEETCODE_ANSWER_TEMPLATE,
        LEETCODE_CSS,
    ),
}


def is_dynamic_llm(notetype: dict) -> bool:
    return notetype["name"] == NOTETYPE_NAME


def is_leetcode(notetype: dict) -> bool:
    return notetype["name"] == LEETCODE_NOTETYPE_NAME


def ensure_notetype(col: Collection) -> None:
    for name, spec in SPECS.items():
        _ensure(col, name, spec)


def _ensure(col: Collection, name: str, spec: NotetypeSpec) -> None:
    models = col.models
    existing = models.by_name(name)
    if existing:
        if existing["css"] != spec.css:
            existing["css"] = spec.css
            models.update_dict(existing)
        return

    notetype = models.new(name)
    for field_name in spec.fields:
        models.add_field(notetype, models.new_field(field_name))

    template = models.new_template("Card 1")
    template["qfmt"] = spec.question
    template["afmt"] = spec.answer
    models.add_template(notetype, template)
    notetype["css"] = spec.css

    models.add(notetype)
