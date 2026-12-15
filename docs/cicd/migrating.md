# Migrating

## From a repository made from pyfabricops-template

The template copied its scripts into each repository, in `scripts/`, with
`pyproject.toml` and `uv.lock` to install them. The `pyfabricops` command
replaces them: `environments.yml`, `fabric-workspace/`, `apps/` and
`tests/` stay as they are.

1. Install pyfabricops and write the pipelines again, from the root of the
   repository, on a branch of its own:

    ```bash
    pip install pyfabricops
    pyfabricops cicd-init --platform azure   # or github
    ```

    `cicd-init` reads `environments.yml` and asks nothing. It writes the
    pipelines and `requirements.txt`, adds what is missing, such as
    `pytest.ini`, and leaves every other file as it is. It warns about the
    files of the template the command replaces.

2. Delete them:

    ```bash
    git rm -r scripts pyproject.toml uv.lock
    git rm .github/workflows/template-quality.yml   # when there is one
    ```

    On Azure DevOps, `cicd-init --platform azure` writes only
    `azure-pipelines/`: delete `.github/` too, if the template left it.

3. Change the imports of your tests: the modules `environments` and
   `common` of `scripts/` are `pyfabricops.cicd.config` and
   `pyfabricops.cicd.credentials`.

    | Before | Now |
    | :--- | :--- |
    | `from environments import read_environment` | `from pyfabricops.cicd.config import read_environment` |
    | `from environments import ROOT` | `from pyfabricops.cicd.config import root` (a function: `root()`) |
    | `ROOT / "fabric-workspace"` | `source_folder()`, from `pyfabricops.cicd.config` |
    | `from common import load_credentials, check_tenant` | `from pyfabricops.cicd.credentials import load_credentials, check_tenant` |

4. Run what the CI runs, and check the environments:

    ```bash
    pip install -r requirements.txt "pytest>=8"
    pyfabricops environments --check
    pytest
    pyfabricops cicd-check --plan
    ```

5. Open a pull request. Its merge changes `requirements.txt` and the
   pipelines, so the next run of each branch deploys everything once:
   with nothing to send, it sends nothing.

The variable groups, GitHub environments, secrets, checks and branch
policies stay as they are: the pipelines use the same names.

## From the environments/ folder or fabric-apps-cicd

Before `environments.yml`, each environment was a file of `environments/`.
The commands stop while that folder holds a `.yml` file. To move:

1. Put the content of each `environments/<name>.yml` under
   `environments: <name>:` in `environments.yml`, indented once.
2. Move what every environment but dev repeats, such as `valueSet`, to
   `defaults`, if you like.
3. Delete `environments/`.
4. In Azure DevOps, rename the variable group `fabric` to `fabric-<name>`,
   one per environment, or make one per environment with the same values.
5. From `fabric-apps-cicd`: move `app/` to `apps/<name>/`, and `item` and
   `semanticModels` of each environment file under `apps: <name>:` of its
   environment, with `apps: { <name>: { item: ... } }` at the top. On
   GitHub, the secrets move to the GitHub environment of each environment.
6. Run `pyfabricops cicd-init --platform <github or azure>`, and follow
   the steps above from step 2.

## From create_support_files

`pyfabricops.create_support_files()` wrote a GitHub Actions workflow and
the files a deployment read, `branches.json` among them. It is deprecated
since 0.14.0 and goes in 0.15.0: `pyfabricops cicd-init` writes the
pipelines of both platforms, and `environments.yml` takes the place of
`branches.json`.
