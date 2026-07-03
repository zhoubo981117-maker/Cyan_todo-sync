from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_web_file(name: str) -> str:
    return (ROOT / "web" / name).read_text(encoding="utf-8")


def test_index_exposes_mobile_first_navigation_and_premium_wordmark():
    html = read_web_file("index.html")

    assert "随记 · Flow" in html
    assert 'class="mobile-nav"' in html
    assert 'href="#todoList"' in html
    assert 'href="#calendarGrid"' in html
    assert 'href="#aiInput"' in html
    assert 'href="#archivePanel"' in html
    assert 'class="mobile-fab"' in html
    assert "随记 · CRAFT" not in html


def test_styles_define_option_d_visual_system():
    css = read_web_file("styles.css")

    assert "--radius-lg:24px" in css
    assert "--primary:#2f7d66" in css
    assert ".mobile-nav" in css
    assert ".mobile-fab" in css
    assert "@media (max-width:720px)" in css
    assert "border-radius:0" not in css
    assert "text-transform:uppercase" not in css
