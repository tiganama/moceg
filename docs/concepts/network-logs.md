# Network logs

Firewall logs, NetFlow exports, proxy and access logs share one structure: a source, a destination,
usually a port, a size and a time. Moceg profiles who talks to whom and flags hours that are unusual
**for that source**, using each source's own baseline rather than one global threshold.
Code: `src/moceg/logs.py`.

## When it runs

Two columns of IP addresses (or columns named like `ip`, `host`, `addr`, `mac`, `hostname`) are
read as source and destination (names like `src`, `source`, `client`, `sip` versus `dst`,
`dest`, `server`, `dip` decide which is which). Optional: a port column (`dport`, `dst_port`), a size
column (`bytes`, `packets`, `length`) and a timestamp.

## What it reports

* **Volume**: events, distinct sources, destinations and pairs, total volume, first and last event.
* **Top sources, destinations, pairs and ports** by number of events.
* **Rare ports**: ports used at most once per 10,000 events (at least once) and by at most three
  sources. Scans light up here.
* **Activity by hour of day.**

With a timestamp, events are grouped per source per hour, and three tests run:

**Bursts.** For each source with at least 6 active hours, its usual hourly count is the median of its
hours, and its spread the MAD. An hour is a burst when it has at least 50 events and

```text
events > median + 8 × max(1.4826 × MAD, 1)
```

A busy server that always sends 5,000 events an hour is not flagged at 5,200; a workstation that
usually sends 20 is flagged at 900.

**Scans.** One source touching at least 100 distinct ports, or 100 distinct destinations, within an
hour, and more than 20 times the typical (median) source-hour.

**New destinations.** Source–destination pairs first seen in the last 30% of the period, for sources
that were already active before: a known machine starting to talk to new hosts.

## Example: the example network log

20 workstations send about 20 events an hour each to 60 servers over 48 hours (20,785 events). Two
things were planted: `10.0.0.12` sends 900 extra events in one hour, and `10.0.0.7` probes 600
ports on one server in ten minutes.

```text
Logs (src_ip → dst_ip): 20,785 events, 20 sources, 60 destinations, 2 bursts, 1 scans
```

| Finding | Source | Hour | Detail |
| --- | --- | --- | --- |
| burst | 10.0.0.12 | 2026-03-02 06:00 | 925 events, usually 20 (MAD 5.19) |
| burst | 10.0.0.7 | 2026-03-03 02:00 | 600 events, usually 21 |
| scan | 10.0.0.7 | 2026-03-03 02:00 | 600 distinct ports, 1 destination |

Ports 1000 to 1599 each appear once from one source, so they top the rare-port list. The
[classes](classes-and-anomalies.md) module separates workstations (send only, many counterparties)
from servers (receive only), and lists the scanned server `172.16.0.9` as fitting no class (74% of
its events at night, two thirds of them tiny 60-byte probes).

## Limits

* Without a timestamp, only volumes, tops and rare ports are reported.
* Baselines need history: a source seen in fewer than 6 hours is never called bursty.
* The tests look at counts, not payloads. A slow scan spread over many hours stays under the
  hourly thresholds; use the rare-port list and the [classes](classes-and-anomalies.md) for those.
