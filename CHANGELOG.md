# Changelog

This project follows Semantic Versioning. Releases and Git tags use `vMAJOR.MINOR.PATCH`.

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
