"""Mac-local Tiny-JEPA console. Only a deliberate local action starts one trial."""
import argparse
from http.server import ThreadingHTTPServer
import json
import secrets
import sys
import threading
import time
import webbrowser

from live import Worker
from run import ROOT
from track import BallHandler
from tinyjepa.mac_link import Link, MODEL, display
from tinyjepa.trial_control import Console, Refused


MAX_CLIP = 20 * 1024 * 1024


class Handler(BallHandler):
    def do_GET(self):
        if self.path != "/api/console":
            return super().do_GET()
        if (self.headers.get_all("Host") != [self.server.hostport] or
                self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"):
            return self.reply({}, 403)
        return self.reply(self.server.console.status())

    def do_POST(self):
        if not self.path.startswith("/api/control/"):
            return super().do_POST()
        host = self.server.hostport
        console = self.server.console
        token = self.headers.get("X-Microduck-Token", "")
        if (self.headers.get_all("Host") != [host] or
                self.headers.get_all("Origin") != ["http://" + host] or
                self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin" or
                not token.isascii() or not secrets.compare_digest(token, console.token)):
            return self.reply({"error": "请从本机控制台操作。"}, 403)
        action = self.path[len("/api/control/"):]
        if action not in ("connect", "start", "stop", "video"):
            return self.reply({"error": "不支持该操作。"}, 404)
        try:
            if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
                raise ValueError
            n = int(self.headers["Content-Length"])
            if not 0 < n <= (MAX_CLIP if action == "video" else 512):
                return self.reply({"error": "请求大小无效。"}, 413)
            kind = self.headers.get_content_type()
            if action == "video":
                return self._clip(n, kind, console)
            if kind != "application/json":
                return self.reply({"error": "请求格式无效。"}, 415)
            body = self.rfile.read(n)
            if len(body) != n:
                raise ValueError
            data = json.loads(body.decode("utf-8"))
            if action == "start":
                if (not isinstance(data, dict) or set(data) != {"selection", "confirmed", "record_video"}
                        or data["confirmed"] is not True or type(data["record_video"]) is not bool
                        or type(data["selection"]) is not str or len(data["selection"]) != 36):
                    raise ValueError
                return self.reply(console.start(data["selection"], data["record_video"]))
            if data != {}:
                raise ValueError
            if action == "stop":
                console.stop()
            else:
                console.connect()
            return self.reply(console.status())
        except Refused as exc:
            return self.reply({"error": str(exc), "log": exc.log}, 409)
        except (ValueError, RecursionError):
            return self.reply({"error": "控制请求无效。"}, 400)
        except OSError:
            return self.reply({"error": "本地读写异常，请核对本轮状态和保存目录。"}, 503)

    def _clip(self, size, kind, console):
        ext = {"video/webm": "webm", "video/mp4": "mp4"}.get(kind)
        if not ext:
            return self.reply({"error": "视频格式不支持。"}, 415)
        key = self.headers.get("X-Microduck-Log")
        with console.lock:
            directory = console.video_dir
            if not directory or key != console.log.relative:
                raise Refused("本轮未选择录像或目录不匹配。")
            # Reserve once, never use a client-supplied path for writing.
            console.video_dir = None
        clip = self.rfile.read(size)
        if (len(clip) != size or size < 12 or
                (ext == "webm" and not clip.startswith(bytes.fromhex("1a45dfa3"))) or
                (ext == "mp4" and clip[4:8] != b"ftyp")):
            raise ValueError
        if directory.resolve() != directory:
            raise Refused("录像目录已改变。")
        name = "tracking." + ext
        with (directory/name).open("xb") as file:
            file.write(clip)
        return self.reply({"saved": key+"/"+name})


def interactive(server):
    console = server.console
    try:
        console.connect()
        print("网页点选白圆后，点击「一键跟随」才启动本轮。终端可选 s 查状态、f 跟随、回车停止、q 退出。")
        print("只撤回本程序发出的头部偏航，退出不停止原有步态，不卸力。")
        while True:
            cmd = input("Microduck > ").strip()
            if cmd == "q":
                break
            if not cmd:
                console.stop()
            elif cmd == "s":
                status = console.status()
                status.pop("token")
                print(json.dumps(status, ensure_ascii=False))
            elif cmd == "f":
                status = console.status()
                if not status["ready"]:
                    print(status["reason"])
                    continue
                code = secrets.token_hex(2).upper()
                print("请确认已排除总线异常，有独立防跌支撑，可随时断电，头部活动自由，手机和手柄已停。")
                started = time.monotonic()
                answer = input("执行一次跟随（最长 3 秒，偏航指令上限 1.9°，全身可能调整）请输入 YES "+code+" > ")
                if answer == "YES "+code and time.monotonic()-started <= 30:
                    try:
                        console.start(status["selection"])
                    except (Refused, OSError) as exc:
                        print("未启动", exc)
                else:
                    print("取消或确认超时。")
            else:
                print("s 查状态、f 跟随、回车停止、q 退出")
    finally:
        console.shutdown()


def dashboard(browser):
    worker = Worker(local=True, color=True)
    try:
        if worker.model_hash != MODEL:
            raise ValueError("Tiny-JEPA 权重与验证版本不符，控制台未启动")
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.hostport = "127.0.0.1:"+str(server.server_port)
            server.guard, server.worker, server.summary = threading.Lock(), worker, {}
            server.console = Console(server, ROOT)
            url = "http://"+server.hostport+"/track"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                print(worker.backend, url, flush=True)
                if browser:
                    webbrowser.open(url)
                interactive(server)
            finally:
                server.shutdown()
                thread.join(2)
    finally:
        worker.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="只读检查 robotd")
    group.add_argument("--demo", action="store_true", help="纯离线模型和指令传输测试")
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    if args.demo:
        from tinyjepa.demo_wire import demo
        def show(sample, active, count, peak):
            if sample["seq"]%10 == 1:
                print(f"模拟采样 {sample['seq']} · 已回执 {count} · 峰值 {peak:.2f}°", flush=True)
        print("离线模拟。真实 ONNX 和合成白圆，模拟机器人接收指令，不连接 SSH。", flush=True)
        n, peak = demo(show)
        print(f"完成 · {n} 次模拟偏航回执 · 峰值 {peak:.2f}° · 模拟回中已验证")
    elif args.check:
        link = Link()
        try:
            print(json.dumps(display(link.request("poll", timeout=6)), ensure_ascii=False))
        finally:
            link.close()
    else:
        if not sys.stdin.isatty():
            raise RuntimeError("请从本机交互式终端启动")
        dashboard(not args.no_browser)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n已退出。退出不卸力，若刚才正在跟随，请现场核对头部和机身。")
    except Exception as exc:
        sys.exit("已停止 · "+str(exc))
