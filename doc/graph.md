# Explore a pipeline as an offline HTML graph

```bash
python -m synpp config.yml --graph
```

The command writes `config.graph.html` beside the configuration file and prints
its absolute location. Open that file in a browser or download it from the
cluster. Everything needed to display and interact with it is embedded; it makes
no requests to external servers and does not require a web server or Graphviz.

Select one or more target stages using the existing `--run` option:

```bash
python -m synpp config.yml --graph --run matsim.output
python -m synpp config.yml --graph --run analysis.counts.run --run analysis.mode_shares.run
```

The exported graph includes every upstream dependency of those targets.
`--run` replaces the YAML `run` list. Without it, the YAML targets are used.
Use `--graph-output other.html` to select an output file (this also enables
HTML graph mode). The destination's parent directory must exist. Graph export
always takes precedence over debug or dry-run execution flags.

## Read and explore

- Arrows point from inputs to consumers. Purple boxes identify requested stages.
- Search for a stage by name, then press Enter or Find. Suggestions include all
  resolved instances. Parameterized instances remain distinct, even when their
  module names match. The sidebar shows the full cache identity and declared
  configuration option names, never their values.
- Click a stage to highlight all its upstream inputs and downstream impact.
  Direct inputs and consumers are clickable in the sidebar.
- Focus on dependencies to show only that stage and all its ancestors. Show all
  restores the exported graph. The browser can only select stages included in
  the export; use `--run` to export other targets.
- Drag to pan, scroll/pinch to zoom, or use the zoom and Fit buttons. The
  left-to-right layout can be changed to top-to-bottom.
- Export SVG downloads the current visible graph as a scalable image.

## Conditional dependencies

Dependencies are discovered by calling the actual stages' `configure()` methods
with the selected configuration, aliases, external modules and CLI overrides.
Stages are not executed or validated. Working-directory caches and the configured
JSON flowchart are not read or written. Imports and `configure()` code still run,
so all required modules/options must be available and their own side effects
remain possible.

To inspect another configuration, generate a second page:

```bash
python -m synpp config.yml --graph-output with-freight.html --config:json use_freight true
python -m synpp config.yml --graph-output without-freight.html --config:json use_freight false
```

The page does not run Python or recalculate conditional dependencies when opened.
These are separate configured graphs, not a claim that both branches are active.
Configuration values, private input paths, cache contents and validation tokens
are excluded from the exported data. Stage names, option names and hashed instance
identities are included. Choose a suitable filename if the config's name is private.

## Visual simplification and architecture review

Hide redundant edges displays a *transitive reduction*: it hides direct edges
that also have an indirect path, while preserving reachability. All original
edges remain embedded in the page. This is a drawing aid, not a recommendation
to delete a `context.stage()` declaration. Consumers may use that direct input.
The sidebar reports the number of such edges as a starting point for review.

The graph cannot determine whether moving a computation downstream is safe or
would reduce reruns: that requires examining data use, configuration propagation,
validation and side effects. No stages or declarations are automatically moved.

## Python API and packaged assets

```python
from synpp.graph import export_graph
from synpp import Synpp
pipeline = Synpp.build_from_yml('config.yml')
export_graph(pipeline, 'config.graph.html', 'My pipeline')
```

The viewer bundles Dagre 3.1.4 (MIT) for layered layout, from the official
`@dagrejs/dagre` npm distribution. The unmodified minified asset and its license
are under `src/synpp/graph_assets/`; these assets are included in built packages.
Generated pages include the full third-party license.
