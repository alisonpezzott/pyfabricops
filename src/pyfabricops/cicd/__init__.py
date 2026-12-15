"""CI/CD of a repository of Fabric items and Fabric Apps.

The ``pyfabricops`` command runs these modules, locally or in a pipeline,
in a repository whose ``environments.yml`` says where each branch deploys
(see ``config.py``):

- ``cicd-init`` writes that file, the pipelines and what goes with them
  (``scaffold.py``);
- ``cicd-check`` checks the repository and the access to each environment
  (``check.py``);
- ``deploy`` deploys the items of ``fabric-workspace/`` (``workspace.py``);
- ``deploy-app`` deploys the Fabric Apps of ``apps/`` (``apps.py``);
- ``resolve`` tells a pipeline what changed and where (``resolve.py``);
- ``environments`` reads and checks ``environments.yml`` (``config.py``);
- ``export-apps`` writes the Fabric Apps of the workspace connected to Git
  into the repository (``export_apps.py``);
- ``git-credentials`` gives the service principal Git credentials of its
  own on that workspace (``git_credentials.py``).
"""
