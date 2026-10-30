import importlib
import json
import sys

import pytest
import synpp
from synpp.general import PipelineError


@pytest.fixture
def chain(tmp_path, monkeypatch):
    package = tmp_path / 'debug_chain'
    package.mkdir()
    (package / '__init__.py').write_text('events = []\n')
    sources = {
        'a': '''def configure(context):
    context.config("value", 1)
def execute(context):
    events.append("a")
    context.set_info("value", context.config("value"))
    with open(context.path() + "/value.txt", "w") as stream:
        stream.write(str(context.config("value")))
    return context.config("value")
''',
        'b': '''def configure(context):
    context.stage("debug_chain.a")
def execute(context):
    events.append("b")
    with open(context.path("debug_chain.a") + "/value.txt") as stream:
        assert int(stream.read()) == context.stage("debug_chain.a")
    assert context.get_info("debug_chain.a", "value") == context.stage("debug_chain.a")
    return context.stage("debug_chain.a") + 1
''',
        'c': '''def configure(context):
    context.stage("debug_chain.b")
def execute(context):
    events.append("c")
    return context.stage("debug_chain.b") + 1
''',
        'd': '''def configure(context):
    context.stage("debug_chain.c")
def execute(context):
    events.append("d")
    return context.stage("debug_chain.c") + 1
''',
        'unused': '''def configure(context): pass
def execute(context): raise AssertionError("unused upstream executed")
''',
    }
    for name, source in sources.items():
        (package / (name + '.py')).write_text('from debug_chain import events\n' + source)
    monkeypatch.syspath_prepend(str(tmp_path))
    modules = {name: importlib.import_module('debug_chain.' + name) for name in sources}
    events = importlib.import_module('debug_chain').events
    working = tmp_path / 'cache'
    working.mkdir()

    def run(names, **kwargs):
        return synpp.run([{'descriptor': 'debug_chain.' + name} for name in names],
                         working_directory=str(working), verbose=True, **kwargs)

    run(['d'])
    events.clear()
    yield run, events, modules, working
    for name in list(sys.modules):
        if name == 'debug_chain' or name.startswith('debug_chain.'):
            del sys.modules[name]


def fail_validation(context):
    raise AssertionError('debug mode must not validate stages')


def test_debug_only_requested_and_connecting_paths(chain, monkeypatch):
    run, events, modules, working = chain
    for module in modules.values():
        monkeypatch.setattr(module, 'validate', fail_validation, raising=False)
    result = run(['d', 'b'], debug=True)
    assert events == ['b', 'c', 'd']
    assert result['results'] == [4, 2]
    assert len(result['stale']) == 3


def test_debug_stops_at_cached_boundary(chain, monkeypatch):
    run, events, modules, working = chain
    # A has a newly added upstream stage with no cache. Neither is needed by C/D.
    monkeypatch.setattr(modules['a'], 'configure', lambda context: context.stage('debug_chain.unused'))
    for file in working.glob('debug_chain.a*'):
        if file.is_file():
            file.unlink()
    result = run(['c', 'd'], debug=True)
    assert events == ['c', 'd']
    assert result['results'] == [3, 4]


def test_debug_single_stage_does_not_run_descendants(chain):
    run, events, modules, working = chain
    assert run(['b'], debug=True)['results'] == [2]
    assert events == ['b']


def test_debug_missing_cache_fails_before_execution(chain):
    run, events, modules, working = chain
    for file in working.glob('debug_chain.b*.p'):
        file.unlink()
    before = (working / 'pipeline.json').read_bytes()
    with pytest.raises(PipelineError, match='missing cache for reused stage debug_chain.b'):
        run(['c', 'd'], debug=True)
    assert events == []
    assert (working / 'pipeline.json').read_bytes() == before


def test_debug_fallback_cache_paths_results_and_info(chain):
    run, events, modules, working = chain
    old_metadata = json.loads((working / 'pipeline.json').read_text())
    result = run(['b', 'd'], config={'value': 99}, debug=True)
    assert result['results'] == [2, 4]
    assert events == ['b', 'c', 'd']
    metadata = json.loads((working / 'pipeline.json').read_text())
    old_a = next(key for key in old_metadata if key.startswith('debug_chain.a__'))
    assert metadata[old_a] == old_metadata[old_a]
    b = next(value for key, value in metadata.items()
             if key.startswith('debug_chain.b__') and value.get('debug'))
    assert set(b['dependencies']) == {old_a}


def test_debug_fallback_selects_newest_complete_cache(chain, caplog):
    run, events, modules, working = chain
    run(['d'], config={'value': 7})
    events.clear()
    meta = json.loads((working / 'pipeline.json').read_text())
    for key, value in meta.items():
        if key.startswith('debug_chain.a__'):
            value['updated'] = value['config']['value']
    (working / 'pipeline.json').write_text(json.dumps(meta))
    # Incomplete candidates must not qualify.
    (working / 'debug_chain.a__incomplete.p').write_bytes(b'incomplete')
    assert run(['b'], config={'value': 99}, debug=True)['results'] == [8]
    assert 'reusing fallback cache' in caplog.text


def test_debug_cache_without_metadata(chain):
    run, events, modules, working = chain
    (working / 'pipeline.json').unlink()
    assert run(['d'], debug=True)['results'] == [4]
    assert events == ['d']


def test_debug_outputs_are_rebuilt_by_normal_run(chain):
    run, events, modules, working = chain
    run(['c', 'd'], debug=True)
    events.clear()
    run(['d'], debug=False)
    assert events == ['c', 'd']
    meta = json.loads((working / 'pipeline.json').read_text())
    assert all(not item.get('debug') for item in meta.values())


def test_false_matches_default(chain):
    run, events, modules, working = chain
    default = run(['d'])
    events.clear()
    explicit = run(['d'], debug=False)
    assert events == ['d']
    assert explicit['results'] == default['results']
    assert explicit['stale'] == default['stale']


def test_debug_yaml_and_single_api(chain, tmp_path):
    run, events, modules, working = chain
    config = tmp_path / 'config.yml'
    config.write_text('working_directory: %s\ndebug: true\nrun: [debug_chain.d]\n' % working)
    pipeline = synpp.Synpp.build_from_yml(str(config))
    assert pipeline.debug is True
    assert pipeline.run_pipeline() == [4]
    assert events == ['d']
    events.clear()
    assert pipeline.run_single('debug_chain.c') == 3
    assert events == ['c']
    config.write_text('debug: "false"\nrun: [debug_chain.d]\n')
    with pytest.raises(PipelineError, match='YAML boolean'):
        synpp.Synpp.build_from_yml(str(config))


def test_debug_requires_disk_cache(chain):
    with pytest.raises(PipelineError, match='existing working directory'):
        synpp.run([{'descriptor': 'debug_chain.d'}], debug=True)


def test_debug_all_connecting_branches_and_cached_side_input(chain, monkeypatch):
    run, events, modules, working = chain

    def configure_d(context):
        context.stage('debug_chain.c')
        context.stage('debug_chain.b')
        context.stage('debug_chain.a')

    def execute_d(context):
        events.append('d')
        return (context.stage('debug_chain.c') + context.stage('debug_chain.b')
                + context.stage('debug_chain.a'))

    monkeypatch.setattr(modules['d'], 'configure', configure_d)
    monkeypatch.setattr(modules['d'], 'execute', execute_d)
    # B has paths both directly to D and through C. A is a shared cached input.
    result = run(['d', 'b'], debug=True)
    assert events == ['b', 'c', 'd']
    assert result['results'] == [6, 2]


def test_debug_dryrun_does_not_require_or_modify_caches(chain):
    run, events, modules, working = chain
    before = (working / 'pipeline.json').read_bytes()
    graph = synpp.run([{'descriptor': 'debug_chain.d'}], debug=True, dryrun=True)
    assert len(graph['nodes']) == 4
    assert events == []
    assert (working / 'pipeline.json').read_bytes() == before


def test_debug_failure_removes_previous_result(chain, monkeypatch):
    run, events, modules, working = chain

    def fail(context):
        raise RuntimeError('stage failed')

    monkeypatch.setattr(modules['d'], 'execute', fail)
    with pytest.raises(RuntimeError, match='stage failed'):
        run(['d'], debug=True)
    assert not list(working.glob('debug_chain.d*.p'))
    meta = json.loads((working / 'pipeline.json').read_text())
    assert not any(key.startswith('debug_chain.d') for key in meta)


def test_debug_alias_dependency_uses_fallback(chain, monkeypatch):
    run, events, modules, working = chain

    def configure_b(context):
        context.stage('debug_chain.a', alias='input')

    def execute_b(context):
        events.append('b')
        with open(context.path('input') + '/value.txt') as stream:
            assert int(stream.read()) == context.stage('input')
        return context.stage('input') + context.get_info('input', 'value')

    monkeypatch.setattr(modules['b'], 'configure', configure_b)
    monkeypatch.setattr(modules['b'], 'execute', execute_b)
    assert run(['b'], config={'value': 99}, debug=True)['results'] == [2]
    assert events == ['b']
