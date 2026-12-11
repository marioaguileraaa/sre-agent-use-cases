// Case 08 - Azure Databricks dependency mapping, configuration and FinOps review (same tenant).
// Deploys the resource group and the Azure SRE Agent with its user-assigned managed identity, Log Analytics and
// Application Insights. deploy.ps1 runs this template, then runs grant-databricks-permissions.ps1 for the identity
// (Reader and Cost Management Reader, read-only access inside each workspace) and uploads the tool, skill and subagent.
// It does not create or change any Databricks workspace.
// The agent definition is adapted from microsoft/sre-agent (sreagent-templates/bicep/agent-core.bicep, MIT License).
targetScope = 'subscription'

@description('Region of the SRE Agent, for example swedencentral or eastus2. The workspaces can be in any region.')
param location string

param resourceGroupName string = 'rg-databricks-review-demo'

@minLength(3)
@maxLength(40)
param agentName string = 'sre-databricks-review'

@description('Object ID of the person who runs the deployment. It receives SRE Agent Administrator on the agent.')
param deployerObjectId string

@allowed([
  'User'
  'ServicePrincipal'
])
param deployerPrincipalType string = 'User'

@description('Model provider of the agent. The providers available depend on the subscription and region.')
param modelProvider string = 'OpenAI'

@description('Feature flags the service set on an existing agent of the same name; deploy.ps1 passes them back so a second run keeps them.')
param experimentalSettings object = {}

param tags object = {
  'sre-agent-use-case': '08-databricks-dependency-configuration-review'
}

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
  tags: tags
}

module workload 'resources.bicep' = {
  name: 'databricks-review-${agentName}'
  scope: rg
  params: {
    location: location
    agentName: agentName
    deployerObjectId: deployerObjectId
    deployerPrincipalType: deployerPrincipalType
    modelProvider: modelProvider
    experimentalSettings: experimentalSettings
    tags: tags
  }
}

output resourceGroupName string = rg.name
output agentId string = workload.outputs.agentId
output agentEndpoint string = workload.outputs.agentEndpoint
output identityClientId string = workload.outputs.identityClientId
output identityPrincipalId string = workload.outputs.identityPrincipalId
