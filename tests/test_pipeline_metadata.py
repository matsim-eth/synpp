"""Optional output destinations are run metadata, not stage dependencies."""

import pytest
import synpp
from synpp.pipeline import PipelineError


class MetadataStage:
    def execute(self, context):
        with pytest.raises(PipelineError):
            context.config('output_path')
        return dict(context.pipeline_config)


@pytest.mark.parametrize('config', [{}, {'output_path': '/outputs'}, {'output_id': 'scenario'},
                                    {'output_path': '/outputs', 'output_id': 'scenario'},
                                    {'output_path': None, 'output_id': '', 'processes': 2, 'progress_interval': 1.}])
def test_optional_output_metadata(config):
    result = synpp.run([{'descriptor': MetadataStage()}], config=config)[0]
    assert result == config


def test_output_metadata_does_not_invalidate_stage_cache(tmp_path):
    definitions = [{'descriptor': MetadataStage()}]
    first = synpp.run(definitions, config={'output_path': '/first'},
                      working_directory=str(tmp_path), rerun_required=False, verbose=True)
    second = synpp.run(definitions, config={'output_path': '/second', 'output_id': 'changed'},
                       working_directory=str(tmp_path), rerun_required=False, verbose=True)
    assert first['stale']
    assert not second['stale']
    assert second['results'] == first['results']
