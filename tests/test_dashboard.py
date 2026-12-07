import re

from dashboard.build import build_report, main


def test_report_is_self_contained_and_labelled(pipeline_out, tmp_path):
    report = build_report(pipeline_out / "parmestore.db", tmp_path / "report.html")
    page = report.read_text(encoding="utf-8")

    assert "Synthetic sample data." in page
    assert "None of it is a ParmeStore figure." in page
    assert len(re.findall(r'src="data:image/png;base64,', page)) == 4
    # No external scripts, stylesheets, images or fonts.
    assert not re.search(r'(src|href)="(https?:)?//', page)
    assert "<script" not in page and "<link" not in page
    assert page.count('<td class="pass">pass</td>') == 25
    assert '<td class="fail">' not in page
    assert "marketplace=&#x27;ebay&#x27; is not one of amazon_de, bol" in page


def test_main_runs_the_pipeline_when_database_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--out-dir", "out"]) == 0
    assert (tmp_path / "out" / "parmestore.db").exists()
    assert (tmp_path / "data" / "synthetic" / "manifest.json").exists()
    assert "Synthetic sample data." in (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
