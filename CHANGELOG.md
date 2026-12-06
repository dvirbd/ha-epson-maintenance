## 0.3.1

- Add administrator-confirmed uncertain-job recovery, exact identity matching,
  empty-queue verification, persistent audit history and no same-day retry.
- Handle missing, empty and duplicate required IPP groups as printer errors.
- Defer automatic maintenance until a suspected counter reset is confirmed.
- Preserve existing settings, entities, polling cadence and verification.

# Changelog

This project follows Semantic Versioning. Releases and Git tags use `vMAJOR.MINOR.PATCH`.

## 0.3.0 - 2026-12-07

- Add optional, disabled-by-default diagnostic sensors for global printer state and last boot time.
- Collect both in one IPP attributes response during the existing poll, only when at least one sensor is enabled.
- Keep the same polling interval and scheduler, with no extra diagnostic polling during active job verification.
- Reuse fresh diagnostic attributes for print readiness; isolate diagnostic failures from counter monitoring.
- Support standard on-demand entity refresh through the same shared poll pipeline.

## 0.2.0 - 2026-12-07

- Default routine counter polling to once per hour, configurable from 1 to 1440 minutes in the UI.
- Force a fresh counter read before each daily print decision, without duplicating the preflight read.
- Preserve three-second job verification and up-to-three-minute counter sampling during active verification.
- Persist poll timing to avoid extra reads on reload and back off old uncertain-job reconciliation.
- Account for the configured interval when detecting a monitoring outage; expose last valid sample metadata.
- Document sleep/wake limits and interaction with other printer-monitoring integrations.

## 0.1.1 - 2026-12-07

- Fix history import after HA imports the integration's time platform.
- Validate all imported timestamps before changing history.
- Add a native HA regression test for administrator history import and its one-time guard.

## 0.1.0 - 2026-12-07

- First local Home Assistant integration for Epson L3250.
- UI setup, model/capability detection and explicit local certificate trust.
- Three-minute lifetime colour/black counter monitoring with persistent baselines.
- Restart-safe IPPS job verification and duplicate suppression.
- Useful Notes and minimal maintenance pages bundled as PWG Raster.
- Native sensors, button, switch, number, time and page selection entities.
- Configurable failure/overdue notifications through local HA actions.
- One-time administrator history import for migration from an earlier setup.
