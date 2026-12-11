"""Generate the synthetic FIT fixtures on demand.

The .fit fixtures are binary and intentionally not committed. If they are
missing (fresh clone), regenerate them with tests/make_fixtures.py before
the test session starts.
"""

from pathlib import Path

import make_fixtures

FIXTURES = Path(__file__).parent / "fixtures"


def pytest_sessionstart(session):
    if not (FIXTURES / "ride_full.fit").exists() or not (
        FIXTURES / "ride_no_hr.fit"
    ).exists():
        make_fixtures.main()
