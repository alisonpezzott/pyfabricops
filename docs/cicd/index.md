# CI/CD with the pyfabricops command

The `pyfabricops` command deploys the items of a Fabric or Power BI
workspace, and the [Fabric Apps](https://learn.microsoft.com/fabric/apps/overview)
that read them, from a Git repository to one workspace per environment,
from GitHub Actions or Azure DevOps. A repository holds only what tells
its environments apart and its items: the logic of the deployment comes
with pyfabricops, at the version `requirements.txt` pins.

## Quick start

In an empty folder, or a clone of an empty GitHub repository, which lets
it set the secrets of the GitHub environments too:

```bash
pip install pyfabricops
pyfabricops cicd-init
```

It signs you in through the browser, asks for the CI platform, the
workspace and branch of each environment (by default `dev` from `develop`
and `prod` from `main`), which one is connected to Git, whether there are
Fabric Apps, the capacity of each workspace that does not exist yet and
the service principal (blank creates one). Then it writes the repository
and, once you confirm, creates the workspaces, the service principal and
its access, `.env.<environment>` and the GitHub secrets (see
[Set up by cicd-init](setup.md#set-up-by-cicd-init)); `--offline` writes
the files only. Then:

1. Do the steps it lists, which are also in the `README.md` it writes
   (see [Before the first deploy](setup.md)).
2. Commit, create `develop` from `main`, and push both.
3. Connect dev to Git, signed in as you, and check everything:

    ```bash
    pyfabricops git-connect
    pyfabricops cicd-check --plan
    ```

From then on, a merge to the branch of an environment deploys to it.

## What one repository serves

| Case | How |
| :--- | :--- |
| A workspace on a **Fabric capacity** | every item type pyfabricops deploys |
| A **Power BI Pro** workspace, without a capacity | semantic models and reports; the environments may mix Pro and capacity |
| **Fabric Apps** | from the workspace connected to Git, or one Rayfin project per folder of `apps/`, deployed after the workspace |
| **One tenant** | one service principal per environment, or one for all |
| **Several tenants** | dev in one tenant and prod in another, or the same solution for each client of a consultancy or ISV: one environment per client, each with the service principal of its tenant, all deployed by the same branch, at once or in waves |

The workspace can be written in two ways, which `environments.yml` tells
apart:

- **dev connected to Git.** Fabric Git integration syncs the dev workspace
  with `fabric-workspace/`. A run of `develop` only updates dev from Git;
  no item is deployed to it through the API. The items hold the IDs of
  dev, so for prod each dev ID becomes the ID of the same item in prod
  before it is sent. Every item type pyfabricops deploys goes this way, in
  any tenant: one of another tenant reads the IDs of dev from a record,
  `fabric-workspace.ids.json`, that the deploy pipeline makes with the
  credentials of dev.
- **No workspace connected to Git.** Power BI Desktop saves a Power BI
  Project, which holds no workspace IDs, and the repository is the source
  of every environment, dev included, in any tenant. Only variable
  libraries, semantic models and reports go this way.

Nothing records what a run deployed: each run compares the repository with
the workspace and sends what differs. A run deploys only what changed since
the last run that succeeded: a change to an app installs Node.js and
compares no workspace, and a change to the workspace installs no Node.js.

## The repository

```text
.
├── environments.yml                  every environment: workspace, branch, tenant, wave, apps
├── fabric-workspace.ids.json         optional: the IDs of dev, for the environments of another tenant
├── fabric-workspace/                 the items: Git folder of dev, or a Power BI Project
├── apps/<name>/                      one Fabric App (a Rayfin project) per folder, if any
├── tests/                            your tests: of the files, and of the workspace after a deploy
├── requirements.txt                  the version of pyfabricops the pipelines install
├── pytest.ini                        keeps tests/post_deploy/ out of a bare pytest
├── .github/workflows/{ci,deploy}.yml GitHub Actions: pull request checks, deployment
├── azure-pipelines/{ci,deploy}.yml   or Azure DevOps
└── .env.example                      the credentials, for local runs
```

`pyfabricops cicd-init` owns the pipelines and the pyfabricops line of
`requirements.txt`: run it again to update them. Every other file is
yours once written, and it never changes `environments.yml`.

| Environment | Branch | Who writes the workspace |
| :--- | :--- | :--- |
| `dev` | `develop` | Fabric Git integration, updated from Git by the pipeline |
| `prod` | `main` | `pyfabricops deploy`, then `pyfabricops deploy-app` |

## How you work

1. Work in the dev workspace, or in Power BI Desktop against dev.
2. Commit from **Source control** in the dev workspace to `develop`, or
   from a feature branch through a pull request to `develop`. The pipeline
   then updates dev from Git, so that what reached `develop` from outside
   the workspace, such as a merged pull request, gets there too.
3. Open a pull request from `develop` to `main`. Once it is merged, the
   pipeline deploys to prod.

Never edit or publish to prod by hand: the next deployment overwrites it.
`pyfabricops deploy --environment prod --reconcile` tells, at any time,
whether prod still matches `main`.

## Moving to a newer pyfabricops

Before 1.0, a new minor version may change behaviour, so a repository
moves to one on purpose:

```bash
pip install --upgrade pyfabricops
pyfabricops cicd-init      # rewrites the pipelines and requirements.txt
pyfabricops cicd-check
```

Review the diff in a pull request like any change: a change to
`requirements.txt` deploys every environment again, which costs time and
never correctness.

## Read next

- [Before the first deploy](setup.md): the service principal, the
  platform, Git credentials, connections.
- [environments.yml](environments.md): every key, and several tenants.
- [What a deployment does](deployment.md): the items, the environment
  connected to Git, deletions, mirrored databases.
- [The pipelines](pipelines.md): GitHub Actions and Azure DevOps, tests.
- [Fabric Apps](fabric-apps.md).
- [Commands](commands.md): every command and option.
- [Migrating from pyfabricops-template](migrating.md).
