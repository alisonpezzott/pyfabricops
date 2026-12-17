# Fabric Apps

A [Fabric App](https://learn.microsoft.com/fabric/apps/) goes one of two
ways: from the definition Fabric Git integration writes, or from its Rayfin
project in `apps/`. An app of `apps/` that dev committed too is deployed
by `deploy-app` alone (see
[In the workspace connected to Git](#in-the-workspace-connected-to-git)).

## From the workspace connected to Git (no Node)

Fabric Git integration writes a Fabric App of dev in
`fabric-workspace/<name>.AppBackend/`: `rayfin.yml`, the schema of its
database (`data/dab-config.json`) and its built frontend
(`frontend/static-app.zip`). `pyfabricops deploy` creates or updates the
app from that definition, after the other items, and Fabric makes the SQL
database and the functions of its backend.

The IDs of dev become those of the target in `rayfin.yml` and in the files
of the frontend, as the ID of a semantic model the code of the app holds.
The frontend finds its backend at run time, from the `rayfin.config.json`
the app is served with, so the build of dev serves prod. Nothing builds
the app in the pipeline: it is the build of dev, as last committed.

Fabric Git integration does not see an app deployed again to dev with
`rayfin up`: its definition changes, but Source control shows nothing to
commit. Write it into the repository instead, with the credentials of dev
in `.env`:

```bash
pyfabricops export-apps            # all the apps of dev
pyfabricops export-apps --check    # exit 1 when one differs
```

Commit `fabric-workspace/` and bring it to `develop` as any change. The
run of `develop` then updates dev from Git, and Fabric does not let a
service principal update a Fabric App whose connectors read semantic
models, even one with Build on them (`Could not verify Build permission`).
dev has the app already: select **Update all** in Source control of dev,
as a user with Build on those models, such as the owner of the app, and
run the pipeline of `develop` again. The other environments are deployed
as usual.

## From its Rayfin project in apps/

`pyfabricops deploy-app` runs the
[Rayfin CLI](https://learn.microsoft.com/fabric/apps/cli-reference)
(`rayfin up`) for each app of the environment, after the workspace, and
builds it for each one:

1. looks up the workspace of the app and the semantic models it reads, by
   name, so the repository holds no ID of the tenant;
2. binds the app to those models (see
   [Semantic models of an app](#semantic-models-of-an-app));
3. runs `rayfin up --workspace-id <id> --item-name <item> --yes`, which
   builds the app, syncs its settings, applies the database schema and
   uploads the bundle; `--yes` reuses the app of that name;
4. checks the deployed endpoint (`rayfin up status`, HTTP 200). When the
   check gets no answer, it prints what `rayfin up status --verbose` says,
   as `--json` writes nothing when it cannot check.

The Rayfin CLI gets an access token of the service principal in
`RAYFIN_TOKEN`, never its secret: no `rayfin login`, no secret on a command
line, nothing stored on the agent. Neither the CLI nor the build of the app
sees `FAB_CLIENT_SECRET`. It needs Node.js 20, 22 or 24.

```yaml
apps:
  sales:
    item: Sales App               # the Fabric App item, in every environment

environments:
  prod:
    workspace: Sales-PRD
    apps:
      sales:
        workspace: Apps-PRD       # optional: the app in another workspace
        item: Sales               # optional: another name in this one
        semanticModels:           # by the alias the app code uses
          sales: Sales Model      # a model of the app's workspace, name or ID
          finance: { workspace: Shared, model: Finance }
```

Every environment of an app binds the same aliases, as its code reads them
all. An app is deployed only to the environments that list it, and only
once its folder holds `package.json`: `pyfabricops cicd-init` asks whether
the repository has apps, and writes `apps/README.md` with how to start one.

```bash
pyfabricops deploy-app --environment dev
pyfabricops deploy-app --environment dev --apps sales
```

### Semantic models of an app

An app reads a semantic model one of two ways, and `deploy-app` gives each
environment its own model either way, by the alias of `semanticModels`:

- **Through a Rayfin connector**, as the Universal App of
  `npm create @microsoft/rayfin` does (`rayfin connector add --type
  fabric-semanticmodel --name sales ...`). The connector lives in
  `rayfin/rayfin.yml`, and the browser sends only its name: write its
  workspace and item as variables, named after the alias, which
  `deploy-app` gives `rayfin up` in each environment:

  ```yaml
  connectors:
    - name: sales
      type: fabric-semanticmodel
      config:
        workspaceId: ${SALES_WORKSPACE_ID}
        itemId: ${SALES_ITEM_ID}
  ```

  An alias such as `sm-teste` gives `SM_TESTE_WORKSPACE_ID` and
  `SM_TESTE_ITEM_ID`. `rayfin connector add` writes the IDs of the model it
  was given: replace them. Rayfin resolves those variables wherever it
  reads `rayfin.yml`, in `rayfin env` before a build too, so
  `deploy-app --bind-only` writes them to `rayfin/.env`, which Git ignores,
  keeping its other lines: `--placeholder` in the CI, for the build, and
  `--environment dev` on your machine, for `rayfin dev` and `rayfin
  connector`. A connector of a bound alias that still names its IDs stops the
  run, in the CI of each pull request too, as the model of each environment
  would not reach it; one of no bound alias reads the same model in every
  environment, and the run says so.
- **Through `@microsoft/fabric-app-data`**, as the `dataapp` template does:
  `deploy-app` writes the IDs into `fabric.yaml` and the generated config,
  so they go into the bundle at build time, and each environment gets its
  own build. An app is read this way when it has `fabric.yaml` or depends
  on that package.

### Schema changes

The SQL database of an app gets its schema from the entities of
`apps/<name>/rayfin/data/`, applied by every `rayfin up`. A change that
loses data, such as dropping a column, fails the deployment; to apply it
on purpose, run the deploy pipeline by hand with *force*, or
`pyfabricops deploy-app --environment dev --force` locally.

### In the workspace connected to Git

dev is often the workspace connected to Git, and deploy-app deploys an app
of `apps/` to it like to any other. Fabric Git integration sees that app
as an item of the workspace, not committed: the run of `develop` says so,
and does not count it as a change of the workspace. Commit it, or not:

- not committed, it stays an uncommitted item in **Source control**;
- committed, `fabric-workspace/<item>.AppBackend/` holds the build of dev
  at the time of the commit. `pyfabricops deploy` leaves that app to
  `deploy-app` in every environment that lists it, as sending the
  definition would undo the build `deploy-app` sent. Do not delete the
  folder later: the next update of dev from Git would delete the app.

## Only the owner deploys an app

Being Admin of the workspace is not enough: a deployment by anyone else
than the owner of an app fails with `403 Forbidden: Only AppBackend
artifact owner can perform this operation`. The identity that first
deploys an app becomes its owner, and stays so. So each environment that
has apps has a service principal of its own, whose secret lives only where
that environment is deployed from: the pipeline for prod, `.env` on the
developers' machines for dev.

There is no transfer of ownership: to give an app another owner, delete
it, delete it for good from the workspace recycle bin (its name stays
taken there), and deploy again. Its SQL data is lost.

The items an app makes in its workspace, the app itself, its SQL database
and its functions, are not the workspace's: `pyfabricops deploy
--reconcile` does not count them as orphans, and `--allow-deletions` never
deletes them.

## Tenant settings

A tenant admin enables:

- **Fabric Apps (preview)**;
- **Service principals can use Fabric APIs**;
- for apps that read semantic models, **Semantic Model Execute Queries
  REST API**.

The users of an app need Build and Read on the models it reads: it
queries them as the signed-in user.
