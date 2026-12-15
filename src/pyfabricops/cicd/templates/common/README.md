# @@TITLE@@

Fabric items and Fabric Apps, deployed to each environment of
`environments.yml` by the pipelines, with
[pyfabricops](https://github.com/alisonpezzott/pyfabricops).

| Folder or file | What it holds |
| :--- | :--- |
| `environments.yml` | Each environment: its workspace, the branch that deploys to it, its tenant |
| `fabric-workspace/` | The items, as Fabric Git integration or Power BI Desktop write them |
@@APPS_ROW@@| `tests/` | Your tests: on each pull request, and after each deploy |
| `requirements.txt` | The version of pyfabricops the pipelines install |
@@PIPELINES_ROW@@
## Before the first deploy

@@STEPS@@

Then check it all, with the credentials of each environment in
`.env.<environment>` (see `.env.example`):

```bash
pip install -r requirements.txt
pyfabricops cicd-check
```

## Every day

- Change the items in the workspace connected to Git, or in Power BI
  Desktop, and commit them to a branch.
- A pull request runs the CI: `environments.yml` and your tests.
- A merge to the branch of an environment deploys to it, only what
  changed since the last deploy that succeeded.

```bash
pyfabricops deploy --environment prod --plan    # what a deploy would do
pyfabricops deploy --environment prod --reconcile
pyfabricops --help                              # every command
```

To move to a newer pyfabricops, change `requirements.txt` and run
`pyfabricops cicd-init` again: it rewrites the pipelines and keeps
everything else.
