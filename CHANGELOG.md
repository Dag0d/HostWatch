# Changelog

## 2026.12.4

The maintenance panel no longer appears in the Home Assistant sidebar. Administrators can still open it from the configuration link on each node's device page, including in the Companion app. No agent update is required.

## 2026.12.3

- Pair using a terminal-only one-time code and a pinned TLS certificate.
- Authenticate and encrypt v2 webhook payloads, reject replays and disable legacy transport after the first secure request.
- Require administrator access for user-initiated maintenance activation, agent refresh and APT preparation.
- Expire pending commands, bound terminal history in memory and acknowledge secure command delivery.
- Route legacy agent upgrades through the signed migration bridge and confirm completion from secure metrics.

Update this integration first and restart Home Assistant. Then select Install on the agent update entity. Existing nodes retain their IDs. Re-pair if the previous secret may have been exposed.
