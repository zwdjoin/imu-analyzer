# Independent C5 review — sample-cap finding

- Reviewer agent: `c5_pr_head_review` (independent child agent; read-only)
- Reviewed PR #46 head: `8733f034b6ccfae4a23006610edb474c53a25f44`
- Review conclusion: PASS WITH ISSUES
- Scope: PR #46 C5 capture, lifecycle, discovery, recording, CLI, tests and deployment docs.

## P1 finding

`execute_capture()` checked `max_samples_per_sensor` only before requesting the next IIO batch, then emitted every sample in the returned batch. A final batch could exceed the configured cap by up to `batch_frames - 1`, affecting both CSV recording and TCP batches.

## Disposition

Fixed in `7d00a65d54cd8c7d368bb04839f4f66080a77d0a`: capture clips accepted rows per sensor inside each batch, emits each intentionally omitted row as a `capture_sample_limit` gap to both CSV and TCP, and unregisters/stops providers after their requested sensor roles reach their caps. New fake end-to-end test verifies exact sample and gap counts in both destinations. See the 7d00a65 re-review record.
