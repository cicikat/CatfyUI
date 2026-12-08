"""Workflow startup checks without starting engines or touching user data."""
import sys
from pathlib import Path
from unittest.mock import patch, Mock
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server

@pytest.fixture(autouse=True)
def isolated():
    old=dict(server.preparation)
    server.preparation.update(status='idle',workflow='',message='')
    with patch.object(server,'resource_busy',return_value=''), patch.object(server,'active',{}):
        yield
    server.preparation.clear();server.preparation.update(old)

def run_inline(**kw):
    return Mock(start=kw['target'])

def test_unknown_rejected():
    with pytest.raises(ValueError):server.prepare_engine('unknown')

def test_repeated_click_does_not_launch_twice():
    server.preparation['status']='running'
    with patch.object(server.threading,'Thread') as thread:
        assert server.prepare_engine('wan22')['status']=='running'
        thread.assert_not_called()

def test_wan_starts_real_adapter_path():
    with patch.object(server,'workflows',return_value=[dict(id='wan22',ready=True)]), patch.object(server,'initialize_templates'), patch.object(server,'start_comfy') as start, patch.object(server.threading,'Thread',side_effect=run_inline):
        assert server.prepare_engine('wan22')['status']=='ready'
        start.assert_called_once()

def test_failure_reported_and_retry_allowed():
    with patch.object(server,'workflows',return_value=[dict(id='wan22',ready=False,detail='missing model')]), patch.object(server,'initialize_templates'), patch.object(server.threading,'Thread',side_effect=run_inline):
        assert server.prepare_engine('wan22')['status']=='error'
        assert server.preparation['message']=='missing model'
    with patch.object(server,'workflows',return_value=[dict(id='wan22',ready=True)]), patch.object(server,'initialize_templates'), patch.object(server,'start_comfy'), patch.object(server.threading,'Thread',side_effect=run_inline):
        assert server.prepare_engine('wan22')['status']=='ready'

def test_existing_comfy_is_reused():
    with patch.object(server,'req',return_value={}), patch.object(server.subprocess,'Popen') as popen:
        server.start_comfy()
        popen.assert_not_called()
