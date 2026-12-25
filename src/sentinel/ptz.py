"""Operator-only, single-camera ONVIF positioning. No tracker, gallery or inference runs in this mode.

Protocol reference: https://www.onvif.org/specs/srv/ptz/ONVIF-PTZ-Service-Spec.pdf
Only timed, generic continuous velocities are used. Stop is also sent explicitly.
"""
from __future__ import annotations

import base64
import datetime as dt
import getpass
import hashlib
import http.client
import ipaddress
import math
import os
import re
import secrets
import signal
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class Refused(Exception):
    """Only fixed, operator-safe reasons cross a device or HTTP boundary."""


SOAP = "http://www.w3.org/2003/05/soap-envelope"
WS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
SECURITY = WS + "wssecurity-secext-1.0.xsd"
UTILITY = WS + "wssecurity-utility-1.0.xsd"
TYPES = "http://www.onvif.org/ver10/schema"
DEVICE = "http://www.onvif.org/ver10/device/wsdl"
MEDIA = "http://www.onvif.org/ver10/media/wsdl"
PTZ = "http://www.onvif.org/ver20/ptz/wsdl"
MAX_REPLY = 512 * 1024
PENDING = "ptz-position-pending"
LAN = tuple(ipaddress.ip_network(v) for v in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def endpoint(url: str):
    """No discovery scan, redirects, proxies, userinfo, arbitrary hosts or local file URLs."""
    try:
        parsed = urlsplit(url)
        address = ipaddress.IPv4Address(parsed.hostname or "")
        if (any(address in network for network in LAN) and parsed.scheme in ("https", "http")
                and parsed.username is None and parsed.password is None and parsed.port != 0
                and parsed.path.startswith("/") and not parsed.path.startswith("//")
                and not parsed.query and not parsed.fragment and not any(c.isspace() for c in url)):
            return parsed
    except (TypeError, ValueError):
        pass
    raise Refused("Enter a local IPv4 device service URL without credentials or query parameters.")


def child(parent, namespace, name, value=None, **attrs):
    node = ET.SubElement(parent, "{" + namespace + "}" + name, attrs)
    node.text = value
    return node


def request(action, ns=PTZ, **fields):
    node = ET.Element("{" + ns + "}" + action)
    for name, value in fields.items():
        child(node, ns, name, value)
    return node


class Device:
    def __init__(self, url: str, username: str, password: str):
        self.base = endpoint(url)
        self._credentials = (username, password)

    def call(self, path, action, data):
        username, password = self._credentials
        nonce = secrets.token_bytes(20)
        created = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = hashlib.sha1(nonce + created.encode() + password.encode()).digest()  # ONVIF UsernameToken
        envelope = ET.Element("{" + SOAP + "}Envelope")
        header = child(envelope, SOAP, "Header")
        token = child(child(header, SECURITY, "Security"), SECURITY, "UsernameToken")
        child(token, SECURITY, "Username", username)
        child(token, SECURITY, "Password", base64.b64encode(digest).decode(),
              Type=WS+"username-token-profile-1.0#PasswordDigest")
        child(token, SECURITY, "Nonce", base64.b64encode(nonce).decode(),
              EncodingType=WS+"soap-message-security-1.0#Base64Binary")
        child(token, UTILITY, "Created", created)
        child(envelope, SOAP, "Body").append(data)
        ns = data.tag[1:].split("}")[0]
        transport = http.client.HTTPSConnection if self.base.scheme == "https" else http.client.HTTPConnection
        conn = transport(self.base.hostname, self.base.port, timeout=2)
        try:
            conn.request("POST", path, ET.tostring(envelope, encoding="utf-8"),
                         {"Content-Type": f'application/soap+xml; charset=utf-8; action="{ns}/{action}"'})
            reply = conn.getresponse()
            raw = reply.read(MAX_REPLY + 1)
            if (reply.status != 200 or len(raw) > MAX_REPLY or b"<!" in raw or b"\x00" in raw):
                raise Refused("Camera rejected the request or returned an invalid reply.")
            root = ET.fromstring(raw.decode("utf-8"))
            response = root.find(f"{{{SOAP}}}Body/{{{ns}}}{action}Response")
            if response is None:
                raise Refused("Camera did not acknowledge the requested operation.")
            return response
        except (ValueError, OSError, ET.ParseError, http.client.HTTPException):
            raise Refused("No valid camera response. Check the device and connection.") from None
        finally:
            conn.close()


def seconds(value: str):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value)
    if m and any(m.groups()):
        h, minutes, sec = (float(v or 0) for v in m.groups())
        return h * 3600 + minutes * 60 + sec
    return math.nan


def axis(space, name):
    try:
        low, high = [float(space.findtext("{*}"+name+"/{*}"+tag, "")) for tag in ("Min", "Max")]
    except ValueError:
        return (0.0, 0.0)
    if not (math.isfinite(low) and math.isfinite(high) and low <= 0 <= high):
        return (0.0, 0.0)
    return max(-0.30, low), min(0.30, high)


@dataclass(frozen=True)
class Profile:
    device: Device
    path: str
    token: str
    moves: dict[str, tuple[str, dict[str, str]]]
    timeout: float
    home: bool

    def send(self, name, **fields):
        return self.device.call(self.path, name, request(name, ProfileToken=self.token, **fields))


def discover(device, url: str) -> Profile:
    base = endpoint(url)
    info = device.call(base.path, "GetCapabilities", request("GetCapabilities", DEVICE, Category="All"))

    def service(name):
        target = endpoint(info.findtext(".//{*}"+name+"/{*}XAddr", ""))
        if (target.scheme, target.hostname, target.port or (443 if target.scheme == "https" else 80)) != (
                base.scheme, base.hostname, base.port or (443 if base.scheme == "https" else 80)):
            raise Refused("The camera advertised a different service address. No request sent there.")
        return target.path

    media, ptz = service("Media"), service("PTZ")
    profiles = device.call(media, "GetProfiles", request("GetProfiles", MEDIA))
    for p in profiles.findall("{*}Profiles"):
        config = p.find("{*}PTZConfiguration")
        if config is not None and p.get("token") and config.get("token") and config.findtext("{*}NodeToken"):
            break
    else:
        raise Refused("This camera reports no compatible PTZ profile.")
    node = device.call(ptz, "GetNode", request("GetNode", NodeToken=config.findtext("{*}NodeToken")))
    opts = device.call(ptz, "GetConfigurationOptions",
                       request("GetConfigurationOptions", ConfigurationToken=config.get("token")))
    low = seconds(opts.findtext(".//{*}PTZTimeout/{*}Min", ""))
    high = seconds(opts.findtext(".//{*}PTZTimeout/{*}Max", ""))
    moves = {}
    timeout = 0.0
    if 0 <= low <= high and low <= 1 and high >= 0.1:
        timeout = min(max(low, 0.4), high)
        for kind, axes in (("PanTilt", (("left", "right"), ("down", "up"))), ("Zoom", (("zoom_out", "zoom_in"),))):
            uri = f"http://www.onvif.org/ver10/tptz/{kind}Spaces/VelocityGenericSpace"
            for space in opts.findall(".//{*}Continuous"+kind+"VelocitySpace"):
                if space.findtext("{*}URI") != uri:
                    continue
                for coord, pair in zip("xy", axes):
                    for verb, speed in zip(pair, axis(space, coord.upper()+"Range")):
                        if speed:
                            attrs = {"space":uri, "x":"0"}
                            if kind == "PanTilt":
                                attrs["y"] = "0"
                            attrs[coord] = str(speed)
                            moves[verb] = (kind, attrs)
    home = node.findtext(".//{*}HomeSupported", "").strip().lower() in ("1", "true")
    return Profile(device, ptz, p.attrib["token"], moves, timeout, home)


class Controller:
    def __init__(self, profile: Profile, directory: Path):
        self.profile = profile
        self.marker = directory / PENDING
        self.actions = frozenset(profile.moves) | {"stop"} | ({"home"} if profile.home else set())
        self._motion = threading.Lock()
        self._cancel = threading.Event()
        self._armed = False
        self._next = 0.0

    @property
    def pending(self):
        return os.path.lexists(self.marker)

    def _sync(self):
        fd = os.open(self.marker.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _mark(self):
        if not self.pending:
            with self.marker.open("x",encoding="ascii") as f:
                f.write("Confirm the original camera framing before monitoring.")
                f.flush()
                os.fsync(f.fileno())
            self._sync()

    def _stop(self):
        self._armed = False
        try:
            # Omitting the two optional flags stops every supported movement.
            self.profile.send("Stop")
        except (OSError, Refused):
            raise Refused("Stop was not acknowledged. Check the camera directly.") from None
        self._armed = True

    def command(self, action):
        if action == "stop":
            self._cancel.set()
            self._stop()
            return
        if action not in self.actions or not self._armed or not self._motion.acquire(blocking=False):
            raise Refused("Movement unavailable. Check Stop and the camera capabilities.")
        try:
            if time.monotonic() < self._next:
                raise Refused("Wait for the camera to settle.")
            self._cancel.clear()
            self._mark()
            if self._cancel.is_set():
                return
            try:
                if action == "home":
                    self.profile.send("GotoHomePosition")
                    deadline = time.monotonic()+6
                    while not self._cancel.wait(0.25):
                        states = self.profile.send("GetStatus")
                        axes = states.findall(".//{*}MoveStatus/*")
                        if axes and all(node.text == "IDLE" for node in axes):
                            break
                        if time.monotonic() >= deadline:
                            raise Refused("Home position unconfirmed. Verify the view.")
                else:
                    kind, vector = self.profile.moves[action]
                    move = request("ContinuousMove", ProfileToken=self.profile.token)
                    child(child(move, PTZ, "Velocity"), TYPES, kind, **vector)
                    child(move, PTZ, "Timeout", f"PT{self.profile.timeout:g}S")
                    self.profile.device.call(self.profile.path, "ContinuousMove", move)
                    self._cancel.wait(self.profile.timeout)
            finally:
                self._stop()
                self._next = time.monotonic()+0.15
        except (OSError, Refused):
            self._armed = False
            raise Refused("Movement or Stop unconfirmed. Check the camera and press Stop.") from None
        finally:
            self._motion.release()

    def confirm(self, answer):
        if answer != "ALIGNED" or not self._motion.acquire(blocking=False):
            raise Refused("The framing has not been confirmed.")
        try:
            self._stop()
            if self.pending:
                self.marker.unlink()
                self._sync()
        finally:
            self._motion.release()


def page(actions, nonce):
    labels = {"left": "← Left", "right": "Right →", "up": "↑ Up", "down": "↓ Down",
              "stop": "Stop", "zoom_in": "+ Zoom in", "zoom_out": "− Zoom out", "home": "⌂ Home"}
    def button(name):
        if name not in actions:
            return ""
        return f'<button type="button" id="{name}" disabled>{labels[name]}</button>'
    return ("""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Position camera · Sentinel</title>
<style nonce="@nonce">
:root{color-scheme:light dark;--bg:#edf1f4;--fg:#1d282f;--up:#fff;--low:#cdd5dc;--accent:#edb448}
@media(prefers-color-scheme:dark){:root{--bg:#202327;--fg:#fcf5e7;--up:#2d3138;--low:#121416}}
*{box-sizing:border-box}body{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui;margin:0}
main{max-width:32rem;margin:auto;padding:clamp(16px,5vw,36px)}h1{font-size:1.55rem;margin:.4em 0}
strong{letter-spacing:.1em;font-size:.82rem}label,input,output{display:block;width:100%}
input,button{font:inherit;color:inherit;background:inherit;border:0;padding:.75em .4em;border-radius:15px}
input{box-shadow:inset 3px 3px 6px var(--low),inset -3px -3px 6px var(--up);padding-inline:1em}
button{box-shadow:4px 5px 11px var(--low),-4px -5px 11px var(--up);cursor:pointer;font-weight:600;min-height:48px}
button:disabled{opacity:.46;cursor:default}button:active{box-shadow:inset 3px 3px 6px var(--low)}
:focus-visible{outline:3px solid #3074c0;outline-offset:3px}
section{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px;margin:22px 0}
#left{grid-area:2/1}#right{grid-area:2/3}#up{grid-area:1/2}#down{grid-area:3/2}
#stop{grid-area:2/2;background:var(--accent);color:#201c15}footer{display:flex;flex-wrap:wrap;gap:12px}
footer button{flex:1 1 6rem}output{margin-top:24px;font-weight:600}small{display:block;margin-top:20px}
</style><main><strong>SENTINEL · POSITIONING</strong>
<h1>Position camera</h1><p>Monitoring is off. Watch the camera in Imou Life as you move it one step at a time.</p>
<label>Session key<input type="password" id="secret" autocomplete="off" placeholder="From the Jetson terminal"></label>
<section aria-label="Direction">""" + "".join(button(n) for n in ("left","right","up","down","stop")) +
        '</section><footer>' + "".join(button(n) for n in ("zoom_out","home","zoom_in")) +
        """</footer><output role="status">Enter the key and press Stop to check the connection.</output>
<small>Return to the original framing before restarting monitoring. Finish in the Jetson terminal.</small></main>
<script nonce="@nonce">
const key=document.getElementById('secret'), note=document.querySelector('output');
let armed=false, busy=false, generation=0;
function refresh(){
  for(const button of document.querySelectorAll('button'))
    button.disabled=!key.value || (button.id!=='stop' && (!armed || busy));
}
async function send(action){
  const current=++generation;
  busy=true;refresh();
  note.textContent=action==='stop'?'Stopping…':'Positioning…';
  try{
    const response=await fetch('/'+action,{method:'POST',headers:{Authorization:'Bearer '+key.value},
      redirect:'error',cache:'no-store',signal:AbortSignal.timeout(11000)});
    const result=await response.text();
    if(current!==generation)return;
    armed=response.ok;
    note.textContent=result;
  } catch (_) {
    if(current===generation){armed=false;note.textContent='Connection lost. Check the camera directly.';}
  } finally {
    if(current===generation){busy=false;refresh();}
  }
}
key.addEventListener('input',()=>{generation++;armed=false;busy=false;refresh()});
for(const b of document.querySelectorAll('button')) b.onclick=()=>send(b.id);
window.addEventListener('keydown',e=>{if(e.key==='Escape' && key.value) send('stop')});
window.addEventListener('blur',()=>{if(busy && key.value) send('stop')});
</script></html>""").replace("@nonce", nonce).encode()


def panel(controller: Controller, key: str, port=18090):
    """A positioning-only, loopback page. The operator's per-session key stays out of URLs and access logs."""
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *args):
            pass

        def respond(self, code, data, nonce=None):
            raw = data if isinstance(data, bytes) else data.encode()
            self.send_response(code)
            self.send_header("Content-Type", ("text/html" if nonce else "text/plain")+"; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            if nonce:
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; connect-src 'self'; "
                                 f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != allowed:
                return self.respond(404, "No such page.")
            nonce = secrets.token_urlsafe(20)
            self.respond(200, page(controller.actions, nonce), nonce)

        def do_POST(self):
            if (self.headers.get_all("Host") != [allowed] or self.headers.get_all("Origin") != ["http://"+allowed]
                    or self.headers.get("Content-Length","0") != "0" or "Transfer-Encoding" in self.headers
                    or not secrets.compare_digest(self.headers.get("Authorization","").encode("latin-1"),
                                                  ("Bearer "+key).encode())):
                return self.respond(403, "Check your session key and the local dashboard address.")
            action = self.path[1:]
            if action not in controller.actions:
                return self.respond(400, "Unsupported control.")
            try:
                controller.command(action)
            except (Refused, OSError):
                return self.respond(409, "Command unconfirmed. Check the camera and press Stop.")
            self.respond(200, "Stop acknowledged. Check the live view." if action == "stop"
                         else "Command acknowledged. Check the live view.")

    server = ThreadingHTTPServer(("127.0.0.1",port), Handler)
    server.daemon_threads = False
    allowed = "127.0.0.1:"+str(server.server_port)
    return server


def main(path: Path) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Refused("Use an interactive terminal.")
    print("Positioning only. No monitoring, recording or recognition. Stop other camera control apps.")
    print("Use a trusted private network. Only HTTPS verifies the camera and encrypts the connection.")
    url = input("ONVIF device service URL, without credentials: ").strip()
    endpoint(url)
    if input("Type POSITION to query controls and allow manual movement: ") != "POSITION":
        return 0
    device = Device(url, getpass.getpass("ONVIF user: "), getpass.getpass("ONVIF password: "))
    control = Controller(discover(device, url), path)
    key = secrets.token_urlsafe(24)
    with panel(control, key) as server:
        print("Open http://127.0.0.1:18090 through the local SSH tunnel. Session key:", key)
        print("Available controls:", ", ".join(sorted(control.actions)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            input("Press Enter when done positioning. The controls will close. ")
        finally:
            server.shutdown()
            server.server_close()  # no in-flight motion can outlive the final Stop
            thread.join()
            if control.pending:
                control.command("stop")
    if control.pending:
        print("Verify the view and every saved zone against the original framing before enabling monitoring.")
        control.confirm(input("Type ALIGNED only after checking the camera is still and aligned: "))
    return 0


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, interrupted)
    try:
        sys.exit(main(Path(sys.argv[1])))
    except (KeyboardInterrupt, EOFError, OSError, Refused, ValueError, IndexError) as exc:
        print(str(exc) if isinstance(exc, Refused) else "Positioning interrupted. Verify the camera directly.")
        sys.exit(1)
