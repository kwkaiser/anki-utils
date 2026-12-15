from anki.collection import Collection

NOTETYPE_NAME = "leetcode"
FIELD_TITLE = "Title"
FIELD_PROBLEM = "Problem"
FIELD_SOLUTION = "Solution"
FIELD_STUB = "Stub"
FIELD_TESTS = "Tests"
FIELDS = (FIELD_TITLE, FIELD_PROBLEM, FIELD_SOLUTION, FIELD_STUB, FIELD_TESTS)

QUESTION_TEMPLATE = f"""{{{{Deck}}}}<br>
----<br>
<div class="lc-title">{{{{{FIELD_TITLE}}}}}</div>
<div class="lc-body">{{{{{FIELD_PROBLEM}}}}}</div>"""

ANSWER_TEMPLATE = f"""{{{{FrontSide}}}}

<hr id="answer">

<div class="lc-tags">{{{{Tags}}}}</div>
<div class="lc-body">{{{{{FIELD_SOLUTION}}}}}</div>"""

CSS = """.card {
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

.lc-tags {
  font-size: 14px;
  color: gray;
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


def is_leetcode(notetype: dict) -> bool:
    return notetype["name"] == NOTETYPE_NAME


def ensure_notetype(col: Collection) -> None:
    models = col.models
    existing = models.by_name(NOTETYPE_NAME)
    if existing:
        template = existing["tmpls"][0]
        if (
            existing["css"] != CSS
            or template["qfmt"] != QUESTION_TEMPLATE
            or template["afmt"] != ANSWER_TEMPLATE
        ):
            existing["css"] = CSS
            template["qfmt"] = QUESTION_TEMPLATE
            template["afmt"] = ANSWER_TEMPLATE
            models.update_dict(existing)
        return

    notetype = models.new(NOTETYPE_NAME)
    for field_name in FIELDS:
        models.add_field(notetype, models.new_field(field_name))

    template = models.new_template("Card 1")
    template["qfmt"] = QUESTION_TEMPLATE
    template["afmt"] = ANSWER_TEMPLATE
    models.add_template(notetype, template)
    notetype["css"] = CSS

    models.add(notetype)
