from dataclasses import dataclass

from anki.collection import Collection

NOTETYPE_NAME = "Dynamic LLM"
FIELD_SUBJECT = "Subject"
FIELD_MODEL = "Model"
FIELD_EXAMPLE = "Example"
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
}


def is_dynamic_llm(notetype: dict) -> bool:
    return notetype["name"] == NOTETYPE_NAME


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
