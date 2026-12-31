targetScope = 'resourceGroup'

@allowed(['dev', 'uat', 'prod'])
param env string
param location string = resourceGroup().location
@description('Resource id of the Linux App Service plan to host CR (create or choose it by hand; see README).')
param appServicePlanId string
@description('Image tag from the CR release workflow, e.g. 1.0.0 (prod) or edge (dev, uat).')
param imageTag string
param imageRepository string = 'ghcr.io/health-informatics-uon/carrot-registry'
param namePrefix string = 'carrot-registry'
param tags object = {
  'Cost Centre': 'PR10166'
  FriendlyIdentifier: 'carrot-registry'
  Environment: env
}

// The three CR apps. api and worker share the backend image; the worker
// runs the import loop instead of gunicorn.
var apps = [
  { role: 'api',    image: 'backend',  commandLine: '',                                  healthCheckPath: '/health' }
  { role: 'worker', image: 'backend',  commandLine: 'python manage.py run_import_worker', healthCheckPath: '/health' }
  { role: 'web',    image: 'frontend', commandLine: '',                                  healthCheckPath: '/' }
]

module webApps 'modules/container-webapp.bicep' = [for app in apps: {
  name: '${namePrefix}-${env}-${app.role}'
  params: {
    name: '${namePrefix}-${env}-${app.role}'
    location: location
    tags: tags
    appServicePlanId: appServicePlanId
    image: '${imageRepository}/${app.image}:${imageTag}'
    commandLine: app.commandLine
    healthCheckPath: app.healthCheckPath
  }
}]

// The principal ids are what you grant Key Vault and storage access to by hand.
output apps array = [for (app, i) in apps: {
  role: app.role
  name: webApps[i].outputs.name
  hostname: webApps[i].outputs.defaultHostname
  principalId: webApps[i].outputs.principalId
}]
