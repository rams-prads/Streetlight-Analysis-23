"""Every step the module records and every message it sends has plain words on screen."""
import pathlib
import re

from tpl_kit import *  # noqa: F401,F403
from app.api.v1.tpl import activity

SOURCE = "".join(p.read_text(encoding="utf-8") for p in (pathlib.Path(activity.__file__).parent).glob("*.py"))


def test_no_code_reaches_the_screen():
    assert not set(re.findall(r'audit\(db, ctx, "([A-Z_]+)"', SOURCE)) - set(activity.ACTIONS)
    assert not set(re.findall(r'(?:inform\(db, \w+|tell\(db, [^"]*), "([A-Z_]+)"', SOURCE)) - set(activity.MESSAGE_WORDS)
