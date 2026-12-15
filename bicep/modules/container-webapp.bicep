@description('Web app name; globally unique, it becomes <name>.azurewebsites.net.')
param name string
param location string
param tags object
@description('Resource id of the Linux App Service plan.')
param appServicePlanId string
@description('Full image reference, e.g. ghcr.io/health-informatics-uon/carrot-registry/backend:1.0.0.')
param image string
@description('Arguments passed to the image entrypoint. Empty = the image default.')
param commandLine string = ''
@description('Path App Service polls to check the instance is healthy. Empty = no health check.')
param healthCheckPath string = ''

resource site 'Microsoft.Web/sites@2024-04-01' = {
  name: name
  location: location
  tags: tags
  kind: 'app,linux,container'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: appServicePlanId
    reserved: true
    httpsOnly: true
    clientAffinityEnabled: false
    publicNetworkAccess: 'Enabled'
    keyVaultReferenceIdentity: 'SystemAssigned'
    siteConfig: {
      linuxFxVersion: 'DOCKER|${image}'
      appCommandLine: commandLine
      alwaysOn: true
      http20Enabled: true
      minTlsVersion: '1.2'
      scmMinTlsVersion: '1.2'
      ftpsState: 'Disabled'
      healthCheckPath: empty(healthCheckPath) ? null : healthCheckPath
      // appSettings deliberately omitted: they are managed by hand (see README).
    }
  }
}

// Same deploy pattern as Mapper: GitHub uses azure/webapps-deploy with a publish
// profile, which needs SCM (Kudu) basic auth. FTP isn't used, so it stays off.
resource ftp 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-04-01' = {
  parent: site
  name: 'ftp'
  properties: { allow: false }
}
resource scm 'Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-04-01' = {
  parent: site
  name: 'scm'
  properties: { allow: true }
}

output name string = site.name
output defaultHostname string = site.properties.defaultHostName
output principalId string = site.identity.principalId
