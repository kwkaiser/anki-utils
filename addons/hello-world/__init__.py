from aqt import mw
from aqt.qt import QAction
from aqt.utils import showInfo


def show_hello() -> None:
    showInfo("Hello from the kwkaiser/anki repo!")


action = QAction("Hello World", mw)
action.triggered.connect(show_hello)
mw.form.menuTools.addAction(action)
