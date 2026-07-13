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


def test_index_exposes_codex_plan_handoff_controls():
    html = read_web_file("index.html")

    assert "Codex 计划交接" in html
    assert 'id="codexPlanDate"' in html
    assert 'id="codexPlanRevision"' in html
    assert 'id="codexPlanCapacity"' in html
    assert 'id="codexPlanLines"' in html
    assert 'id="btnCodexPlanPreview"' in html
    assert 'id="codexPlanPreview"' in html
    assert "预览变化" in html
    assert 'id="btnCodexPlanApply"' in html
    assert "确认应用" in html
    assert 'id="codexCurrentPlan"' in html
    assert "当前计划" in html
    assert 'id="btnCopyCodexContext"' in html
    assert "复制给 Codex" in html


def test_ai_and_codex_fields_are_not_interpolated_into_inner_html():
    app = read_web_file("app.js")
    inner_html_statements = [
        statement
        for statement in app.split(";")
        if ".innerHTML" in statement and "=" in statement
    ]
    untrusted_fields = (
        "plan.date",
        "plan.planDate",
        "plan.revision",
        "plan.summary",
        "item.time",
        "item.text",
        "item.title",
        "item.note",
        "item.plannedStart",
        "item.sourceKey",
        "action.title",
        "candidate.title",
        "contextText",
    )

    offenders = [
        (field, statement.strip())
        for statement in inner_html_statements
        for field in untrusted_fields
        if field in statement
    ]
    assert not offenders, (
        "AI/Codex 字段必须通过 textContent 或安全 DOM 节点渲染，"
        f"不得拼入 innerHTML: {offenders}"
    )
