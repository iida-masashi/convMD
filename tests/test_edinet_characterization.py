"""Characterization tests pinning the exact Markdown produced by ``render_markdown``."""

from __future__ import annotations

from convmd.parsers.media.edinet import render_markdown


def _row(el: str, label: str, ctx: str, year: str, scope: str, period: str, unit: str, val: str) -> dict[str, str]:
    return {
        "要素ID": el,
        "項目名": label,
        "コンテキストID": ctx,
        "相対年度": year,
        "連結・個別": scope,
        "期間・時点": period,
        "単位": unit,
        "値": val,
    }


_BANNER = (
    "> [!NOTE] EDINET XBRL（CSV）の値をそのまま転記（単位は「単位」列）。"
    "テキストブロック・セグメント別の値は省略。\n"
)


def test_render_markdown_filters_orders_and_single_scope() -> None:
    rows = [
        _row("jpdei_cor:FilerNameInJapaneseDEI", "x", "c", "-", "その他", "-", "", "テスト株式会社"),
        _row("jpcrp_cor:DocumentTitleCoverPage", "x", "c", "-", "その他", "-", "", "有価証券報告書"),
        _row("jpcrp_cor:NetSalesSummaryOfBusinessResults", "売上高|計", "CurrentYearDuration", "前期", "連結", "期間", "円", "1234567"),
        _row("jpcrp_cor:NetSalesSummaryOfBusinessResults", "売上高|計", "Prior1YearDuration", "当期", "連結", "期間", "円", "2345678"),
        _row("jpcrp_cor:NetSalesSummaryOfBusinessResults", "売上高|計", "Prior2YearDuration", "前々期", "連結", "期間", "円", "999"),
        _row("jppfs_cor:Assets", "資産", "CurrentYearInstant", "当期", "個別", "時点", "円", "500000"),
        _row("jppfs_cor:Assets", "資産", "CurrentYearInstant_NonConsolidatedMember", "前期", "その他", "時点", "円", "400000"),
        _row("jppfs_cor:Cash", "現金", "CurrentYearInstant", "当期", "連結", "時点", "円", "－"),
        _row("jppfs_cor:BlockTextBlock", "t", "CurrentYearInstant", "当期", "連結", "時点", "円", "text"),
        _row("jppfs_cor:Seg", "seg", "CurrentYearInstant_FoodsMember", "当期", "連結", "時点", "円", "77"),
        _row("jpcrp_cor:Employees", "従業員\n数", "CurrentYearInstant", "当期", "その他", "時点", "人", "12"),
        _row("jpcrp_cor:Address", "住所", "CurrentYearInstant", "当期", "その他", "時点", "", "東京"),
        _row("jpcrp_cor:Other2", "他", "CurrentYearInstant", "", "その他", "", "", "3.5"),
    ]
    dei, body = render_markdown(rows)
    assert dei == {
        "filer": "テスト株式会社",
        "edinet_code": "",
        "sec_code": "",
        "doc_type": "",
        "period_end": "",
        "fiscal_year_end": "",
        "title": "有価証券報告書",
    }
    assert body == (
        _BANNER
        + "\n## 主要な経営指標等\n\n### 期間\n\n| 項目名 | 当期 | 前期 | 前々期 | 単位 |\n|---|---:|---:|---:|---|\n"
        "| 売上高\\|計 | 2,345,678 | 1,234,567 | 999 | 円 |\n\n"
        "## 財務諸表\n\n### 時点\n\n| 項目名 | 当期 | 前期 | 単位 |\n|---|---:|---:|---|\n"
        "| 資産 | 500,000 | 400,000 | 円 |\n\n"
        "## その他の数値項目\n\n### 時点\n\n| 項目名 | 当期 | 単位 |\n|---|---:|---|\n"
        "| 従業員 数 | 12 | 人 |\n\n"
        "### -\n\n| 項目名 | - | 単位 |\n|---|---:|---|\n| 他 | 3.5 |  |\n"
    )


def test_render_markdown_multi_scope_shows_scope_heading() -> None:
    rows = [
        _row("jppfs_cor:Assets", "資産", "CurrentYearInstant", "当期", "連結", "時点", "円", "100"),
        _row("jppfs_cor:Assets", "資産", "CurrentYearInstant_NonConsolidatedMember", "当期", "その他", "時点", "円", "50"),
    ]
    _, body = render_markdown(rows)
    assert body == (
        _BANNER
        + "\n## 財務諸表\n\n### 連結 / 時点\n\n| 項目名 | 当期 | 単位 |\n|---|---:|---|\n| 資産 | 100 | 円 |\n\n"
        "### 個別 / 時点\n\n| 項目名 | 当期 | 単位 |\n|---|---:|---|\n| 資産 | 50 | 円 |\n"
    )


def test_render_markdown_empty_rows() -> None:
    dei, body = render_markdown([])
    assert dei["title"] == ""
    assert body == _BANNER
