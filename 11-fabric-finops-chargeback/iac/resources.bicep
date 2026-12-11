// Resource-group part of main.bicep: F-SKU capacity, observability, managed identity and the SRE Agent.
param location string
param capacityLocation string
param agentName string
param capacityName string
param capacitySku string
param capacityAdmins array
param deployerObjectId string
param deployerPrincipalType string
param modelProvider string
param experimentalSettings object
param deployCapacity bool
param tags object

var suffix = uniqueString(resourceGroup().id, agentName)
var sreAgentAdministrator = 'e79298df-d852-4c6d-84f9-5d13249d1e55'

// The agent sandbox starts in Limited egress mode. These are its default hosts plus the two the tool also calls:
// the Azure Retail Prices API (price per CU and reservations) and OneLake (lakehouse and warehouse size).
var allowedHosts = [
  '*.vault.azure.net'
  '*.azmk8s.io'
  '*.applicationinsights.azure.com'
  'api.applicationinsights.io'
  'api.loganalytics.io'
  'api.loganalytics.azure.com'
  'graph.microsoft.com'
  'aka.ms'
  'learn.microsoft.com'
  'www.bing.com'
  'azcliprod.blob.core.windows.net'
  'azcliextensionsync.blob.core.windows.net'
  'azurecliextensionsync.blob.core.windows.net'
  '*.dev.azure.com'
  '*.scm.azurewebsites.net'
  '*.prometheus.monitor.azure.com'
  'api.securitycenter.microsoft.com'
  'api.powerbi.com'
  'api.fabric.microsoft.com'
  'adf.azure.com'
  'dev.azure.com'
  'msazure.visualstudio.com'
  'management.azure.com'
  'api.github.com'
  'prices.azure.com'
  'onelake.dfs.fabric.microsoft.com'
]

resource capacity 'Microsoft.Fabric/capacities@2023-11-01' = if (deployCapacity) {
  name: capacityName
  location: capacityLocation
  tags: tags
  sku: {
    name: capacitySku
    tier: 'Fabric'
  }
  properties: {
    administration: {
      members: capacityAdmins
    }
  }
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'law-${agentName}-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${agentName}-${suffix}'
  location: location
  kind: 'web'
  tags: tags
  properties: {
    Application_Type: 'web'
    Request_Source: 'SreAgent'
    WorkspaceResourceId: logs.id
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${agentName}-id'
  location: location
  tags: tags
}

#disable-next-line BCP081
resource agent 'Microsoft.App/agents@2026-07-01' = {
  name: agentName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned, UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: union({
    knowledgeGraphConfiguration: {
      identity: identity.id
      managedResources: []
    }
    actionConfiguration: {
      accessLevel: 'Low'
      identity: identity.id
      mode: 'Review'
    }
    logConfiguration: {
      applicationInsightsConfiguration: {
        appId: appInsights.properties.AppId
        connectionString: appInsights.properties.ConnectionString
        applicationInsightsResourceId: appInsights.id
      }
    }
    upgradeChannel: 'Stable'
    monthlyAgentUnitLimit: 500
    defaultModel: {
      provider: modelProvider
      name: 'Automatic'
    }
    sandboxConfiguration: {
      egress: {
        mode: 'Limited'
        allowedHosts: allowedHosts
        allowedRegistries: [
          'pypi'
          'npmjs'
          'nuget-org'
          'ubuntu'
        ]
        allowedCodeRepositories: [
          'Github'
          'AzureDevOps'
          'GithubEnterprise'
        ]
        allowHttpMcpServerNetworkAccess: true
      }
    }
  }, empty(experimentalSettings) ? {} : {
    // A second run on the same agent passes back the feature flags the service set, so they are not cleared.
    experimentalSettings: experimentalSettings
  })
}

// Lets the person who deploys upload the tool, skill, subagent and task, and use the agent.
resource deployerAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(agent.id, deployerObjectId, sreAgentAdministrator)
  scope: agent
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', sreAgentAdministrator)
    principalId: deployerObjectId
    principalType: deployerPrincipalType
  }
}

output agentId string = agent.id
output agentEndpoint string = agent.properties.agentEndpoint
output identityClientId string = identity.properties.clientId
output identityPrincipalId string = identity.properties.principalId
output capacityId string = deployCapacity ? capacity.id : ''
