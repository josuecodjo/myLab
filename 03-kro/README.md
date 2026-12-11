# kro abstractions

The ResourceGraphDefinitions and their demo instances now live in
[argocd-apps](https://github.com/josuecodjo/argocd-apps), synced by the
base-apps chart in sync-wave order:

| Wave | Application | Path in argocd-apps | Default |
|---|---|---|---|
| 0 | `kro` | the kro Helm chart | on |
| 1 | `kro-rgds` | `declarative/apps/kro-rgds/` | on |
| 2 | `kro-instances` | `declarative/apps/kro-instances/` | off |

Wave 2 only starts once every RGD reports `Active`. Argo CD v3.6 judges kro
objects with built-in health checks, and the Argo CD install in `00-kubeSetup`
adds the check for child Applications, so the parent waits on them.

Inspect the platform API:

```bash
kubectl get rgd                          # STATE should be Active
kubectl get rgd webapp -o wide
kubectl get rgd appbd -o jsonpath='{.status.conditions}' | jq
```

Turn on the demo instances: set `apps.kro-instances.enabled: true` in
`argocd-apps/base-apps/values.yaml`, push, then:

```bash
kubectl get webapps,appbds,postgresinstances,applications.kro.run -A
```

Local-development shortcut, without Argo CD: in an argocd-apps checkout, run
`kubectl apply -k declarative/apps/kro-rgds`, wait for `kubectl get rgd` to show
`Active`, then run `kubectl apply -k declarative/apps/kro-instances`.
