"""Private settings for one local session. Never store passwords or print endpoints."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


CONFIG = Path(__file__).resolve().parents[1] / "connection.local.json"
LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Connection:
    host: str
    ssh_user: str
    expected_hostname: str
    camera_port: int

    def __post_init__(self):
        # The host goes into both an SSH destination and a browser CSP directive.
        host = self.host
        if (not isinstance(host, str) or len(host) > 253 or
                not all(LABEL.fullmatch(part) for part in host.split("."))):
            raise ConfigurationError("host 需要有效的 DNS 主机名或 IPv4 地址。")
        if re.fullmatch(r"[0-9]+|0[xX][0-9A-Fa-f]+", host.rsplit(".", 1)[-1]):
            try:
                ipaddress.IPv4Address(host)
            except ValueError:
                raise ConfigurationError("host 中的 IPv4 地址格式无效。") from None
        if not isinstance(self.ssh_user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,62}", self.ssh_user):
            raise ConfigurationError("请填写有效的 ssh_user。")
        if not isinstance(self.expected_hostname, str) or not LABEL.fullmatch(self.expected_hostname):
            raise ConfigurationError("expected_hostname 须为主板的短主机名。")
        if type(self.camera_port) is not int or not 1 <= self.camera_port <= 65535:
            raise ConfigurationError("camera_port 须为 1 到 65535 的整数。")

    @property
    def destination(self):
        return self.ssh_user + "@" + self.host

    @property
    def socket_path(self):
        identity = self.destination + "/" + self.expected_hostname
        tag = hashlib.sha256(identity.encode("ascii")).hexdigest()[:16]
        return Path.home() / ".ssh" / ("microduck-" + tag + ".sock")

    @property
    def camera_origin(self):
        return f"ws://{self.host}:{self.camera_port}"

    @property
    def ssh(self):
        return ["/usr/bin/ssh", "-4", "-S", str(self.socket_path)]

    def remote(self, command, *, batch=False, master=False):
        check = ('test "$(hostname -s)" = ' + shlex.quote(self.expected_hostname) +
                 ' && test "$(id -un)" = ' + shlex.quote(self.ssh_user))
        options = ["-T", "-oStrictHostKeyChecking=yes", "-oUpdateHostKeys=no",
                   "-oClearAllForwardings=yes", "-oForwardAgent=no", "-oForwardX11=no",
                   "-oServerAliveInterval=10", "-oServerAliveCountMax=2",
                   "-oConnectTimeout=" + ("5" if batch else "8")]
        if batch:
            options.append("-oBatchMode=yes")
        if master:
            options += ["-M", "-oControlPersist=no"]
        return self.ssh + options + [self.destination, check + " && { " + command + "; }"]

    def connected(self):
        return self.socket_path.is_socket() and subprocess.run(
            self.ssh + ["-O", "check", self.destination], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=3).returncode == 0


def load_config(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigurationError("请先按 README 填写 connection.local.json，再重新启动。") from None
    except (OSError, ValueError):
        raise ConfigurationError("无法读取 connection.local.json，请检查文件和 JSON 格式。") from None
    if type(data) is not dict or set(data) != {"host", "ssh_user", "expected_hostname", "camera_port"}:
        raise ConfigurationError("请严格使用模板中的四个字段，不要填写密码或密钥。")
    return Connection(**data)


@lru_cache(maxsize=1)
def connection():
    # Pin host, identity checks and camera to the same configuration for this run.
    return load_config(CONFIG)


def login():
    cfg = connection()
    if cfg.connected():
        print("已有连接，请保留 SSH 窗口。")
        return
    if cfg.socket_path.exists() or cfg.socket_path.is_symlink():
        raise ConfigurationError("临时套接字已存在但无响应。请核对旧连接，不会覆盖文件。")
    print("仅在终端的 SSH 提示中输入密码。登录成功后请保留窗口。", flush=True)
    argv = cfg.remote('echo "已连接机器鸭。请保留此窗口，完成后按 Control+C 断开。" && cat >/dev/null',
                      master=True)
    os.execv(argv[0], argv)


if __name__ == "__main__":
    try:
        login()
    except (OSError, ConfigurationError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
