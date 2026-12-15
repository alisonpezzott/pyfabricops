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

If the app reads semantic models through `@microsoft/fabric-app-data`,
`fabric.yaml` and `src/fabric.generated.ts` are written per environment
by `pyfabricops deploy-app` and stay out of Git (see `.gitignore`).
