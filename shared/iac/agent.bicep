// Shared one-command deployment of a field guide case: resource group and the Azure SRE Agent.
// SreAgentCase.psm1 runs this template, then grants the case's read-only access and uploads its tool, skill,
// subagent and scheduled task through the agent API.
// The agent definition is adapted from microsoft/sre-agent (sreagent-templates/bicep/agent-core.bicep, MIT License).
targetScope = 'subscription'

@description('Region of the SRE Agent, for example swedencentral or eastus2.')
param location string

param resourceGroupName string

@minLength(3)
@maxLength(40)
param agentName string

@description('Object ID of the person who runs the deployment. It receives SRE Agent Administrator on the agent.')
param deployerObjectId string

@allowed([
  'User'
  'ServicePrincipal'
])
param deployerPrincipalType string = 'User'

@description('Model provider of the agent. The providers available depend on the subscription and region.')
param modelProvider string = 'OpenAI'

@description('Hosts the case\'s tool calls that are not in the agent\'s default outbound list.')
param extraAllowedHosts array = []

@description('Feature flags the service keeps on an agent that already exists; empty for a new agent.')
param experimentalSettings object = {}

param tags object = {}

@description('Other names for the managed identity, Log Analytics and Application Insights. Empty: the usual ones, from the agent name.')
param identityName string = ''
param workspaceName string = ''
param appInsightsName string = ''

@description('true when the resource group is already there and has to stay as it is, with its tags and its region.')
param reuseResourceGroup bool = false

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = if (!reuseResourceGroup) {
  name: resourceGroupName
  location: location
  tags: tags
}

module workload 'agent-resources.bicep' = {
  name: 'sre-agent-${agentName}'
  scope: resourceGroup(resourceGroupName)
  dependsOn: [
    rg
  ]
  params: {
    location: location
    agentName: agentName
    deployerObjectId: deployerObjectId
    deployerPrincipalType: deployerPrincipalType
    modelProvider: modelProvider
    extraAllowedHosts: extraAllowedHosts
    experimentalSettings: experimentalSettings
    tags: tags
    identityName: identityName
    workspaceName: workspaceName
    appInsightsName: appInsightsName
  }
}

output resourceGroupName string = resourceGroupName
output agentId string = workload.outputs.agentId
output agentEndpoint string = workload.outputs.agentEndpoint
output identityClientId string = workload.outputs.identityClientId
output identityPrincipalId string = workload.outputs.identityPrincipalId
