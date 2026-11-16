# Debug execution with existing caches

Set `debug` at the top level of the YAML file, alongside `working_directory`:

```yaml
working_directory: /path/to/existing/cache
debug: true
run:
  - my_pipeline.B
  - my_pipeline.D
config:
  sample_size: 0.1
```

Debug mode forces the requested stages to execute, plus all intermediate stages
on dependency paths between them. Execution follows graph order, regardless of
the order in `run`. For `A -> B -> C -> D`:

| Requested | Executed | Cached input required |
| --- | --- | --- |
| C, D | C, D | B |
| B, D | B, C, D | A |
| D | D | C |
| B | B | A |

Only direct dependencies of executing stages need caches. A cached stage is a
boundary: its own upstream caches are not checked, even if upstream dependencies
were added since it was cached. With branches, all connecting paths execute;
other direct inputs use cached results.

Synpp still imports stages and calls `configure()` to build the graph, resolve
configuration and compute the usual identifiers. Configuration errors, missing
modules and dependency cycles can therefore still prevent a debug run. It skips
freshness checks and `validate()` callbacks, including after execution.

## Cache lookup

For each reused input, synpp first tries its current cache identifier. If either
the `.p` result or `.cache` directory is absent, it searches the working directory
for complete caches of the same resolved stage name with other identifiers.
It chooses the most recently updated candidate using `pipeline.json` timestamps,
or result-file modification times when metadata is absent. Ties are resolved by
identifier. Locations being overwritten by this run cannot be fallback inputs.
Every fallback choice is logged as a warning.

This deliberately permits reuse across configuration changes. The caller is
responsible for choosing a working directory whose historical inputs are useful.
Existing cache identifiers and hashing rules do not change. Code changes alone
normally change freshness metadata rather than the cache identifier.

All reused inputs are resolved before any stage execution or cache removal. If
no suitable cache exists, synpp raises `PipelineError` naming the missing stage.
Metadata is optional for reusing a result or path; `context.get_info()` still
requires the requested information to exist in the cached metadata.

Debug runs use the selected historical location for `context.stage()`,
`context.path()` and `context.get_info()`. Reused cache files and metadata are
left unchanged. Executed stages replace their own results as in a normal run;
debug mode retains their caches, including ephemeral stages.

## Returning to normal execution

Omit `debug` or set `debug: false` to use the existing normal execution path.
Debug outputs are recorded with a debug marker and an invalid module freshness
hash, so normal execution rebuilds them and applies its usual downstream
invalidation. Reused upstream entries retain their previous freshness metadata.

Debug mode always executes requested stages, even if the Python API receives
`rerun_required=False` or `run_single(..., rerun_if_cached=False)`. `dryrun: true`
continues to return the graph without checking caches or executing stages.

The Python entry points also accept debug mode:

```python
synpp.run(definitions, working_directory=cache_path, debug=True)
pipeline = synpp.Synpp(config={}, working_directory=cache_path, debug=True)
pipeline.run_pipeline(definitions)
```

The YAML option must be a boolean (`true` or `false`), not a quoted string. It is
not a stage configuration option under `config`.

## Command-line overrides

Override either top-level execution setting for one invocation:

```bash
python -m synpp config.yml --dryrun true --debug false
```

Both options require an explicit `true` or `false` value (case-insensitive).
Command-line values take precedence over YAML, including `false`. Omitted
options retain their YAML values, or default to false when absent from YAML.
The YAML file is not edited. If an option is repeated, its last value wins.
When both are true, dry-run behavior takes precedence: only the graph is built.

Options under `config:` continue to use `--config KEY VALUE` and its typed
variants. `--config:json debug true` sets a stage option called `debug`; use
`--debug true` to enable the pipeline's debug execution mode.
