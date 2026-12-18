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
its own credentials and approvals, all at once, or in [waves](#waves).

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
| `wave` | The [wave](#waves) of the environment among those of its branch, a whole number from 1, which it is without the key. A run deploys it once no environment of a lower wave failed. |

`defaults` gives `tenant`, `valueSet`, `parameters`, `connections` or
`keep` to every environment that does not give its own; an environment
connected to Git takes only its `tenant`.

Whether the workspace is on a capacity is not in the file: the deployment
reads it from Fabric.

## Adding an environment

To add an environment, such as `test` from `release/*`, add it under
`environments:` with `branch: release/*`, then:

- **GitHub Actions:** the GitHub environment `test`, with its secrets.
  Nothing else, unless it brings a new wave: then `pyfabricops cicd-init`,
  which writes a job per wave in `.github/workflows/deploy.yml`.
- **Azure DevOps:** the variable group `fabric-test`, the environment
  `test`, and its entry in the `environments` parameter of
  `azure-pipelines/deploy.yml`, which must know its environments, and the
  waves they wait for, before it reads any file. `pyfabricops cicd-init`
  writes that list again from `environments.yml`, and the CI checks that
  it matches.

## Waves

The environments of a branch deploy all at once, each in its own job, and
one failing leaves the others. With `wave`, they deploy in order instead:
those of wave 2 start once every environment of wave 1 the run deploys
succeeded, those of wave 3 after wave 2, and so on. Such as production of
your own first, and the clients only once it went well:

```yaml
environments:
  prod:
    workspace: Sales-PRD
    branch: main                 # wave 1, without the key
  prod-client-a:
    workspace: Sales
    branch: main
    tenant: <tenant-of-client-a>
    wave: 2
  prod-client-b:
    workspace: Sales
    branch: main
    tenant: <tenant-of-client-b>
    wave: 2
```

- An environment of a wave waits for those of every lower wave, its
  approvals included: a wave whose approval is pending holds the next one.
- One failure in a wave stops every later wave; the others of the same
  wave still run.
- A wave with nothing to deploy, as when nothing changed for it, or whose
  environments are of another branch, holds nothing up.
- On GitHub Actions, each wave after the first is a job of its own,
  `deploy-wave-<n>`, as a matrix has no order among its rows; on Azure
  DevOps, the stage of each environment waits for the stages of the lower
  waves. `pyfabricops cicd-init` writes them from `environments.yml`, and
  the CI checks that they match: run it again after changing a wave.

## Several tenants

Each environment has its own credentials, so each one may live in its own
tenant. The same solution for several clients is one environment per
client, all with `branch: main` and each with its `tenant`: a push to
`main` deploys to every client, each with the service principal of its
tenant and its own approvals, at once or in [waves](#waves).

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

How dev is written does not change what the clients get:

- **No environment connected to Git.** Power BI Desktop writes the
  repository, which holds no ID of a workspace: every environment is
  deployed from it, in any tenant. Only variable libraries, semantic models
  and reports go this way.
- **dev connected to Git.** The items hold the IDs of dev, which a run
  translates into those of its workspace. In the tenant of dev, it reads
  them from the workspace of dev. In another tenant, which the file tells
  when it gives the `tenant` of both, the service principal cannot read
  dev: the run reads them from a record of the IDs of dev,
  `fabric-workspace.ids.json`, that the deploy pipeline makes with the
  credentials of dev in each run that needs it. Every item type goes,
  lakehouses and notebooks included.

### The record of the IDs of dev

The items Git integration writes carry the logical IDs of `.platform`, but
not the IDs of the items of dev that they point to, such as the default
lakehouse of a notebook. The record holds them: the ID of the workspace of
dev and, for each of its items, its type, name, ID and logical ID, and the
SQL endpoint of the lakehouses and warehouses and the URIs of the
eventhouses. A run of another tenant reads it in place of dev, and reads
only its own workspace.

Nothing is to do by hand: when the repository holds no
`fabric-workspace.ids.json`, the deploy pipeline makes it in each run that
deploys the workspace of an environment of another tenant. A job with the
credentials of dev, `record` on GitHub Actions or the stage `Record` on
Azure DevOps, runs `pyfabricops snapshot` and hands the record to the jobs
of those environments as an artifact; the record always fits the items of
dev of that moment. `pyfabricops resolve` tells the pipeline when to.
On GitHub Actions the job runs in the GitHub environment of dev, for its
secrets: a rule of that environment applies to it too, so let `main`
deploy to it and give it no required reviewer (`cicd-init` sets neither on
dev).
On your machine, `pyfabricops deploy` and `pyfabricops cicd-check --plan`
of such an environment make it from `.env.<dev>` the same way, and write
no file.

To have what reaches a client come from the commit alone, commit the
record instead:

```bash
pyfabricops snapshot     # with the credentials of dev, from .env.dev
git add fabric-workspace.ids.json
```

The runs then read it as it is, and make none. Write it again, and commit
it, when an item is made, renamed, or deleted and made again in dev, as
its ID changes then. Until then:

- `pyfabricops environments --check`, which the CI runs on every pull
  request, and `pyfabricops cicd-check` name each item of
  `fabric-workspace/` the record lacks, or whose logical ID is not the one
  recorded, and fail;
- a run of `develop` warns, once dev is updated, so you know before the
  pull request to `main`;
- a deploy to another tenant stops before it calls Fabric.

Delete the file to go back to a record made in each run.
`pyfabricops snapshot --check` tells how the record stands, and calls
nothing.

Two things do not travel between tenants whatever the record: a OneLake
shortcut to another workspace than dev, which stays as it is and which
another tenant cannot reach, and the data of the lakehouses and
warehouses, which the deployment never copies.

The connections of `connections` are given by the ID of the one of dev
for an environment of another tenant: its service principal cannot see
the connection of dev by name.

!!! warning "The data of clients"
    Workspace names, tenant IDs and connection names in `environments.yml`
    are the data of a client: keep the repository of a client private, and
    never paste them in an issue, a chat or a public log. The commands
    print no ID.
