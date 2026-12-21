"""The checks jetlink publishes for a fork (jetlink/openpilot/testing.py), and this fork's own seams."""
from pathlib import Path

import numpy as np
import pytest

from openpilot.cereal import custom, log, messaging
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.sunnypilot import jetlink_adapter

testing = pytest.importorskip('jetlink.openpilot.testing')

HOOKS = ('should_run', 'status', 'reason', 'prepare', 'attach', 'handed_over', 'shutdown_step', 'runtime', 'swap_events')


@pytest.fixture(autouse=True)
def own_params(tmp_path, monkeypatch):
  (tmp_path / 'd').mkdir()
  monkeypatch.setenv('PARAMS_ROOT', str(tmp_path))
  monkeypatch.delenv('OPENPILOT_PREFIX', raising=False)
  return tmp_path / 'd'


def test_adapter():
  assert testing.check_adapter(jetlink_adapter, heavy=('openpilot.common.params', 'openpilot.common.swaglog', 'openpilot.cereal')) == []


@pytest.mark.parametrize('modeld', ['openpilot/selfdrive/modeld/modeld.py', 'openpilot/sunnypilot/modeld_v2/modeld.py'])
def test_modeld_seam(modeld):
  assert testing.check_seam(Path(BASEDIR) / modeld) == []


def test_fallback():
  assert testing.check_fallback(jetlink_adapter._NoJetlink('missing'), HOOKS, link_on=jetlink_adapter.link_on) == []


@pytest.mark.parametrize('value, on, port', [(None, False, False), ('0', False, False), ('1', True, True), ('2', True, True),
                                             ('3', True, False), ('9', False, False), ('x', False, False)])
def test_link_setting(own_params, value, on, port):
  if value is not None:
    (own_params / 'JetlinkLink').write_text(value)
  assert (jetlink_adapter.link_on(), jetlink_adapter.link_holds_port()) == (on, port)


def test_link_off_leaves_modeld_alone():
  assert not jetlink_adapter.hooks().prepare(False)
  assert not jetlink_adapter.should_run(False, None, None)


def test_param_keys_registered():
  known = {k.decode() if isinstance(k, bytes) else k for k in Params().all_keys()}
  assert {'JetlinkLink', 'JetlinkProgress', 'JetlinkSpec', 'JetlinkChargePhone', 'JetlinkFetch', 'Offroad_JetlinkUnavailable'} <= known


def test_events_have_alerts():
  from openpilot.sunnypilot.selfdrive.selfdrived.events import EVENTS_SP
  names = custom.OnroadEventSP.EventName
  assert names.bigModelAvailable in EVENTS_SP and names.bigModelLinkLost in EVENTS_SP


def test_big_model_action_takes_modeld_v2_call():
  # modeld_v2 calls the big model's action function with its own blendful and Insight arguments
  action_from = jetlink_adapter.adapter().action_function()
  out = {'action': np.array([[0.4, 0.5]], dtype=np.float32)}
  prev = log.ModelDataV2.Action()
  kwargs = {'turn_signal_active': False, 'atm_angle_mode': True, 'insight': True}
  plain = action_from(out, prev, 0.3, 0.4, 20., None, **kwargs)
  nudged = action_from(out, prev, 0.3, 0.4, 20., lambda k: 0.001, **kwargs)
  assert nudged.desiredCurvature > plain.desiredCurvature > 0.


@pytest.mark.parametrize('enabled, mads, want', [(False, False, False), (True, False, True), (False, True, True)])
def test_engaged_reads_real_messages(enabled, mads, want):
  sm = {name: getattr(messaging.new_message(name), name) for name in ('carState', 'carControl', 'carControlSP')}
  sm['carControl'].enabled = enabled
  sm['carControlSP'].mads.enabled = mads
  assert jetlink_adapter.adapter().engaged(sm) is want


def test_runtime_has_the_state_selfdrived_reads(own_params):
  # selfdrived falls back to 'none' for no state, which would hide a renamed field
  from jetlink.openpilot.status import Runtime
  assert 'state' in Runtime._fields


def test_ui_reads_status_with_the_link_off():
  from openpilot.selfdrive.ui.ui_state import ChestnutState
  status = jetlink_adapter.hooks().status()
  assert status.enabled is False and status.running is None
  assert ChestnutState(status.icon(False, False, False, 'none'))
