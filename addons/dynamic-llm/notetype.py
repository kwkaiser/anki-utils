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

.dynamic-llm-error {
  color: #c0392b;
}"""


def is_dynamic_llm(notetype: dict) -> bool:
    return notetype["name"] == NOTETYPE_NAME


def ensure_notetype(col: Collection) -> None:
    models = col.models
    if models.by_name(NOTETYPE_NAME):
        return

    notetype = models.new(NOTETYPE_NAME)
    for name in (FIELD_SUBJECT, FIELD_MODEL, FIELD_EXAMPLE):
        models.add_field(notetype, models.new_field(name))

    template = models.new_template("Card 1")
    template["qfmt"] = QUESTION_TEMPLATE
    template["afmt"] = ANSWER_TEMPLATE
    models.add_template(notetype, template)
    notetype["css"] = CSS

    models.add(notetype)
