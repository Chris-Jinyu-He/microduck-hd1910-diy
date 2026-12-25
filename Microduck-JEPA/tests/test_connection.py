"""Offline checks for connection settings. No SSH, camera or local credentials."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))

from live import LiveHandler, Worker
from tinyjepa.connection import ConfigurationError, Connection, load_config
from tinyjepa.mac_link import Link


def label():
    return "t" + uuid4().hex[:12]


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.fields = dict(host=label(), ssh_user=label(), expected_hostname=label(),
                           camera_port=1 + uuid4().int % 65535)

    def load(self, **changes):
        path = Mock()
        path.read_text.return_value = json.dumps({**self.fields, **changes})
        return load_config(path)

    def test_missing_or_empty_settings_never_connect(self):
        path = Mock()
        path.read_text.side_effect = FileNotFoundError
        for p in (path, ROOT / "connection.example.json"):
            with self.assertRaises(ConfigurationError):
                load_config(p)
        with patch("subprocess.Popen") as launch:
            for module, call in (("live.connection", Worker), ("tinyjepa.mac_link.connection", Link)):
                with patch(module, side_effect=ConfigurationError), self.assertRaises(ConfigurationError):
                    call()
            launch.assert_not_called()

    def test_reject_malformed_values_and_extra_fields(self):
        for field, value in (("host", "-x"), ("host", label() + "/"),
                             ("host", label() + ";*"), ("host", label() + "\n"),
                             ("ssh_user", label() + "@"), ("ssh_user", ""),
                             ("expected_hostname", "$(id)"), ("expected_hostname", None),
                             ("camera_port", True), ("camera_port", 0), ("camera_port", 65536),
                             ("password", label())):
            with self.subTest(field=field), self.assertRaises(ConfigurationError):
                self.load(**{field: value})

    def test_socket_is_private_and_scoped_to_identity(self):
        cfg = self.load()
        self.assertEqual(cfg.socket_path, Connection(**self.fields).socket_path)
        for key in ("host", "ssh_user", "expected_hostname"):
            self.assertNotIn(self.fields[key], cfg.socket_path.name)
            self.assertNotEqual(cfg.socket_path, self.load(**{key: label()}).socket_path)
        argv = cfg.remote("true", master=True)
        self.assertIn("-oStrictHostKeyChecking=yes", argv)
        self.assertIn("-oControlPersist=no", argv)
        self.assertEqual(argv[-2], cfg.destination)
        self.assertIn(cfg.expected_hostname, argv[-1])
        self.assertIn(cfg.ssh_user, argv[-1])

    def test_only_camera_endpoint_exposed_to_page(self):
        cfg = self.load()
        worker = SimpleNamespace(camera_origin=None, camera_error="", model_hash="",
                                 proc=Mock(), backend="", remote=False)
        worker.proc.poll.return_value = None
        handler = object.__new__(LiveHandler)
        handler.server = SimpleNamespace(worker=worker, hostport=label())
        handler.headers = {"Host": handler.server.hostport}
        handler.path = "/api/live"
        handler.reply = lambda data: data
        self.assertIn("connect-src 'self';", handler.policy)
        self.assertIsNone(handler.do_GET()["camera_origin"])
        worker.camera_origin = cfg.camera_origin
        body = handler.do_GET()
        self.assertEqual(body["camera_origin"], "ws://" + cfg.host + ":" + str(cfg.camera_port))
        self.assertIn("connect-src 'self' " + cfg.camera_origin + ";", handler.policy)
        for private in (cfg.ssh_user, cfg.expected_hostname, str(cfg.socket_path)):
            self.assertNotIn(private, json.dumps(body) + handler.policy)


if __name__ == "__main__":
    unittest.main()
