# Fabric Apps

Each folder here is one [Fabric App](https://learn.microsoft.com/fabric/apps/overview),
a Rayfin project, deployed by `pyfabricops deploy-app` to the environments
that list it in `environments.yml`. The folder name is the app's name
there: lowercase letters, digits and `-`.

```text
apps/
└── sales/                    # apps: { sales: { item: Sales App } }
    ├── package.json          # and package-lock.json: npm ci needs it
    ├── rayfin/rayfin.yml     # services.auth.fabric.enabled: true
    └── src/
```

Make one with the Universal App template, then move it here:

```bash
npx -y @microsoft/create-rayfin@latest --project-name sales --template blankapp
```

An app without `package.json` is skipped by the pipelines. The pipelines run these scripts of its `package.json`:

| Script | Used by |
| :--- | :--- |
| `npm run lint` | CI (not blocking) |
| `npx tsc -b` | CI |
| `npm test` | CI |
| `npm run build:fabric` | CI; `rayfin up` runs `staticHosting.buildCommand` |

The semantic models an app reads are bound per environment, by the alias
of `semanticModels` in `environments.yml`:

- through a Rayfin connector (the Universal App: `rayfin connector add
  --type fabric-semanticmodel --name sales ...`), write its IDs in
  `rayfin/rayfin.yml` as `workspaceId: ${SALES_WORKSPACE_ID}` and
  `itemId: ${SALES_ITEM_ID}`, and the values of dev in `rayfin/.env`, which
  Git ignores; `pyfabricops deploy-app` gives `rayfin up` those of each
  environment;
- through `@microsoft/fabric-app-data` (the `dataapp` template),
  `fabric.yaml` and `src/fabric.generated.ts` are written per environment
  by `pyfabricops deploy-app` and stay out of Git (see `.gitignore`).
