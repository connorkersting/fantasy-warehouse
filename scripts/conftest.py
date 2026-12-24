"""Adds `--fail-on-skip` to pytest: a run with a skipped test fails.

Most script tests skip themselves when the fixture build is missing, and pytest still exits 0 then. CI passes the
flag so that a run which tested nothing cannot look green:
    uv run pytest scripts --fail-on-skip
"""
import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--fail-on-skip", action="store_true", help="exit with an error if any test was skipped")


def skipped_count(config: pytest.Config) -> int:
    return len(config.pluginmanager.get_plugin("terminalreporter").stats.get("skipped", []))


def pytest_sessionfinish(session: pytest.Session) -> None:
    if (session.config.getoption("--fail-on-skip") and session.exitstatus == pytest.ExitCode.OK
            and skipped_count(session.config)):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter, config: pytest.Config) -> None:
    if config.getoption("--fail-on-skip") and (n := skipped_count(config)):
        terminalreporter.write_line(f"--fail-on-skip: {n} skipped, so this run fails", red=True)
