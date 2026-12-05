# M4-HW01 sysfs provider review-fix evidence

Recorded 2026-12-06 Asia/Shanghai.

## Independent review and correction

The independent review of PR #36 head `73d2d5e812dae1601fb42391da65e12eb7aa54af` found that non-finite numeric observed settings were raised as `ValueError` and then caught by a broad fallback, allowing `NaN`/`inf` text to be recorded as an observed string. The parser now falls back to a string only when numeric parsing itself fails; numeric non-finite values are rejected. Added negative cases for `nan`, `inf`, and `-inf` in `tests/test_sysfs_provider.py`.

## Validation after correction

```sh
.venv/bin/pytest -q tests/test_sysfs_provider.py tests/test_providers.py tests/test_streaming.py
```

Result: exit code 0; 32 passed.

```sh
.venv/bin/ruff check src/imu_analyzer/providers/sysfs.py tests/test_sysfs_provider.py
```

Result: exit code 0; all checks passed.

```sh
/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md
```

Result: `VALID`, process exit code 0, no registry issues.

The previous PR head CI run `47543524715` had both Python 3.11 and 3.12 jobs `SUCCESS`; it predates this correction and is not evidence for the corrected head. A new GitHub CI run and independent review against the corrected exact head are required. No real device or sysfs path was accessed.
