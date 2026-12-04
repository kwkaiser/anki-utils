from anki.collection import Collection

NOTETYPE_NAME = "Dynamic LLM"
LEETCODE_NOTETYPE_NAME = "leetcode"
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


def is_dynamic_llm(notetype: dict) -> bool:
    return notetype["name"] in (NOTETYPE_NAME, LEETCODE_NOTETYPE_NAME)


def is_leetcode(notetype: dict) -> bool:
    return notetype["name"] == LEETCODE_NOTETYPE_NAME


def ensure_notetype(col: Collection) -> None:
    for name in (NOTETYPE_NAME, LEETCODE_NOTETYPE_NAME):
        _ensure(col, name)


def _ensure(col: Collection, name: str) -> None:
    models = col.models
    existing = models.by_name(name)
    if existing:
        if existing["css"] != CSS:
            existing["css"] = CSS
            models.update_dict(existing)
        return

    notetype = models.new(name)
    for field_name in (FIELD_SUBJECT, FIELD_MODEL, FIELD_EXAMPLE):
        models.add_field(notetype, models.new_field(field_name))

    template = models.new_template("Card 1")
    template["qfmt"] = QUESTION_TEMPLATE
    template["afmt"] = ANSWER_TEMPLATE
    models.add_template(notetype, template)
    notetype["css"] = CSS

    models.add(notetype)
