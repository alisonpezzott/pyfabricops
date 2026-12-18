# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.20.0] - 2026-12-18

### Changed
- The deploy pipeline records the IDs of dev itself: when an environment of
  another tenant deploys its workspace and the repository holds no
  `fabric-workspace.ids.json`, a job with the credentials of dev (`record`
  on GitHub Actions, the stage `Record` on Azure DevOps) runs
  `pyfabricops snapshot` and hands the record to the jobs of the other
  tenants as an artifact. No one runs `snapshot` or commits the file when
  an item is made, renamed or made again in dev. `pyfabricops resolve`
  tells the pipeline when to record (`record`, `source`, and `record` on
  each row or `<env>_record`). A committed record is still read as it is,
  and still checked by `environments --check` and `cicd-check`; delete it
  to go back to a record made in each run.
- A missing `fabric-workspace.ids.json` is no longer a problem:
  `environments --check`, `cicd-check` and `snapshot --check` say each run
  records the IDs of dev. A local `deploy` or `cicd-check --plan` of an
  environment of another tenant makes the record from `.env.<dev>`,
  writing no file.
- The `deploy` pipelines need `pyfabricops cicd-init` again: on Azure
  DevOps, the new `recordFrom` parameter names the environment connected
  to Git when another is in another tenant, and `environments --check`
  tells when it does not fit `environments.yml`. On GitHub Actions the
  deploy jobs are named after their environment (`Deploy prod`,
  `Deploy client-b (wave 2)`).

### Fixed
- A token the service principal was refused (a wrong secret, a secret ID
  in place of its value) ended the command with a traceback that named
  the application. It now ends in one line with the reason Entra gives
  (`AADSTS...`), with no ID, and the credentials to check.
- A credential that Azure DevOps left as `$(FAB-CLIENT-SECRET)`, because
  the variable group names it otherwise (`FAB_CLIENT_SECRET`, with `_`),
  was sent to Entra as it is. The run now stops first and says to name the
  variables `FAB-TENANT-ID`, `FAB-CLIENT-ID` and `FAB-CLIENT-SECRET`.

## [0.19.1] - 2026-12-18

### Fixed
- `cicd-check` and `snapshot --check` said every item of
  `fabric-workspace/` was in `fabric-workspace.ids.json` while the folder
  held no item yet and the record did not exist, so the record looked done
  until dev committed its first item. They now say there is nothing to
  record yet, and to run `pyfabricops snapshot` once dev commits an item.

## [0.19.0] - 2026-12-18

### Added
- A repository with dev connected to Git deploys every item type to an
  environment of another tenant, lakehouses and notebooks included, as for
  an ISV or a consultancy delivering the same solution to several clients.
  Such a run cannot read dev, so it translates the IDs of dev from
  `fabric-workspace.ids.json`, the record the new `pyfabricops snapshot`
  writes beside `environments.yml` with the credentials of dev, and reads
  only its own workspace. The run used to stop on any environment whose
  tenant differs from the one connected to Git.
- `pyfabricops environments --check` (run by the CI on every pull
  request), `cicd-check` and `snapshot --check` name each item of
  `fabric-workspace/` the record lacks, or whose logical ID is not the
  recorded one, as when it was made, renamed, or made again in dev since;
  a run of `develop` warns about it, and a deploy to another tenant stops
  before it calls Fabric.
- `pf.snapshot_workspace()`, `pf.snapshot_problems()` and
  `pf.WorkspaceIdMap.from_snapshot()`: the same record from the library.
- `wave` in `environments.yml`: the environments of a branch deploy wave
  after wave instead of all at once, as your own production before the
  clients. A wave starts once no environment of an earlier wave failed; a
  wave with nothing to deploy holds nothing up. On GitHub Actions each wave
  after the first is a job of its own, `deploy-wave-<n>`; on Azure DevOps
  each stage waits for those of the lower waves. Without `wave`, nothing
  changes.

### Changed
- On Azure DevOps, each entry of the `environments` parameter of
  `azure-pipelines/deploy.yml` is `{ name, after }`, with the environments
  whose stages it waits for. Run `pyfabricops cicd-init` to write the
  pipelines again; the CI still reads a list of names.
- The deploy pipelines of both platforms also run on a change to
  `fabric-workspace.ids.json`, which deploys the workspace.

### Removed
- `check_same_tenant` of `pyfabricops.cicd.credentials`: a deploy across
  tenants reads the record instead of stopping.

## [0.18.2] - 2026-12-17

### Fixed
- The CI of an app that reads its semantic models through Rayfin
  connectors failed its build: `rayfin env`, which the Universal App runs
  before `build:fabric`, resolves `rayfin.yml` too, and stopped on
  `<ALIAS>_WORKSPACE_ID` not set. `deploy-app --bind-only` writes the
  variables to the app's `rayfin/.env`, which Git ignores, keeping its
  other lines: placeholders with `--placeholder`, in the CI; the models of
  the environment with `--environment`, for `rayfin dev` on your machine.

## [0.18.1] - 2026-12-17

### Fixed
- `deploy-app` read no answer from `rayfin up status` when signed in with
  a token, as Rayfin writes `[rayfin] using ambient token from
  RAYFIN_TOKEN` before its JSON, so every deployment of an app failed its
  endpoint check after deploying it. The JSON is read after any line
  before it, for `rayfin up` too.
- `rayfin up status` gets the variables of the semantic models of the app
  (`<ALIAS>_WORKSPACE_ID`, `<ALIAS>_ITEM_ID`) as `rayfin up` does: it reads
  `rayfin.yml` too, and stopped on a variable not set.
- An update from Git whose new commits change no item of the workspace,
  only `apps/` or the pipelines, says so instead of listing 0 items, and
  `--reconcile` no longer fails on it.

## [0.18.0] - 2026-12-17

### Added
- `deploy-app` binds the semantic models of an app that reads them through
  Rayfin connectors, as the Universal App does, not only through
  `@microsoft/fabric-app-data`: each alias of `semanticModels` gives
  `rayfin up` the environment variables `<ALIAS>_WORKSPACE_ID` and
  `<ALIAS>_ITEM_ID`, which the connector names in `rayfin.yml`
  (`workspaceId: ${SALES_WORKSPACE_ID}`). An app with no `fabric.yaml` and
  no dependency on `@microsoft/fabric-app-data` no longer runs
  `fabric-app-data`. A connector of a bound alias that still names its IDs
  stops the run, in the CI of each pull request too, as the model of each
  environment would not reach it; one of no bound alias reads the same
  model in every environment, and the run says so.

### Fixed
- Azure DevOps pipelines: the npm cache key `apps/*/package-lock.json`
  never matched, as Cache@2 lists a pattern's files recursively only when
  it holds `**`, so the *Restore the npm cache* step failed in every
  repository with an app. It is `apps/**/package-lock.json`. Run
  `pyfabricops cicd-init` again to rewrite the pipelines.
- A run of the environment connected to Git no longer fails on a change
  not committed in the workspace. A workspace already on the commit of its
  branch is left alone, its changes named. An update touches only the
  items the new commits changed, so the changes of other items stay as
  they are, named; only an item changed both in the workspace and in Git,
  whose change the update would discard, fails the run. `--reconcile`
  still fails on a change not committed.
- A Fabric App of `apps/` that `deploy-app` made in the workspace
  connected to Git, which Source control shows as not committed, is no
  change of the workspace: the run says so and leaves it out.
- An app of `apps/` that the workspace connected to Git committed too is
  left to `deploy-app` by `pyfabricops deploy` in every environment that
  lists it. Its definition, the build of dev when it was committed, used
  to be sent on every run and undid the build `deploy-app` sent.
- `deploy-app`: an endpoint check with no answer prints what
  `rayfin up status --verbose` says, as `--json` writes nothing when it
  cannot check, such as when it finds no deployment of the workspace; and
  the error `rayfin up status` gives at the top of its JSON is printed,
  instead of `no answer`.

## [0.17.2] - 2026-12-16

### Fixed
- `cicd-init` on Azure DevOps: a variable group or an environment that a
  dropped connection left half set up is named in the message
  (`Azure DevOps environment dev: not set up: ...`), instead of
  `Azure DevOps dev: not set up`, and cicd-init says that each deploy of
  its branch waits for a permission on it until it is set up. The
  variable group and the environment are now separate steps: one failing
  no longer skips the other.
- A dropped connection to Azure DevOps is tried again for about two
  minutes (7 tries, 5 s more of wait each time) instead of 30 s: a network
  that drops one connection often drops a streak.
- The next steps of `cicd-init` no longer list the variable groups,
  environments and pipelines as work by hand when cicd-init set up part
  of them: they say to run `pyfabricops cicd-init --sign-in` again.

### Added
- In a repository that has commits already, the next steps of `cicd-init`
  list the files it wrote or updated and Git sees as changed, to commit
  and push: the pipelines read them from the remote.

## [0.17.1] - 2026-12-16

### Fixed
- `cicd-init` on Azure DevOps: a dropped connection no longer stops the
  whole setup. Each step (the service principal as a member, variable
  groups, environments, pipelines, permissions, Build Validation) is tried
  again when the connection drops or Azure DevOps answers 502, 503 or
  504. Each step looks for what exists first, so trying again never makes
  a duplicate. Seen on networks where the IPv6 addresses of
  `dev.azure.com` reset connections.
- An Azure Repos URL without the project, such as
  `https://dev.azure.com/<org>/_git/<repo>`, is taken, with the project of
  the name of the repository. Azure DevOps shows that URL for a repository
  of the name of its project. Applies to `cicd-init` and `git-connect`.
- On GitHub, the environments of `main` only take deployments from `main`,
  even when GitHub refuses required reviewers. On a private repository,
  required reviewers take GitHub Enterprise, and the message now says so.
  It no longer blames the Free plan.

### Changed
- The branch protection `cicd-init` sets on `main` applies to
  administrators too, so that a merge waits for the `check` of the CI.

### Added
- `--remote new` (or the answer `new`, or `init.remote: new`) creates the
  GitHub repository, private, as `<your login>/<folder>`, with `gh`.

## [0.17.0] - 2026-12-16

### Added
- `pyfabricops cicd-init` prepares Git once signed in: `git init` on
  `main` when needed, the first commit of the files it writes only (any
  other file is listed and left out), the branches of `environments.yml`
  such as `develop`, the remote `origin` from the URL it asks for
  (`--remote`, or `init.remote` in `--answers`), and the push of the
  branches `origin` does not have yet.
- On GitHub, `cicd-init` makes you the required reviewer of each
  environment `main` deploys to, and protects `main` with a pull request
  and the `check` of the CI. The branch of the workspace connected to Git
  is left without a pull request rule, as Fabric commits to it.
- On Azure DevOps, `cicd-init` sets up, with your sign-in, the variable
  groups `fabric-<environment>`, the environments with an Exclusive Lock
  and your Approval on those of `main`, the deploy and CI pipelines, the
  deploy one allowed to use them, and Build Validation on `main`. The
  service principal becomes a member of the organization, with Basic
  access, and a Contributor of the project, as the source control
  connection of Fabric reaches the repository with its credentials; a
  member already keeps its access level.
- The `azuredevops` audience of `pf.api_request` and of the token
  providers, for the REST API of Azure DevOps; with it, `api_request`
  takes an absolute URL of a host of Azure DevOps, such as
  `vsaex.dev.azure.com`. `api_request` also takes `method="put"`.

### Changed
- The plan of `cicd-init` says when it skips the secrets of the GitHub
  environments, for lack of `gh` or of a remote on GitHub, instead of
  leaving them out silently.

## [0.16.0] - 2026-12-15

### Added
- `pf.sign_in()`: signs in and returns who signed in (`tenant_id`,
  `object_id`, `username`). Every call after runs as that account, as with
  `set_auth_provider("oauth")`; `fresh=True` opens the browser to sign in
  as someone else.
- The browser sign-in is kept between runs: MSAL keeps the session
  encrypted for the user (DPAPI on Windows, the Keychain on macOS,
  libsecret on Linux) and `auth_record.json`, next to the token cache,
  names the account, so the next run, such as `git-connect` after
  `cicd-init`, opens no browser while the session lasts.
  `clear_token_cache()` forgets it; `--another-account` on `cicd-init` and
  `git-connect` signs in as someone else.
- `pyfabricops cicd-init` signs you in through the browser before it asks
  anything, and with that sign-in sets up what was left to the portal:
  the tenant of dev and prod, from the sign-in; each workspace that does
  not exist yet, created by you on the capacity you choose (or Pro); the
  service principal of the pipelines, an existing one by client ID or a
  new one you own with a secret per environment; the service principal as
  a Contributor of each workspace; `.env.<environment>`, only when Git
  ignores it; and, on GitHub with `gh`, the secrets each GitHub
  environment does not have yet, a secret it has keeping its value. It
  shows the plan and does it once you confirm, then checks that the
  service principal reads each workspace. `--offline`
  writes the files only; `--sign-in` sets up the environments of an
  existing repository. `--capacity` and `--client-id`, or
  `init.capacity` and `init.servicePrincipal` in `--answers`, answer the
  new questions.
- `pyfabricops git-connect --service-principal`: the former behaviour,
  with no browser.

### Changed
- `pyfabricops git-connect` signs you in through the browser and connects
  the workspace as you, an Admin of it: you own the connection it creates,
  your Git credentials are set (the account shows in Source control), and
  the service principal of `.env.<environment>` is made a user of the
  connection and gets Git credentials of its own. The service principal
  no longer needs to be an Admin of the workspace: Contributor is enough.
- `pyfabricops cicd-init --answers ... --yes` signs in unless `--offline`
  is given.
- The browser sign-in (`set_auth_provider("oauth")`) asks once per
  process: a token for another audience (Power BI, Graph, OneLake) no
  longer opens the browser again.

### Fixed
- `pyfabricops git-connect --owner` makes the users owners of a connection
  it finds too, not only of one it creates.
- A workspace that the service principal may not connect to Git says that
  it takes an Admin of the workspace, instead of advising Contributor.
- `pyfabricops git-connect` without `GITHUB_TOKEN` and without a terminal
  stops and says so, instead of waiting for ever: on Windows the null
  device passes `isatty()` while `getpass` reads the console. The secret
  `cicd-init` asks for has the same check.

## [0.15.0] - 2026-12-15

### Added
- `pyfabricops git-connect`: connects the workspace of the environment
  connected to Git to the repository, as the service principal, in one
  step: the source control connection (for Azure DevOps with the service
  principal; for GitHub with `GITHUB_TOKEN`, or a token it asks for
  without echo), the Git connection of the workspace on its branch and
  `fabric-workspace`, the Git credentials of the service principal, and
  the first commit or update. Run again, it leaves what is done as it is.

### Changed
- Every command reads the credentials of a local run from
  `.env.<environment>` first, then `.env`, as `cicd-check` did.
- The next steps of `cicd-init` push the repository, then run
  `pyfabricops git-connect`; `cicd-check` and a run that cannot read the
  Git status point at it.

### Removed
- `create_support_files()` and the `pyfabricops.cd` package, deprecated
  in 0.14.0: `pyfabricops cicd-init` writes what a repository needs, and
  `environments.yml` takes the place of `branches.json` (see Migrating in
  the CI/CD docs).

### Fixed
- A name that is not found no longer raises `TypeError` (`"/workspaces/" +
  None`): the 208 places in `pyfabricops.core` and `pyfabricops.items`
  that built an endpoint from a `resolve_*` result now return None, with
  the warning of the resolver, and call no API. Among them
  `get_workspace`, `add_workspace_role_assignment`, `get_item`,
  `delete_notebook` and the functions of folders, domains, connections
  and dataflows.
- `github_connect`, `ado_connect` and `update_from_git`, which return a
  bool, return False when the workspace or connection is not found.
- `bind_semantic_model_connection` no longer logs success when the API
  refuses the binding, nor sends a request for a workspace, model or
  connection that is not found; it logs the error of the API.
- `pyfabricops deploy` printed the ID of the workspace in the lines of
  pyfabricops, such as "1 item(s) deployed to workspace '<ID>'", and other
  IDs in the errors of Fabric. Its log now names the workspace by its
  environment, such as `prod`, and writes `<id>` for any other ID.

---

## [0.14.0] - 2026-12-15

### Added
- The `pyfabricops` command (also `python -m pyfabricops`), for the CI/CD
  of a repository whose `environments.yml` says where each branch
  deploys. It runs what the scripts of pyfabricops-template did, so a
  pipeline installs pyfabricops instead of carrying `scripts/`:
  `deploy` (was `scripts/deploy.py`), `deploy-app`
  (`scripts/deploy_app.py`), `resolve` (`scripts/resolve.py`),
  `environments` (`scripts/environments.py`), `export-apps`
  (`scripts/export_apps.py`) and `git-credentials`
  (`scripts/setup_git_credentials.py`), each with the options it had.
  The repository is the nearest folder, from the current one up, that
  holds `environments.yml`, or the one `--root` names.
- `pyfabricops cicd-init`: writes a repository that deploys with
  pyfabricops, in an empty folder, from a few questions or `--answers`:
  `environments.yml`, the pipelines of GitHub Actions or Azure DevOps,
  `requirements.txt` pinned to the version that runs it, and an empty
  `tests/`. In a repository with `environments.yml` it asks nothing and
  rewrites the pipelines and the pyfabricops line of `requirements.txt`,
  which is how a repository moves to a newer version; it never changes a
  file it does not own once it exists.
- `pyfabricops cicd-check`: checks the files of the repository and, with
  the credentials of `.env.<environment>` or `.env`, the sign-in, tenant
  and workspace of each environment, and the Git connection and Git
  credentials of the one connected to Git. `--offline` checks the files
  only; `--plan` also runs `pyfabricops deploy --plan`. It changes
  nothing.
- `pyfabricops.cicd`, the modules behind the command.
- `api_request` is overloaded for type checkers: with
  `return_result=True` it returns an `ApiResult`.
- A CI/CD section in the docs: the setup of Fabric, Entra and the CI
  platform, `environments.yml`, what a deployment does, the pipelines,
  Fabric Apps, every command, and how to migrate from
  pyfabricops-template.

### Changed
- `pyyaml` is a dependency, for `environments.yml`.

### Removed
- Python 3.10 and 3.11: pyfabricops requires Python 3.12 or later. 3.10
  is past its end of life; pip keeps installing 0.12.1 on 3.10 and 3.11,
  such as in Fabric Runtime 1.3 (Python 3.11).

### Deprecated
- `create_support_files()`, and the `branches.json` flow it writes, in
  favour of `environments.yml` and the `pyfabricops` command. It warns
  now and goes away in 0.15.0.

---

## [0.12.1] - 2026-11-15

### Removed
- The `examples/` folder, its test and the link to the examples
  repository, in the README and in `pyproject.toml`: the template
  repository is where a project starts. The README and the documentation
  home page describe the template as it is now.
- The `branches.json` section of the README and the documentation home
  page, which described a flow the template no longer uses.
  `get_workspace_suffix()` and `create_support_files()` are unchanged.

---

## [0.12.0] - 2026-11-15

### Added
- Mirrored databases deploy: `DEPLOY_ORDER` has `MirroredDatabase` after
  `VariableLibrary` and before `Lakehouse`, whose shortcuts may point to
  its tables. Its definition, `mirroring.json`, goes as it is, with the ID
  of the connection to its source: point it at the connection of each
  environment before deploying. A deletion of a mirrored database is
  blocked by a reference to its SQL analytics endpoint, as for a
  lakehouse.
- `pyfabricops.items.mirrored_databases`: deploying the definition does
  not start the replication, so `start_mirroring`,
  `start_mirroring_and_wait`, `stop_mirroring`, `get_mirroring_status` and
  `get_tables_mirroring_status` drive it. `start_mirroring_and_wait`
  waits for the replication to run, not for the first copy of the tables,
  and fails when it stops on its way up, as when the managed identity of
  the mirrored database has no access to the source, which no Fabric API
  grants.

### Changed
- `WorkspaceIdMap` points a OneLake shortcut to an item other than a
  lakehouse, such as the tables of a mirrored database, at the ID of the
  item with the ID of the target workspace, not at its logical ID: Fabric
  does not resolve those, and failed the lakehouse with
  `MissingShortcutDependency` although the target had the item. A shortcut
  to a lakehouse still gets its logical ID.
- A reconciliation, and so a restore, logs each definition it reads, which
  can take minutes over a whole workspace.
- A reconciliation no longer reports two differences Fabric makes by
  itself: the `artifactType` of a OneLake shortcut, which Git integration
  writes and the workspace does not return, and what publishing a data
  agent writes (`Files/Config/publish_info.json` and the
  `Files/Config/published/` copy of its draft, which is compared). Both
  made a lakehouse with shortcuts to a mirrored database, and any data
  agent published after its deployment, look drifted after every run.
- `restore_items(reconciliation=...)` applies a reconciliation already made
  by `reconcile_items` over the same path, for the item types in scope,
  after one listing of the workspace, without reading any definition again.
  A run that reconciles once and restores one type at a time reads each
  definition once instead of twice. The definitions sent are read from the
  path then, as it is after any translation since.

---

## [0.11.0] - 2026-11-15

### Changed
- Python 3.15 is supported: `requires-python` is `>=3.10,<3.16`.
- **Breaking:** pandas 3 is allowed (`pandas>=2.3.0,<4.0.0`), since no
  pandas 2 release ships wheels for Python 3.15. On Python 3.11 and later,
  installing pyfabricops now pulls pandas 3 unless the environment pins
  pandas 2, which also applies in a Fabric notebook whose runtime ships
  pandas 2. Pin `pandas<3` alongside pyfabricops to keep the old one.

---

## [0.10.0] - 2026-10-26

### Added
- Eventhouses and KQL databases deploy: `DEPLOY_ORDER` has `Eventhouse`
  and `KQLDatabase` after `Warehouse`.
  - A KQL database is read where Fabric Git integration writes it, in
    `<eventhouse>.Eventhouse/.children/`, or beside its eventhouse. It is
    in the workspace folder of its eventhouse, and a change to its files
    is a change to it, not to the eventhouse, whose definition leaves its
    databases out.
  - It needs its eventhouse, by nesting or by the logical ID of
    `parentEventhouseItemId`, and is sent with the ID of that eventhouse
    in the workspace, as a report is bound to its semantic model. An ID of
    an eventhouse of the workspace, as a copy translated by
    `WorkspaceIdMap` holds, goes as it is.
  - A database Fabric created along with its eventhouse is updated rather
    than created again, and a database moves with its eventhouse: Fabric
    moves no child item on its own.
  - `WorkspaceIdMap.references()` leaves out what the databases nested in
    an eventhouse refer to.
  - A KQL database whose `databaseType` is not `ReadWrite`, a shortcut
    database that only a creation payload creates, is blocked in the plan.
- Eventstreams, ontologies and data agents deploy: `DEPLOY_ORDER` ends
  with `Eventstream`, `Ontology` and `DataAgent`, after what they read.
  - Fabric Git integration writes them with a reference to an item of
    their workspace as that item's logical ID, with the empty GUID as
    `workspaceId`: an eventstream's destinations, an ontology's data
    bindings, a data agent's data sources. Each such reference is a
    dependency, and is sent as the ID of the item in the workspace; each
    empty `workspaceId` of their JSON files as the ID of the workspace.
    A reference to a local item the workspace lacks fails the item.
  - An ontology name that breaks the rule Fabric documents (a letter
    first, then letters, digits and underscores, under 100 characters) is
    blocked in the plan.
- `WorkspaceIdMap` maps the endpoints items hold as text: the query and
  ingestion URIs of each eventhouse, which a KQL database's queryset or an
  ontology's binding holds, to those of the eventhouse of the same name in
  the target, and the SQL endpoint of the source workspace to that of the
  target. `load()` reads them; `endpoints` gives the pairs, and an
  eventhouse the target lacks counts as missing in `references()` for the
  items that hold its URI. A URI not provisioned yet is read again at the
  next `reload_target()`.
- `publish_data_agent()`: publishes the draft of a data agent, which a
  deployment of its definition does not publish for sure (preview API).

### Changed
- A deployment logs the start of each action that changes the workspace,
  such as `Creating Bronze.Lakehouse...`, at INFO: a create can take a
  while, and its outcome is logged only once it ends.
- `deploy_all_items()`, `plan_all_items()`, `reconcile_items()` and
  `restore_items()` without `item_types` now take eventhouses, KQL
  databases, eventstreams, ontologies and data agents, which they used to
  leave alone; a reconciliation no longer
  lists them as unmanaged. Pass `item_types` to keep a run as it was.
- A reconciliation compares a KQL database, an eventstream, an ontology
  or a data agent as a deployment would send it, with the IDs of the
  workspace in place of the logical IDs Git holds. It leaves out what a
  KQL database holds rather than what was sent: `DatabaseSchema.kql`,
  which Fabric returns as the whole schema of the database, and
  `EmbeddedRealTimeQueryset.json`, the tabs of its query editor. The `ref`
  lines Fabric adds to the `model.tmdl` of an ontology are left out, as
  those of a semantic model were.
- `export_item()` and `export_all_items()` put a KQL database where Fabric
  Git integration writes it, in the `.children` folder of its eventhouse.

---

## [0.9.0] - 2026-10-25

### Added
- `WorkspaceIdMap`: maps each ID of a source workspace, such as the one
  connected to Git, to the ID of the item of the same type and display
  name in a target workspace, by ID and by logical ID. `translate()` puts
  the IDs of the target in a staging copy of the items, OneLake shortcuts
  and the empty workspace GUID of pipelines and notebooks included, and
  `references()` tells what an item still refers to in the source, as an
  `IdReferences`, so that a run deploys first what the others refer to.
- `get_active_value_set()` and `set_active_value_set()`: the active value
  set of a variable library, which is no part of its definition, so no
  deployment sets it. `set_active_value_set()` sends nothing when the
  value set is active already, and returns the active value set read back.
- `refresh_semantic_model_and_wait()`: refreshes a semantic model and
  waits for the refresh to end, returning its entry of the refresh
  history. A refresh already running is waited for first. Without
  `options` the refresh is a plain one, which a workspace without a
  capacity also takes; `refresh_semantic_model()`, which always sends the
  options of an enhanced refresh, is unchanged.
- [pyfabricops-template](https://github.com/alisonpezzott/pyfabricops-template),
  a template repository of its own, made into a new repository with **Use
  this template** on GitHub or imported in Azure DevOps. It deploys the
  items of a Fabric workspace to one workspace per environment, DEV from
  `develop` and PRD from `main`, with CI for Azure DevOps and GitHub
  Actions. A file per environment, in Git, gives its workspace and,
  optionally, the value set of its variable libraries and the parameters
  of its semantic models; a parameter it leaves out keeps the value of the
  repository, and the run says which.
  - With DEV connected to Git, no run deploys to DEV, and every item type
    pyfabricops deploys goes to PRD, each ID of DEV mapped to the ID of the
    same item there with `WorkspaceIdMap`, one item type at a time and
    pipelines last.
  - With no workspace connected, the repository is the source of every
    environment, DEV included, for variable libraries, semantic models and
    reports.
  - A workspace may be on a Fabric capacity or a Pro workspace, without
    one, and the environments may mix them. An item a Pro workspace cannot
    hold stops the run before anything is deployed.
  - The value set of the environment is made active in each variable
    library with `set_active_value_set()`, and each import model deployed
    is bound to the shareable cloud connection of its data source and
    refreshed with `refresh_semantic_model_and_wait()`.
  - `--plan`, `--reconcile` and `--restore`, with the deployment state on a
    branch of the repository, in a lakehouse or in a folder.
  - It needs pyfabricops 0.9.0.

### Removed
- `examples/Adventure-Works-LT` and `examples/Deploy-PowerBI-Pro`, the
  deploy examples: the template repository does what they did.

---

## [0.8.1] - 2026-09-29

### Fixed
- `GitStateBackend` given a folder below the root of the repository, such
  as the folder of the items the Adventure Works LT example gives it, left
  each lock in place when releasing it: the commit that should remove it
  changed nothing, so the next deployment of the run found the environment
  locked by the run itself. `force_unlock()` removed nothing either, and a
  lock that could not be read was dated from the moment it was read. git
  now runs at the root of the repository, whatever folder the backend is
  given, and a commit that does not hold its change is never pushed.

### Changed
- The examples install `pyfabricops>=0.8.1,<0.9.0`, since their
  `deploy.py` gives the backend the folder of the items.

---

## [0.8.0] - 2026-09-28

### Added
- `GitStateBackend(repository, branch)` keeps the deployment state on a
  branch of the repository, `pyfabricops/state` by default, so a project
  with no Fabric capacity for a lakehouse still keeps its state between
  runs. It locks and keeps journals, as the other backends do:
  - the first write creates the branch as an orphan, with a README and a
    marker, and the backend writes to no branch without the marker;
  - each change is a commit pushed without force, so a state is saved only
    over the one the run read, and a lock is created only where there is
    none; when another environment wrote meanwhile, the change is made
    again over the new tip;
  - the commits say `[skip ci]`, skip the local pre-push hooks, and leave
    the working tree, index and branches of the checkout as they are; git
    pushes them with its own credentials.
- `scripts/e2e_state.py --git-remote <url>` runs its checks against a
  temporary branch of a real remote, which it deletes at the end.

### Changed
- The examples deploy from a workspace connected to Git.
  `examples/Adventure-Works-LT` holds a medallion project on Adventure
  Works LT, as Fabric Git integration writes it, and `deploy.py`, which
  deploys it to another workspace:
  - in a staging copy, each ID of the source workspace becomes the ID of
    the same item in the target, whether a definition holds its ID or its
    logical ID; a shortcut to an item of the same workspace gets the
    logical ID of that item in the target;
  - the item types go one at a time, pipelines last, and within a type the
    items the others refer to go first;
  - the variable libraries are sent as they are, and the value set of the
    target is made active in them;
  - `--plan`, `--reconcile` and `--restore`, with CI definitions for Azure
    DevOps and GitHub Actions;
  - the deployment state on the `pyfabricops/state` branch of the
    repository (`--state-branch`), so no workspace has to keep it.

### Removed
- The sample workspace with placeholders, and the examples built on it
  (`03-deploy-full` to `07-reconcile`): `examples/Adventure-Works-LT` does
  what they did.

---

## [0.7.0] - 2026-09-26

### Added
- `deploy_all_items()` accepts `item_types`, to deploy only some item types
  (e.g. `["Notebook", "DataPipeline"]` on every merge), and `fail_fast`. It
  returns a `DeploymentReport` with the outcome and duration of each item:
  `report.failed`, `report.summary()`, `report.durations_by_type()`,
  `report.to_df()` and `report.describe()`, which gives it as text.
- `DEPLOY_ORDER` — the item types `deploy_all_items()` deploys by default, in
  dependency order.
- `plan_all_items()` shows what `deploy_all_items()` would do with the
  same arguments, without doing it: it returns the `DeploymentPlan`, one
  action per item saying what would happen and why (`plan.describe()` gives
  it as text), and only reads the local items, Git and one listing of the
  workspace. The deployment state is read, never updated.
  `DeploymentPlan`, `DeploymentAction`, `DeploymentActionType` and
  `DeploymentReason` are exported.
- Selective deployment: `deploy_all_items(baseline_commit=...)` deploys only
  the items changed in Git between that commit and HEAD, and
  `repository_path` names the repository folder to compare when `path` is a
  staging copy (as made by `copy_to_staging()`). An item deleted since the
  baseline is deleted only with `allow_deletions` (below), and needs nothing
  once the workspace no longer has it. Git must be on PATH and the baseline
  commit in the local history; a shallow clone may lack it.
- Deployment state: `deploy_all_items(state_backend=..., environment=...)`
  takes the baseline from the last successful deployment to the environment,
  instead of a manual `baseline_commit`. The state keeps one commit per item
  type, so a run limited by `item_types` advances only its types and a later
  full run still deploys what changed in the others. HEAD is recorded only
  when every item succeeded; a type never deployed gets every item. A state
  recorded for another workspace is ignored. `LocalJsonStateBackend` keeps
  states as JSON files in a folder; any object with `load(environment)` and
  `save(environment, state)` is a `DeploymentStateBackend`. States hold no
  secrets.
- Content hash: with a deployment state, an item whose definition and
  folder are those its last successful deployment sent is skipped, even
  when Git lists it as changed, and one whose folder only changed is moved
  (`MOVE` in the plan, `"moved"` in the report) without sending its
  definition again, to the workspace root too. The hash is taken on what
  would be sent (after placeholders are replaced, so it is per environment)
  and ignores part order, UTF-8 byte order marks, Windows line endings and
  the layout and key order of JSON files. The state records it per item;
  states written without it still load. Without a state, nothing is
  skipped or moved without its definition.
- `OneLakeStateBackend(workspace, lakehouse)` keeps deployment states in
  the Files of a lakehouse, where they outlive any CI run.
  - The workspace and the lakehouse are given by name or ID, looked up once
    and then reached by ID. `folder` sets the folder under `Files`, and
    `endpoint` a regional endpoint, to keep the state in its region.
  - A state is saved only over the one the run read. When another run
    saved one in between, the save fails and leaves that state as it is.
  - It needs no new dependency. Its token comes from `set_auth_provider()`,
    which now gets tokens for OneLake (the Azure Storage audience) in the
    `env`, `oauth` and `fabric` modes.
  - The CI examples keep their state there, instead of in a cache, which
    GitHub drops after 7 days unused and Azure DevOps keeps per pipeline.
- Locks: `deploy_all_items()` holds the lock of its environment from before
  it reads the state until after it records it, so two runs never deploy
  to one environment at a time.
  - `LocalJsonStateBackend` and `OneLakeStateBackend` keep the lock next to
    the state; it says who holds it and until when. A run the lock is held
    against fails at once with `DeploymentLockedError`, before it deploys
    anything; `lock_timeout` makes it wait.
  - A lock holds for `lock_ttl` seconds, two hours by default, unless its
    run releases it; then another run takes it over. `force_unlock()`
    removes it, for a run that is gone.
  - `plan_all_items()` and `reconcile_items()` take no lock.
  - A backend with `lock()` and `force_unlock()` is a `LockingStateBackend`;
    one with only `load()` and `save()` still works, without a lock.
    `DeploymentLock`, `LockingStateBackend`, `OneLakeStateBackend` and
    `DeploymentLockedError` are exported.
- Journal and resume: with a state backend, `deploy_all_items()` writes
  the journal of its run next to the state, each time an item ends: what
  it did, and the hash and folder it sent.
  - When a run fails, or dies, before it records the state, the next run
    skips each item still in the workspace that it sent and that has not
    changed since. The plan says so: "Definition and folder unchanged since
    an interrupted run sent it at ...".
  - The state is still recorded only when a whole run succeeds, with what
    the interrupted runs sent. A run that resumes another carries that
    run's entries over.
  - A journal that cannot be written costs only the resume.
    `LocalJsonStateBackend` and `OneLakeStateBackend` keep journals, as
    `<environment>.journal.json`; a backend with `load_journal()` and
    `save_journal()` is a `JournalingStateBackend`. `DeploymentJournal`,
    `JournalEntry` and `JournalingStateBackend` are exported.
- Dependency resolution: `deploy_all_items()` and `plan_all_items()` read
  the references between local items:
  - a report's semantic model;
  - a notebook's default lakehouse, by logical ID or else by name;
  - a notebook's environment, by logical ID;
  - the notebooks a notebook runs with `%run`.

  With `resolve_dependencies=True`, the default, each item is deployed
  after what it needs.
  - A needed item that is not selected is validated when the workspace has
    it (`DeploymentReason.DEPENDENCY_REQUIRED`).
  - Otherwise it is created, when it is in the source and among
    `item_types`.
  - An item is blocked when a reference of its definition is broken, when it
    is part of a dependency cycle, or when something it needs is blocked or
    cannot be created.
  - Each action lists in `DeploymentAction.needs` the items of the plan it
    needs. When one of them fails to deploy, the item is skipped, and so is
    what needs a skipped item; the rest of the run goes on, and since the
    deployment state does not move, the next run tries them again.
  - A data pipeline's references by ID (notebooks, pipelines, dataflows,
    lakehouses and other items, nested activities included) are checked
    against the workspace after staging. An ID the workspace lacks, or a
    value that is no ID (a placeholder left unreplaced), gives a warning in
    the plan and in the log, without blocking, since an item created in the
    same run gets its ID when created. References to other workspaces are
    not checked.

  `resolve_dependencies=False` keeps the earlier behavior. The Dependencies
  page of the documentation shows what the plan does in each case.
- Reports whose `definition.pbir` points to their semantic model by path
  (`byPath`), as Fabric Git integration and Power BI projects write it, can
  be deployed. `deploy_all_items()` sends the reference as a connection to
  the model's ID in the target workspace (`byConnection`), the only form
  the Fabric API accepts, using the model created earlier in the run or the
  one already there. The file is unchanged. Without such a model the report
  fails with the reason, and nothing is sent.
- Deletions: with `allow_deletions=True`, `deploy_all_items()` deletes from
  the workspace an item deleted in Git since the baseline, and
  `plan_all_items()` plans it as `DELETE`.
  - Without the flag the item is blocked and fails the run, so the state
    stays and the deletion is not missed. Deleted by hand, it needs nothing.
  - Flag or not, a deletion is blocked while an item that stays in the
    source refers to the item: by a reference the engine reads (as for
    dependencies), checked against the item as it was at the baseline, or
    by its ID in the workspace in any file, a lakehouse's SQL analytics
    endpoint included. Items deleted together do not block each other, and
    nothing is deleted because another item is.
  - An item the source still defines in another folder is not deleted,
    even when the run does not select that folder.
  - Deletions run last, dependents first, and only when every item before
    them succeeded; otherwise they are skipped, and the next run plans them
    again.
  - A run without a baseline, or a type left out of `item_types`, deletes
    nothing, and `reconcile_items()` never deletes.
  - Fabric's default delete applies: an item whose type supports it goes to
    the workspace recycle bin; semantic models, reports and dataflows are
    deleted for good. `DeploymentReport` counts `deleted` items. The
    Deletions page of the documentation explains each case.
- A lakehouse to create under a name Fabric refuses is blocked in the plan,
  before anything is sent. Fabric's documented rule: start with a letter,
  hold only letters, digits and underscores, up to 123 characters. A
  lakehouse already in the workspace is updated whatever its name, and no
  rule is guessed for other item types.
- `reconcile_items()` tells how a workspace stands against the source,
  changing nothing. It returns a `Reconciliation`:
  - a plan of what would bring the workspace back: `CREATE` for an item it
    lacks, with the new reason `TARGET_MISSING`; `UPDATE` for one whose
    definition differs, with the new reason `WORKSPACE_DRIFT`, or
    `SOURCE_CHANGED` when the deployment state shows the source changed
    since the last deployment; `MOVE` for one in another folder;
  - the items the workspace holds and the source does not
    (`UnmanagedItem`), of any type but the SQL endpoint of a lakehouse;
  - the items whose definition could not be compared, and the items in
    sync.

  Each definition is compared with the one the workspace returns, leaving
  out what Fabric rewrites by itself: layout, the logical ID in
  `.platform`, a report's reference to its model, the `ref` lines of
  `model.tmdl`, and the empty parts it adds, such as a lakehouse's
  `shortcuts.metadata.json`. A difference names the parts that differ.
  `Reconciliation` and `UnmanagedItem` are exported. The Reconciliation
  page of the documentation explains each finding.
- `restore_items()` brings a workspace back to the source where it
  drifted. It reconciles as `reconcile_items()` does, then applies what
  undoes the drift, as `deploy_all_items()` applies a plan: an item deleted
  from the workspace is created again, one edited or moved there is
  updated or moved back, and a report goes back bound to its model's ID.
  - An item changed in the source since the last deployment
    (`SOURCE_CHANGED`) is left to the next deployment. Without a
    deployment state every difference counts as drift.
  - Nothing is deleted, and an item whose definition could not be compared
    is left alone.
  - It holds the lock of the environment and never records the state. It
    returns a `DeploymentReport`.
  - `examples/07-reconcile` takes `--restore`.
- `set_lro_options()` — configures the long-running operation timeout
  (default 600 s) and the maximum polling interval (default 5 s).
- `get_item_definition()` accepts an optional `format` (e.g. `"TMDL"`).
- `create_item()` accepts `item_type`, sent as the `type` property the Create
  Item API documents as required. `deploy_item()` now passes it.
- `api_request()` accepts `return_result=True` to get the final `ApiResult`
  after pagination or LRO polling, so callers can tell a failure from a
  success without data.
- `copy_to_staging()` accepts `staging_dir`, the folder to copy into (as
  `<staging_dir>/<folder name>`), such as a temporary folder of the CI run.
  Without it the copy still goes to `_stg` inside the installed package,
  which every run using the installation shares and which cannot be
  written on a read-only install.
- An `examples/` folder, in the repository but not in the package:
  - a sample workspace in Fabric's Git format, with a lakehouse, notebooks,
    a pipeline, a semantic model and a report that refer to one another;
  - scripts that authenticate, export a workspace, and deploy the sample
    fully or only what changed since the last deployment;
  - Azure DevOps and GitHub Actions definitions that run the selective
    deployment;
  - a reconciliation that reports drift, with scheduled Azure DevOps and
    GitHub Actions definitions that fail when anything differs.

  `tests/test_examples.py` checks the plan the sample gives, and that no
  ID other than its own made-up ones gets into the folder.

### Changed
- `deploy_all_items()` and the `deploy_all_*` helpers for notebooks, semantic
  models, reports, environments, data pipelines and dataflows gen2 share one
  engine and now return a `DeploymentReport` instead of `None`:
  - the engine plans before it deploys: a planner decides what happens to
    each item, and why, without changing the workspace, and an executor
    then applies the plan, the one `plan_all_items()` returns;
  - the workspace items and folders are listed once per run, not once per
    item;
  - item types are deployed in dependency order (VariableLibrary → Lakehouse
    → Warehouse → Environment → Notebook → Dataflow → CopyJob → DataPipeline
    → SemanticModel → Report);
  - items are created through the generic Create Item API, with `type`;
  - existing items are moved only when their folder differs;
  - a failed item no longer aborts the run, and the final message is a
    success only when every item succeeded.
- Long-running operations are polled with a backoff (1 s, 2 s, 4 s, up to
  5 s) until a 600 s timeout, instead of every 5 s for at most 50 s.
- Throttled requests (429) are retried after the `Retry-After` seconds the
  service returns, up to 3 times and for waits of up to 60 s.
- A request that is safe to repeat is retried on a transient failure too,
  up to 3 times, after its `Retry-After` or 2, 4 and 8 seconds. A transient
  failure is a connection error or timeout, a 500, 502, 503 or 504, or an
  error Fabric marks `isRetriable`.
  - Safe requests are every GET and, in `deploy_all_items()` and
    `reconcile_items()`, reading a definition, updating one and moving an
    item.
  - Creating an item is not retried, since a create that seemed to fail may
    have been made.
  - `api_request(retry=...)` sets it for a request.
- `deploy_all_items()` waits while Fabric has not freed the name of an item
  deleted moments ago (`ItemDisplayNameNotAvailableYet`), trying the create
  again every 30 s for about 5 minutes, instead of failing it.
- Pagination follows the `continuationUri` returned by the service, which
  keeps the original query parameters.
- The error of a failed item in a `DeploymentReport`, and of a failed
  long-running operation, goes on with the messages of the service's
  `moreDetails`, which often hold the cause: `InvalidInput - The request has
  an invalid input` is followed by, say, `DisplayName is Invalid for
  ArtifactType. DisplayName: Bronze-Raw`.

### Fixed
- `copy_to_staging()` refuses a staging folder that is the source folder,
  holds it or lies inside it, since replacing it would delete the source or
  copy it into itself. A source path ending with a separator no longer
  stages into the parent folder itself.
- A long-running operation that had already succeeded at the first status
  check returned no data, so `get_item_definition()` and the export helpers
  could intermittently get `None`. The result is now fetched from the URL
  the service advertises.
- A failed long-running operation was reported as a success: the operation
  state came back as if it were the result.
- The `export_all_*` helpers for items, notebooks, semantic models, reports,
  environments, data pipelines and dataflows gen2 stopped at the first item
  whose definition could not be read. They now log it, skip it and go on,
  without leaving an empty folder behind.
- `deploy_environment()` and `deploy_all_environments()` passed
  `item_definition=` to functions that take `environment_definition`, and
  failed with `TypeError`.
- Two local folders with the same type and display name were deployed onto
  the same item, the last one silently winning. `deploy_all_items()` now
  reports the second one as failed.
- `pack_item_definition()` return annotation is now `dict[str, Any]`.
- Cached access tokens are kept per identity (tenant, client ID and, for
  `credential_type="user"`, the username), so switching credentials no
  longer reuses the previous identity's token. The cache moved from the
  shared temporary folder to `pyfabricops/token_cache.json` in the user's
  cache folder, in a folder and a file only that user can read, and it is
  no longer created on import. `set_auth_provider()` and
  `clear_token_cache()` are unchanged.
- `docs/functions/items/environments.md` referenced the removed
  `pyfabricops.items.environments_gen2` module (renamed to `environments` in
  an earlier refactor), which made `mkdocs build` fail outright and broke
  the entire generated API reference, not just that one page.
- `create_workspace_custom_pool()` docstring documented a `workspace_custom_pool`
  parameter that isn't part of its signature (copy-pasted from
  `update_workspace_custom_pool`), and mislabeled `display_name` in the
  example. Corrected the `Args`, `Returns`, and example to match the actual
  function.

---

## [0.6.0] - 2026-05-06

### Added
- `set_auth_provider()` now accepts a `credential_type` keyword argument
  (`"spn"` or `"user"`) when using the `"env"` provider. Setting
  `credential_type="user"` activates the ROPC (`password`) grant flow using
  `FAB_USERNAME` and `FAB_PASSWORD`, enabling authentication in CI/CD
  environments without a Service Principal.
- `move_item()` — moves any Fabric item to a target folder using the
  `POST /workspaces/{id}/items/{id}/move` endpoint.
- `delete_empty_folders()` — recursively deletes all folders in a workspace
  that contain no items and no sub-folders. Iterates in passes (leaves
  first) until no empty folders remain.

### Fixed
- `get_folder_id()` and `resolve_folder()` now accept an optional
  `parent_folder_id` argument. Folder resolution in
  `create_folders_from_path_string()` is scoped per path segment, preventing
  items from being deployed to the wrong folder when two folders share the
  same display name under different parents.
- `deploy_folders()` had a typo (`parente_folder` instead of `parent_folder`)
  that silently skipped parent assignment for name-based parent references.
- `parse_tmdl_parameters()` now recognises numeric parameters
  (`Decimal Number` / `Whole Number`) whose values are not enclosed in
  double quotes in `expressions.tmdl`, and returns them as `int` or `float`
  instead of `str`.
- `extract_middle_path()` now normalises both `path` and `start_path` with
  `Path.as_posix()` before comparison, fixing cases where a `./workspace`
  prefix caused the folder path to resolve as `None`.
- All `deploy_*` and `deploy_all_*` helpers (`semantic_models`, `reports`,
  `notebooks`, `data_pipelines`, `dataflows_gen2`, `environments`, `items`)
  now call `move_item()` on the update path, so existing items are moved to
  the correct folder whenever the local folder structure changes.

---

## [0.5.4] - 2026-03-15

### Changed
- Optimized module imports.

---

## [0.5.3] - 2026-03-15

### Fixed
- Fixed Ruff linting issues in `utils/utils`.

---

## [0.5.2] - 2026-03-15

### Changed
- Renamed `FileNotFoundError` to `PyFabricOpsFileNotFoundError` for namespacing consistency.

---

## [0.5.1] - 2026-03-14

### Changed
- Migrated package manager from Poetry to `uv`.
- Migrated build backend from `poetry-core` to `hatchling`.
- Upgraded Python support to include 3.13+.
- Updated CI/CD workflows for `uv`.

---

## [0.4.4] - 2026-03-08

### Fixed
- Fixed export of Dataflows Gen1.

---

## [0.4.3] - 2026-03-08

Internal build.

---

## [0.4.2] - 2026-03-08

Internal build.

---

## [0.4.1] - 2026-03-08

### Changed
- Migrated from `blue` + `isort` to `ruff` for linting and formatting.
- Adopted double-quote style consistently across the codebase.
- Fixed docstring errors across 19 source files. (Closes #60)

---

## [0.3.15] - 2026-02-15

### Fixed
- Fixed logging in `convert_report_definition_to_by_connection`. (Fixes #56)
- Fixed logging in `deploy_item`. (Fixes #55)

---

## [0.3.14] - 2026-02-14

### Fixed
- Fixed `deploy_item` creating items inside folders. (Fixes #57)

---

## [0.3.13] - 2026-02-08

### Added
- Added `create_azure_devops_connection_with_service_principal` function.

### Fixed
- Fixed `ado_connect` — added required `connection_id` parameter.
- Fixed `resolve_folder` parameter order in `create_report` and `create_variable_library`.

---

## [0.3.12] - 2026-02-08

### Fixed
- Fixed payload key in `assign_domain_workspaces_by_ids` and `unassign_domain_workspaces_by_ids` (`workspacesIds`).

---

## [0.3.11] - 2026-02-07

### Added
- Added graph methods to retrieve `object_id` from user emails, security groups and service principals. (#49)
- Added `create_adlsgen2_connection_with_service_principal_credentials` function. (#48)

### Fixed
- Fixed `deploy_item` to use `POST` method. (#50)

---

## [0.3.10] - 2026-02-01

### Changed
- Improved logging verbosity: long-running operations, environment libraries and utils now log at `DEBUG` level.

---

## [0.3.9] - 2026-02-01

### Fixed
- Fixed `VariableLibraries` API endpoint path in `get_variable_library` and `create_variable_library`.

---

## [0.3.8] - 2026-02-01

### Fixed
- Fixed `publish_environment` to return the API response directly.

---

## [0.3.7] - 2026-02-01

### Added
- Added `delete_path` utility function.

---

## [0.3.6] - 2026-02-01

Internal build.

---

## [0.3.5] - 2026-02-01

Internal build.

---

## [0.3.4] - 2026-02-01

### Changed
- Improved auth module and environments helper; updated public exports in `__init__.py`.

---

## [0.3.3] - 2026-01-31

### Changed
- Extended Python version support to 3.13.
- Updated project description.

---

## [0.3.2] - 2026-01-31

### Fixed
- Fixed environments dependencies hotfix.

---

## [0.3.1] - 2026-01-31

### Added
- PyFabricOps now runs inside Microsoft Fabric Notebooks. (Fixes #16)
- Added 27 new functions for **Environments** and **Spark Pools** management:
  - Primitives: `create_environment`, `delete_environment`, `get_environment`, `get_environment_definition`, `get_environment_id`, `get_environment_spark_compute`, `list_environments`, `publish_environment`, `resolve_environment`, `update_environment`, `update_environment_definition`, `update_environment_spark_compute`.
  - Helpers: `deploy_all_environments`, `deploy_environment`, `export_all_environments`, `export_environment`, `get_all_environments_config`, `get_environment_config`.
  - Spark Pools: `create_workspace_custom_pool`, `delete_workspace_custom_pool`, `get_workspace_custom_pool`, `get_workspace_custom_pool_id`, `get_workspace_spark_settings`, `list_workspace_custom_pools`, `resolve_workspace_custom_pool`, `update_workspace_custom_pool`, `update_workspace_spark_settings`.

---

## [0.2.11] - 2026-01-30

### Removed
- Removed Azure Key Vault authentication provider (`vault`) and `VaultCredentialProvider` class.
- Removed `azure-keyvault-secrets` dependency.

---

## [0.2.10] - 2026-01-30

### Added
- Added documentation pages for Variable Libraries, Domains, Tags and Deployment Pipelines.

---

## [0.2.9] - 2026-01-29

Internal build.

---

## [0.2.8] - 2026-01-24

### Added
- Added Variable Libraries item support (`variable_libraries`).

### Fixed
- Fixed `export_item` when item is outside a folder.
- Fixed `export_all_items` to exclude unsupported `SQLEndpoint` type.
- Fixed `convert_report_definition_to_by_path` with semantic model names containing spaces. (Fixes #27)
- Fixed `export_all_semantic_models`. (Fixes #28)

---

## [0.2.7] - 2025-10-20

Internal build.

---

## [0.2.6] - 2025-10-20

Internal build.

---

## [0.2.5] - 2025-10-18

Internal build.

---

## [0.2.4] - 2025-09-05

Internal build.

---

## [0.2.3] - 2025-09-03

### Added
- Added DMV (Data Model Viewer) support with 9 new functions: `get_semantic_model_refreshes`, `get_semantic_model_refresh_details`, `execute_queries`, `set_dmv_connection_string_spn`, `set_dmv_connection_string_user`, `evaluate_dmv_queries`, `dmv_fetch_tables_raw`, `dmv_fetch_partitions_raw`, `dmv_fetch_partitions_enriched`.

---

## [0.2.2] - 2025-08-28

Internal build.

---

## [0.2.1] - 2025-08-27

### Fixed
- Fixed cryptography compatibility in Microsoft Fabric: implemented lazy loading for gateway credential encryption functions to avoid `_get_backend` ImportError.

---

## [0.2.0] - 2025-08-27

### Added
- Added `get_available_auth_providers()` function to diagnose which authentication providers are available in the current environment.
- Added `auto` authentication provider that automatically detects and uses available credentials.
- Added `AutoCredentialProvider` class.

### Changed
- Implemented lazy loading for Azure KeyVault to resolve Microsoft Fabric compatibility issues with `azure-core`.

### Fixed
- Resolved `ImportError: AccessTokenInfo from azure.core.credentials` in Microsoft Fabric environments.

---

## [0.1.29] - 2025-08-19

### Fixed
- Fixed `refresh_semantic_model` function. (#15)

---

## [0.1.28] - 2025-08-02

### Changed
- Code linting and style cleanup.

---

## [0.1.27] - 2025-08-01

Internal build.

---

## [0.1.26] - 2025-08-01

Internal build.

---

## [0.1.25] - 2025-07-31

### Fixed
- Fixed semantic model parameters starting with `#` not being supported.
- Fixed invalid docstrings.

---

## [0.1.24] - 2025-07-31

Internal build.

---

## [0.1.23] - 2025-07-19

Internal build.

---

## [0.1.22] - 2025-07-19

### Fixed
- Fixed notebooks export: corrected extension casing `.notebooks` → `.Notebooks`.

---

## [0.1.21] - 2025-07-19

### Fixed
- Fixed data pipelines export: corrected extension path handling.

---

## [0.1.20] - 2025-07-19

Internal build.

---

## [0.1.19] - 2025-07-17

Internal build.

---

## [0.1.18] - 2025-07-17

Internal build.

---

## [0.1.17] - 2025-07-17

Internal build.

---

## [0.1.16] - 2025-07-16

### Changed
- Logging system improvements.

---

## [0.1.15] - 2025-07-16

### Added
- New logging icons.
- Script to install the library locally.

### Changed
- Added success flag to logging system.

### Fixed
- Fixed deployment of reports and semantic models to support multiple target workspaces.

---

## [0.1.14] - 2025-07-15

Internal build.

---

## [0.1.13] - 2025-07-15

### Fixed
- Hotfix: critical error in `find_project_root_path`.

---

## [0.1.12] - 2025-07-15

### Added
- New custom logging system.

### Changed
- Modular authentication control improvements.
- Increased core API performance.
- Changed export parameters approach across data pipelines, dataflows, notebooks, reports, semantic models and warehouses.

---

## [0.1.11] - 2025-07-12

### Fixed
- Fixed `deploy_dataflow_gen1` `nameConflict` parameter handling.

### Changed
- Updated project structure documentation in README.

---

## [0.1.10] - 2025-07-12

Internal build.

---

## [0.1.9] - 2025-07-12

### Fixed
- Fixed `add_workspace_role_assignment` with bulk operations.
- Fixed lakehouses and warehouses sort by platform.

---

## [0.1.8] - 2025-07-11

### Changed
- Exposed maintenance scripts.

---

## [0.1.7] - 2025-07-11

### Added
- Added `json_to_df` utility function.
- Added scopes platform support.

### Fixed
- Fixed export lakehouse to support shortcuts.

---

## [0.1.6] - 2025-07-11

### Fixed
- Fixed shortcut bugs.

---

## [0.1.5] - 2025-07-10

### Added
- Added Shortcuts support.

---

## [0.1.4] - 2025-07-09

### Added
- Added orchestration module.

### Fixed
- Fixed git and folders handling.
- Fixed dataflows gen1 JSON behavior.

---

## [0.1.3] - 2025-07-08

### Fixed
- Fixed `export_semantic_models` `update_config` parameter default value.

---

## [0.1.2] - 2025-07-08

### Fixed
- Fixed `export_semantic_models`.

---

## [0.1.1] - 2025-07-08

### Changed
- Added documentation link to README.

---

## [0.1.0] - 2025-07-08

### Added
- Initial release.

[Unreleased]: https://github.com/alisonpezzott/pyfabricops/compare/v0.18.2...HEAD
[0.18.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.17.2...v0.18.0
[0.17.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.17.1...v0.17.2
[0.17.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.12.1...v0.14.0
[0.12.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.5.4...v0.6.0
[0.5.4]: https://github.com/alisonpezzott/pyfabricops/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/alisonpezzott/pyfabricops/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.4.4...v0.5.1
[0.4.4]: https://github.com/alisonpezzott/pyfabricops/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/alisonpezzott/pyfabricops/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.15...v0.4.1
[0.3.15]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.14...v0.3.15
[0.3.14]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.13...v0.3.14
[0.3.13]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.12...v0.3.13
[0.3.12]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.11...v0.3.12
[0.3.11]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.10...v0.3.11
[0.3.10]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.9...v0.3.10
[0.3.9]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.8...v0.3.9
[0.3.8]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.7...v0.3.8
[0.3.7]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.6...v0.3.7
[0.3.6]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.11...v0.3.1
[0.2.11]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.10...v0.2.11
[0.2.10]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.9...v0.2.10
[0.2.9]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.8...v0.2.9
[0.2.8]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.7...v0.2.8
[0.2.7]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.6...v0.2.7
[0.2.6]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.5...v0.2.6
[0.2.5]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.29...v0.2.0
[0.1.29]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.28...v0.1.29
[0.1.28]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.27...v0.1.28
[0.1.27]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.26...v0.1.27
[0.1.26]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.25...v0.1.26
[0.1.25]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.24...v0.1.25
[0.1.24]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.23...v0.1.24
[0.1.23]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.22...v0.1.23
[0.1.22]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.21...v0.1.22
[0.1.21]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.20...v0.1.21
[0.1.20]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.19...v0.1.20
[0.1.19]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.18...v0.1.19
[0.1.18]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.17...v0.1.18
[0.1.17]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.16...v0.1.17
[0.1.16]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.15...v0.1.16
[0.1.15]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.14...v0.1.15
[0.1.14]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.13...v0.1.14
[0.1.13]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.12...v0.1.13
[0.1.12]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.11...v0.1.12
[0.1.11]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.9...v0.1.10
[0.1.9]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/alisonpezzott/pyfabricops/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/alisonpezzott/pyfabricops/releases/tag/v0.1.0
