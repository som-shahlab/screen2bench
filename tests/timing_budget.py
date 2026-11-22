"""Wall-clock budgets in tests: checked as written locally and with SLACK on shared CI runners (GitHub Actions sets CI).

A 2-core CI runner with xdist workers, one Chromium each, ran golden-walker steps about 3x slower than a workstation
(median 375 vs 126 ms per step, same code). SLACK = 1.6 keeps every bound it scales below the failure the test detects:
a step held by a poller or a missing target waits out the walker's 5 s settle or target budget, and 2.5 s x 1.6 = 4 s.
"""
import os

SLACK = 1.6 if os.environ.get("CI") else 1.0
