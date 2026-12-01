"""Desktop entrypoint smoke tests; no real display or GitHub transport."""
import unittest

import GitHub_Transfer_Tool_V9_UI_Prototype as ui


class FakeRoot:
    def __init__(self, events):
        self.events = events
        self.callbacks = {}
        self.protocols = {}
        self.destroyed = False
        self.after_count = 0
        self.mainloop_count = 0
        self.events.append("root_created")

    def title(self, value):
        self.events.append("title")

    def geometry(self, value):
        self.events.append("geometry")

    def minsize(self, width, height):
        self.events.append("minsize")

    def configure(self, **kwargs):
        pass

    def protocol(self, name, callback):
        self.protocols[name] = callback
        self.events.append("close_handler_installed")

    def after(self, milliseconds, callback):
        self.after_count += 1
        token = f"timer-{self.after_count}"
        self.callbacks[token] = (milliseconds, callback)
        self.events.append(f"after_{milliseconds}")
        return token

    def after_cancel(self, token):
        self.callbacks.pop(token, None)

    def mainloop(self):
        self.mainloop_count += 1
        self.events.append("mainloop")

    def destroy(self):
        self.destroyed = True
        self.events.append("destroy")


class FakeShell:
    def __init__(self, root, events):
        self.root = root
        self.events = events
        self.status_messages = []
        self.events.append("shell_created")

    def set_lifecycle_status(self, message):
        self.status_messages.append(message)
        self.events.append("status")


class FakeBootstrap:
    def __init__(self, root_port, application, *, on_ready, on_blocked, on_closing=lambda message: None):
        self.root_port = root_port
        self.application = application
        self.on_ready = on_ready
        self.on_blocked = on_blocked
        self.on_closing = on_closing

    def start(self):
        if getattr(self.root_port, "close_handler_installed", False):
            self.root_port.set_close_handler(lambda: None)
        else:
            self.root_port.install_close_handler(lambda: None)
        self.root_port.after(0, lambda: None)


class DesktopEntrypointSmokeTests(unittest.TestCase):
    def test_one_root_shell_close_handler_after_zero_and_mainloop_in_order(self):
        events = []
        roots = []

        def root_factory():
            root = FakeRoot(events)
            roots.append(root)
            return root

        def shell_factory(root):
            return FakeShell(root, events)

        def application_factory(root_port):
            events.append("application_created")
            return object()

        root, composition = ui.run_desktop(
            root_factory=root_factory,
            shell_factory=shell_factory,
            application_factory=application_factory,
            bootstrap_factory=FakeBootstrap,
        )

        self.assertEqual(len(roots), 1)
        self.assertEqual(root.mainloop_count, 1)
        self.assertEqual(root.after_count, 1)
        self.assertEqual(
            events,
            [
                "root_created",
                "close_handler_installed",
                "shell_created",
                "status",
                "application_created",
                "after_0",
                "mainloop",
            ],
        )
        self.assertEqual(len(composition), 4)

    def test_application_status_callback_is_connected_to_existing_status_bar(self):
        events = []
        root = FakeRoot(events)

        class FakeApplication:
            def set_lifecycle_status_callback(self, callback):
                self.status_callback = callback

        app = FakeApplication()
        shell = FakeShell(root, events)
        result = ui.launch_desktop(
            root,
            shell_factory=lambda r: shell,
            application_factory=lambda port: app,
            bootstrap_factory=FakeBootstrap,
        )
        self.assertIs(result[2], app)
        app.status_callback("Penutupan belum aman. Resources dan guard dipertahankan.")
        self.assertEqual(shell.status_messages[-1], "Penutupan belum aman. Resources dan guard dipertahankan.")

    def test_safe_close_handler_exists_before_shell_factory_failure(self):
        events = []
        root = FakeRoot(events)

        def fail_shell(_root):
            events.append("shell_factory_failed")
            raise RuntimeError("injected shell construction failure")

        shell, adapter, application, bootstrap = ui.launch_desktop(
            root,
            shell_factory=fail_shell,
            application_factory=lambda port: self.fail("application factory must not run"),
            bootstrap_factory=FakeBootstrap,
        )
        self.assertIsNone(shell)
        self.assertIsNone(application)
        self.assertIsNone(bootstrap)
        self.assertLess(events.index("close_handler_installed"), events.index("shell_factory_failed"))
        root.protocols["WM_DELETE_WINDOW"]()
        self.assertTrue(adapter.destroyed)
        self.assertTrue(root.destroyed)

    def test_safe_close_handler_is_installed_before_application_factory(self):
        events = []
        root = FakeRoot(events)

        def application_factory(root_port):
            self.assertTrue(root_port.close_handler_installed)
            events.append("application_factory_failed")
            raise RuntimeError("LOCALAPPDATA missing")

        composition = ui.launch_desktop(
            root,
            shell_factory=lambda r: FakeShell(r, events),
            application_factory=application_factory,
            bootstrap_factory=FakeBootstrap,
        )
        self.assertEqual(len(composition), 4)
        shell, adapter, application, bootstrap = composition
        self.assertIsNone(application)
        self.assertIsNone(bootstrap)
        self.assertIn("Periksa lokasi data lokal", shell.status_messages[-1])
        self.assertEqual(events.index("close_handler_installed") < events.index("application_factory_failed"), True)
        root.protocols["WM_DELETE_WINDOW"]()
        self.assertTrue(adapter.destroyed)
        self.assertTrue(root.destroyed)

    def test_shell_skin_rebuild_keeps_current_page_and_uses_same_root(self):
        shell = ui.TransferToolPrototype.__new__(ui.TransferToolPrototype)
        shell.root = object()
        shell.skin = "modern_dark"
        shell.theme = "dark"
        shell.current_page = "Settings"
        shell.skin_return_page = "Settings"
        calls = []
        shell._build_style = lambda: calls.append("style")
        shell._build_shell = lambda: calls.append("shell")
        shell.show_page = lambda page: calls.append(("page", page))

        ui.TransferToolPrototype.apply_skin(shell, "cyber_neon")

        self.assertEqual(shell.skin, "cyber_neon")
        self.assertEqual(shell.theme, "dark")
        self.assertEqual(calls, ["style", "shell", ("page", "Settings")])
        self.assertIsNotNone(shell.root)

    def test_theme_rebuild_keeps_active_skin_and_current_page(self):
        shell = ui.TransferToolPrototype.__new__(ui.TransferToolPrototype)
        shell.root = object()
        shell.skin = "winamp_classic"
        shell.theme = "dark"
        shell.current_page = "File Manager"
        calls = []
        shell._build_style = lambda: calls.append("style")
        shell._build_shell = lambda: calls.append("shell")
        shell.show_page = lambda page: calls.append(("page", page))

        ui.TransferToolPrototype.toggle_theme(shell)

        self.assertEqual(shell.skin, "winamp_classic")
        self.assertEqual(shell.theme, "light")
        self.assertEqual(calls, ["style", "shell", ("page", "File Manager")])

    def test_unknown_skin_is_ignored_without_rebuilding(self):
        shell = ui.TransferToolPrototype.__new__(ui.TransferToolPrototype)
        shell.skin = "modern_dark"
        calls = []
        shell._build_style = lambda: calls.append("style")
        shell._build_shell = lambda: calls.append("shell")
        shell.show_page = lambda page: calls.append(("page", page))

        ui.TransferToolPrototype.apply_skin(shell, "unknown")

        self.assertEqual(shell.skin, "modern_dark")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
