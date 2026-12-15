"""Manual positioning. No RTSP stream, external services, hardware or secrets."""
from __future__ import annotations

import http.client
import threading
import xml.etree.ElementTree as ET

import pytest


class Camera:
    """Synthetic ONVIF endpoint. The PTZ controller and the HTTP request parser are real."""
    host = "192.168.55.8"
    zoom = False
    home = True
    minimum = "PT0.05S"
    fail = None
    moving = False
    axes = []

    def __init__(self):
        self.axes = []
        self.calls = []

    def call(self, path, action, data):
        self.calls.append(action)
        if action == self.fail:
            raise OSError("a device error that must stay private")
        profile = '<Profiles token="camera-1"><PTZConfiguration token="c"><NodeToken>n</NodeToken></PTZConfiguration></Profiles>'
        bounds = "<Min>-1</Min><Max>1</Max>"
        def space(name, axis):
            return (f"<Continuous{name}VelocitySpace><URI>http://www.onvif.org/ver10/tptz/{axis}/"
                    f"VelocityGenericSpace</URI><XRange>{bounds}</XRange>"
                    + (f"<YRange>{bounds}</YRange>" if name == "PanTilt" else "")
                    + f"</Continuous{name}VelocitySpace>")
        spaces = space("PanTilt","PanTiltSpaces") + (space("Zoom","ZoomSpaces") if self.zoom else "")
        replies = {
            "GetCapabilities": f"<Capabilities><Media><XAddr>http://{self.host}/media</XAddr></Media>"
                               f"<PTZ><XAddr>http://{self.host}/ptz</XAddr></PTZ></Capabilities>",
            "GetProfiles": profile,
            "GetNode": f"<PTZNode><HomeSupported>{str(self.home).lower()}</HomeSupported></PTZNode>",
            "GetConfigurationOptions": f"<PTZConfigurationOptions><Spaces>{spaces}</Spaces>"
                                       f"<PTZTimeout><Min>{self.minimum}</Min><Max>PT3S</Max></PTZTimeout>"
                                       "</PTZConfigurationOptions>",
            "GetStatus": "<PTZStatus><MoveStatus><PanTilt>IDLE</PanTilt><Zoom>IDLE</Zoom></MoveStatus></PTZStatus>",
        }
        if action == "ContinuousMove":
            self.moving = True
            self.axes.append(data)
        elif action == "Stop":
            self.moving = False
        return ET.fromstring(f"<{action}Response>" + replies.get(action, "") + f"</{action}Response>")


def module():
    import importlib.util
    assert importlib.util.find_spec("sentinel.ptz"), "Manual PTZ is missing"
    from sentinel import ptz
    return ptz


def setup(tmp_path, camera):
    ptz = module()
    return ptz.Controller(ptz.discover(camera, "http://192.168.55.8/onvif/device_service"), tmp_path)


def test_no_move_on_discovery_and_unsupported_controls_stay_unavailable(tmp_path):
    camera = Camera()
    camera.home = False
    control = setup(tmp_path, camera)
    assert set(control.actions) == {"left", "right", "up", "down", "stop"}
    for action in ("zoom_in", "home", "left", "follow"):
        with pytest.raises(module().Refused):
            control.command(action)
    assert not camera.moving and not camera.axes and not control.pending


def test_archive_has_real_manual_controls_and_separates_monitoring(tmp_path):
    import runpy
    from pathlib import Path
    source = Path(__file__).resolve().parents[2]
    builder = runpy.run_path(str(source / "packaging/build_archive.py"))
    name, parts = builder["package_members"](10, worktree=True)
    assert parts["app/src/sentinel/ptz.py"] == (source/"src/sentinel/ptz.py").read_bytes()
    assert name.removesuffix("-worktree").encode() in parts["QUICKSTART.md"]


def test_no_remote_or_credential_bearing_onvif_urls():
    ptz = module()
    for address in ("https://127.0.0.1/device", "http://10.0.0.2/a?u=abc", "file:///tmp/test",
                    "http://name:password@10.0.0.2/s", "http://169.254.169.254/x", "http://example.org/"):
        with pytest.raises(ptz.Refused):
            ptz.endpoint(address)


def test_no_network_target_from_a_camera_response_and_no_unbounded_moves(tmp_path):
    ptz = module()
    camera = Camera()
    camera.host = "192.168.55.9"
    with pytest.raises(ptz.Refused):
        setup(tmp_path, camera)
    assert camera.calls == ["GetCapabilities"]
    camera = Camera()
    camera.minimum = "PT2S"
    control = setup(tmp_path, camera)
    assert "left" not in control.actions


def test_pan_and_zoom_end_in_stop_and_require_view_confirmation_across_restarts(tmp_path):
    camera = Camera()
    camera.zoom = True
    control = setup(tmp_path, camera)
    control.command("stop")
    control.command("left")
    assert not camera.moving and control.pending
    assert float(camera.axes[0].find(".//{*}PanTilt").get("x")) < 0
    assert camera.axes[0].findtext(".//{*}Timeout") == "PT0.4S"
    other = setup(tmp_path, camera)
    assert other.pending
    other.command("stop")
    other.command("zoom_in")
    assert float(camera.axes[-1].find(".//{*}Zoom").get("x")) > 0
    assert not camera.moving and other.pending
    restarted = setup(tmp_path, camera)
    restarted.command("stop")
    restarted.command("home")
    assert "GotoHomePosition" in camera.calls and restarted.pending
    with pytest.raises(module().Refused):
        restarted.confirm("yes")
    restarted.confirm("ALIGNED")
    assert not restarted.pending


def test_move_timeout_attempts_stop_and_failed_stop_blocks_more_motion(tmp_path):
    camera = Camera()
    control = setup(tmp_path, camera)
    control.command("stop")
    camera.fail = "ContinuousMove"
    with pytest.raises(module().Refused):
        control.command("right")
    assert camera.calls[-1] == "Stop" and control.pending
    camera.fail = "Stop"
    with pytest.raises(module().Refused):
        control.command("stop")
    camera.fail = None
    with pytest.raises(module().Refused):
        control.command("left")
    assert not camera.moving


def test_http_controls_require_this_origin_and_operator_key(tmp_path):
    camera = Camera()
    control = setup(tmp_path, camera)
    ptz = module()
    with ptz.panel(control, "local-session", port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            origin = "http://127.0.0.1:" + str(server.server_port)
            def request(method, action, source=origin, key="local-session"):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                connection.request(method, action, headers={"Authorization": "Bearer "+key, "Origin": source})
                res = connection.getresponse()
                data = res.read()
                connection.close()
                return res.status, data
            status, body = request("GET", "/")
            assert status == 200 and b"left" in body and b"zoom_in" not in body
            assert b"local-session" not in body and b"192.168.55.8" not in body
            assert request("POST", "/left", key="other")[0] == 403
            assert request("POST", "/left", source="http://elsewhere")[0] == 403
            assert request("POST", "/follow")[0] == 400
            assert not camera.axes
            assert request("POST", "/stop")[0] == 200
            assert request("POST", "/up")[0] == 200
            assert not camera.moving and control.pending
        finally:
            server.shutdown()
            thread.join(2)
