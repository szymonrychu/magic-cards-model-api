"""Who gets the touch screen layout: `ui/touch.js` under Node, and the style
links in `ui/index.html`.
"""

from __future__ import annotations

import re

from ui_node import UI, requires_node, run_module


@requires_node
def test_only_a_coarse_pointer_gets_it() -> None:
    result = run_module(
        "touch.js",
        """
        const win = (coarse) => ({
          matchMedia: (query) => ({ matches: coarse && query === "(pointer: coarse)" }),
        });
        [m.touchUi(win(true)), m.touchUi(win(false)), m.touchUi()]
        """,
    )
    assert result == [True, False, False]


def test_the_touch_styles_apply_to_a_coarse_pointer_only() -> None:
    links = re.findall(r"<link[^>]*touch/[^>]*>", (UI / "index.html").read_text())
    assert len(links) == 5
    for link in links:
        assert re.search(r' href="touch/\w+\.css" media="\(pointer: coarse\)"', link), link
