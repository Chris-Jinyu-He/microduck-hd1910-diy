"""Microduck-JEPA · Local live viewer. One SSH worker, no robot control API."""
import argparse
import base64
import hashlib
import json
import select
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from run import LabHandler, ROOT, WEB, TYPES

from tinyjepa.connection import ConfigurationError, connection

STATIC = {'/': 'live.html', '/live': 'live.html', '/live.css': 'live.css',
          '/live.js': 'live.js', '/camera.js': 'camera.js'}
REMOTE_COMMAND = 'cd "$HOME/Microduck-JEPA" && exec nice -n 15 .venv/bin/python -B -u -m '


class Worker:
    """Use stdio exclusively. A lost remote never silently falls back to the Mac."""
    def __init__(self, local=False, *, color=False):
        module = 'board.ball_worker' if color else 'board.worker'
        command = [sys.executable, '-B', '-u', '-m', module]
        self.remote = not local
        self.camera_origin = None
        self.camera_error = ""
        try:
            cfg = connection()
        except ConfigurationError as exc:
            if self.remote:
                raise
            self.camera_error = str(exc)
        else:
            self.camera_origin = cfg.camera_origin
            if self.remote:
                command = cfg.remote(REMOTE_COMMAND + module)
        self.proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            greeting = self.receive(90)
            expected = hashlib.sha256((ROOT/'models/tiny_jepa.onnx').read_bytes()).hexdigest()
            if greeting.get('protocol') != (2 if color else 1) or greeting.get('model') != expected:
                raise RuntimeError("主板与本机的模型或协议不一致，停止实验。")
            self.model_hash = expected
            self.backend = ('机器鸭 · ARM CPU' if self.remote else 'Mac · CPU') + ' · ORT ' + greeting['runtime']
        except BaseException:
            self.close()
            raise

    def receive(self, timeout):
        if not select.select([self.proc.stdout], [], [], timeout)[0]:
            raise TimeoutError('推理进程响应超时')
        raw = self.proc.stdout.readline(4096)
        if not raw:
            raise RuntimeError('推理进程已断开，请核对 SSH 登录和板端环境。')
        msg = json.loads(raw)
        if isinstance(msg.get('error'), str):
            raise RuntimeError(msg['error'])
        return msg

    def exchange(self, data):
        self.proc.stdin.write(json.dumps(data).encode() + b'\n')
        self.proc.stdin.flush()
        return self.receive(3)

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        self.proc.stdout.close()


def decode_request(path, body):
    url = urlsplit(path)
    if url.path == "/api/reset" and not body:
        return {"reset": True}
    if url.path != '/api/frame' or len(body) != 128 * 128:
        raise ValueError("选区长度错误")
    params = parse_qs(url.query, strict_parsing=True, max_num_fields=3)
    if set(params) != {'seq', 'ms', 'source'} or params['source'][0] not in {'camera', 'demo'}:
        raise ValueError("选区参数错误")
    seq, ms = int(params['seq'][0]), int(params['ms'][0])
    if not 0 <= seq < 2**31 or not 0 <= ms < 2**53:
        raise ValueError("帧编号或时间戳无效")
    return dict(source=params['source'][0], seq=seq, ms=ms,
                gray=base64.b64encode(body).decode('ascii'))


class LiveHandler(LabHandler):
    files = STATIC
    frame_size = 128 * 128
    decode = staticmethod(decode_request)
    summary_keys = ('n', 'mean', 'linear_mean', 'ms', 'status')

    @staticmethod
    def annotate(request, result, previous, now):
        """Allow a viewer to add numerical observations, never images."""

    def observe(self, request, summary, result):
        """Optional local preview hook. Called inside the worker's request lock."""

    @property
    def policy(self):
        endpoint = getattr(getattr(self.server, "worker", None), "camera_origin", None)
        optional = " " + endpoint if endpoint else ""
        return ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "media-src 'self' blob:; connect-src 'self'" + optional + "; "
                "base-uri 'none'; frame-ancestors 'none'")

    def do_GET(self):
        srv = self.server
        if self.headers.get('Host') != srv.hostport:
            return self.reply({}, 403)
        if self.path in self.files:
            file = WEB / self.files[self.path]
            return self.reply(file.read_bytes(), mime=TYPES[file.suffix])
        if self.path == '/api/live':
            return self.reply(dict(ready=srv.worker.proc.poll() is None,
                                   mac_console=hasattr(srv, "console"),
                                   camera_origin=srv.worker.camera_origin,
                                   camera_error=srv.worker.camera_error,
                                   model_sha256=srv.worker.model_hash,
                                   backend=srv.worker.backend, remote=srv.worker.remote))
        if self.path == '/api/summary':
            return self.reply(srv.summary)
        self.reply({}, 404)

    def do_POST(self):
        srv = self.server
        if (self.headers.get('Host') != srv.hostport or
                self.headers.get('Origin') != 'http://' + srv.hostport):
            return self.reply({}, 403)
        try:
            n = int(self.headers.get('Content-Length', '-1'))
            if n not in (0, self.frame_size) or self.headers.get('Transfer-Encoding'):
                return self.reply({}, 413)
            if n and self.headers.get_content_type() != 'application/octet-stream':
                return self.reply({}, 415)
            request = self.decode(self.path, self.rfile.read(n))
        except (ValueError, OSError):
            return self.reply({'error':'无效的选区或时间戳'}, 400)
        with srv.guard:
            try:
                result = srv.worker.exchange(request)
            except (RuntimeError, OSError, ValueError) as exc:
                srv.summary = {}
                print("推理中断", type(exc).__name__, str(exc)[:140], flush=True)
                srv.worker.close()
                return self.reply({'error':'主板推理中断，请检查终端并重新启动实验。'}, 503)
            if 'reset' in request:
                srv.summary = {}
            else:
                now = time.time()
                self.annotate(request, result, srv.summary, now)
                summary = {k: result[k] for k in self.summary_keys}
                summary.update(source=request['source'], seq=request['seq'], received=now,
                               backend=srv.worker.backend, remote=srv.worker.remote)
                self.observe(request, summary, result)
                srv.summary = summary
            return self.reply(result)


def serve(worker, browser, handler=LiveHandler, route='/live'):
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        server.hostport = '127.0.0.1:' + str(server.server_port)
        server.guard, server.worker, server.summary = threading.Lock(), worker, {}
        url = 'http://' + server.hostport + route
        print(worker.backend, url, '  Control+C / Shift+F5 停止', flush=True)
        if browser:
            threading.Timer(.3, webbrowser.open, args=(url,)).start()
        server.serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--local', action='store_true', help='显式切换到 Mac 推理')
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args()
    if not args.local:
        print('连接配置的机器鸭，若有提示仅在终端输入 SSH 密码。', flush=True)
    worker = Worker(args.local)
    try:
        serve(worker, not args.no_browser)
    finally:
        worker.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, ValueError, OSError) as exc:
        sys.exit('无法启动实时实验 · ' + str(exc))
