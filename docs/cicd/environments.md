# environments.yml

Everything that tells the environments apart is in `environments.yml`, at
the root of the repository, in Git and reviewed in pull requests like the
items, side by side, so that a reviewer sees in one diff what differs
between dev and prod. An environment's name is the one passed to
`--environment`, and the name of the environment in GitHub or Azure
DevOps: lowercase letters, digits and `-`.

`pyfabricops environments --check` validates the file, and the CI runs it
on every pull request.

```yaml
apps:                           # the Fabric Apps, by folder of apps/
  sales:
    item: Sales App

defaults:                       # what every environment deployed through
  valueSet: Production          # the API has, unless it says otherwise

environments:
  dev:
    workspace: Sales-DEV
    branch: develop
    gitConnected: true
    tenant: <tenant-id>
  prod:
    workspace: Sales-PRD
    branch: main
    tenant: <tenant-id>
    parameters:
      <model name>:
        <parameter name>: "<value in prod>"
    connections:
      <connection of dev>: <connection of prod>
    keep:
      - "Sandbox .*"
    apps:
      sales:
        semanticModels:
          sales: Sales Model
```

The pipelines name no environment: they pass their branch, and every
environment whose `branch` matches is deployed, each in its own job, with
its own credentials and approvals.

## Keys of an environment

| Key | What it does |
| :--- | :--- |
| `workspace` | The workspace to deploy to, by name or ID. `--workspace` overrides it for a local run. |
| `branch` | The branch that deploys to it, by name or as a glob such as `release/*`, or a list of them. Several environments may have the same branch: a push deploys to all of them. Without it, the environment is deployed only with `--environment`. |
| `tenant` | The ID of the tenant of the workspace. A run whose credentials are of another tenant stops before it calls Fabric, so that the credentials of one client never reach the workspace of another one, whose name may be the same. Optional, and recommended as soon as there is more than one tenant. |
| `gitConnected` | `true` for the environment Fabric Git integration writes; one at most. No item is deployed to it through the API: a run of its branch updates it from Git, and the runs of the other environments read its items to translate their IDs. It gives no `valueSet`, `parameters`, `connections` nor `keep`. |
| `valueSet` | The value set made active in every variable library after the deployment. Every library must have it, with this exact name, and the run stops when the repository has no variable library. Without it, the libraries keep their default values, which are those of dev. |
| `parameters` | The text parameters of each semantic model, by model and parameter name. Quote every value, and any name YAML could read otherwise: YAML reads `5432` as a number and `yes` or `on` as true, and the run stops on a name or a value that is not text. A parameter left out keeps the value of the repository, the one of dev, and the run says which; so does a parameter that is not text, such as a date, which the file cannot set. A model or parameter the repository does not have stops the run, so a misspelled name never goes unnoticed. |
| `connections` | The connection of this environment in place of each connection of dev, both by name or by ID. Every ID of the one of dev in the items becomes the ID of the other, as the source of a mirrored database, the connection of a shortcut or of a copy activity. A mirrored database also gets the database its new connection names. The service principal must be a user of both: a name it cannot see stops the run, and an ID it cannot see leaves the database of a mirrored database as it is, which the run says. Prefer names. |
| `keep` | The names of the items `--allow-deletions` leaves in the workspace although the repository does not have them, as regular expressions matched against the whole display name, such as `"Sandbox .*"`. Escape `.`, `(` and the other special characters of a literal name. |
| `apps` | The Fabric Apps of the environment, by folder of `apps/`, each with the semantic models it reads (see [Fabric Apps](fabric-apps.md)). |

`defaults` gives `tenant`, `valueSet`, `parameters`, `connections` or
`keep` to every environment that does not give its own; an environment
connected to Git takes only its `tenant`.

Whether the workspace is on a capacity is not in the file: the deployment
reads it from Fabric.

## Adding an environment

To add an environment, such as `test` from `release/*`, add it under
`environments:` with `branch: release/*`, then:

- **GitHub Actions:** the GitHub environment `test`, with its secrets.
  Nothing else.
- **Azure DevOps:** the variable group `fabric-test`, the environment
  `test`, and its name in the `environments` parameter of
  `azure-pipelines/deploy.yml`, which must know its environments before it
  reads any file. `pyfabricops cicd-init` writes that list again from
  `environments.yml`, and the CI checks that it matches.

## Several tenants

Each environment has its own credentials, so each one may live in its own
tenant:

- **The same solution for several clients.** One environment per client,
  all with `branch: main` and each with its `tenant`. A push to `main`
  deploys to every client in parallel, each with the service principal of
  its tenant and its own approvals; one failing leaves the others.

    ```yaml
    environments:
      prod-client-a:
        workspace: Sales
        branch: main
        tenant: <tenant-of-client-a>
      prod-client-b:
        workspace: Sales
        branch: main
        tenant: <tenant-of-client-b>
    ```

- **dev in one tenant, prod in another.** The items must then hold no ID
  of dev: the repository has no environment connected to Git, and Power BI
  Desktop writes it. With dev connected to Git, the run translates the IDs
  of dev by reading the dev workspace with the credentials of prod, which
  another tenant refuses: when both environments give their `tenant` and
  they differ, the run says so and stops before anything is sent. The
  connections of `connections` are then given by the ID of the one of dev,
  which the service principal of prod cannot see by name.

!!! warning "The data of clients"
    Workspace names, tenant IDs and connection names in `environments.yml`
    are the data of a client: keep the repository of a client private, and
    never paste them in an issue, a chat or a public log. The commands
    print no ID.
