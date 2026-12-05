import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import synpp
from synpp.graph import build_graph, export_graph
from synpp.general import PipelineError


def test_parameterized_instances_are_preserved_without_execution(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Graph export must not execute or validate stages')
    monkeypatch.setattr(synpp.StageInstance, 'execute', forbidden)
    monkeypatch.setattr(synpp.StageInstance, 'validate', forbidden)
    pipeline = synpp.Synpp(config={}, working_directory=str(tmp_path / 'absent'),
                          definitions=[{'descriptor': 'tests.fixtures.downstream.chain_d'}])
    data = build_graph(pipeline)
    assert len(data['nodes']) == 7
    assert len({n['id'] for n in data['nodes']}) == 7
    assert sum(n['requested'] for n in data['nodes']) == 1
    assert not (tmp_path / 'absent').exists()


def test_graph_reduction_keeps_all_real_edges(monkeypatch):
    registry = {key: {'wrapper': SimpleNamespace(name=key), 'dependencies': deps}
                for key, deps in [('a', []), ('b', ['a']), ('c', ['a', 'b'])]}
    monkeypatch.setattr('synpp.pipeline.process_stages', lambda *args: registry)
    data = build_graph(synpp.Synpp(config={}, definitions=[]))
    assert len(data['edges']) == 3
    assert [e for e in data['edges'] if e['redundant']] == [
        {'source': 'a', 'target': 'c', 'redundant': True}]
    assert data['depth'] == 2


def test_cli_export_is_offline_safe_and_beside_config(tmp_path):
    config = tmp_path / 'example.yml'
    config.write_text('run: [tests.fixtures.devalidation.C]\nconfig:\n  a: PRIVATE_VALUE\n'
                      'working_directory: /does/not/exist\nflowchart_path: /also/missing/file.json\n')
    result = synpp.run_from_cmd([str(config), '--graph'])
    output = config.with_suffix('.graph.html')
    assert result == str(output)
    text = output.read_text()
    assert 'PRIVATE_VALUE' not in text
    assert '<script src=' not in text
    assert '__SYNPP_' not in text
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', text).group(1))
    assert payload['title'] == config.name
    assert len(payload['nodes']) == 4
    assert 'config' not in payload['nodes'][0]
    assert list(tmp_path.iterdir()) == [config, output]


def test_cli_stage_selection_and_conditional_overrides(tmp_path):
    (tmp_path / 'conditional_graph.py').write_text('''def configure(context):
    if context.config("extra", False):
        context.stage("tests.fixtures.devalidation.A2")
def execute(context):
    raise RuntimeError("must never run")
''')
    import sys
    sys.path.insert(0, str(tmp_path))
    try:
        config = tmp_path / 'config.yml'
        config.write_text('run: [tests.fixtures.devalidation.C]\n')
        off = synpp.run_from_cmd([str(config), '--graph', '--run', 'conditional_graph'])
        original = Path(off).read_text()
        on = synpp.run_from_cmd([str(config), '--graph-output', str(tmp_path / 'on.html'),
                                 '--run', 'conditional_graph', '--config:json', 'extra', 'true'])
        assert 'tests.fixtures.devalidation.A2' not in original
        assert 'tests.fixtures.devalidation.A2' in Path(on).read_text()
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop('conditional_graph', None)


def test_export_escapes_script_endings(tmp_path):
    pipeline = synpp.Synpp(config={}, definitions=[])
    path = export_graph(pipeline, tmp_path / 'empty.html', '</script><script>alert(1)</script>')
    document = Path(path).read_text()
    assert '</script><script>alert(1)</script>' not in document
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', document).group(1))
    assert payload['nodes'] == []
    assert payload['title'] == '</script><script>alert(1)</script>'


def test_graph_rejects_cycle():
    with pytest.raises(PipelineError, match='cycle'):
        build_graph(synpp.Synpp(config={}, definitions=[{'descriptor': 'tests.fixtures.cycle_stage_a'}]))


@pytest.mark.parametrize('args', [['--graph-output'], ['--graph-output', '--graph'],
                                  ['--graph-output', 'config.yml']])
def test_invalid_output_does_not_overwrite_config(tmp_path, args):
    config = tmp_path / 'config.yml'
    config.write_text('run: []\n')
    before = config.read_bytes()
    with pytest.raises(PipelineError):
        synpp.run_from_cmd([str(config)] + args)
    assert config.read_bytes() == before
