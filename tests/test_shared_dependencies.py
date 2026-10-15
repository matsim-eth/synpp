"""Bounded traversal with cache/config compatibility against release v1.7.3."""
import json
from pathlib import Path

import networkx as nx
import pytest
import synpp.pipeline as pipeline


class Stage:
    def __init__(self, dependencies=(), options=()):
        self.dependencies = dependencies
        self.options = options

    def configure(self, context):
        for name, default, volatile in self.options:
            context.config(name, default, volatile=volatile)
        for name, config, alias, ephemeral in self.dependencies:
            context.stage(name, config=config, alias=alias, ephemeral=ephemeral)

    def execute(self, context):
        pytest.fail('Graph resolution must not execute stages')


def dependency(name, config=None, alias=None, ephemeral=False):
    return name, config or {}, alias, ephemeral


def resolve(monkeypatch, stages, definitions, config=None):
    def resolve_stage(descriptor, externals=None, aliases=None):
        name = (aliases or {}).get(descriptor, descriptor)
        return pipeline.StageInstance(stages[name], name, 'test-module-hash')
    monkeypatch.setattr(pipeline, 'resolve_stage', resolve_stage)
    return pipeline.process_stages(definitions, config or {})


def signature(registry):
    fields = ('config', 'required_config', 'volatile_config', 'dependencies', 'aliases', 'ephemeral', 'required-index')
    result = {key: {field: stage.get(field) for field in fields} for key, stage in registry.items()}
    return json.loads(json.dumps(result, default=lambda value: sorted(value)))


def diamond(depth):
    stages = {'leaf': Stage(options=[('input', 'data', False), ('threads', 4, True)])}
    root = 'leaf'
    for index in range(depth):
        left, right, join = f'left{index}', f'right{index}', f'root{index}'
        stages[left] = Stage([dependency(root)])
        stages[right] = Stage([dependency(root)])
        stages[join] = Stage([dependency(left), dependency(right)])
        root = join
    return stages, [{'descriptor': root, 'config': {}}]


def graph_cases():
    return {
        'diamond': diamond(3),
        'parameters': ({
            'leaf': Stage(options=[('rate', 1., False), ('threads', 4, True)]),
            'left': Stage([dependency('leaf', {'rate': 2.}, alias='custom', ephemeral=True)]),
            'right': Stage([dependency('leaf', {'rate': 3.})]),
            'root': Stage([dependency('right'), dependency('left')], options=[('seed', 5, False)]),
        }, [{'descriptor': 'root', 'config': {}}, {'descriptor': 'leaf', 'config': {'rate': 8.}}]),
        'unequal_depths': ({
            'a': Stage(options=[('a_value', 1, False)]),
            'b': Stage(options=[('b_value', 2, False)]),
            'middle': Stage([dependency('a')]),
            'root': Stage([dependency('a'), dependency('middle'), dependency('b')]),
            'isolated': Stage(),
        }, [{'descriptor': name, 'config': {}} for name in ('root', 'isolated')]),
    }


@pytest.mark.parametrize('case', ['diamond', 'parameters', 'unequal_depths'])
def test_release_cache_and_config_compatibility(monkeypatch, case):
    # Captured from unmodified v1.7.3. Includes hash keys, ordered dependencies,
    # explicit parameter overrides, aliases, volatile options and ephemeral flags.
    expected = json.loads(Path(__file__).with_name('fixtures').joinpath('shared_dependencies_v1_7_3.json').read_text())
    stages, definitions = graph_cases()[case]
    assert signature(resolve(monkeypatch, stages, definitions)) == expected[case]


def test_volatile_values_change_without_changing_cache_keys(monkeypatch):
    stages, definitions = graph_cases()['parameters']
    first = resolve(monkeypatch, stages, definitions, {'threads': 4})
    second = resolve(monkeypatch, stages, definitions, {'threads': 16})
    assert first.keys() == second.keys()
    for stage in second.values():
        if stage['wrapper'].name == 'leaf':
            assert stage['required_config']['threads'] == 16
        else:
            assert 'threads' not in stage['config']


def test_deep_shared_graph_visits_each_stage_once(monkeypatch):
    stages, definitions = diamond(28)
    sort, seen = nx.topological_sort, []
    def count_visits(graph):
        for key in sort(graph):
            seen.append(key)
            yield key
    monkeypatch.setattr(nx, 'topological_sort', count_visits)
    registry = resolve(monkeypatch, stages, definitions)
    assert len(registry) == len(stages)
    assert len(seen) == len(set(seen))
    assert len(seen) <= len(stages) + 1


def test_cycle_fails_instead_of_looping(monkeypatch):
    stages = {'a': Stage([dependency('b')]), 'b': Stage([dependency('a')])}
    with pytest.raises(pipeline.PipelineError, match='cycle'):
        resolve(monkeypatch, stages, [{'descriptor': 'a', 'config': {}}])
