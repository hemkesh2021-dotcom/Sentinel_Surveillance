"""A WebKit page for the dashboard's browser tests (beta.2 F3), driven line by line; system Python only.

Run by webkit_harness.py as ``/usr/bin/python3 -I -B webkit_driver.py URL WIDTH HEIGHT`` inside a private headless
Wayland compositor (Weston), so nothing appears on any desktop. It opens URL in a WebKitGTK 6.0 web view (GTK 4) of
that size, and then reads one JSON command per line on stdin and answers one JSON line on stdout:

    {"eval": "<JavaScript expression>"}   -> {"value": <its JSON value>} or {"error": "..."}
    {"size": [width, height]}             -> {"value": null}   (the window's new size; the page lays out again)
    {"quit": true}                        -> the driver ends

The first line it writes is {"ready": true, "webkit": "<version>"} once the page has loaded, or {"error": ...}.
Nothing here types: WebKitGTK has no input API like Chromium's DevTools, so a test sets focus, text and selection
from script (DOM focus and events, not a keyboard); the page under test cannot tell the difference except that the
events are not trusted.
"""

from __future__ import annotations

import json
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit  # noqa: E402


def say(item: dict) -> None:
    sys.stdout.write(json.dumps(item) + "\n")
    sys.stdout.flush()


def main() -> int:
    url, width, height = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    app = Gtk.Application(application_id=None)
    state: dict = {"loaded": False}

    def activate(application: Gtk.Application) -> None:
        window = Gtk.ApplicationWindow(application=application)
        window.set_default_size(width, height)
        view = WebKit.WebView()
        settings = view.get_settings()
        settings.set_enable_developer_extras(False)
        window.set_child(view)
        window.present()
        state.update(window=window, view=view)

        def loaded(web_view: WebKit.WebView, event: WebKit.LoadEvent) -> None:
            if event == WebKit.LoadEvent.FINISHED and not state["loaded"]:
                state["loaded"] = True
                version = f"{WebKit.get_major_version()}.{WebKit.get_minor_version()}.{WebKit.get_micro_version()}"
                say({"ready": True, "webkit": version})
                GLib.io_add_watch(GLib.IOChannel.unix_new(0), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP,
                                  command)

        def failed(web_view: WebKit.WebView, event: WebKit.LoadEvent, uri: str, error: GLib.Error) -> bool:
            say({"error": f"load failed: {error.message}"})
            application.quit()
            return True

        view.connect("load-changed", loaded)
        view.connect("load-failed", failed)
        view.load_uri(url)

    def command(channel: GLib.IOChannel, condition: GLib.IOCondition) -> bool:
        line = sys.stdin.readline()
        if not line:
            app.quit()
            return False
        try:
            item = json.loads(line)
        except ValueError:
            say({"error": "not a JSON line"})
            return True
        if item.get("quit"):
            app.quit()
            return False
        if "size" in item:
            w, h = item["size"]
            state["window"].set_default_size(int(w), int(h))
            say({"value": None})
            return True
        script = f"return JSON.stringify((() => ({item['eval']}))())"

        def done(view: WebKit.WebView, result: object) -> None:
            try:
                value = view.call_async_javascript_function_finish(result)
                text = value.to_string() if value is not None and not value.is_undefined() else "null"
                say({"value": json.loads(text) if text not in ("undefined", "") else None})
            except GLib.Error as error:
                say({"error": error.message})

        state["view"].call_async_javascript_function(script, -1, None, None, None, None, done)
        return True

    app.connect("activate", activate)
    app.run([])
    return 0


if __name__ == "__main__":
    sys.exit(main())
