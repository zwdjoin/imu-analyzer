# Independent C5 review — sample-cap fix

- Reviewer agent: `c5_pr_head_review` (independent child agent; read-only)
- Reviewed PR #46 head: `7d00a65d54cd8c7d368bb04839f4f66080a77d0a`
- Review conclusion: PASS WITH ISSUES
- Scope: C5 sample cap handling and related capture changes, reviewed with the ODR metadata fix.

## Review result

The per-sensor cap fix was confirmed: accepted samples are limited in-batch, excess samples become timestamped `capture_sample_limit` gaps, providers stop after their selected sensor roles reach cap, and the new regression asserts exact CSV and TCP batch counts. The earlier ODR metadata issue is also resolved and covered.

## P2 finding

For an IIO node selected for multiple sensor roles, `build_lifecycle_request()` independently chose an available-rate attribute and an effective-rate attribute. Mixed sensor-specific/generic attribute layouts could pair one role's current ODR with another role's available ODR list.

## Disposition

The follow-up `0fa3fe8d5c9992ff39a6a006068aad09c9dc9cac` now pairs current and available rate attributes per selected role. If one IIO node requires different attribute pairs across roles, C5 planning fails closed. A fake-sysfs regression verifies this ambiguity is rejected. The follow-up SHA still needs independent re-review.
