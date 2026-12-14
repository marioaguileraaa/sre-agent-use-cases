"""sre-usecase-builder-kit - turn a use-case spec into a tested Azure SRE Agent Python tool and the 4 Builder blocks.

Operations (parameter `operation`):
  catalog      compact index of recipes, source types, operators and spec fields; spec_json=<recipe|source type|spec|
               operators|all> returns the details of that topic (e.g. the full spec of a recipe to copy); spec_json=<the
               user's idea in plain words> returns the recipes that match it
  environment  what the agent managed identity can see: subscriptions, Log Analytics workspaces, storage accounts,
               Azure roles and Microsoft Graph app roles already granted
  probe        build the tool from `spec_json` and run it LIVE in discover mode: real columns, field check, permission fixes
               (spec_json={"recipe": "<name>", ...overrides} starts from a recipe as is)
  scaffold     validate `spec_json`, generate the tool, lint it, run its self_test (network blocked), run a live check
               when the agent identity is available, then write the 4 Builder blocks + setup guide to the thread
  brand        spec_json={"website": "https://www.customer.com"} (or logo_url): reads the customer's site, proposes logo,
               colours and font, caches the logo for scaffold and returns a branded sample report (HTML + PDF) to show
  get          spec_json='<name>/<part>[/<page>]' returns a generated part page by page (answer, tool, config, skill,
               subagent, task, permissions, tests, setup, iac, code, spec)
  lint         static safety and contract checks for any Python tool passed in `code`
Every answer fits the ~4,000-character tool-result budget of Azure SRE Agent; long content is paged or saved to files.
The kit is read-only: it never creates, changes or deletes Azure resources, permissions or Builder objects.
"""
import ast
import base64
import contextlib
import difflib
import hashlib
import io
import json
import os
import pprint
import re
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

KIT_VERSION = "3.2.1"
ARM = "https://management.azure.com"


def main(operation: str = "catalog", spec_json: str = "", code: str = "") -> dict:
    """Entry point. Kept at the top so the Builder Test playground detects the parameters; the logic is _kit_main."""
    return _kit_main(operation, spec_json, code)


# While embedded, the template's main() is renamed so Builder only detects the kit's own main().
TEMPLATE = r'''__TEMPLATE__'''.replace("\ndef __TEMPLATE_MAIN__(", "\ndef main(")

SEVERITIES = ["critical", "high", "medium", "low", "info"]
TOOL_NAME_MAX = 36  # Tool Name limit of the SRE Agent portal; a generated tool is named run-<name>
NAME_MAX = TOOL_NAME_MAX - len("run-")
OPERATORS = {
    "eq": "equals value (case-insensitive text)", "ne": "differs from value", "in": "is one of value[list]",
    "not_in": "is not one of value[list]", "contains": "contains value (text)", "regex": "matches regex value",
    "gt": "number > value", "gte": "number >= value", "lt": "number < value", "lte": "number <= value",
    "empty": "is empty or missing", "not_empty": "has a value", "expired": "date is in the past",
    "expires_within_days": "date is within the next value days (includes already expired)",
    "older_than_days": "date is older than value days", "newer_than_days": "date is within the last value days",
}
NO_VALUE_OPS = {"empty", "not_empty", "expired"}
AGGREGATIONS = {"count": "rows (after optional where)", "distinct": "distinct values of field", "sum": "sum of field",
                "avg": "average of field", "max": "max of field", "min": "min of field"}
CRON_PRESETS = {"hourly": "0 * * * *", "daily": "0 7 * * *", "weekdays": "0 7 * * 1-5", "weekly": "0 7 * * 1",
                "monthly": "0 7 1 * *"}

SOURCE_TYPES = {
    "log_analytics": {
        "required": ["workspace_id", "query"], "optional": ["max_rows", "sample_rows"], "permission": "log_analytics",
        "notes": "workspace_id = workspace customerId GUID (operation environment lists them). KQL. Use ago({days}d) "
                 "for the lookback window. Project only the columns you need and give them stable names.",
    },
    "resource_graph": {
        "required": ["query"], "optional": ["subscriptions", "explode", "max_rows", "sample_rows"], "permission": "reader",
        "notes": "Azure Resource Graph KQL (tables resources, advisorresources, healthresources, securityresources, "
                 "patchassessmentresources, servicehealthresources). Paged automatically. Omit subscriptions = all visible.",
    },
    "graph": {
        "required": ["path"], "optional": ["advanced_query", "explode", "max_rows", "sample_rows"], "permission": "graph",
        "notes": "Microsoft Graph GET path such as v1.0/applications?$select=... Paged by @odata.nextLink. Use explode to "
                 "turn an array property (passwordCredentials) into one row per element (fields become prop.child; parents with an empty array are dropped).",
    },
    "arm": {
        "required": ["path"], "optional": ["explode", "max_rows", "sample_rows"], "permission": "reader",
        "notes": "Azure Resource Manager GET path starting with /subscriptions/... and including ?api-version=. Paged by nextLink.",
    },
    "cost_management": {
        "required": ["scope"], "optional": ["group_by", "body", "sample_rows"], "permission": "cost",
        "notes": "scope = /subscriptions/<id> or /subscriptions/<id>/resourceGroups/<rg>. Default body: ActualCost for the "
                 "lookback window grouped by group_by (ResourceGroupName, ServiceName, ResourceId, MeterCategory...). "
                 "Columns: Cost, <group_by>, Currency.",
    },
    "adx": {
        "required": ["cluster_url", "database", "query"], "optional": ["max_rows", "sample_rows"], "permission": "adx",
        "notes": "Azure Data Explorer KQL. cluster_url like https://<cluster>.<region>.kusto.windows.net",
    },
    "sharepoint_file": {
        "required": ["folder"], "one_of": [["site_id", "site_url"]],
        "optional": ["file", "pattern", "sheet", "header_row", "all_sheets", "delimiter", "json_path", "max_rows", "sample_rows"],
        "permission": "sharepoint_read",
        "notes": "Reads the most recently modified file in folder that matches file/pattern (default *.xlsx) in memory: "
                 ".xlsx/.xlsm (openpyxl), .csv (; or , detected) or .json. site_url like https://contoso.sharepoint.com/sites/Ops. "
                 "folder is relative to the default document library root, e.g. Informes/ADFS.",
    },
    "blob_file": {
        "required": ["account", "container"], "optional": ["prefix", "file", "pattern", "sheet", "header_row", "all_sheets",
                                                          "delimiter", "json_path", "max_rows", "sample_rows"],
        "permission": "blob_read",
        "notes": "Reads the newest blob under prefix matching file/pattern (default *.csv). Same formats as sharepoint_file.",
    },
}

GRAPH_ROLES = [
    (r"(applications|serviceprincipals)", "Application.Read.All"), (r"users/[^/]+/authentication", "UserAuthenticationMethod.Read.All"),
    (r"users", "User.Read.All"), (r"groups", "GroupMember.Read.All"), (r"auditlogs/signins", "AuditLog.Read.All + Directory.Read.All"),
    (r"auditlogs", "AuditLog.Read.All"), (r"(rolemanagement|directoryroles)", "RoleManagement.Read.Directory"),
    (r"security/alerts", "SecurityAlert.Read.All"), (r"security/incidents", "SecurityIncident.Read.All"),
    (r"devicemanagement", "DeviceManagementManagedDevices.Read.All"), (r"devices", "Device.Read.All"),
    (r"reports", "Reports.Read.All"), (r"(identity/conditionalaccess|policies)", "Policy.Read.All"),
    (r"identityprotection", "IdentityRiskyUser.Read.All"), (r"sites", "Sites.Selected"), (r"domains", "Domain.Read.All"),
    (r"(organization|subscribedskus)", "Organization.Read.All"),
]

# Detection logic adapted from dolevshor/azure-orphan-resources (Azure Orphaned Resources Workbook, Copyright (c) 2023 Dolev Shor,
# MIT License, https://github.com/dolevshor/azure-orphan-resources). One Azure Resource Graph scan, read-only (Reader).
ORPHAN_CREDIT = ("Detection logic adapted from dolevshor/azure-orphan-resources (Copyright (c) 2023 Dolev Shor, MIT License, "
                 "https://github.com/dolevshor/azure-orphan-resources).")
ORPHAN_QUERY = (
    'resources\n'
    "| where type in~ ('microsoft.compute/disks', 'microsoft.compute/snapshots', 'microsoft.web/serverfarms', 'microsoft.sql/servers/elasticpools', 'microsoft.network/publicipaddresses', 'microsoft.network/loadbalancers', 'microsoft.network/natgateways', 'microsoft.network/applicationgateways', 'microsoft.network/virtualnetworkgateways', 'microsoft.network/privatednszones', 'microsoft.network/privateendpoints', 'microsoft.network/ddosprotectionplans', 'microsoft.network/networkinterfaces', 'microsoft.network/networksecuritygroups', 'microsoft.network/routetables', 'microsoft.network/virtualnetworks')\n"
    '| extend t = tolower(type), lid = tolower(id), tagText = tostring(tags)\n'
    "| where not(tagText contains 'aks-managed' or resourceGroup startswith 'mc_')\n"
    "| join kind=leftouter (resources | where type =~ 'microsoft.sql/servers/databases' | extend lid = tolower(tostring(properties.elasticPoolId)) | where isnotempty(lid) | summarize PoolDatabases = count() by lid) on lid\n"
    "| join kind=leftouter (resources | where type =~ 'microsoft.network/connections' | mv-expand gw = pack_array(tolower(tostring(properties.virtualNetworkGateway1.id)), tolower(tostring(properties.virtualNetworkGateway2.id))) to typeof(string) | where isnotempty(gw) | summarize GatewayConnections = count() by lid = gw) on lid\n"
    '| extend diskState = tostring(properties.diskState), pools = tostring(properties.backendAddressPools), natRules = tostring(properties.inboundNatRules), tier = tostring(sku.tier)\n'
    '| extend pec = iff(array_length(properties.manualPrivateLinkServiceConnections) > 0, properties.manualPrivateLinkServiceConnections[0], properties.privateLinkServiceConnections[0])\n'
    '| extend Evidence = case(\n'
    "    t == 'microsoft.compute/disks' and (diskState =~ 'Unattached' or (isempty(managedBy) and diskState !in~ ('ActiveSAS', 'ActiveSASFrozen'))) and not(name endswith '-ASRReplica' or name startswith 'ms-asr-' or name startswith 'asrseeddisk-') and tagText !contains 'kubernetes.io-created-for-pvc' and tagText !contains 'ASR-ReplicaDisk' and tagText !contains 'asrseeddisk' and tagText !contains 'RSVaultBackup', 'Not attached to any VM',\n"
    "    t == 'microsoft.compute/snapshots' and todatetime(properties.timeCreated) < ago(90d), 'Created more than 90 days ago',\n"
    "    t == 'microsoft.web/serverfarms' and toint(properties.numberOfSites) == 0, 'No apps in the plan',\n"
    "    t == 'microsoft.sql/servers/elasticpools' and isnull(PoolDatabases), 'No databases in the pool',\n"
    "    t == 'microsoft.network/publicipaddresses' and isempty(tostring(properties.ipConfiguration)) and isempty(tostring(properties.natGateway)) and isempty(tostring(properties.publicIPPrefix)), 'Not associated with any resource',\n"
    '    t == \'microsoft.network/loadbalancers\' and countof(pools, \'/ipConfigurations/\') + countof(pools, \'"ipAddress"\') + countof(natRules, \'/ipConfigurations/\') == 0, \'No backend pool members or NAT rule targets\',\n'
    "    t == 'microsoft.network/natgateways' and coalesce(array_length(properties.subnets), 0) == 0, 'Not attached to any subnet',\n"
    '    t == \'microsoft.network/applicationgateways\' and countof(pools, \'/ipConfigurations/\') + countof(pools, \'"ipAddress"\') + countof(pools, \'"fqdn"\') == 0, \'No backend targets in its pools\',\n'
    "    t == 'microsoft.network/virtualnetworkgateways' and isnull(GatewayConnections) and isempty(tostring(properties.vpnClientConfiguration)), 'No connections and no point-to-site configuration',\n"
    "    t == 'microsoft.network/privatednszones' and toint(properties.numberOfVirtualNetworkLinks) == 0, 'No virtual network links',\n"
    "    t == 'microsoft.network/privateendpoints' and tostring(pec.properties.privateLinkServiceConnectionState.status) =~ 'Disconnected', 'Connection to its service is disconnected',\n"
    "    t == 'microsoft.network/ddosprotectionplans' and coalesce(array_length(properties.virtualNetworks), 0) == 0, 'Protects no virtual network',\n"
    "    t == 'microsoft.network/networkinterfaces' and isnull(properties.privateEndpoint) and isnull(properties.privateLinkService) and coalesce(array_length(properties.hostedWorkloads), 0) == 0 and tostring(properties) !contains 'virtualMachine', 'Not attached to a VM or private endpoint',\n"
    "    t == 'microsoft.network/networksecuritygroups' and coalesce(array_length(properties.networkInterfaces), 0) == 0 and coalesce(array_length(properties.subnets), 0) == 0, 'Not associated with any subnet or network interface',\n"
    "    t == 'microsoft.network/routetables' and coalesce(array_length(properties.subnets), 0) == 0, 'Not associated with any subnet',\n"
    "    t == 'microsoft.network/virtualnetworks' and coalesce(array_length(properties.subnets), 0) == 0, 'No subnets',\n"
    "    '')\n"
    '| where isnotempty(Evidence)\n'
    "| extend Kind = case(t == 'microsoft.compute/disks', 'Managed disk', t == 'microsoft.compute/snapshots', 'Snapshot', t == 'microsoft.web/serverfarms', 'App Service plan', t == 'microsoft.sql/servers/elasticpools', 'SQL elastic pool', t == 'microsoft.network/publicipaddresses', 'Public IP address', t == 'microsoft.network/loadbalancers', 'Load balancer', t == 'microsoft.network/natgateways', 'NAT gateway', t == 'microsoft.network/applicationgateways', 'Application gateway', t == 'microsoft.network/virtualnetworkgateways', 'Virtual network gateway', t == 'microsoft.network/privatednszones', 'Private DNS zone', t == 'microsoft.network/privateendpoints', 'Private endpoint', t == 'microsoft.network/ddosprotectionplans', 'DDoS protection plan', t == 'microsoft.network/networkinterfaces', 'Network interface', t == 'microsoft.network/networksecuritygroups', 'Network security group', t == 'microsoft.network/routetables', 'Route table', 'Virtual network')\n"
    "| extend CostsMoney = iff(t in ('microsoft.network/networkinterfaces', 'microsoft.network/networksecuritygroups', 'microsoft.network/routetables', 'microsoft.network/virtualnetworks') or (t == 'microsoft.web/serverfarms' and tier in~ ('Free', 'Shared', 'Dynamic', 'FlexConsumption')), 'no', 'yes')\n"
    "| extend Sku = iff(t in ('microsoft.network/applicationgateways', 'microsoft.network/virtualnetworkgateways'), tostring(properties.sku.name), tostring(sku.name))\n"
    "| extend SizeGB = iff(t in ('microsoft.compute/disks', 'microsoft.compute/snapshots'), toint(properties.diskSizeGB), int(null))\n"
    "| extend Since = iff(t == 'microsoft.compute/disks', coalesce(todatetime(properties.LastOwnershipUpdateTime), todatetime(properties.timeCreated)), iff(t == 'microsoft.compute/snapshots', todatetime(properties.timeCreated), datetime(null)))\n"
    "| extend AgeDays = datetime_diff('day', now(), Since)\n"
    '| extend Owner = tostring(coalesce(tags.owner, tags.Owner, tags.OWNER))\n'
    "| join kind=leftouter (resourcecontainers | where type =~ 'microsoft.resources/subscriptions' | project subscriptionId, SubscriptionName = name) on subscriptionId\n"
    '| project id, ResourceName = name, Kind, CostsMoney, resourceGroup, SubscriptionName, subscriptionId, location, Sku, SizeGB, AgeDays, Owner, Evidence, ResourceType = t'
)
ORPHAN_TYPES = [("disks", "Managed disk", "Managed disks"), ("snapshots", "Snapshot", "Snapshots"), ("public_ips", "Public IP address", "Public IP addresses"),
                ("plans", "App Service plan", "App Service plans"), ("load_balancers", "Load balancer", "Load balancers"),
                ("nat_gateways", "NAT gateway", "NAT gateways"), ("app_gateways", "Application gateway", "Application gateways"),
                ("vnet_gateways", "Virtual network gateway", "Virtual network gateways"), ("elastic_pools", "SQL elastic pool", "SQL elastic pools"),
                ("private_endpoints", "Private endpoint", "Private endpoints"), ("private_dns", "Private DNS zone", "Private DNS zones"),
                ("ddos_plans", "DDoS protection plan", "DDoS protection plans"), ("nics", "Network interface", "Network interfaces"),
                ("nsgs", "Network security group", "Network security groups"), ("route_tables", "Route table", "Route tables"),
                ("vnets", "Virtual network", "Virtual networks")]
PREMIUM_DISKS = ["Premium_LRS", "Premium_ZRS", "PremiumV2_LRS", "UltraSSD_LRS"]


def _orphan_rule(rid, severity, kind, paid, title, message, action, *extra):
    when = {"all": [{"field": "Kind", "op": "eq", "value": kind}, {"field": "CostsMoney", "op": "eq", "value": "yes" if paid else "no"}] + list(extra)}
    return {"id": rid, "dataset": "orphans", "severity": severity, "title": title, "when": when, "message": message, "action": action}


DISK_MSG = "{ResourceName}: {Sku}, {SizeGB} GB, unattached for {AgeDays} days"
ORPHAN_RULES = [
    _orphan_rule("disk_premium_30d", "high", "Managed disk", True, "Premium or Ultra disk unattached for 30+ days", DISK_MSG,
                 "Confirm with the owner that no VM or restore needs it; snapshot it if in doubt, then delete it or move it to a Standard SKU.",
                 {"field": "Sku", "op": "in", "value": PREMIUM_DISKS}, {"field": "AgeDays", "op": "gte", "value": 30}),
    _orphan_rule("plan_empty_paid", "high", "App Service plan", True, "Paid App Service plan with no apps", "{ResourceName} ({Sku}) hosts no apps",
                 "An empty paid plan is billed every hour: confirm with the owner that no deployment is pending, then scale it down or delete it."),
    _orphan_rule("elastic_pool_empty", "high", "SQL elastic pool", True, "SQL elastic pool with no databases", "{ResourceName} ({Sku}) holds no databases",
                 "The pool is billed for its capacity even when empty: confirm that no database will move in, then delete it."),
    _orphan_rule("app_gateway_no_backends", "high", "Application gateway", True, "Application gateway with no backend targets",
                 "{ResourceName} ({Sku}) has no backend targets",
                 "Confirm with the owner that the app behind it was retired; export the configuration if needed, then delete the gateway."),
    _orphan_rule("vnet_gateway_unused", "high", "Virtual network gateway", True, "Virtual network gateway with no connections",
                 "{ResourceName} ({Sku}) has no connections and no point-to-site setup",
                 "Confirm with the network team that no VPN or ExpressRoute connection is planned, then delete it and its public IP."),
    _orphan_rule("ddos_plan_unused", "high", "DDoS protection plan", True, "DDoS protection plan that protects no network",
                 "{ResourceName} protects no virtual network",
                 "The plan has a fixed monthly charge: link the virtual networks that need it or ask the network team to remove it."),
    _orphan_rule("disk_unattached_30d", "medium", "Managed disk", True, "Disk unattached for 30+ days", DISK_MSG,
                 "Confirm with the owner that no VM or restore needs it; snapshot it if in doubt, then delete it.",
                 {"field": "Sku", "op": "not_in", "value": PREMIUM_DISKS}, {"field": "AgeDays", "op": "gte", "value": 30}),
    _orphan_rule("snapshot_old", "medium", "Snapshot", True, "Snapshot older than 90 days", "{ResourceName}: {SizeGB} GB, taken {AgeDays} days ago",
                 "Check whether it is still a needed restore point and whether Azure Backup already covers the disk; if not, delete it.",
                 {"field": "AgeDays", "op": "gt", "value": 90}),
    _orphan_rule("public_ip_unassociated", "medium", "Public IP address", True, "Public IP address not associated",
                 "{ResourceName} ({Sku}) is not associated with any resource",
                 "Check that no DNS record, firewall rule or partner allow-list still uses the address: a released address cannot be recovered."),
    _orphan_rule("load_balancer_idle", "medium", "Load balancer", True, "Load balancer with no backends", "{ResourceName} ({Sku}) has no backend pool members",
                 "Check with the owner whether the backends were removed for good; if so, delete the load balancer and its public IP."),
    _orphan_rule("nat_gateway_unused", "medium", "NAT gateway", True, "NAT gateway not attached to a subnet", "{ResourceName} is not attached to any subnet",
                 "Confirm that no subnet should use it for outbound traffic, then delete it and release its public IPs."),
    _orphan_rule("private_endpoint_disconnected", "medium", "Private endpoint", True, "Private endpoint disconnected from its service",
                 "{ResourceName}: the connection to its service is disconnected",
                 "The target service was probably deleted or the connection rejected: confirm with the owner, then delete the endpoint and its DNS record."),
    _orphan_rule("disk_unattached_recent", "low", "Managed disk", True, "Disk unattached for less than 30 days", DISK_MSG,
                 "Ask the owner whether it is kept on purpose (VM rebuild, migration, restore test); review it again next week.",
                 {"any": [{"field": "AgeDays", "op": "lt", "value": 30}, {"field": "AgeDays", "op": "empty"}]}),
    _orphan_rule("private_dns_unlinked", "low", "Private DNS zone", True, "Private DNS zone with no virtual network links",
                 "{ResourceName} is linked to no virtual network",
                 "Nothing resolves through an unlinked zone: link it to the right virtual network or delete it with the owner's agreement."),
    _orphan_rule("plan_empty_free", "low", "App Service plan", False, "Free or consumption App Service plan with no apps",
                 "{ResourceName} ({Sku}) hosts no apps", "No cost, only clutter: delete it when the owner confirms it is not a placeholder."),
    _orphan_rule("nic_unattached", "low", "Network interface", False, "Network interface not attached", "{ResourceName} is not attached to a VM or private endpoint",
                 "No cost, but it holds a private IP address: delete it when the owner confirms no VM will reuse it."),
    _orphan_rule("nsg_unused", "low", "Network security group", False, "Network security group not associated",
                 "{ResourceName} is not associated with any subnet or network interface",
                 "No cost, but unused rules confuse audits: delete it, or associate it where it was meant to apply."),
    _orphan_rule("route_table_unused", "low", "Route table", False, "Route table not associated", "{ResourceName} is not associated with any subnet",
                 "No cost: delete it, or associate it if a subnet was meant to use its routes."),
    _orphan_rule("vnet_no_subnets", "low", "Virtual network", False, "Virtual network with no subnets", "{ResourceName} has no subnets",
                 "No cost, but it reserves an address range: delete it when the network team confirms the range is free."),
]
ORPHAN_SPEC = {
    "name": "orphaned-resources", "title": "Orphaned Azure resources", "language": "en",
    "description": "Find Azure resources that nothing uses any more (unattached disks, unused public IPs and network cards, empty App Service "
                   "plans, old snapshots, idle gateways and more), flag the types that cost money and give each team its own list to clean up.",
    "sources": [{"id": "orphans", "type": "resource_graph", "only_findings": True, "query": ORPHAN_QUERY}],
    "rules": ORPHAN_RULES,
    "kpis": [{"id": "total", "label": "Orphaned resources", "dataset": "orphans", "good": "down"},
             {"id": "paid", "label": "Of types that cost money", "dataset": "orphans", "where": {"field": "CostsMoney", "op": "eq", "value": "yes"}, "good": "down"},
             {"id": "disk_gb", "label": "Unattached disk capacity", "dataset": "orphans", "agg": "sum", "field": "SizeGB",
              "where": {"field": "Kind", "op": "eq", "value": "Managed disk"}, "unit": "GB", "good": "down"},
             {"id": "standard_ips", "label": "Standard public IPs", "dataset": "orphans", "good": "down",
              "where": {"all": [{"field": "Kind", "op": "eq", "value": "Public IP address"}, {"field": "Sku", "op": "eq", "value": "Standard"}]}}]
            + [{"id": kid, "label": label, "dataset": "orphans", "where": {"field": "Kind", "op": "eq", "value": kind}, "good": "down"}
               for kid, kind, label in ORPHAN_TYPES],
    "charts": [{"title": "Orphaned resources by type", "dataset": "orphans", "by": "Kind", "limit": 16},
               {"title": "Orphaned resources by resource group", "dataset": "orphans", "by": "resourceGroup", "limit": 10}],
    "tables": [{"title": "Orphaned resources", "dataset": "orphans", "columns": ["ResourceName", "Kind", "Sku", "SizeGB", "AgeDays", "Owner", "Evidence",
                                                                               "CostsMoney", "resourceGroup", "SubscriptionName", "location"],
                "sort": "Kind", "limit": 500}],
    "labels": {"ResourceName": "Resource", "Kind": "Type", "CostsMoney": "Costs money", "resourceGroup": "Resource group", "SubscriptionName": "Subscription",
               "location": "Location", "Sku": "SKU", "SizeGB": "Size (GB)", "AgeDays": "Age (days)", "Owner": "Owner tag",
               "Evidence": "Why it is orphaned", "ResourceType": "Resource type"},
    "review_by": ["Owner", "resourceGroup"],
    "flag": {"field": "CostsMoney", "value": "yes", "label": "Costs money"},
    "credit": ORPHAN_CREDIT,
    "keys": {"orphans": ["id"]}, "lookback_days": 7, "schedule": "weekly"}

RECIPES = [
    {"name": "vm-heartbeat-gaps", "keywords": ["heartbeat", "latido", "stopped reporting", "not reporting", "no reporta", "offline", "arc server", "servidores arc", "silent"], "use": "Weekly report of machines (Azure VMs and Arc servers) that stopped sending heartbeats.",
     "spec": {
         "name": "vm-heartbeat-gaps", "title": "Machines without heartbeat", "language": "en",
         "description": "Detect Azure VMs and Arc-enabled servers that stopped reporting to Log Analytics, before users notice.",
         "sources": [{"id": "heartbeat", "type": "log_analytics", "workspace_id": "<workspace customerId>",
                      "query": "Heartbeat\n| where TimeGenerated > ago({days}d)\n| summarize LastHeartbeat = max(TimeGenerated), "
                               "OSType = take_any(OSType), ComputerEnvironment = take_any(ComputerEnvironment), "
                               "ResourceGroup = take_any(ResourceGroup) by Computer\n| extend HoursSilent = round((now() - LastHeartbeat) / 1h, 1)"}],
         "rules": [{"id": "silent_24h", "dataset": "heartbeat", "severity": "high", "title": "No heartbeat for more than 24 h",
                    "when": {"field": "HoursSilent", "op": "gt", "value": 24}, "message": "{Computer} silent for {HoursSilent} h (last {LastHeartbeat})",
                    "action": "Check whether the machine is down, deallocated or retired; if it runs, check the Azure Monitor Agent and its network path."},
                   {"id": "silent_1h", "dataset": "heartbeat", "severity": "medium", "title": "No heartbeat for 1-24 h",
                    "when": {"all": [{"field": "HoursSilent", "op": "gt", "value": 1}, {"field": "HoursSilent", "op": "lte", "value": 24}]},
                    "message": "{Computer} silent for {HoursSilent} h",
                    "action": "Check for a planned restart or maintenance; if the gap repeats, check the agent service and connectivity."}],
         "kpis": [{"id": "machines", "label": "Machines reporting in window", "dataset": "heartbeat"},
                  {"id": "silent", "label": "Silent > 1 h", "dataset": "heartbeat", "good": "down",
                   "where": {"field": "HoursSilent", "op": "gt", "value": 1}}],
         "tables": [{"title": "Silent machines", "dataset": "heartbeat", "columns": ["Computer", "OSType", "ComputerEnvironment", "ResourceGroup", "LastHeartbeat", "HoursSilent"],
                     "sort": "HoursSilent", "desc": True, "where": {"field": "HoursSilent", "op": "gt", "value": 1}}],
         "charts": [{"title": "Silent machines by resource group", "dataset": "heartbeat", "by": "ResourceGroup", "where": {"field": "HoursSilent", "op": "gt", "value": 1}},
                    {"title": "Machines by operating system", "dataset": "heartbeat", "by": "OSType"}],
         "labels": {"HoursSilent": "Hours silent", "ComputerEnvironment": "Environment", "LastHeartbeat": "Last heartbeat"},
         "keys": {"heartbeat": ["Computer"]}, "schedule": "weekdays"}},
    {"name": "entra-app-secrets-expiry", "keywords": ["secret", "secreto", "client secret", "app registration", "registro de aplicaci", "credential", "credencial", "expir", "caduc", "venc"], "use": "Entra ID app registrations with client secrets expired or expiring soon.",
     "spec": {
         "name": "entra-app-secrets-expiry", "title": "Entra app secrets expiring", "language": "en",
         "description": "Find app registration client secrets that are expired or expire within 30 days so owners rotate them before outages.",
         "sources": [{"id": "secrets", "type": "graph", "explode": "passwordCredentials",
                      "path": "v1.0/applications?$select=id,appId,displayName,passwordCredentials&$top=999"}],
         "derive": [{"name": "days_left", "dataset": "secrets", "field": "passwordCredentials.endDateTime", "type": "days_until"}],
         "rules": [{"id": "expired", "dataset": "secrets", "severity": "critical", "title": "Secret expired",
                    "when": {"field": "passwordCredentials.endDateTime", "op": "expired"},
                    "message": "{displayName}: secret '{passwordCredentials.displayName}' expired {passwordCredentials.endDateTime}",
                    "action": "Confirm the app is still used; if so, add a new secret, update its consumers and remove the expired one."},
                   {"id": "expiring_30d", "dataset": "secrets", "severity": "high", "title": "Secret expires within 30 days",
                    "when": {"all": [{"field": "days_left", "op": "gte", "value": 0}, {"field": "days_left", "op": "lte", "value": 30}]},
                    "message": "{displayName}: secret '{passwordCredentials.displayName}' expires in {days_left} days",
                    "action": "Plan the rotation with the app owner: add the new secret before the expiry date and update its consumers."}],
         "kpis": [{"id": "apps", "label": "Apps with secrets", "dataset": "secrets", "agg": "distinct", "field": "appId"},
                  {"id": "expired", "label": "Expired secrets", "dataset": "secrets", "good": "down",
                   "where": {"field": "passwordCredentials.endDateTime", "op": "expired"}},
                  {"id": "expiring", "label": "Expiring in 30 days", "dataset": "secrets", "good": "down",
                   "where": {"all": [{"field": "days_left", "op": "gte", "value": 0}, {"field": "days_left", "op": "lte", "value": 30}]}}],
         "tables": [{"title": "Secrets by expiry", "dataset": "secrets", "columns": ["displayName", "appId", "passwordCredentials.displayName", "passwordCredentials.endDateTime", "days_left"],
                     "sort": "days_left", "where": {"field": "days_left", "op": "lte", "value": 90}}],
         "charts": [{"title": "Secrets by days to expiry", "dataset": "secrets", "by": "days_left", "buckets": [0, 30, 90]},
                    {"title": "Apps with most secrets", "dataset": "secrets", "by": "displayName", "limit": 8}],
         "labels": {"displayName": "Application", "passwordCredentials.displayName": "Secret", "passwordCredentials.endDateTime": "Expires", "days_left": "Days left"},
         "keys": {"secrets": ["appId", "passwordCredentials.keyId"]}, "schedule": "weekly"}},
    {"name": "advisor-high-impact", "keywords": ["advisor", "recommendation", "recomendaci", "best practice", "buenas pr"], "use": "Azure Advisor high-impact recommendations across all visible subscriptions.",
     "spec": {
         "name": "advisor-high-impact", "title": "Azure Advisor high-impact recommendations", "language": "en",
         "description": "Track high-impact Advisor recommendations (reliability, security, cost, performance) and what changed since last week.",
         "sources": [{"id": "advisor", "type": "resource_graph",
                      "query": "advisorresources\n| where type == 'microsoft.advisor/recommendations'\n| extend Category = tostring(properties.category), "
                               "Impact = tostring(properties.impact), Problem = tostring(properties.shortDescription.problem), "
                               "Resource = tostring(properties.resourceMetadata.resourceId), Updated = tostring(properties.lastUpdated)\n"
                               "| project id, subscriptionId, resourceGroup, Category, Impact, Problem, Resource, Updated"}],
         "rules": [{"id": "high_security_reliability", "dataset": "advisor", "severity": "high", "title": "High impact security/reliability",
                    "when": {"all": [{"field": "Impact", "op": "eq", "value": "High"}, {"field": "Category", "op": "in", "value": ["Security", "HighAvailability"]}]},
                    "message": "{Category}: {Problem} ({resourceGroup})", "action": "Open the recommendation in Advisor and plan the fix with the resource owner."},
                   {"id": "high_other", "dataset": "advisor", "severity": "medium", "title": "High impact cost/performance",
                    "when": {"all": [{"field": "Impact", "op": "eq", "value": "High"}, {"field": "Category", "op": "in", "value": ["Cost", "Performance", "OperationalExcellence"]}]},
                    "message": "{Category}: {Problem} ({resourceGroup})",
                    "action": "Review the saving or the gain with the owner, then act on it or dismiss it in Advisor with a reason."}],
         "kpis": [{"id": "total", "label": "Recommendations", "dataset": "advisor", "good": "down"},
                  {"id": "high", "label": "High impact", "dataset": "advisor", "good": "down", "where": {"field": "Impact", "op": "eq", "value": "High"}}],
         "tables": [{"title": "High impact", "dataset": "advisor", "columns": ["Category", "Problem", "resourceGroup", "Resource", "Updated"],
                     "sort": "Category", "where": {"field": "Impact", "op": "eq", "value": "High"}}],
         "charts": [{"title": "Recommendations by category", "dataset": "advisor", "by": "Category"},
                    {"title": "Resource groups with most recommendations", "dataset": "advisor", "by": "resourceGroup", "limit": 8}],
         "keys": {"advisor": ["id"]}, "schedule": "weekly"}},
    {"name": "sharepoint-excel-register", "keywords": ["sharepoint", "excel", "spreadsheet", "hoja de c", "register", "registro", "contract", "contrato", "licen"], "use": "Excel register kept in SharePoint (certificates, contracts, licences) with expiry dates.",
     "spec": {
         "name": "certificate-register", "title": "Certificate register", "language": "en",
         "description": "Read the team's certificate Excel in SharePoint, flag expired and soon-to-expire items and keep a history of changes.",
         "sources": [{"id": "register", "type": "sharepoint_file", "site_url": "https://<tenant>.sharepoint.com/sites/<site>",
                      "folder": "<library folder, e.g. Shared Documents/Certificates>", "pattern": "*.xlsx", "header_row": 1}],
         "derive": [{"name": "days_left", "dataset": "register", "field": "ExpiryDate", "type": "days_until"}],
         "rules": [{"id": "expired", "dataset": "register", "severity": "critical", "title": "Expired", "when": {"field": "ExpiryDate", "op": "expired"},
                    "message": "{Certificate} ({Owner}) expired {ExpiryDate}", "action": "Renew or retire the certificate, then update the register."},
                   {"id": "expiring", "dataset": "register", "severity": "high", "title": "Expires within 30 days",
                    "when": {"all": [{"field": "days_left", "op": "gte", "value": 0}, {"field": "days_left", "op": "lte", "value": 30}]},
                    "message": "{Certificate} ({Owner}) expires in {days_left} days", "action": "Start the renewal with its owner before the expiry date."},
                   {"id": "no_owner", "dataset": "register", "severity": "low", "title": "No owner", "when": {"field": "Owner", "op": "empty"},
                    "message": "{Certificate} has no owner", "action": "Assign an owner in the register."}],
         "kpis": [{"id": "items", "label": "Items in register", "dataset": "register"},
                  {"id": "expiring", "label": "Expired or < 30 days", "dataset": "register", "good": "down", "where": {"field": "days_left", "op": "lte", "value": 30}}],
         "tables": [{"title": "Next expiries", "dataset": "register", "columns": ["Certificate", "Owner", "ExpiryDate", "days_left"], "sort": "days_left", "limit": 30}],
         "charts": [{"title": "Items by days to expiry", "dataset": "register", "by": "days_left", "buckets": [0, 30, 90]},
                    {"title": "Items by owner", "dataset": "register", "by": "Owner"}],
         "labels": {"days_left": "Days left", "ExpiryDate": "Expiry date"},
         "keys": {"register": ["Certificate"]},
         "publish": {"sharepoint": {"site_url": "https://<tenant>.sharepoint.com/sites/<site>", "folder": "<folder for reports>"}},
         "history": "sharepoint", "schedule": "weekly"}},
    {"name": "cost-by-resource-group", "keywords": ["cost", "coste", "spend", "gasto", "budget", "presupuesto", "factura", "billing", "invoice"], "use": "Cost of the last N days per resource group with threshold alerts and week-over-week change.",
     "spec": {
         "name": "cost-by-resource-group", "title": "Cost by resource group", "language": "en",
         "description": "Show actual cost per resource group for the lookback window, flag the groups above budget and the change versus last report.",
         "sources": [{"id": "cost", "type": "cost_management", "scope": "/subscriptions/<subscription id>", "group_by": "ResourceGroupName"}],
         "rules": [{"id": "over_budget", "dataset": "cost", "severity": "high", "title": "Resource group above 1,000 in window",
                    "when": {"field": "Cost", "op": "gt", "value": 1000}, "message": "{ResourceGroupName}: {Cost} {Currency}",
                    "action": "Review the largest services of the group with its owner and look for idle or oversized resources."}],
         "kpis": [{"id": "total", "label": "Total cost", "dataset": "cost", "agg": "sum", "field": "Cost", "good": "down"},
                  {"id": "groups", "label": "Resource groups with cost", "dataset": "cost"}],
         "tables": [{"title": "Top resource groups", "dataset": "cost", "columns": ["ResourceGroupName", "Cost", "Currency"], "sort": "Cost", "desc": True, "limit": 25}],
         "charts": [{"title": "Cost by resource group", "dataset": "cost", "by": "ResourceGroupName", "agg": "sum", "field": "Cost", "limit": 10}],
         "keys": {"cost": ["ResourceGroupName"]}, "lookback_days": 30, "schedule": "weekly"}},
    {"name": "activity-deletes", "keywords": ["delete", "deleted", "deletion", "borr", "elimin", "activity log", "registro de actividad", "who removed", "audit"], "use": "Who deleted Azure resources in the window (audit).",
     "spec": {
         "name": "azure-delete-audit", "title": "Azure delete operations", "language": "en",
         "description": "List successful delete operations in the Azure Activity Log with caller and resource, to audit unexpected deletions.",
         "sources": [{"id": "deletes", "type": "log_analytics", "workspace_id": "<workspace customerId>",
                      "query": "AzureActivity\n| where TimeGenerated > ago({days}d)\n| where OperationNameValue endswith '/DELETE' and ActivityStatusValue == 'Success'\n"
                               "| project TimeGenerated, Caller, Operation = OperationNameValue, ResourceGroup, Resource = tostring(split(_ResourceId, '/')[-1]), "
                               "SubscriptionId, CorrelationId"}],
         "rules": [{"id": "rg_delete", "dataset": "deletes", "severity": "high", "title": "Resource group deleted",
                    "when": {"field": "Operation", "op": "contains", "value": "RESOURCEGROUPS/DELETE"}, "message": "{Caller} deleted {Resource} at {TimeGenerated}",
                    "action": "Confirm with the caller that the deletion was planned; if it was not, open an incident."},
                   {"id": "any_delete", "dataset": "deletes", "severity": "info", "title": "Resource deleted",
                    "when": {"not": {"field": "Operation", "op": "contains", "value": "RESOURCEGROUPS/DELETE"}}, "message": "{Caller} deleted {Resource} ({Operation})", "action": "Check the deletion against the change records."}],
         "kpis": [{"id": "deletes", "label": "Delete operations", "dataset": "deletes"},
                  {"id": "callers", "label": "Distinct callers", "dataset": "deletes", "agg": "distinct", "field": "Caller"}],
         "tables": [{"title": "Deletes", "dataset": "deletes", "columns": ["TimeGenerated", "Caller", "Operation", "ResourceGroup", "Resource"], "sort": "TimeGenerated", "desc": True}],
         "charts": [{"title": "Deletes by caller", "dataset": "deletes", "by": "Caller"},
                    {"title": "Deletes by resource group", "dataset": "deletes", "by": "ResourceGroup"}],
         "keys": {"deletes": ["CorrelationId", "Resource"]}, "lookback_days": 7, "schedule": "daily"}},
    {"name": "orphaned-resources", "reference": True, "credit": ORPHAN_CREDIT,
     "keywords": ["orphan", "huérfan", "huerfan", "unused", "not used", "no longer use", "sin usar", "no se usa", "unattached", "not attached",
                  "detached", "desasociad", "desconectad", "idle", "waste", "desperdicio", "clean up", "cleanup", "limpi", "empty", "vací",
                  "snapshot", "instantánea", "public ip", "ip pública", "ips públicas", "network card", "network interface", "nics", "nic ",
                  "tarjeta de red", "app service plan", "plan de app service", "planes de app service", "load balancer", "nat gateway",
                  "unattached disk", "discos", "leftover", "zombie"],
     "use": "Weekly report of orphaned Azure resources across 16 types (unattached disks, unused public IPs and NICs, empty App Service "
            "plans, old snapshots, idle gateways...): what costs money vs hygiene, by owner tag or resource group. Scaffold it as "
            "{\"recipe\": \"orphaned-resources\"}.",
     "spec": ORPHAN_SPEC},
]

SPEC_FIELDS = {
    "name": f"kebab-case use-case name, 3-{NAME_MAX} chars (tool = run-<name>, at most {TOOL_NAME_MAX} chars; skill and subagent = <name>)",
    "title": "report title shown in HTML and chat", "description": "one sentence: what it detects and why it matters (business value)",
    "language": "es | en (report language; the subagent answers in the user's language)", "client": "optional customer/team label",
    "audience": "optional: who reads the report", "accent": "legacy single colour; prefer brand.primary",
    "brand": "optional report identity {name, website, logo_url, primary, accent, dark, font: plex|nunito|fira, hero: auto|brand|dark|light}. "
             "Call operation=brand with the customer website first; scaffold embeds the official logo and colours. Without brand: Azure SRE Agent design",
    "charts": "optional list of {title, dataset, by, agg=count|sum|avg|max|min|distinct, field?, where?, limit=8, buckets?: [0,30,90], unit?} "
              "- bar charts grouped by a column (1-3 per report: by resource group, owner, OS, category, expiry window...)",
    "series": "optional list of {title, dataset, time, value?, by?, agg=avg|sum|count|max|min, bin_hours=1, threshold?, threshold_label?, good=down|up, "
              "style=line|strip, limit, unit} - time charts: line = up to 4 entities (worst first) with a dashed threshold and an interval inspector; "
              "strip = data present per bin (heartbeat-style), worst first. The source must return one row per entity and time bin "
              "(KQL: summarize ... by bin(TimeGenerated, 1h), Computer); keep rules on a summarised source",
    "labels": "optional {column: display name} for table headers and finding chips (default: humanised column names)",
    "pdf": "auto (default; landscape when a table has more than 6 columns) | portrait | landscape | none - PDF printed from the HTML",
    "lookback_days": "default 7 (1-366)", "max_rows_per_source": "default 50000",
    "sources": "list of {id, type, ...type fields, only_findings?}; id = snake_case dataset name used by rules/kpis/tables; only_findings: true when the query returns only problem rows (self-test makes no clean rows)",
    "derive": "optional list of {name, dataset, field, type: days_until|days_since} computed columns",
    "kpis": "list of {id, label, dataset, agg=count, field?, where?, good: up|down, unit?}",
    "rules": "list of {id, dataset, severity, title, when: condition, message: '{field} text', show: [fields], action} - action: the first check for the owner, one short sentence (shown in Where to start and in each item record)",
    "review_by": "optional column for the review table, e.g. Owner or resourceGroup, or a fallback list [\"Owner\", \"resourceGroup\"] (each row uses the first filled column; {dataset: column} for several sources); default: an owner-like column filled in most rows, else the resource group",
    "flag": "optional {field, value: yes, label} - a yes/no column to highlight (e.g. CostsMoney: the type costs money): marker on each item, a register filter chip, a pill and priority in Where to start for the rules that require it",
    "recipe": "optional recipe name to start from as is: {\"recipe\": \"orphaned-resources\", ...overrides}. Every other field replaces the recipe's; sources, rules and kpis with a known id are merged ({\"id\": \"snapshot_old\", \"severity\": \"low\"}), {\"id\": ..., \"drop\": true} removes one",
    "credit": "optional attribution for adapted queries or logic (kept in the tool code, its README and the report receipts)",
    "tables": "optional list of {title, dataset, columns, sort, desc, limit=50, where}",
    "keys": "{dataset: [fields that identify one row]} - REQUIRED for stable comparison with the previous run",
    "publish": "optional {sharepoint: {site_url|site_id, folder}, blob: {account, container, prefix}}",
    "history": "none | sharepoint | blob (default = the publish target, so the next run compares with this one)",
    "schedule": "cron (5 fields, UTC) or preset: " + ", ".join(CRON_PRESETS),
    "condition": "{field, op, value} or {all: [...]} / {any: [...]} / {not: {...}}",
}


def _catalog():
    return {"kit_version": KIT_VERSION, "spec_fields": SPEC_FIELDS, "source_types": SOURCE_TYPES,
            "rule_operators": OPERATORS, "kpi_aggregations": AGGREGATIONS, "derive_types": ["days_until", "days_since"],
            "severities": SEVERITIES, "cron_presets": CRON_PRESETS,
            "message_placeholders": "Use {Column} in rule messages; dotted names like {passwordCredentials.endDateTime} work.",
            "query_placeholders": "{days}, {since_iso}, {now_iso}, {since_date} are replaced at run time.",
            "graph_least_privilege": {pattern: role for pattern, role in GRAPH_ROLES},
            "recipes": [{k: v for k, v in r.items() if k != "keywords"} for r in RECIPES],
            "workflow": ["environment (once per thread)", "write spec from the closest recipe", "probe if you are unsure of columns",
                         "scaffold (lint + self_test + live check + 4 blocks)", "fix errors and scaffold again (max 3)"]}


def _catalog_index():
    """Compact catalog that fits in one tool answer; details come from catalog + spec_json=<topic>."""
    return {
        "status": "OK", "kit_version": KIT_VERSION,
        "next": "Call catalog again with spec_json=<recipe name> to get its full spec (copy it and adapt), or with the user's idea in plain "
                "words to get the matching recipes. Other topics: spec (every field + condition syntax), operators, <source type> (notes), all.",
        "recipes": [{"name": r["name"], "source": r["spec"]["sources"][0]["type"], "use": r["use"]} for r in RECIPES],
        "source_types": {t: {"required": v["required"] + ([" | ".join(g) for g in v.get("one_of", [])]), "permission": v["permission"]}
                         for t, v in SOURCE_TYPES.items()},
        "spec_fields": list(SPEC_FIELDS),
        "rule_operators": list(OPERATORS), "kpi_aggregations": list(AGGREGATIONS), "derive_types": ["days_until", "days_since"],
        "severities": SEVERITIES, "schedule_presets": list(CRON_PRESETS),
        "workflow": ["catalog", "catalog <recipe>", "environment", "brand <website> (when a customer is named)", "write spec", "probe (optional)", "scaffold", "get <name>/<part>"],
    }


def _suggest(text):
    """Recipes whose keywords appear in a plain-words idea (English or Spanish stems matched at a word start), best first."""
    low = " " + re.sub(r"\s+", " ", str(text).lower()) + " "
    scored = []
    for r in RECIPES:
        hits = [k for k in r.get("keywords", []) if re.search(r"(?<![a-z0-9áéíóúñü])" + re.escape(k), low)]
        if hits:
            scored.append((len(hits), r, hits))
    scored.sort(key=lambda x: -x[0])
    return [{"recipe": r["name"], "matched": hits[:8], "use": r["use"]} for _, r, hits in scored[:3]]


def _recipe_summary(recipe):
    """Compact view of a recipe too large to copy in one answer: it is scaffolded by reference."""
    spec = recipe["spec"]
    rules = {}
    for r in spec.get("rules", []):
        rules.setdefault(r.get("severity", "medium"), []).append(f"{r['id']}: {r.get('title', '')}")
    return {"status": "OK", "recipe": recipe["name"], "use": recipe["use"], "title": spec.get("title"), "description": spec.get("description"),
            "sources": [f"{s['id']}: {s['type']}" + (" (read-only, Reader)" if s["type"] in ("resource_graph", "arm") else "") for s in spec["sources"]],
            "rules_by_severity": rules, "kpis": [k.get("label", k["id"]) for k in spec.get("kpis", [])],
            "charts": [c.get("title") for c in spec.get("charts", [])], "review_by": spec.get("review_by"), "flag": spec.get("flag"),
            "credit": recipe.get("credit"),
            "spec": {"recipe": recipe["name"]},
            "next": "Scaffold it by reference: spec_json={\"recipe\": \"" + recipe["name"] + "\"} plus only the fields you change (brand, name, language, "
                    "schedule, publish; sources/rules/kpis merge by id, e.g. {\"rules\": [{\"id\": \"snapshot_old\", \"severity\": \"low\"}]}). "
                    "Keep every rule unless the user asks otherwise. get <name>/spec shows the full spec after scaffold."}


def _catalog_detail(topic):
    raw = (topic or "").strip().strip('"')
    topic = raw.lower()
    recipe = next((r for r in RECIPES if r["name"] == topic or r["spec"]["name"] == topic), None)
    if recipe:
        types = {s["type"] for s in recipe["spec"]["sources"]}
        full = {"status": "OK", "recipe": recipe["name"], "use": recipe["use"], "spec": recipe["spec"],
                "source_notes": {t: SOURCE_TYPES[t]["notes"] for t in types},
                "next": "Copy spec, replace <placeholders> with values from environment, adapt rules/kpis, then scaffold."}
        return _recipe_summary(recipe) if recipe.get("reference") or len(json.dumps(full, ensure_ascii=False)) > 3600 else full
    if topic in SOURCE_TYPES:
        out = dict(SOURCE_TYPES[topic], status="OK", source_type=topic)
        if topic == "graph":
            out["graph_least_privilege"] = {pattern: role for pattern, role in GRAPH_ROLES}
        return out
    if topic == "spec":
        return {"status": "OK", "spec_fields": SPEC_FIELDS,
                "message_placeholders": "Use {Column} in rule messages; dotted names like {passwordCredentials.endDateTime} work.",
                "query_placeholders": "{days}, {since_iso}, {now_iso}, {since_date} are replaced at run time."}
    if topic in ("operators", "rule_operators"):
        return {"status": "OK", "rule_operators": OPERATORS, "no_value_operators": sorted(NO_VALUE_OPS), "kpi_aggregations": AGGREGATIONS,
                "cron_presets": CRON_PRESETS, "severities": SEVERITIES}
    if topic == "all":
        try:
            folder = Path.cwd() / "sre-usecase-builder"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "catalog-full.json"
            path.write_text(json.dumps(_catalog(), ensure_ascii=False, indent=1), encoding="utf-8")
            link = _thread_link(path)
        except OSError:
            link = None
        return {"status": "OK", "full_catalog": link,
                "message": "The full catalog is saved to full_catalog. Prefer catalog with a single topic; each fits in one answer.",
                "topics": [r["name"] for r in RECIPES] + list(SOURCE_TYPES) + ["spec", "operators"]}
    if len(topic.split()) >= 3:
        suggested = _suggest(raw)
        best = suggested[0]["recipe"] if suggested else None
        reference = best and next(r for r in RECIPES if r["name"] == best).get("reference")
        return {"status": "OK", "idea": raw[:240], "suggested": suggested,
                "recipes": [{"name": r["name"], "source": r["spec"]["sources"][0]["type"]} for r in RECIPES],
                "next": (f"Best match: {best}. " + ("Scaffold it by reference: spec_json={\"recipe\": \"" + best + "\"} plus only what you change "
                         "(brand, name, language, schedule); catalog " + best + " lists its rules." if reference else
                         f"Call catalog with spec_json='{best}' for its full spec, adapt it to the idea, then scaffold.")) if best else
                        "No recipe matches: write a spec from the closest source type (catalog <source type>, catalog spec), then scaffold."}
    return {"status": "INVALID", "message": f"Unknown catalog topic '{topic}'.",
            "topics": [r["name"] for r in RECIPES] + list(SOURCE_TYPES) + ["spec", "operators", "all"]}


def _expand_recipe(spec):
    """{"recipe": "<name>", ...overrides} -> the recipe's spec with the overrides: other fields replace the recipe's, labels/brand/keys
    merge, and sources/rules/kpis merge by id ({"id": ..., "drop": true} removes one). Specs without recipe pass through."""
    if not isinstance(spec, dict) or not spec.get("recipe"):
        return spec, None
    name = str(spec["recipe"]).strip().lower()
    recipe = next((r for r in RECIPES if name in (r["name"], r["spec"]["name"])), None)
    if not recipe:
        return None, {"status": "INVALID", "errors": [{"path": "recipe", "error": f"unknown recipe '{name}'",
                                                       "fix": "use one of " + ", ".join(r["name"] for r in RECIPES)}]}
    out = json.loads(json.dumps(recipe["spec"]))
    for key, value in spec.items():
        if key == "recipe":
            continue
        if key in ("sources", "rules", "kpis") and isinstance(value, list) and isinstance(out.get(key), list):
            merged = {x.get("id"): x for x in out[key] if isinstance(x, dict)}
            order = list(merged)
            for item in value:
                if not isinstance(item, dict) or item.get("id") is None:
                    order.append(len(order))
                    merged[order[-1]] = item
                elif item.get("drop"):
                    merged.pop(item["id"], None)
                elif item["id"] in merged:
                    merged[item["id"]] = dict(merged[item["id"]], **item)
                else:
                    merged[item["id"]] = item
                    order.append(item["id"])
            out[key] = [merged[k] for k in order if k in merged]
        elif key in ("labels", "brand", "keys") and isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = dict(out[key], **value)
        else:
            out[key] = value
    return out, None
