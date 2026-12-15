# fabric-workspace/

The items of the workspace, one folder each, as Fabric Git integration
writes them (`Sales.SemanticModel/`, `Sales.Report/`, `Bronze.Lakehouse/`)
or as Power BI Desktop saves a Power BI Project.

- With an environment connected to Git (`gitConnected: true` in
  `environments.yml`), connect its workspace to its branch on this folder
  (Workspace settings > Git integration), and commit from Source control.
  `pyfabricops deploy` translates the IDs of that workspace into those of
  each other environment.
- Without one, save Power BI Projects here: variable libraries, semantic
  models and reports deploy to every environment.

`pyfabricops deploy --environment <name> --plan` tells what a deployment
would do, and changes nothing.
