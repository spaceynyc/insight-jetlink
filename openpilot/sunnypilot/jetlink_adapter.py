"""
Jetlink on this fork: the adapter it runs over, and the hooks that manager, modeld, hardwared,
selfdrived and the UI call. From jetlink's docs/porting.md, with zoompilot's sunnypilot overrides (MIT).

manager imports this and runs it as jetlinkd, the resident USB gadget owner, so the top level is the
standard library only. The hooks never raise, and answer as if the link were off when jetlink is
missing or broken.
"""
import functools
import os

API = 4  # the jetlink.openpilot API this adapter is written to
OWNER = 'jetlinkd'


@functools.cache
def _adapter_class():
  from jetlink.openpilot.stock import Stock

  class Adapter(Stock):
    # no KEYS.big_model or catalog: the big model is picked on the host
    IN_CONTROL_SERVICES = ('carState', 'carControl', 'carControlSP')

    def small_reset(self, small):
      # stock modeld here swaps each recurrent state with its next_ output every frame, so zero both of the pair
      if not all(hasattr(small, name) for name in ('input_queues', 'state_pairs', 'packed_input', 'outputs')):
        return super().small_reset(small)
      from jetlink.openpilot.warp import reset_queues
      queues = [q for name, next_name in small.state_pairs.items() for q in (small.input_queues[name], small.outputs[next_name])]
      return reset_queues(queues, (small.packed_input,), getattr(small, 'prev_desire', None))

    def model_constants(self):
      # modeld_v2 reads its own off the model
      from openpilot.sunnypilot.modeld_v2.constants import ModelConstants
      return ModelConstants

    def engaged(self, sm) -> bool:
      # selfdrived's enabled or mads.enabled. MADS counts while paused: it steers again on its own
      return bool(sm['carControl'].enabled or sm['carControlSP'].mads.enabled)

    def camera_clients(self):
      # lets jetlink warp a frame before camerad publishes it
      import time
      from msgq.visionipc import VisionIpcClient
      from openpilot.cereal.visionipc import VisionStreamType
      available = VisionIpcClient.available_streams('camerad', False)
      if not available:
        return None
      kinds = [VisionStreamType.VISION_STREAM_WIDE_ROAD]
      if VisionStreamType.VISION_STREAM_NARROW_ROAD in available:
        kinds.insert(0, VisionStreamType.VISION_STREAM_NARROW_ROAD)
      clients = [VisionIpcClient('camerad', kind, True) for kind in kinds]
      end = time.monotonic() + 5.0
      for client in clients:
        while not client.connect(False):
          if time.monotonic() > end:
            return None
          time.sleep(0.05)
      return clients[0], clients[-1]

  return Adapter


def adapter():
  return _adapter_class()()


def owner_config():
  return _adapter_class().owner_config()


def main() -> None:
  _adapter_class().main()


def _link_mode() -> int:
  """JetlinkLink: 0 off, 1 USB, 2 iPhone, 3 Wi-Fi (testing). Read as a file, so it works with no jetlink at all."""
  prefix = os.environ.get('OPENPILOT_PREFIX', '')
  root = os.environ.get('PARAMS_ROOT') or ('/data/params' if os.path.isfile('/AGNOS') else os.path.expanduser(f'~/.comma{prefix}/params'))
  try:
    with open(os.path.join(root, prefix or 'd', 'JetlinkLink')) as f:
      mode = int(f.read())
  except (OSError, ValueError):
    return 0
  return mode if 0 <= mode <= 3 else 0


def link_on() -> bool:
  return _link_mode() != 0


def link_holds_port() -> bool:
  """A cable on the USB-C port is then the host's, not a chestnut still enumerating."""
  return _link_mode() in (1, 2)


def _cloudlog():
  from openpilot.common.swaglog import cloudlog
  return cloudlog


class _NoJetlink:
  """The hooks with no usable jetlink checkout: the link off on every one."""
  def __init__(self, why: str): self._why = why
  def should_run(self, started, params, CP): return False
  def status(self): return None
  def reason(self): return self._why if link_on() else None
  def prepare(self, chestnut): return False
  def attach(self, model, small, cam_w, cam_h): return model
  def handed_over(self, model): return False
  def shutdown_step(self, should_shutdown, reason=''): return should_shutdown
  def runtime(self): return None
  def swap_events(self, tick_s): return None


@functools.cache
def hooks():
  """What every hook line calls, one per process. Never raises."""
  try:
    from jetlink.openpilot.hooks import Hooks
    return Hooks(API, adapter, link_on=link_on, log=_cloudlog)
  except Exception as e:
    return _NoJetlink(f"jetlink cannot be used: {e}")


def should_run(started, params, CP) -> bool:
  return hooks().should_run(started, params, CP)
