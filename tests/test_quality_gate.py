from xml.etree.ElementTree import ParseError

import pytest

from scripts.check_test_report import check_report


@pytest.mark.parametrize("content, message", [
    ('<testsuites><testsuite tests="0"/></testsuites>', "no test cases"),
    ('<testsuite><testcase name="x"><skipped/></testcase></testsuite>', "nonpassing"),
    ('<testsuite><testcase name="x"><failure/></testcase></testsuite>', "nonpassing"),
    ('<testsuite><testcase name="collection"><error/></testcase></testsuite>', "nonpassing"),
    ('<testsuite skipped="1"><testcase name="x"/></testsuite>', "nonpassing"),
])
def test_gate_rejects_nonpassing_or_empty_reports(tmp_path, content, message):
    p = tmp_path / "report.xml"
    p.write_text(content)
    with pytest.raises(ValueError, match=message):
        check_report(p)


def test_gate_accepts_all_passing_report(tmp_path):
    p = tmp_path / "report.xml"
    p.write_text('<testsuites><testsuite tests="2"><testcase name="x"/><testcase name="y"/></testsuite></testsuites>')
    assert check_report(p) == 2


def test_gate_rejects_malformed_or_missing_report(tmp_path):
    p = tmp_path / "report.xml"
    with pytest.raises(FileNotFoundError):
        check_report(p)
    p.write_text("<not-closed")
    with pytest.raises(ParseError):
        check_report(p)
