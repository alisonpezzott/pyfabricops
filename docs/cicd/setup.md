# Before the first deploy

`pyfabricops cicd-init` writes the repository, sets up what it can with
your sign-in, and lists what is left outside it. This page tells each step
in full. `pyfabricops cicd-check` tells which ones are missing.

## Set up by cicd-init

`pyfabricops cicd-init` first signs you in through the browser. With that
sign-in, once you confirm the plan it shows, it does what would otherwise
take the portal, Entra ID and the settings of the CI platform:

| What | How |
| :--- | :--- |
| **The tenant** of dev and prod | The one you signed in to, written in `environments.yml`. Another environment may name another one; it is then left out of what follows. |
| **Each workspace that does not exist yet** | Created by you, on the capacity you choose from those you can use, or none for a Pro workspace. You are its Admin. |
| **The service principal** of the pipelines | An existing one, by its client ID (with its secret, asked without echo, or read from `.env.<environment>`), or, left blank, a new application named `pyfabricops-<repository folder>`, which you own, with a secret per environment. A tenant that does not let users register applications refuses it: give an existing one. |
| **Its access** | A Contributor of each workspace, which is all it needs: `pyfabricops git-connect` connects dev to Git as you. One with a role already keeps it. |
| **`.env.<environment>`** | Written with its credentials when missing, and only when Git ignores it. |
| **The Git repository** | `git init` on `main` when the folder is not a repository; the first commit, only while the repository has none, and only of the files cicd-init writes (any other file is listed and left out, so that no data of a client lands in it by mistake); each branch `environments.yml` names, such as `develop`, created from `main`; and the remote `origin`, from the URL it asks for when there is none (`--remote`). The repository on GitHub or Azure Repos must exist already, empty or not; on GitHub, with `gh` signed in, `new` creates `<your login>/<folder>`, private. An Azure Repos URL without the project, as Azure DevOps shows for a repository of the name of its project, is taken. |
| **The push** | Of `main`, then of the other branches, those `origin` does not have yet. Git signs in through its credential manager; a push refused is told, with the command to run, and the rest goes on. |
| **The secrets of the CI** | On GitHub, with `gh` signed in and `origin` on GitHub: each GitHub environment, created when missing, gets those of `FAB_TENANT_ID`, `FAB_CLIENT_ID` and `FAB_CLIENT_SECRET` it does not have yet, sent through stdin; a secret it has keeps its value. On Azure DevOps, a variable group `fabric-<environment>` per environment, with `FAB-CLIENT-SECRET` as a secret; one that exists keeps its values. |
| **The service principal in Azure DevOps** | A member of the organization, with Basic access (a license of the organization), and a Contributor of the project: the source control connection of Fabric reaches the repository with its credentials. One that is a member already keeps its access level, and is made a Contributor only when it is not one. Adding a member takes a Project Collection Administrator: when refused, cicd-init says so and goes on. |
| **The protection of the CI** | On GitHub, on each environment `main` deploys to, a rule that only `main` deploys to it, and you as its required reviewer; and branch protection on `main` (a pull request and the `check` of the CI, for administrators too). On Azure DevOps, an environment per environment, with an *Exclusive Lock* and, on those of `main`, your *Approval*; the pipelines of `azure-pipelines/deploy.yml` and `ci.yml`, the deploy one allowed to use the variable groups and the environments; and *Build Validation* with the CI on `main`. A rule already there is kept. |
| **A check** | The service principal signs in with each secret and reads each workspace. A new secret or role can take a few minutes. |

The sign-in is kept between runs, encrypted for you: `git-connect`, or
`cicd-init` run again, takes the same account without the browser while
its session lasts, and says which one. `--another-account` signs in as
someone else.

Run it again with `--sign-in` in the repository: what is done stays as it
is, so it creates a workspace added to `environments.yml` since.
`--offline` writes the files only, and leaves all of the steps below to
you.

The branch of the workspace connected to Git, `develop` by default, gets
no pull request rule nor Build Validation: Fabric commits to it directly,
and a policy would refuse those commits.

On a private repository, GitHub takes required reviewers only with GitHub
Enterprise, and branch protection only with GitHub Pro, Team or
Enterprise. Without them, cicd-init says so and goes on: the environments
of `main` still take deployments from `main` only.

A connection to Azure DevOps that drops, as its IPv6 addresses do on some
networks, is tried again, step by step, for about two minutes. If it keeps
dropping, cicd-init names the step it could not finish and goes on with
the others: run `pyfabricops cicd-init --sign-in` again, and what is done
already is kept. Until the variable group and the environment of a branch
are set up, each deploy of that branch waits for a permission on them.

In a repository that has commits already, cicd-init commits nothing: the
next steps list the files it wrote or updated, for you to commit and push
(through a pull request where the branch is protected), as the pipelines
read them from the remote.

A Fabric administrator still has to allow the service principal to use
the Fabric APIs (below): no API does it.

## In Fabric and Entra

- **A service principal per tenant, with a secret per environment.**
  Register an application in Entra ID, with no API permission (Fabric
  does not use them), and make one client secret per environment.
- **Allowed to call the Fabric APIs.** A Fabric administrator enables
  *Service principals can use Fabric APIs* in the tenant settings, for the
  service principal or a security group it belongs to.
- **A Contributor of each workspace it deploys to**, able to read the
  items of dev when dev is connected to Git, in the tenant of dev. An
  environment of another tenant reads them from `fabric-workspace.ids.json`
  instead: run `pyfabricops snapshot` once dev holds its items, and commit
  it (see [Several tenants](environments.md#several-tenants)).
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

What `cicd-init` does not set up, such as when it ran `--offline`, without
`gh`, or with no `origin`, is left to do here.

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

## Connect dev to Git

Only with an environment connected to Git. The repository must be pushed
first, with `main` and `develop`, which `cicd-init` does; then, with the credentials of the service
principal of dev in `.env.dev`:

```bash
pyfabricops git-connect
```

It signs you in through the browser and does, as you, what would
otherwise take the portal and a few screens. Connecting a workspace to
Git takes an Admin of it, which you are; the service principal only gets
Git credentials of its own, which takes no more than Contributor.

1. **The source control connection** through which Fabric reaches the
   repository, the remote `origin` of the checkout. It takes the one, among
   those you can use, that points at the repository, or creates one, which
   you own:
    - **Azure DevOps:** with the credentials of the service principal,
      which must be a user of the organization with access to the
      repository, as `cicd-init` makes it. When its secret changes,
      update the connection too.
    - **GitHub:** with a fine-grained token that can read and write the
      contents of the repository (GitHub > Settings > Developer settings >
      Fine-grained tokens), as GitHub has no API to make one. It takes
      `GITHUB_TOKEN` from the environment or `.env.dev`, or asks for it
      without echo. Fabric keeps the token in the connection: delete it
      from `.env.dev` afterwards, and renew it in the connection when it
      expires.

    The service principal is made a user of it; `--owner <object ID>`
    makes another person an owner too, such as to renew its token.
2. **The Git connection of the dev workspace**, on `develop` and the
   folder `fabric-workspace`, with that connection as your Git
   credentials and those of the service principal. Fabric keeps Git
   credentials per identity and per workspace: you see the account in
   Source control, and a run of `develop` reads the Git status with those
   of the service principal. Each other developer adds their own account
   in Source control, or uses this connection once made a user of it.
   On GitHub, a commit made through a connection is authored by the
   account of its token.
3. **The first sync.** When `develop` holds no item yet, the items of the
   workspace are committed to it; otherwise the workspace is updated from
   it. `--no-commit` leaves the commit to you.

Run it again at any time: what is done already is left as it is. A
workspace connected by hand, from Workspace settings > Git integration,
only gets the Git credentials of the service principal. A workspace
connected to another branch or folder stops it: disconnect it, or fix
`environments.yml`.

Until it runs, a run of `develop` fails reading the Git status. The errors
it knows:

| Error | Cause |
| :--- | :--- |
| `GitCredentialsNotConfigured` | The service principal has no Git credentials on the workspace yet. |
| `DMTS_UserIsNotAllowedToAccessAzureKeyVaultConnectionErrorCode` | The connection takes its credentials from Azure Key Vault, which the service principal may not read. |
| `ConnectionNotFound` | The service principal is not a user of the connection. |
| `InsufficientPrivileges` | The service principal may not change the Git settings of the workspace. |

`pyfabricops git-credentials` only points the Git credentials of the
service principal at a connection, for a workspace connected by hand.

With no browser, `pyfabricops git-connect --service-principal` does it all
as the service principal, as before 0.16.0: it must then be an Admin of
the workspace, and owns the connection it creates.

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
PASS  repository  .github/workflows/deploy.yml: of 0.19.0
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
