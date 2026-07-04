from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_web_file(name: str) -> str:
    return (ROOT / "web" / name).read_text(encoding="utf-8")


def test_index_exposes_mobile_first_navigation_and_premium_wordmark():
    html = read_web_file("index.html")

    assert "随记代办同步" in html
    assert 'class="desktop-sidebar"' in html
    assert 'class="mobile-overview"' in html
    assert 'class="task-filters"' in html
    assert "detail-panel" in html
    assert 'class="mobile-nav"' in html
    assert 'href="#todoList"' in html
    assert 'href="#calendarGrid"' in html
    assert 'href="#aiInput"' in html
    assert 'href="#archivePanel"' in html
    assert 'class="mobile-fab"' in html
    assert "随记 · Flow" not in html


def test_styles_define_option_d_reference_layout():
    css = read_web_file("styles.css")

    assert "--radius-lg:12px" in css
    assert "--primary:#007c89" in css
    assert ".desktop-sidebar" in css
    assert ".workbench" in css
    assert "grid-template-columns:220px minmax(0,1fr) 360px" in css
    assert ".mobile-overview" in css
    assert ".mobile-nav" in css
    assert ".mobile-fab" in css
    assert "@media (max-width:720px)" in css
    assert "background:var(--app-bg)" in css
    assert "text-transform:uppercase" not in css
