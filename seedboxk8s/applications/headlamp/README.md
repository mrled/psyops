# Headlamp customizations

`ConfigMap.seedbox-shortcuts.yaml` contains a small, dependency-free UI plugin.
The Helm release mounts its JavaScript and package metadata into Headlamp's plugin directory.
No image build or plugin-manager sidecar is needed.

The plugin adds visible Flux links to Headlamp's existing custom-resource list pages:
Kustomizations and HelmReleases.
These use the active cluster and Headlamp's normal namespace filtering and authorization.

On plugin startup, it also sets the browser-local table preference to 100
only when `tables_rows_per_page` is absent.
Existing preferences and explicit pagination in page URLs are not overwritten.
Users can change the preference under Settings → General Settings → Number of rows for tables.
This does not change preferences in browsers that have already saved a value.

The pagination storage key is a Headlamp implementation detail.
When upgrading Headlamp, check that this key and the plugin runtime API still work,
and verify the default on a fresh browser session, including a direct resource-page load.
ConfigMap volume updates propagate asynchronously;
reload Headlamp after the updated files reach the pod.

Run the plugin's behavior checks without installing dependencies:

```sh
node --test seedboxk8s/applications/headlamp/seedbox-shortcuts.test.cjs
```
