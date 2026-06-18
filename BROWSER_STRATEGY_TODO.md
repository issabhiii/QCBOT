# Browser Strategy TODO (Post-Stabilization)

Current stabilization target is **Chromium-only** for correctness, deterministic behavior, and deployment reliability.

## Current State

- Active browser runtime: `chromium`
- Multi-browser expansion is intentionally deferred until detector quality baselines remain stable in AWS.

## Future Expansion Checklist

### Chromium

- Keep as baseline reference browser for all detector parity checks.
- Maintain current Docker reliability and runtime resource profile.

### Firefox

- Add browser-matrix execution path parity with Chromium.
- Verify detector output parity for:
  - layout/overflow/clipping
  - broken-assets
  - interaction probes
- Add CI parity tests before enabling in production config.

### WebKit

- Add browser-matrix execution path parity with Chromium.
- Verify timing-sensitive detectors and network instrumentation behavior.
- Add CI parity tests before enabling in production config.

## Gate Before Enabling Firefox/WebKit

1. Detector correctness stable on Chromium.
2. False-positive rate acceptable.
3. Scan duration within deployment budget.
4. Report quality stable (no flood/duplication regressions).
5. Docker/runtime reliability verified in AWS.
