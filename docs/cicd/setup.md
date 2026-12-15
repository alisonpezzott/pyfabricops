# Before the first deploy

`pyfabricops cicd-init` writes the repository and lists what is left
outside it. This page tells each step in full. `pyfabricops cicd-check`
tells which ones are missing.

## In Fabric and Entra

- **A service principal per tenant, with a secret per environment.**
  Register an application in Entra ID, with no API permission (Fabric
  does not use them), and make one client secret per environment.
- **Allowed to call the Fabric APIs.** A Fabric administrator enables
  *Service principals can use Fabric APIs* in the tenant settings, for the
  service principal or a security group it belongs to.
- **A Contributor of each workspace it deploys to**, able to read the
  items of dev when dev is connected to Git.
- **A shareable cloud connection per environment** to each SQL server and
  database an import model reads, with the service principal as a user of
  it. The deployment finds it by server and database, so no connection name
  or ID is configured.
- **The connections the items use, valid in each environment**, with the
  service principal as a user of each: those of the shortcuts of a
  lakehouse to an external source, such as ADLS Gen2, and those of
  `connections` in `environments.yml`. A connection that signs in with a
  secret must hold one that is still valid: a lakehouse whose shortcut
  connection holds an expired or replaced secret fails to deploy with
  `AADSTS7000215`.
- **For each mirrored database**, a source of its own per environment (see
  [Mirrored databases](deployment.md#mirrored-databases)).
- **For Fabric Apps**, the tenant settings of
  [Fabric Apps](fabric-apps.md#tenant-settings).

## On the CI platform

=== "GitHub Actions"

    - One **GitHub environment** per environment of `environments.yml`
      deployed by a branch, of the same name, such as `dev` and `prod`
      (Settings > Environments), each with the secrets `FAB_TENANT_ID`,
      `FAB_CLIENT_ID` and `FAB_CLIENT_SECRET` of its service principal.
      Create them before the first push: a job creates an environment it
      names that does not exist, with no protection rule.
    - **Required reviewers** on a production environment make its
      deployment wait for an approval.
    - **Branch protection** on the branches that deploy, with a required
      pull request and the `check` status of the CI.

=== "Azure DevOps"

    - One **variable group** per environment, named `fabric-<environment>`,
      such as `fabric-prod` (Pipelines > Library), with `FAB-TENANT-ID`,
      `FAB-CLIENT-ID` and `FAB-CLIENT-SECRET`, this one as a secret.
    - One **environment** per environment (Pipelines > Environments), with
      an *Exclusive Lock* check, so that one deployment runs at a time, and
      an *Approval* on production.
    - The two **pipelines**, from *Existing Azure Pipelines YAML file*:
      `azure-pipelines/deploy.yml` and `azure-pipelines/ci.yml`. Allow the
      deploy pipeline to use the variable groups and the environments, or
      *Permit* them on its first run; until then a run fails with
      "Variable group was not found or is not authorized for use".
    - **Build Validation** with the CI pipeline on each branch that
      deploys (Project settings > Repositories > Policies): Azure Repos
      ignores the `pr` trigger of the YAML.

## Git credentials of the service principal

Only with an environment connected to Git. The service principal calls the
Git API of Fabric as itself, so it needs Git credentials of its own on the
dev workspace: Fabric keeps them per identity and per workspace, and the
connection of the workspace to Git, made by whoever connected it, is not
the service principal's. Set them up once:

1. Connect the dev workspace to the repository, on `develop` and the
   folder `fabric-workspace` (Workspace settings > Git integration).
2. Have a source control connection to the repository in **Manage
   connections and gateways**: for Azure DevOps, of type Azure DevOps
   source control; for GitHub, of type GitHub with a fine-grained token
   that can read and write the contents of the repository. Make the
   service principal a user of it. When the connection takes its
   credentials from Azure Key Vault, give the service principal access to
   that Azure Key Vault reference and to the secrets of the key vault
   (such as Key Vault Secrets User) too.
3. With the credentials of the service principal of dev in `.env`:

    ```bash
    pyfabricops git-credentials
    ```

    It finds the connection that points at the repository of the workspace
    (or takes `--connection <name or ID>`), points the credentials of the
    service principal at it, and reads the Git status back with them.
    `--check` only tells whether they work.

Until then, a run of `develop` fails with `GitCredentialsNotConfigured`.
The command names the errors it knows:

| Error | Cause |
| :--- | :--- |
| `GitCredentialsNotConfigured` | The service principal has no Git credentials on the workspace yet. |
| `DMTS_UserIsNotAllowedToAccessAzureKeyVaultConnectionErrorCode` | The connection takes its credentials from Azure Key Vault, which the service principal may not read. |
| `ConnectionNotFound` | The service principal is not a user of the connection. |
| `InsufficientPrivileges` | The service principal may not change the Git settings of the workspace. |

Run it again when the pipeline uses another service principal, when the
workspace is connected to Git again, or when the connection is deleted.
When the token of the connection expires, renew it in the connection: the
credentials of the service principal stay as they are.

## Commit the items of dev

When the dev workspace held items before, commit them from **Source
control** in the workspace: Fabric writes one folder per item into
`fabric-workspace/`.

## Check it all

Copy `.env.example` to `.env.<environment>` for each environment, with the
credentials of its service principal. Git ignores those files; never
paste their values anywhere else, and take care with the data of clients.

```bash
pip install -r requirements.txt
pyfabricops cicd-check --plan
```

```text
PASS  repository  environments.yml: valid
PASS  repository  .github/workflows/deploy.yml: of 0.14.0
PASS  repository  requirements.txt: ok
PASS  dev         credentials: from .env.dev
PASS  dev         tenant: matches
PASS  dev         sign-in: token issued
PASS  dev         workspace: found, on a capacity
PASS  dev         git: develop, folder fabric-workspace
PASS  dev         git credentials: set
PASS  prod        credentials: from .env.prod
...
PASS  prod        plan: 4 in sync, 0 create, 0 update ...

All good.
```

It changes nothing and prints no secret or ID. An environment without
credentials is skipped with a warning; `--offline` checks the files only,
and `--environment` one environment.
