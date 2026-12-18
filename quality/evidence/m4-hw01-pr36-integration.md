# M4-HW01 PR #36 integration evidence

Recorded 2026-12-06 Asia/Shanghai from live GitHub and MAEF remote recovery output.

- PR: https://github.com/zwdjoin/imu-analyzer/pull/36
- PR state: MERGED.
- Exact reviewed/CI head: `93123c25a3239412febadd3973dd484608dc7083`.
- CI run: https://github.com/zwdjoin/imu-analyzer/actions/runs/47543842636 — `checks (3.11)` and `checks (3.12)` both completed `SUCCESS` on the exact head.
- Independent reviewer evidence: https://github.com/zwdjoin/imu-analyzer/pull/36#issuecomment-7441584902 — review of the exact head found no blocking technical issue after fixing the non-finite config parsing issue.
- Squash merge to main: `12d473bea9c6ac7598e4fae0e3ec3e4900304522`.
- MAEF requirement check on the final requirement content: `VALID`, process exit code 0.
- MAEF remote recovery of PR #36 returned revision 63 `NEEDS_REVALIDATION`/exit 1. It accurately discovered the merged PR and CI while preserving older stale evidence; task remains incomplete because real tbox hardware and HAL access are still unavailable.

This proves code integration and CI only. It does not show real sysfs access, ASM330LHH sampling quality, a labeled dataset, collision detection performance, or formal product acceptance.
