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
| [`cicd-init`](#cicd-init) | Writes `environments.yml`, the pipelines and the files of a repository. |
| [`cicd-check`](#cicd-check) | Checks the repository and the access to each environment. |
| [`deploy`](#deploy) | Deploys the items of `fabric-workspace/` to an environment. |
| [`deploy-app`](#deploy-app) | Deploys the Fabric Apps of `apps/` to an environment. |
| [`resolve`](#resolve) | Tells a pipeline run what to deploy, and to which environments. |
| [`environments`](#environments) | Lists or checks the environments of `environments.yml`. |
| [`export-apps`](#export-apps) | Writes the Fabric Apps of the workspace connected to Git into the repository. |
| [`git-connect`](#git-connect) | Connects the workspace connected to Git to the repository, with the service principal. |
| [`git-credentials`](#git-credentials) | Gives the service principal Git credentials on the workspace connected to Git. |

## cicd-init

In a folder without `environments.yml`, asks for the platform, the
workspace, branch and tenant of dev and prod, more environments, which one
is connected to Git and whether there are Fabric Apps; then writes
everything at once, once you confirm. In a repository that has
`environments.yml`, asks nothing and writes the pipelines again from it.

```bash
pyfabricops cicd-init
pyfabricops cicd-init --platform azure            # an existing repository
pyfabricops cicd-init --answers answers.yml --yes # no question
```

| Option | What it does |
| :--- | :--- |
| `--answers` | Takes the answers from a file: `environments.yml` as it should be, plus an `init:` mapping with `platform` (`github` or `azure`) and `apps` (`true` or `false`). Refused when `environments.yml` exists. |
| `--platform` | `github` or `azure`: the platform of an existing repository, when its pipelines do not tell it. |
| `--requirement` | The pyfabricops line of `requirements.txt`. Default: `pyfabricops==` the installed version. |
| `--dry-run` | Shows what it would write, and writes nothing. |
| `--yes` | Writes without asking to confirm. |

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
repository, once, as the service principal: the source control
connection, the Git connection of the workspace on its branch and the
folder `fabric-workspace`, the Git credentials of the service principal,
and the first commit or update. See [Connect dev to Git](setup.md#connect-dev-to-git).

```bash
pyfabricops git-connect
pyfabricops git-connect --owner <object ID of a user>
```

| Option | What it does |
| :--- | :--- |
| `--environment` | The environment connected to Git. Default: the one of `environments.yml`. |
| `--repository` | The URL of the repository. Default: the remote `origin` of the checkout. |
| `--connection` | The source control connection, by name or ID. Default: the one that points at the repository, created when there is none. |
| `--owner` | The Entra object ID of a user to make an owner of a connection it creates; repeatable. |
| `--no-commit` | Does not commit the items of the workspace to an empty branch. |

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
