# M2 sampling task validation

- Requirement: REQ-IMU-017
- Initial implementation: PR #10, merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`.
- Post-merge review found the anti-alias filter used irregular samples as if their index spacing were uniform.
- Corrective implementation: commit `e28e73d78bf8609e964cca418dc1c05750b81e77`, PR #11.
- The correction projects jittered timestamps onto their nearest median-rate sample indices before filtering, then interpolates to the requested output grid.
- After correction: sampling tests passed (5); full suite passed (24); Ruff passed; `git diff --check` passed on commit e28e73d.
- CI: the original PR #11 and evaluation PR #13 did not create runs. This PR adds this evidence record and triggers the repository CI workflow. Do not consider integration complete until its checks pass.
