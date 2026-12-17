# What a deployment does

`pyfabricops deploy --environment <name>` deploys the items of
`fabric-workspace/` to the workspace of an environment. The pipelines run
it for each environment of their branch; locally, `--plan` shows what it
would do and changes nothing.

## What can go in fabric-workspace/

| dev connected to Git | No workspace connected |
| :--- | :--- |
| Every item type pyfabricops deploys, such as lakehouses, warehouses, mirrored databases, eventhouses and their KQL databases, notebooks, pipelines, Direct Lake models, variable libraries, semantic models, reports, eventstreams, ontologies and data agents | Variable libraries, import or DirectQuery semantic models, and reports |

An item of a type pyfabricops does not deploy, such as a type newer than
the pyfabricops of the pipeline, is not deployed: make it by hand in each
workspace, with the same name. The run sends nothing of it, but what refers
to it goes pointed at the one of the target. `--reconcile` does not count
it as unmanaged, and no run deletes it.

The run stops before it deploys anything when the repository has:

- an item of a type pyfabricops does not deploy that the target workspace
  lacks;
- without an environment connected to Git, any item but a variable library,
  a semantic model or a report, or a Direct Lake model: their IDs would
  still point to dev;
- for a Pro workspace, any item but a semantic model or a report;
- a model saved as `model.bim`: only the parameters of TMDL are read.

A repository with no item in `fabric-workspace/` deploys no workspace.

## The environment connected to Git

Fabric Git integration does not bring into the workspace what reaches its
branch from elsewhere, such as a pull request merged into `develop` or a
push from a laptop, until someone selects **Update** in **Source control**.
A run of `develop` does that instead, through the Git API of Fabric, and
deploys no item through the item API:

- a workspace already on the commit of `develop` is left alone, as after a
  commit made from the workspace itself, which also triggers the pipeline;
- changes not committed yet are named, and do not fail the run: an update
  touches only the items the new commits changed, so a change to another
  item stays in the workspace as it is, still to commit;
- an item changed both in the workspace and in `develop` is a conflict,
  which the update would resolve for Git, discarding the change of the
  workspace: the run fails and names it, to be committed or undone in
  **Source control**;
- otherwise it is updated to the commit of `develop`, and the run waits.
  When the commits since touch no item, the update only moves the
  workspace to the commit.

A Fabric App of `apps/` that `pyfabricops deploy-app` made in the workspace
is no change of the workspace: Source control shows it as not committed,
and the run says so and leaves it out (see
[Fabric Apps](fabric-apps.md#in-the-workspace-connected-to-git)).

`--plan` tells what an update would bring; `--reconcile` fails when the
workspace is not on the commit of its branch, or has changes not committed.
The service principal needs [Git credentials](setup.md#connect-dev-to-git)
of its own on the workspace.

## The steps of a run

For an environment deployed through the API, `pyfabricops deploy`:

1. Copies `fabric-workspace/` to a staging folder, without what Git
   ignores (the data cache and local settings of `.pbi`) and without
   `diagramLayout.json`, which the service does not keep. The repository
   is never changed.
2. Stops when the staging copy has what it cannot deploy (see above), and
   checks the parameters and the value set of the environment.
3. Sets the text parameters of each model in the staging copy, and puts
   the connections of `connections` in place of those of dev.
4. With dev connected to Git, maps each ID of dev in the staging copy to
   the ID of the same item, by type and name, in the target workspace.
   Fabric lists both workspaces at every run. This covers, for example, the
   default lakehouse of a notebook, the OneLake source of a Direct Lake
   model and the items a pipeline runs. A shortcut to a lakehouse of the
   same workspace gets the logical ID of that lakehouse in the target; a
   shortcut to any other item, such as the tables of a mirrored database,
   gets the ID of the item and of the target workspace. The query URI of
   each eventhouse and the SQL endpoint of dev become those of the target
   as well.
5. Reconciles the staging copy with the workspace: reads the definition of
   every item found on both sides, once, and compares them, leaving out
   what Fabric rewrites by itself. The workspace is the deployment state,
   so nothing else records what a run sent.
6. Sends only the items the workspace lacks or that differ from the
   repository, whether Git changed them or someone changed them in the
   workspace. An item whose definition Fabric does not return cannot be
   compared, so every item of its type is sent. A run that failed leaves
   nothing to resume: the next one sends what still differs.
7. Sends them one item type at a time, in the dependency order of
   pyfabricops, with pipelines last. An item then refers by ID only to
   items already in the target, and a report bound to its model by path
   goes bound to the ID of the model there. Within a type, the items the
   others refer to go first, such as a lakehouse a shortcut points to. The
   run stops before it sends an item that would still refer to dev.
8. Makes the value set of the environment active in each variable library,
   and reads it back. Likewise, once the mirrored databases are deployed,
   checks that each one replicates, starts it when it does not, and waits
   for it, before the lakehouses.
9. Creates or updates the [Fabric Apps](fabric-apps.md) written by Git
   integration, after the other items.
10. With `--allow-deletions`, deletes the orphans (see
    [Deletions](#deletions)).
11. For each import model deployed, never refreshed, or whose last refresh
    failed: the service principal takes the model over; each SQL data
    source is bound to the **shareable cloud connection** of the same
    `server;database`; and the model is refreshed and the run waits for
    it. A Direct Lake model is left alone: it reads its tables as they are
    loaded.
12. Publishes each data agent it deployed: its users get only what is
    published.

The run fails when any step fails, and the next run retries a model that
was deployed but neither bound nor refreshed.

## Deletions

An orphan is an item the workspace holds and the repository does not, of a
type the run manages. Nothing tells whether it was deleted in Git or
created in the workspace by hand, so every run lists the orphans, and only
a run with `--allow-deletions` deletes them, once every other item is
deployed and in the reverse of the deployment order, so that a report goes
before its model. `--plan` lists what it would delete.

Some orphans are never deleted, with or without the option:

- **Items that hold data:** lakehouses, warehouses, mirrored databases,
  eventhouses and KQL databases. Delete them by hand.
- **Items whose name matches `keep`** of the environment.
- **The items of the Fabric Apps** of the environment: the app, its SQL
  database and its functions.
- **Items of a type the run does not manage**, such as a dashboard, or
  without dev connected to Git, any item but a variable library, a semantic
  model or a report.

A semantic model or a report deleted this way is gone for good; Fabric
keeps other types in the workspace recycle bin. The pipelines do not pass
`--allow-deletions`: add it once the repository holds every item the
workspace should have.

## Mirrored databases

A mirrored database is deployed before the lakehouses, whose shortcuts may
point to its tables, and each environment needs a source of its own: a
source database feeds one mirrored database only, so prod mirrors another
database, on another server or under another name. `connections` of the
environment gives the connection to it in place of the one of dev; the run
says when a mirrored database is left on the connection of dev, or when the
connection of the environment reaches the same server and database as the
one of dev.

Its replication is not part of its definition: each run checks that it
runs, starts it when it does not, and waits for it before deploying the
lakehouses. `--reconcile` checks that it runs. What no Fabric API does,
before the first deployment to an environment, at its source:

- the identity of its connection, such as the service principal, needs a
  user in the source database with `SELECT`, `ALTER ANY EXTERNAL MIRROR`,
  `VIEW DATABASE PERFORMANCE STATE` and `VIEW DATABASE SECURITY STATE`;
- for Azure SQL Database, the system-assigned managed identity of the
  logical server must be on.

Check the Fabric documentation on mirroring for the source in use: its
prerequisites change. When the replication cannot start, the run fails and
points at the error shown on the mirrored database in Fabric.

## Good to know

- **A model carries no credentials, and an import model arrives empty.**
  That is why each deployed model is bound and refreshed. A workspace
  without a capacity refreshes a model at most eight times a day, and each
  deployment of a model uses one; `--no-refresh` only binds.
- **A scheduled refresh is not part of the definition.** Set it once on
  the model in prod; no deployment sets or changes it.
- **An environment without `valueSet` stays on the default values.** The
  Fabric API documents no way back to them, so the active value set of such
  an environment is left alone.
- **The service principal owns the models it deploys.** It also takes over
  a model first published to the workspace by someone else.
- **Moving a workspace to a capacity, or off one, changes nothing here,**
  unless the repository has items a Pro workspace cannot hold.
- **Pointing an environment at another workspace is safe.** Nothing is
  recorded about the old one, so the first run sends every item to the new
  one.
- **Each run reads every definition of the workspace, once.** That is the
  price of keeping no state: a workspace of dozens of items takes a minute
  or two to compare, and nothing has to be stored, pushed or locked.
- **A run with nothing to send sends nothing.** Right after a deployment,
  `--reconcile` should report every item in sync. An item that still comes
  back different on every run would be sent, and an import model
  refreshed, every time: report it as an issue of pyfabricops.
- **Dataflow Gen2 creates staging items**, a lakehouse and a warehouse
  named `StagingLakehouseForDataflows_…` and `StagingWarehouseForDataflows_…`.
  They are orphans that hold data, so no run deletes them, but
  `--reconcile` lists them and exits with 1.
