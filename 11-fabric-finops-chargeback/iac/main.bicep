// Case 11 - Microsoft Fabric FinOps & chargeback, Option A (same tenant).
// Deploys the resource group, an F-SKU capacity, the Azure SRE Agent with its user-assigned managed identity and
// Application Insights, and the read-only Azure roles of the case. deploy.ps1 runs this template, then grants Fabric
// access and uploads the tool, skill, subagent and monthly task.
// The agent definition is adapted from microsoft/sre-agent (sreagent-templates/bicep/agent-core.bicep, MIT License).
targetScope = 'subscription'

@description('Region of the SRE Agent, for example swedencentral or eastus2.')
param location string

@description('Region of the Fabric capacity. The subscription needs Fabric capacity unit (CU) quota there.')
param capacityLocation string = location

param resourceGroupName string = 'rg-fabric-finops-demo'

@minLength(3)
@maxLength(40)
param agentName string = 'sre-fabric-finops'

@description('3-63 characters: a lowercase letter, then lowercase letters or digits.')
@minLength(3)
@maxLength(63)
param capacityName string

@allowed([
  'F2'
  'F4'
  'F8'
  'F16'
  'F32'
  'F64'
])
param capacitySku string = 'F2'

@description('Fabric capacity administrators: user principal names of members of this tenant, not guests.')
param capacityAdmins array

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

@description('False to use the Fabric capacities you already have instead of creating one.')
param deployCapacity bool = true

param tags object = {
  'sre-agent-use-case': '11-fabric-finops-chargeback'
}

var subscriptionRoles = {
  reader: 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
  costManagementReader: '72fafb9e-0641-4937-9268-a91bfd8191a3'
}

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
  tags: tags
}

module workload 'resources.bicep' = {
  name: 'fabric-finops-${agentName}'
  scope: rg
  params: {
    location: location
    capacityLocation: capacityLocation
    agentName: agentName
    capacityName: capacityName
    capacitySku: capacitySku
    capacityAdmins: capacityAdmins
    deployerObjectId: deployerObjectId
    deployerPrincipalType: deployerPrincipalType
    modelProvider: modelProvider
    experimentalSettings: experimentalSettings
    deployCapacity: deployCapacity
    tags: tags
  }
}

// Sources 9-13 of the case (capacities, Activity Log and Cost Management) read this subscription.
resource readRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for role in items(subscriptionRoles): {
  name: guid(subscription().id, resourceGroupName, agentName, role.value)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.value)
    principalId: workload.outputs.identityPrincipalId
    principalType: 'ServicePrincipal'
  }
}]

output resourceGroupName string = rg.name
output agentId string = workload.outputs.agentId
output agentEndpoint string = workload.outputs.agentEndpoint
output identityClientId string = workload.outputs.identityClientId
output identityPrincipalId string = workload.outputs.identityPrincipalId
output capacityId string = workload.outputs.capacityId
