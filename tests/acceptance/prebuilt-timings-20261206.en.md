# Source Builder Prebuilt A/B timings

**routerFW:** 4.71; base commit `d3b55b097e9a348b2943ff98957b09f1b8793d8d`, with a dirty build worktree. **OpenWrt:** 25.12.6, source commit `64900e756efa667774214f9c6b17c113222e01f7`. These are single A0/A1 and B0/B1 runs saved under `artifacts/acceptance/prebuilt-e2e-20261205/`; A1 refers to the corrected retry. The figures below are the auditor's retained measurements, not a new independent statistical estimate.

| Pair | Metric | Time saved | Reduction |
|---|---|---:|---:|
| A1/A0, LLVM-only | Full build cycle | 872.426 s | 17.70% |
| A1/A0, LLVM-only | `make world` | 2032.526 s | 49.58% |
| A1/A0, LLVM-only | `make world` + prebuilt preparation | 1975.285 s | 48.19% |
| B1/B0, GCC-only | Full build cycle | 92.450 s | 3.61% |
| B1/B0, GCC-only | `make world` | 1207.851 s | 65.16% |
| B1/B0, GCC-only | `make world` + external toolchain install | 636.533 s | 34.34% |
| B1/B0, GCC-only | Including prebuilt preparation | 543.666 s | 29.33% |

The GCC-only `make world` figure is not a pure compile speedup: 571.318 s moved from that phase into a separate external toolchain installation phase. The full cycle and the saving after including installation better represent user-visible time; including prebuilt preparation, B1 saved 29.33% in this run.

These are single runs, not a controlled benchmark: network latency and transfer volume differed, and the observer added overhead while collecting compiler-process and CCache evidence. They document observed results but do not guarantee the same saving on another host, cache state, or release. Source logs, metadata, and component evidence remain in the local `artifacts/acceptance/prebuilt-e2e-20261205/` collection; a separate evidence archive was created on 2026-12-06. Firmware binaries are not included in this report.
