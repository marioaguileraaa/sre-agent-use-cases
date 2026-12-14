---
name: orphaned-resources
description: Find Azure resources that nothing uses any more (unattached disks, unused public IPs and network cards, empty App Service plans, old snapshots, idle gateways and more), flag the types that cost money and give each team its own list to clean up. Use when the user asks about orphaned azure resources, wants the report, the latest status, what changed since the last report, or to publish it.
---

# Orphaned Azure resources

**Business value:** Find Azure resources that nothing uses any more (unattached disks, unused public IPs and network cards, empty App Service plans, old snapshots, idle gateways and more), flag the types that cost money and give each team its own list to clean up.
**Data sources:** orphans (Azure Resource Graph) - read-only, with the agent managed identity.
**Publishing target:** none (thread only). **History / comparison:** none.

## Tool

Always use `run-orphaned-resources`. Never answer from memory or invent numbers.

| Parameter | Values | Use |
|---|---|---|
| `mode` | `report` (default), `discover`, `self_test` | `report` for any status question; `discover` to troubleshoot data/columns; `self_test` only to prove the tool works without Azure access |
| `publish` | `no` (default), `yes` | `yes` only when the user asks to publish/save/share or in the scheduled run |
| `lookback_days` | integer, 0 = default 7 | when the user gives a period ("last 30 days") |

## Workflow

1. Call `run-orphaned-resources` with `mode=report` (and `lookback_days` if the user gave a period).
2. Check `status`:
   - `OK` - answer with the structure below.
   - `PARTIAL` - answer with the data you have and say clearly which source failed (`sources[].status`, `sources[].error`); a failed source is **unknown, not zero**.
   - `FAILED` - do not show a report. Explain the error with the troubleshooting table and give the exact fix.
   - `SIMULATED` - only after `self_test`: say the data is synthetic.
3. If the user asks to publish, call again with `publish=yes` and give the `published[].url` links.

## Answer structure (user's language)

1. **Verdict** - one sentence: healthy / needs attention / critical, with the count of critical+high findings.
2. **Key indicators** - table of `kpis` with the change versus `previous_report_utc` from `comparison.kpis` (arrow and delta; say "first run" if there is no history).
3. **What changed** - `new_findings` and `resolved_findings` since the previous report.
4. **Top findings** - up to 10 from `top_findings`, most severe first, with the affected item.
5. **Report** - links from `files`: the HTML report first, then the PDF (same design, for e-mail and printing), then CSV/JSON; and `published` when present. Never rebuild, restyle or summarise the report into another document: deliver these files.
6. **Next step** - one concrete action for the owner of the most severe finding.

## Rules evaluated

| Rule | Severity | Title | Condition |
|---|---|---|---|
| `disk_premium_30d` | high | Premium or Ultra disk unattached for 30+ days | `Kind` = "Managed disk" AND `CostsMoney` = "yes" AND `Sku` in ["Premium_LRS", "Premium_ZRS", "PremiumV2_LRS", "UltraSSD_LRS"] AND `AgeDays` ≥ 30 |
| `plan_empty_paid` | high | Paid App Service plan with no apps | `Kind` = "App Service plan" AND `CostsMoney` = "yes" |
| `elastic_pool_empty` | high | SQL elastic pool with no databases | `Kind` = "SQL elastic pool" AND `CostsMoney` = "yes" |
| `app_gateway_no_backends` | high | Application gateway with no backend targets | `Kind` = "Application gateway" AND `CostsMoney` = "yes" |
| `vnet_gateway_unused` | high | Virtual network gateway with no connections | `Kind` = "Virtual network gateway" AND `CostsMoney` = "yes" |
| `ddos_plan_unused` | high | DDoS protection plan that protects no network | `Kind` = "DDoS protection plan" AND `CostsMoney` = "yes" |
| `disk_unattached_30d` | medium | Disk unattached for 30+ days | `Kind` = "Managed disk" AND `CostsMoney` = "yes" AND `Sku` not in ["Premium_LRS", "Premium_ZRS", "PremiumV2_LRS", "UltraSSD_LRS"] AND `AgeDays` ≥ 30 |
| `snapshot_old` | medium | Snapshot older than 90 days | `Kind` = "Snapshot" AND `CostsMoney` = "yes" AND `AgeDays` > 90 |
| `public_ip_unassociated` | medium | Public IP address not associated | `Kind` = "Public IP address" AND `CostsMoney` = "yes" |
| `load_balancer_idle` | medium | Load balancer with no backends | `Kind` = "Load balancer" AND `CostsMoney` = "yes" |
| `nat_gateway_unused` | medium | NAT gateway not attached to a subnet | `Kind` = "NAT gateway" AND `CostsMoney` = "yes" |
| `private_endpoint_disconnected` | medium | Private endpoint disconnected from its service | `Kind` = "Private endpoint" AND `CostsMoney` = "yes" |
| `disk_unattached_recent` | low | Disk unattached for less than 30 days | `Kind` = "Managed disk" AND `CostsMoney` = "yes" AND (`AgeDays` < 30 OR `AgeDays` is empty) |
| `private_dns_unlinked` | low | Private DNS zone with no virtual network links | `Kind` = "Private DNS zone" AND `CostsMoney` = "yes" |
| `plan_empty_free` | low | Free or consumption App Service plan with no apps | `Kind` = "App Service plan" AND `CostsMoney` = "no" |
| `nic_unattached` | low | Network interface not attached | `Kind` = "Network interface" AND `CostsMoney` = "no" |
| `nsg_unused` | low | Network security group not associated | `Kind` = "Network security group" AND `CostsMoney` = "no" |
| `route_table_unused` | low | Route table not associated | `Kind` = "Route table" AND `CostsMoney` = "no" |
| `vnet_no_subnets` | low | Virtual network with no subnets | `Kind` = "Virtual network" AND `CostsMoney` = "no" |

## Indicators

| Indicator | Calculation | Better when |
|---|---|---|
| Orphaned resources | count | lower |
| Of types that cost money | count where `CostsMoney` = "yes" | lower |
| Unattached disk capacity | sum of `SizeGB` where `Kind` = "Managed disk" | lower |
| Standard public IPs | count where `Kind` = "Public IP address" AND `Sku` = "Standard" | lower |
| Managed disks | count where `Kind` = "Managed disk" | lower |
| Snapshots | count where `Kind` = "Snapshot" | lower |
| Public IP addresses | count where `Kind` = "Public IP address" | lower |
| App Service plans | count where `Kind` = "App Service plan" | lower |
| Load balancers | count where `Kind` = "Load balancer" | lower |
| NAT gateways | count where `Kind` = "NAT gateway" | lower |
| Application gateways | count where `Kind` = "Application gateway" | lower |
| Virtual network gateways | count where `Kind` = "Virtual network gateway" | lower |
| SQL elastic pools | count where `Kind` = "SQL elastic pool" | lower |
| Private endpoints | count where `Kind` = "Private endpoint" | lower |
| Private DNS zones | count where `Kind` = "Private DNS zone" | lower |
| DDoS protection plans | count where `Kind` = "DDoS protection plan" | lower |
| Network interfaces | count where `Kind` = "Network interface" | lower |
| Network security groups | count where `Kind` = "Network security group" | lower |
| Route tables | count where `Kind` = "Route table" | lower |
| Virtual networks | count where `Kind` = "Virtual network" | lower |

## Troubleshooting

| `sources[].status` | Meaning | Fix |
|---|---|---|
| `FORBIDDEN` / `UNAUTHORIZED` | The agent managed identity lacks the permission | Grant the permission listed in the setup guide for that source, wait 5-10 minutes, run again |
| `NOT_FOUND` | Workspace, site, folder, file or container does not exist | Check the value in CONFIG (run `mode=discover`) |
| `BAD_REQUEST` | Query or path rejected | Fix the query in CONFIG; test it in the portal first |
| `CONFIG_ERROR` | Placeholder `<...>` still in CONFIG or missing identity | Edit CONFIG in the tool code |
| `AUTH_FAILED` | No managed identity token | Check the agent identity; `identity_client_id` or `AZURE_CLIENT_ID` |
| `NETWORK_ERROR` / `HTTP_ERROR` | Transient | Run again later |

## Guardrails

- Read-only: never change Azure resources, permissions or files other than publishing this report when asked.
- Never invent values, owners or dates; unknown is not zero.
- Do not paste the full CSV in chat; give the links.
