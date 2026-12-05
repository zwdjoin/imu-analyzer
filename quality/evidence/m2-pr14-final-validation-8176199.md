# PR #14 final validation evidence (pre-integration)

- Exact PR head: `8176199da571da356e39c43ece37b2561200043b`.
- Local targeted command: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_sampling.py tests/test_filtering.py` — 15 passed, exit 0.
- Local full command: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q` — 42 passed, exit 0.
- Local lint: `.venv/bin/ruff check .` — all checks passed, exit 0.
- Local whitespace check: `git diff --check` — clean, exit 0.
- CI: run `47487873546`, Python 3.11 and 3.12 both SUCCESS on exact head.
- Independent review: `/root/m1_acceptance_review`, read-only, exact head. No blocking source issue. The reviewer confirmed complete regular-grid filtering and the startup settling estimate/impulse-tail test semantics. No tests were run by the reviewer.
- Review details: `quality/evidence/m2-pr14-review-8176199.md`.
- PR: `https://github.com/zwdjoin/imu-analyzer/pull/14`, still open when this evidence was recorded.
- Limits: this evidence verifies the scoped implementation and does not claim integration or formal product acceptance.
