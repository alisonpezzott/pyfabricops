# The pipelines

`pyfabricops cicd-init` writes two pipelines for the platform you pick:
`ci`, which checks every pull request with no secret, and `deploy`, which
deploys. Both install pyfabricops from `requirements.txt` with pip, on
Python 3.14, and call the `pyfabricops` command: the repository holds no
script.

## ci

On every pull request, `ci`:

1. runs `pyfabricops environments --check`, which validates
   `environments.yml`; checks that the deploy pipeline fits it: on Azure
   DevOps, the `environments` parameter of `azure-pipelines/deploy.yml`
   lists its environments and their waves, and on GitHub Actions,
   `.github/workflows/deploy.yml` has a job per wave; and, when an
   environment is in another tenant than dev connected to Git and
   `fabric-workspace.ids.json` is committed, checks that it records every
   item of `fabric-workspace/`
   (see [The record of the IDs of dev](environments.md#the-record-of-the-ids-of-dev));
2. runs the tests of `tests/` with pytest, but those of
   `tests/post_deploy/`; none is fine;
3. for each app of `apps/` that has a `package.json`, installs it, binds it
   to placeholder IDs (`pyfabricops deploy-app --bind-only --placeholder`)
   and runs its lint, type check, tests and build.

## deploy

On a push to a branch that deploys, `deploy`:

1. asks `pyfabricops resolve`, in a first job with no secret, which
   environments the branch deploys to and, for each one, whether its
   workspace or which of its apps changed since the last run of the
   pipeline that succeeded on that branch;
2. when an environment of another tenant than dev deploys its workspace
   and the repository holds no `fabric-workspace.ids.json`, records the
   IDs of dev in a job with the credentials of dev (`pyfabricops
   snapshot`) and hands the record to the jobs of those environments;
3. runs one job per environment that has something to deploy, with the
   credentials of that environment: `pyfabricops deploy --environment
   <name>`, then Node.js and `pyfabricops deploy-app` for its apps. They
   run all at once, or wave after wave when `environments.yml` gives
   [waves](environments.md#waves): a wave starts once no job of an earlier
   wave failed;
4. runs the tests of `tests/post_deploy/` at the end of each job, with the
   credentials of the environment and its name in `ENVIRONMENT`.

A deployment that failed leaves its change to the next run, which compares
with the last run that succeeded; when that run is unknown, everything is
deployed, which costs time and never correctness. A change to
`environments.yml`, `requirements.txt` or the pipelines deploys everything
too.

A manual run deploys what it is asked to, compared with nothing:
`components` is `all`, `workspace` or `apps`, and `force` allows schema
changes of an app that lose data (see [Fabric Apps](fabric-apps.md)).

There is no scheduled drift report: every deployment reconciles and sends
back what differs, and `pyfabricops deploy --reconcile` checks a workspace
by hand at any time.

## Azure DevOps and GitHub Actions

| | Azure DevOps | GitHub Actions |
| :--- | :--- | :--- |
| Definitions | `azure-pipelines/ci.yml`, `azure-pipelines/deploy.yml` | `.github/workflows/ci.yml`, `.github/workflows/deploy.yml` |
| Credentials | a variable group `fabric-<environment>` per environment | the secrets of the GitHub environment of each environment |
| Environments of a run | one stage per entry of the `environments` parameter; only those `resolve` names run | one job per environment `resolve` names, from a matrix |
| Waves | each stage waits for the stages of the lower waves (`after` of its entry) | a job per wave, `deploy-wave-<n>`, from a matrix of its own |
| The record of the IDs of dev | the stage `Record`, with the variable group of the environment of the `recordFrom` parameter | the job `record`, in the GitHub environment of dev |
| Adding an environment | its entry, its variable group, and `pyfabricops cicd-init` again for the `environments` parameter | its entry, and its GitHub environment; `pyfabricops cicd-init` again for a new wave |
| Approval | an Approval check on the environment | required reviewers on the environment |
| One run at a time | an Exclusive Lock check on each environment | `concurrency`, per environment |
| The last successful run | the Builds API, with `System.AccessToken` | the Actions API, with `actions: read` |
| Cache | `Cache@2`: pip, npm | pip, `node_modules` of the apps |
| Pull request check | a Build Validation policy with `ci.yml` | the required status `check` |

[Before the first deploy](setup.md#on-the-ci-platform) lists what to make
on each platform.

## Tests

`tests/` is yours, and starts empty. pytest runs it from the root of the
repository (`pytest.ini`), and the `pyfabricops` package is installed, so
a test can read the repository the way the commands do:

```python
from pyfabricops.cicd.config import read_environment, source_folder


def test_prod_activates_the_production_value_set() -> None:
    assert read_environment("prod").value_set == "Production"


def test_every_item_has_a_platform_file() -> None:
    for item in source_folder().iterdir():
        if item.is_dir():
            assert (item / ".platform").is_file(), item.name
```

The tests of `tests/post_deploy/` run only in `deploy`, after the
workspace and the apps of an environment are deployed, with the
credentials of the environment and its name in `ENVIRONMENT`. A failing
test fails the job: it tells you the environment is wrong, it does not
undo the deployment. `load_credentials()` reads `.env` when you run them
locally, and `check_tenant()` stops a test whose credentials are of
another tenant than the one of the environment:

```python
import os

import pyfabricops as pf
from pyfabricops.cicd.config import read_environment
from pyfabricops.cicd.credentials import check_tenant, load_credentials

ENVIRONMENT = read_environment(os.environ["ENVIRONMENT"])


def test_the_workspace_holds_the_sales_model() -> None:
    load_credentials()
    check_tenant(ENVIRONMENT)
    models = pf.list_semantic_models(ENVIRONMENT.workspace, df=False) or []
    assert "Sales" in {m["displayName"] for m in models}
```

```bash
pytest                                     # tests/, but post_deploy
ENVIRONMENT=dev pytest tests/post_deploy   # against dev, with .env
```

`tests/README.md`, which `cicd-init` writes, has more examples.
