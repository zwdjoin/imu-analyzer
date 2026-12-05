# M4 IIO review fix validation — revision 53

- Reviewed prior PR #33 head: `826c508e1fad3bad33b546ee232f9422722cf8ee`.
- Independent review found an unbounded scan-frame/batch read budget. The decoder now rejects frames over 65,536 bytes, caps a read to 1 MiB, and accepts `frames_per_batch` only from 1 through 256.
- Device reads use `os.read` through a small adapter so EAGAIN remains distinguishable from EOF. A pipe fixture checks exact `O_RDONLY | O_NONBLOCK` flags and preservation/reassembly of a partial frame across timeout.
- The IIO sidecar now records normalized layout JSON and SHA-256 for reproducible decoding.
- Software evidence: full suite 173 passed; Ruff passed; MAEF 0.2.3 requirement check 43 requirements VALID, 0 issues, exit 0. The checker validates registry format only and does not establish acceptance.
- MAEF progress revision 53 is VALID. Official `progress recover --remote --pr 33 --summary` remains NEEDS_REVALIDATION/exit 1, `ready_to_resume=false`, reporting 102 stale tests and 22 stale tasks; 51 M1/M2 stale tests remain historical evidence. No history was deleted or bypassed.
- Recovery observed PR #33 open at old remote head `826c508e...` with both CI checks successful for that old head. New commit has not yet been pushed; old CI/review do not cover it.
- No real IIO device, sysfs, sensor configuration, or physical data was accessed. Device ABI, source provenance, effective configuration, ODR/range/bandwidth/FIFO and real capture remain unverified and require environment-specific authorization.
