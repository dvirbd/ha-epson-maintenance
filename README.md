# Epson Print Maintenance for Home Assistant

Keep an Epson inkjet active with useful, low-ink maintenance printing, managed
entirely inside Home Assistant. Initially supports **Epson EcoTank L3250**.

No external worker, container, MQTT broker, Home Assistant token, CUPS server or
printer driver is required. Home Assistant connects directly to the printer over
certificate-pinned HTTPS/IPPS. There are no head-cleaning or counter-reset commands.
This is a community project, not affiliated with Epson.

## Installation

Requires Home Assistant 2026.11 or newer. Back up Home Assistant before installing.

1. Open **Settings > Marketplace**. Read and accept its initial warning if you agree.
2. Choose **Add from link** and enter `https://github.com/dvirbd/ha-epson-maintenance`.
   The Marketplace may require you to connect GitHub for a custom repository.
3. Install **Epson Print Maintenance**. Restart only if Home Assistant requests it.
4. Open **Settings > Devices & services > Add integration > Epson Print Maintenance**.
5. Enter the printer's IP address or hostname. The integration detects its model,
   stable identity and required print/counter capabilities.
6. Confirm that the detected printer and local certificate fingerprints are yours.
7. Choose the maintenance interval, daily check time, page and notification options.
   Automatic printing is **disabled by default**. Inspect a manual test before enabling it.

For a manual installation, copy `custom_components/epson_maintenance` into the
Home Assistant configuration directory, restart, then follow steps 4-7. No YAML
editing is needed. Runtime operation never requires a GitHub or HA access token.

## Features and controls

- Lifetime colour and black counters, sampled hourly by default from Epson Web Config.
  Configure the routine polling interval (1-1440 minutes) in integration options.
- Colour activity from any source updates the timer; black-only increments do not.
- Last colour activity, elapsed days, calculated next check due, last maintenance,
  maintenance page count, printer connectivity and status sensors.
- Local print button, automatic enable switch, interval number, daily time entity
  and Notes/minimal page selector. Additional settings are in integration options.
- Persistent HA notifications, plus an optional existing `notify.*` destination.
  Failure and overdue notifications can be enabled independently; overdue defaults
  to 14 days. Both periodic printing and overdue checks follow the enable switch.
- All dates follow the Home Assistant timezone. Intervals are full 24-hour days,
  evaluated once per local day after the configured time. A check missed while HA
  was stopped can run once after restart that day; there is no backlog of pages.

The next-due sensor is a calculated slot even while automatic printing is disabled.
Its `automatic_enabled` attribute indicates whether printing is enabled. Manual
printing can be used with automatic maintenance disabled.

## Pages

**Notes:** one portrait A4 sheet split into two cuttable half-page notepads, ruled
writing lines, a Notes heading, blank date space and a thin C/M/Y/K strip.

**Minimal:** one A4 sheet with only a small C/M/Y/K strip. Both are one-sided,
one-copy colour jobs at the printer's supported 360 dpi PWG Raster resolution.
The PDF files are included for preview/manual use; IPP sends the bundled PWG assets.
Rebuilding assets is optional and needs ReportLab, Pillow and Poppler; see
`tools/build_assets.py`. These are not runtime dependencies.

## Optional printer diagnostics

Two diagnostic sensors, **General printer state** (`idle`, `printing`, `stopped`)
and **Last printer boot**, are registered disabled by default. Enable either under
Settings > Devices & services > Epson Print Maintenance > Entities. Both values
come from one IPP Get-Printer-Attributes response within the existing counter-poll
cycle. There is no separate diagnostic scheduler or increase in polling frequency.
The additional request is made only when at least one diagnostic sensor is enabled.
With both disabled, no routine diagnostic IPP request is sent.

Diagnostic requests respect the configured routine interval, including during
frequent active-job counter verification. A fresh response can also be reused for
print readiness, and data already returned by a readiness check can update the
optional diagnostics. Diagnostic failure does not invalidate a successful colour
counter sample. Standard Home Assistant Update entity can explicitly refresh a
diagnostic sensor through the same shared pipeline; this is not automatic polling.

These are sampled observations, not live activity notifications. The boot timestamp
is estimated from IPP uptime; tiny clock/network rounding differences are stabilised.
A last-sample attribute shows when diagnostics were collected. Enabling a sensor
normally waits for the next existing poll; it does not start an independent timer.
They replace the general-state/uptime diagnostics of HA's original IPP integration.
Removing that monitoring integration does not disable IPP on the printer or change
network print queues. This integration talks directly to the printer.

## What counts as successful

Sending a command is not success. The integration records a printer-confirmed
maintenance page only when the exact job identity reports completed, colour mode,
at least one completed impression, and no error/abort completion reason.

Job creation intent is saved before Create-Job. Job ID/UUID and document-send intent
are synchronously saved before sending the document. A network timeout or restart
never automatically resends the document. The integration reconciles that same
job, and never cancels another job that reused an ID.

Only one attempt, manual or automatic, is allowed per local day. Offline, busy or
error-state printers receive no new document. A stalled matching job is cancelled
after five minutes, when reachable. If power/network is lost mid-job, cancellation
cannot be delivered until communication returns. An uncertain job blocks further
documents until reconciled; this is necessary to avoid blind duplicate printing.
Counter growth alone does not attribute a lost maintenance job to this integration,
because another device may have printed at the same time.

## Counter persistence and reset handling

Counters, observation time, last colour activity, maintenance history, daily guards
and pending job identity live in HA's persistent storage. Invalid, missing,
non-integer, negative, inconsistent or implausible samples are ignored, never zeroed.
The first sample establishes a baseline; it does not invent a recent print date.

A decrease does not indicate a print. Two consistent lower samples are needed to
accept a reset, retaining the prior activity date. This avoids treating a single
bad low response followed by a normal response as a new print. After an observation gap longer than twice the configured polling interval plus a minute,
exact print time is unknown: the earlier poll boundary is used conservatively
so an old print is not assumed to have happened just now.

For migration, the administrator-only **Import maintenance history** action accepts
Unix timestamps and a completed-page count once, before this integration prints a
new maintenance page. It does not alter printer counters. Remove old automations
only after the new integration and its real print path have been verified.

## Polling and sleep

Routine counter polling defaults to **60 minutes** and is editable in the setup/options UI.
A fresh counter read is made before the daily maintenance decision even when the
routine sample is not yet due. Manual printing also forces a fresh read. The daily
decision and preflight reuse the same fresh sample instead of requesting it twice.
During active verification, IPP job status is checked every three seconds and counters
can be sampled at most three minutes apart. Old uncertain jobs fall back to the
routine reconciliation interval while continuing to block blind resubmission.

Poll-attempt timing survives reload/restart, so restarting HA does not itself force
an extra routine read inside the configured window. Availability and counters are
last-known observations, not a continuous live power check; counter attributes show
the last valid sample time. The internal 20-second scheduling callback normally
makes no network request between due polls. No keep-awake, ping, SNMP or extra
sleep-detection probes are sent by this integration.

Whether a Web Config HTTPS read wakes the physical print engine is firmware-dependent.
An HTTP response or IPP idle status does not prove that the printer is awake or
asleep. This integration has no verified sleep-state/energy telemetry and cannot
guarantee that a poll is wake-free. Physical LED observation or independent power
measurement is needed to establish that for a particular device. Epson describes
a slowly pulsing power LED as sleep mode in its [power-saving FAQ](https://www.epson.eu/en_EU/faq/KA-01972/contents).
Other integrations (including a separately configured IPP integration), vendor
software and network clients can still poll independently. Their polling is not
changed by this integration's interval setting.

## Notifications and troubleshooting

Configure notifications under **Settings > Devices & services > Epson Print
Maintenance > Configure**. `persistent_only` keeps alerts inside HA; mobile delivery
uses an already-configured `notify.*` action. No user-specific destination is bundled.

- **Unsupported model/capabilities:** setup refuses to guess. Initially only the
  L3250 profile is enabled. Future models need a tested profile, colour/black counter
  validation and compatible colour PWG/IPP operations.
- **Unavailable:** check printer power and HA network access to HTTPS port 443 and
  IPPS port 631. The printer must serve separated usage counters in Web Config.
- **Certificate changed:** reconfigure the printer in HA and explicitly confirm
  the new fingerprints after verifying the device. Trust is never silently refreshed.
- **Already attempted today:** this protects against duplicate/manual double presses.
- **Uncertain history or identity:** inspect output and the printer queue. Do not
  delete storage or remove/re-add the integration to force a print. If history is
  genuinely lost, stop printing and obtain help before any reviewed state repair.

## Limits

Firmware completion confirms a completed page, not optical ink quality or clear
nozzles. A colour-classified page may use only some inks. No reliable per-ink usage
timestamps are available in this implementation, and Epson controls the final ink
separation of the supported sRGB raster (including dedicated black-ink use).
Regular printing cannot guarantee prevention of every clog. There is no automatic
head cleaning and no generic-total-page fallback for colour activity.

## Privacy and development

Printer addresses, UUIDs, certificate pins, counters and notification destinations
are stored only in your local HA installation. No telemetry is sent by this
integration. Source and tests contain only synthetic printer data. Diagnostics
exclude addresses, certificate pins, job identifiers and usage counts. GitHub and
the Marketplace may make their normal installation/update requests.

Linux development/CI uses Python 3.14 and `pip install -r requirements-dev.txt`.
Run `pytest`, `ruff check .`, `ruff format --check .`, and
`python tools/check_privacy.py`. HA's pytest fixtures require Linux; the pure state
machine tests can also run on Windows without that plugin's auto-loading.
The fixture package currently pins HA 2026.10.4; production support is gated at
2026.11 and installation is validated separately against the target HA version.

Releases use Semantic Versioning and Git tags; update through the Marketplace.
Please include redacted diagnostics and firmware/model information in bug reports,
not tokens, private addresses, printer serial numbers or unredacted HTML pages.


### Recovering an uncertain job (administrator only)

For `uncertain_history_lost`, `uncertain_job_identity`, or `uncertain_cancellation`,
inspect physical output and clear pending jobs at the printer and originating
clients. Ensure no delayed client will resend an old document. In Developer Tools,
Actions, select `epson_maintenance.resolve_uncertain_job`, choose the printer,
copy Maintenance status's `pending_job_name` into `expected_job_name`, and explicitly
confirm that the output and queue were checked.

The action requires an administrator and a reachable, idle printer with an empty
queue. A stale name, busy printer or communication failure preserves the block.
The complete uncertain record and administrator identity are archived in local
persistent storage. Counters, successful history and maintenance totals remain
unchanged. Recovery does not print or assume success and blocks further attempts
until the next local day. Never delete storage to clear a pending job.

Automatic maintenance is deferred while a counter reset awaits a second valid
sample. Polling cadence is unchanged; manual printing keeps its existing checks.
Missing, empty or duplicate required IPP groups are treated as printer errors,
preserving pending job checkpoints.
