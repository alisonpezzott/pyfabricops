# Commands

`pip install pyfabricops` installs the `pyfabricops` command; `python -m
pyfabricops` runs the same one. Every command works on the repository of
the current folder: the nearest folder, from the current one up, that
holds `environments.yml`. `--root` names another one, before the command:

```bash
pyfabricops --root ../sales-bi deploy --environment prod --plan
pyfabricops --version
pyfabricops <command> --help
```

Commands that call Fabric read the service principal from `FAB_TENANT_ID`,
`FAB_CLIENT_ID` and `FAB_CLIENT_SECRET`: from the environment of the
process in a pipeline, or locally from `.env.<environment>` at the root of
the repository, such as `.env.prod`, then from `.env`. They print no secret
and no ID: the log of `deploy` names a workspace by its environment, such as
`prod`.

| Command | What it does |
| :--- | :--- |
| [`cicd-init`](#cicd-init) | Signs you in, writes `environments.yml`, the pipelines and the files of a repository, and sets up the workspaces and the service principal. |
| [`cicd-check`](#cicd-check) | Checks the repository and the access to each environment. |
| [`deploy`](#deploy) | Deploys the items of `fabric-workspace/` to an environment. |
| [`deploy-app`](#deploy-app) | Deploys the Fabric Apps of `apps/` to an environment. |
| [`snapshot`](#snapshot) | Records the IDs of the workspace connected to Git, for the environments of another tenant. |
| [`resolve`](#resolve) | Tells a pipeline run what to deploy, and to which environments. |
| [`environments`](#environments) | Lists or checks the environments of `environments.yml`. |
| [`export-apps`](#export-apps) | Writes the Fabric Apps of the workspace connected to Git into the repository. |
| [`git-connect`](#git-connect) | Connects the workspace connected to Git to the repository, signed in as you, and gives you and the service principal Git credentials on it. |
| [`git-credentials`](#git-credentials) | Gives the service principal Git credentials on the workspace connected to Git. |

## cicd-init

In a folder without `environments.yml`, it first signs you in through the
browser: the tenant of dev and prod is the one you sign in to. Then it asks
for the platform, the workspace and branch of dev and prod, more
environments, which one is connected to Git and whether there are Fabric
Apps; the capacity of each workspace that does not exist yet; and the
service principal of the pipelines, an existing one by its client ID, or
blank to create one; and, when the repository has no remote `origin`, the
URL of the repository on GitHub or Azure Repos, which must exist already.
It shows the files to write and what to do in Git, in Fabric and Entra and
on the CI platform, and does it all once you confirm (see
[Set up by cicd-init](setup.md#set-up-by-cicd-init)). In a repository
that has `environments.yml`, it asks nothing and writes the pipelines
again from it; `--sign-in` sets up its environments too.

```bash
pyfabricops cicd-init
pyfabricops cicd-init --offline                   # the files only
pyfabricops cicd-init --sign-in                   # an existing repository, set up
pyfabricops cicd-init --platform azure            # an existing repository
pyfabricops cicd-init --answers answers.yml --yes # no question
```

| Option | What it does |
| :--- | :--- |
| `--answers` | Takes the answers from a file: `environments.yml` as it should be, plus an `init:` mapping with `platform` (`github` or `azure`), `apps` (`true` or `false`) and, for the sign-in, `capacity` (of each workspace to create: a name, an ID, or `none` for Pro), `servicePrincipal` (a client ID, or `new`) and `remote` (the URL of origin, when the repository has none). Refused when `environments.yml` exists. |
| `--offline` | Writes the files only: no sign-in, no commit or push, nothing set up in Fabric, Entra or the CI platform, as before 0.16.0. |
| `--sign-in` | In a repository that has `environments.yml`, signs in and sets up its environments too. |
| `--capacity` | Signed in: the capacity of each workspace to create, by name or ID, or `none` for Pro, instead of asking. |
| `--client-id` | Signed in: the client ID of the service principal of the pipelines, or `new` to create one, instead of asking. |
| `--remote` | Signed in: the URL of the repository to add as `origin` and push to, when the repository has none, instead of asking; on GitHub, `new` creates `<your login>/<folder>`, private, with `gh`. |
| `--platform` | `github` or `azure`: the platform of an existing repository, when its pipelines do not tell it. |
| `--requirement` | The pyfabricops line of `requirements.txt`. Default: `pyfabricops==` the installed version. |
| `--dry-run` | Shows what it would write and set up, and does nothing. Signed in, it still reads the workspaces and capacities. |
| `--yes` | Does it without asking to confirm. |

What it writes:

| File | Run again |
| :--- | :--- |
| The pipelines (`azure-pipelines/` or `.github/workflows/`) | Written again: they belong to pyfabricops, and their first line names the version that wrote them. |
| `requirements.txt` | Its pyfabricops line is written again; any other line stays. |
| `environments.yml`, `README.md`, `.gitignore`, `.env.example`, `.python-version`, `pytest.ini`, `tests/README.md`, `fabric-workspace/README.md`, `apps/README.md` | Written only when missing: they belong to the repository. |

It changes nothing else, and warns about files of the template the command
replaces (see [Migrating](migrating.md)).

## cicd-check

Checks, for each environment, what a deployment needs, and prints a line
per check: `PASS`, `WARN` or `FAIL`. Exits with 1 when one fails.

- The files: `environments.yml` is valid and has no placeholder left, the
  `environments` parameter of Azure DevOps matches it, `.gitignore` keeps
  `.env` out of Git, and the pipelines and `requirements.txt` are of the
  installed pyfabricops.
- Each environment, with the credentials of `.env.<environment>` or
  `.env`: they are of the tenant of the environment, the service principal
  finds its workspace and, for the one connected to Git, reads its Git
  status with its own Git credentials.

```bash
pyfabricops cicd-check
pyfabricops cicd-check --offline
pyfabricops cicd-check --environment prod --plan
```

| Option | What it does |
| :--- | :--- |
| `--offline` | Checks the files only, and calls nothing. |
| `--environment` | Only this environment. |
| `--plan` | Also runs `pyfabricops deploy --plan` for each environment deployed through the API. |

## deploy

Deploys the items of `fabric-workspace/` to the workspace of an
environment, or updates the environment connected to Git from Git. See
[What a deployment does](deployment.md).

```bash
pyfabricops deploy --environment prod --plan
pyfabricops deploy --environment prod
pyfabricops deploy --environment prod --reconcile
```

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment to deploy to, such as `prod`. |
| `--branch` | Instead of `--environment`, the environment whose `branch` matches, such as `--branch main`, when only one does. |
| `--plan` | Prints what a run would send, delete or update from Git, and changes nothing. |
| `--reconcile` | Reports how the workspace stands against the repository, including the active value sets and the mirroring of each mirrored database, or the Git status for the environment connected to Git, and changes nothing. Exits with 1 when anything differs, an orphan included. |
| `--workspace` | Deploys to another workspace than the one of `environments.yml`. |
| `--source` | Reads the items from another folder than `fabric-workspace/`. |
| `--no-refresh` | Binds the semantic models but does not refresh them. |
| `--allow-deletions` | Deletes the orphans of the workspace, but those that hold data, those of `keep` and those of the apps. Without it, they are only reported. |
| `--log-level` | `INFO` by default, which names each definition it reads; `DEBUG` shows each API call, payloads included. |

## deploy-app

Deploys the Fabric Apps of `apps/` an environment lists, with the Rayfin
CLI. See [Fabric Apps](fabric-apps.md#from-its-rayfin-project-in-apps).

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment whose apps to deploy. Optional with `--placeholder`: every app. |
| `--apps` | Only these apps, by folder, comma-separated. |
| `--bind-only` | Binds the semantic models and stops. |
| `--placeholder` | With `--bind-only`: placeholder IDs, no lookup and no secret, for the CI. |
| `--force` | Allows schema changes that lose data (`rayfin up --force`). |

## snapshot

Writes `fabric-workspace.ids.json`, beside `environments.yml`: the ID of
the workspace connected to Git and, for each of its items, its type, name,
ID and logical ID, and the endpoints of its lakehouses, warehouses and
eventhouses. A deploy to an environment of another tenant than the one
connected to Git translates the IDs of dev from it, as its service
principal cannot read dev (see
[The record of the IDs of dev](environments.md#the-record-of-the-ids-of-dev)).
It reads the workspace with the credentials of the environment connected
to Git, from `.env.<environment>` or `.env`, and prints no ID.

The deploy pipeline runs it in each run that needs the record, when the
repository holds none, and hands the file to the jobs of the other
tenants. Run it yourself only to commit the record: the runs then read it
as it is, and it must be written again when an item is made, renamed, or
deleted and made again in dev.

```bash
pyfabricops snapshot
pyfabricops snapshot --check
```

| Option | What it does |
| :--- | :--- |
| `--check` | Tells how the record stands, and calls nothing: made in each run when none is committed, or whether the committed one holds every item of `fabric-workspace/`, with its logical ID. Exits with 1 when a committed record does not. |

## resolve

What the first job of `deploy` runs, with no secret: it prints the
environments of a branch and, for each, whether its workspace or which of
its apps changed since a commit, in the format of the platform.

| Option | What it does |
| :--- | :--- |
| `--branch` | The branch of the run. |
| `--base` | The commit of the last successful run; `auto`, the default, asks the API of the pipeline; `none` deploys everything. |
| `--components` | `all`, `workspace` or `apps`: what a manual run deploys. |
| `--manual` | A manual run: every component asked for, with no base. |

## environments

```bash
pyfabricops environments --check          # validate environments.yml
pyfabricops environments --names          # every environment, one a line
pyfabricops environments --branch main    # the environments of a branch
```

## export-apps

Writes the Fabric Apps of the workspace connected to Git into
`fabric-workspace/`, when Fabric Git integration does not see them (see
[Fabric Apps](fabric-apps.md#from-the-workspace-connected-to-git-no-node)).

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment connected to Git. Default: the one of `environments.yml`. |
| `--apps` | Only these apps, by name, comma-separated. |
| `--check` | Writes nothing; exits with 1 when an app differs from the repository. |

## git-connect

Connects the workspace of the environment connected to Git to the
repository, once, signed in as you through the browser: the source
control connection, which you own, the Git connection of the workspace on
its branch and the folder `fabric-workspace`, your Git credentials and
those of the service principal of `.env.<environment>`, and the first
commit or update. The service principal needs no more than Contributor.
See [Connect dev to Git](setup.md#connect-dev-to-git).

```bash
pyfabricops git-connect
pyfabricops git-connect --owner <object ID of a user>
pyfabricops git-connect --service-principal       # no browser
```

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment connected to Git. Default: the one of `environments.yml`. |
| `--repository` | The URL of the repository. Default: the remote `origin` of the checkout. |
| `--connection` | The source control connection, by name or ID. Default: the one that points at the repository, created when there is none. |
| `--owner` | The Entra object ID of a user to make an owner of the connection, created or found; repeatable. |
| `--no-commit` | Does not commit the items of the workspace to an empty branch. |
| `--service-principal` | Does it all as the service principal, with no browser, as before 0.16.0: it must be an Admin of the workspace to connect it, and owns the connection it creates. |

## git-credentials

Gives the service principal Git credentials of its own on a workspace
connected to Git by hand, which the update from Git needs.
`pyfabricops git-connect` does it too. See
[Connect dev to Git](setup.md#connect-dev-to-git).

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment connected to Git. Default: the one of `environments.yml`. |
| `--connection` | The source control connection, by name or ID. Default: the one that points at the repository of the workspace. |
| `--check` | Only tells whether the credentials read the Git status. |
