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


@requires_node
def test_the_page_loads_again_when_the_pointer_changes() -> None:
    result = run_module(
        "touch.js",
        """
        let reloads = 0;
        const heard = [];
        m.reloadOnPointerChange({
          matchMedia: (query) => ({
            addEventListener: (type, fn) => heard.push([query, type, fn]),
          }),
          location: { reload: () => reloads++ },
        });
        const before = reloads;
        heard[0][2]();
        [before, reloads, heard.map(([query, type]) => [query, type])]
        """,
    )
    assert result == [0, 1, [["(pointer: coarse)", "change"]]]


def test_the_touch_styles_apply_to_a_coarse_pointer_only() -> None:
    links = re.findall(r"<link[^>]*touch/[^>]*>", (UI / "index.html").read_text())
    assert len(links) == 5
    for link in links:
        assert re.search(r' href="touch/\w+\.css" media="\(pointer: coarse\)"', link), link
