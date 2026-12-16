TOKEN_TEMPLATE = (
    "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
)
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"
POWERBI_SCOPE = "https://analysis.windows.net/powerbi/api/.default"
POWERBI_API = "https://api.powerbi.com/v1.0/myorg"
FABRIC_API = "https://api.fabric.microsoft.com/v1"
PLATFORM_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
PLATFORM_VERSION = "2.0"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
# OneLake accepts only tokens for the Azure Storage audience.
STORAGE_SCOPE = "https://storage.azure.com/.default"
GRAPH_API = "https://graph.microsoft.com/v1.0"
# Azure DevOps, by the ID of its resource: the scope of the REST API of
# Azure DevOps Services.
AZURE_DEVOPS_SCOPE = "499b84ac-1321-427f-aa17-267ca6975798/.default"
AZURE_DEVOPS_API = "https://dev.azure.com"
