"""Offline HTML exploration of the configured stage-instance graph."""
import json
import html
from pathlib import Path
import tempfile
import os

import networkx as nx

from .general import PipelineError


def build_graph(pipeline, config_name="pipeline"):
    # Use stage instances, not descriptor names: parameterized stages stay distinct.
    from .pipeline import process_stages

    registry = process_stages(pipeline.definitions, pipeline.config,
                              pipeline.externals, pipeline.aliases)
    graph = nx.DiGraph()
    graph.add_nodes_from(registry)
    for key, stage in registry.items():
        graph.add_edges_from((dependency, key) for dependency in stage.get("dependencies", []))
    if not nx.is_directed_acyclic_graph(graph):
        raise PipelineError("Cannot export a pipeline graph with dependency cycles")
    reduced = nx.transitive_reduction(graph)
    counts = {}
    for stage in registry.values():
        name = stage["wrapper"].name
        counts[name] = counts.get(name, 0) + 1
    instances = {}
    nodes = []
    for key in nx.lexicographical_topological_sort(graph):
        stage = registry[key]
        name = stage["wrapper"].name
        instances[name] = instances.get(name, 0) + 1
        nodes.append({
            "id": key, "name": name,
            "label": name + (" [%d]" % instances[name] if counts[name] > 1 else ""),
            "requested": "required-index" in stage,
            "ephemeral": stage.get("ephemeral", False),
            # Names help explain conditional dependencies without exposing secrets/paths.
            "options": sorted(stage.get("required_config", {})),
            "group": ".".join(name.split(".")[:2]),
        })
    return {
        "title": config_name,
        "nodes": nodes,
        "edges": [{"source": a, "target": b, "redundant": not reduced.has_edge(a, b)}
                  for a, b in sorted(graph.edges())],
        "depth": nx.dag_longest_path_length(graph) if graph else 0,
    }


def export_graph(pipeline, output_path, config_name="pipeline"):
    """Configure stages and write a self-contained page; never validate or execute."""
    output = Path(output_path).expanduser().resolve()
    if output.suffix.lower() != ".html":
        raise PipelineError("Graph output must have an .html extension")
    data = build_graph(pipeline, config_name)
    assets = Path(__file__).with_name("graph_assets")
    # JSON lives in a script element, so HTML metacharacters must be escaped.
    payload = json.dumps(data, ensure_ascii=True).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    library = (assets / "dagre.min.js").read_text(encoding="utf-8")
    library = "\n".join(line for line in library.splitlines() if not line.startswith("//# sourceMappingURL="))
    document = (assets / "viewer.html").read_text(encoding="utf-8")
    document = document.replace("__SYNPP_LIBRARY__", library)
    document = document.replace("__SYNPP_LICENSE__", html.escape(
        (assets / "DAGRE-LICENSE.txt").read_text(encoding="utf-8")))
    document = document.replace("__SYNPP_DATA__", payload)
    # Write only the requested artifact, never the working directory or flowchart JSON.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = stream.name
            stream.write(document)
        os.replace(temporary, output)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    return str(output)
