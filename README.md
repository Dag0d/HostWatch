# HostWatch

HostWatch is the Home Assistant custom integration for Linux hosts monitored by the separate HostWatch agent.

The agent repository lives here:

- Agent: [github.com/Dag0d/HostWatch-Agent](https://github.com/Dag0d/HostWatch-Agent)

## Features

HostWatch currently provides:

- SSDP-based pairing discovery or manual pairing by IP address or hostname
- periodic heartbeats and metric uploads from each node
- sensors for CPU, load, memory, root filesystem, last boot, and optional temperatures
- APT update checks
- an explicit APT packages `update` entity per node, powered by a manual snapshot action
- Raspberry Pi bootloader checks
- a Home Assistant integrated maintenance panel with live output
- a Home Assistant `update` entity for signed HostWatch agent releases
- on-demand summaries for APT and Raspberry Pi bootloader updates
- HACS-ready packaging for the integration repository

The Last Boot timestamp sensor appears after a node reports its boot time with
agent `2026.12.0` or later. It replaces the legacy uptime sensor. Update dashboards
and automations that reference `sensor.hostwatch_<node_name>_uptime_seconds` to
use `sensor.hostwatch_<node_name>_boot_time`. In an Entities card, use
`time_format: relative` to display the time since boot.

## Repository Contents

- [`custom_components/hostwatch`](custom_components/hostwatch): the Home Assistant integration
- [`docs/architecture.md`](docs/architecture.md): architecture and security model
- [`docs/agent_updates.md`](docs/agent_updates.md): how the integration consumes signed agent releases
- [`hacs.json`](hacs.json): HACS metadata

## Installation

You need Home Assistant 2026.4 or newer and a Linux host running the
[HostWatch Agent](https://github.com/Dag0d/HostWatch-Agent/tree/main/agent).
Home Assistant needs to reach the node during pairing over TCP port 48221 by
default. The node needs to reach the internal or external Home Assistant URL
selected in the agent configuration.

1. In HACS, add `Dag0d/HostWatch` as a custom repository of type Integration,
   then download HostWatch. For a manual installation, copy
   `custom_components/hostwatch` into your Home Assistant configuration directory.
2. Restart Home Assistant and start the agent in pairing mode on the node.
3. Go to **Settings → Devices & services**. Open the discovered HostWatch node
   or select **Add integration → HostWatch** and enter the node's IP address
   or hostname and pairing port. Use the default port unless you configured a
   different one on the agent.
4. Approve the pairing request on the node. Its entities appear as the agent
   starts sending data.

### Reconnect an Existing Node

1. On the node, run `sudo hostwatch-agent pair` (omit `sudo` if logged in as root).
2. In **Settings → Devices & services → HostWatch**, use **Reconfigure** on the
   existing node entry, or open the reauthentication prompt if HA shows one.
3. Enter the node's current address and pairing port. Approve the request on
   that same node.
4. Restart the running agent with `sudo systemctl restart hostwatch-agent` so it
   reads its new credentials. Home Assistant keeps the device, entities, and
   any entity IDs you customized.

The Operating State binary sensor turns off when contact is lost. Measurements
and update entities become unavailable instead of displaying stale values.

## Secure transport upgrade

Install HostWatch integration 2026.12.3 or later first. Select Install on the
agent update entity. Standard root-managed systemd installations use the signed
2026.12.3 bridge to reach 2026.12.4. The bridge checks system Python (3.10+)
and installs python3-cryptography through existing APT sources only if needed.
No new pairing is required. Custom paths and nonstandard service accounts
require a manual installer update. Check the hostwatch-v2-migration journal if
the old agent remains installed. For a later selected release, HA queues that
exact version once secure metrics arrive within one hour of the request.
For fresh pairing or reconfiguration, enter the entire one-time code shown
in the agent terminal. Re-pair to rotate any previously exposed credentials.
Use HTTPS where possible: v2 protects payloads, not HTTP paths or metadata.

## Maintenance Panel

The integration automatically adds **HostWatch** to the Home Assistant sidebar
for administrators. No YAML, frontend resource, or separate installation is
required. Open it from the sidebar or use the configuration link on a node's
device page. Both open inside Home Assistant, including in the Companion app.
Enable maintenance mode on the node before running commands or viewing their
terminal output. The panel uses the current Home Assistant connection.

User-initiated maintenance activation, agent refresh and APT preparation require
administrator rights. Trusted system automations remain supported. Pending
commands expire after five minutes, or sooner if the original maintenance window
ends. Native updates have their own five-minute dispatch deadline. These limits
do not interrupt a running installation. Old pending commands without deadlines
are discarded. Terminal output is cached in memory only, for up to ten minutes
after the last chunk (131,072 characters per run, at most ten runs per node).

## Actions

The actions are available from **Developer tools → Actions** and in automations.

| Action | Behavior |
| --- | --- |
| `hostwatch.get_apt_summary` | Summarizes reported APT package counts and check times. |
| `hostwatch.get_bootloader_summary` | Summarizes Raspberry Pi bootloader status and pending updates. |
| `hostwatch.prepare_apt_updates` | Queues an APT refresh and upgrade preview for supported nodes. The response describes what was queued. The update entity changes when the node sends its results. |
| `hostwatch.refresh_agent_updates` | Refreshes signed agent release metadata from GitHub. |

Both summary actions accept optional `device_id`, `create_notification`
(default `true`) and `include_raw` (default `false`). They can return
structured data to an automation. The APT preparation action also accepts
`device_id` and can return queue metadata. Omit `device_id` to target all
HostWatch nodes selected by the action. APT preparation skips nodes known not to
support APT and reports an error if nothing can be queued. The release refresh
has no inputs and reports failures without clearing the last known release.

## Removal

In **Settings → Devices & services → HostWatch**, use the menu for the node
you want to remove and select **Delete**. Home Assistant removes the node's
entities and HostWatch deletes its pairing and queued commands on the HA side.
To remove HostWatch entirely, delete all node entries, remove the integration
in HACS (or remove `custom_components/hostwatch` for a manual installation),
and restart Home Assistant. The agent runs independently. Use its
[uninstall instructions](https://github.com/Dag0d/HostWatch-Agent/tree/main/agent#installation)
if you also want to remove it from the node.

## HACS

This repository is structured to work as a HACS custom integration repository:

- `custom_components/hostwatch` contains the integration
- `hacs.json` is present at the repository root
- Hassfest workflow is included
- HACS validation workflow is included

HACS should track only this repository's releases, while HostWatch agent updates are sourced from the separate agent repository.

## Integration Quality

HostWatch tracks the [Home Assistant Bronze and Silver requirements](https://contributors.home-assistant.io/core/quality-scale/rules/#silver)
in its [quality checklist](custom_components/hostwatch/quality_scale.yaml),
including notes where the rules differ for a custom integration. The Home
Assistant manifest tier remains [`custom`](https://contributors.home-assistant.io/core/quality-scale/tiers/#custom);
the checklist is a project assessment, not an official Home Assistant rating.

Run the integration tests with Python 3.14. CI requires 100% line coverage
of the config flow and more than 95% of every Python module:

```sh
python -m pip install -r requirements-test.txt
python -m pytest --cov --cov-report=term-missing --cov-report=json
python tests/check_coverage.py
```

## Documentation

- Architecture and security model: [`docs/architecture.md`](docs/architecture.md)
- Signed agent update consumption: [`docs/agent_updates.md`](docs/agent_updates.md)
- Agent repository: [github.com/Dag0d/HostWatch-Agent](https://github.com/Dag0d/HostWatch-Agent)
