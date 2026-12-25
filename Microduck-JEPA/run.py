"""Microduck JEPA · local dashboard, no robot connection. Run from VS Code with F5."""
import argparse
import hashlib
import json
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
WEB = ROOT/'web'
ROUTES = {'/':'index.html', '/dashboard.js':'dashboard.js',
          '/dashboard.css':'dashboard.css', '/phone':'phone.html'}
TYPES = {'.html':'text/html', '.js':'text/javascript', '.css':'text/css'}


def load_experiment():
    from tinyjepa.infer import load_cpu
    model = ROOT/'models/tiny_jepa.onnx'
    metrics = json.loads((ROOT/'results/metrics.json').read_text(encoding='utf-8'))
    if hashlib.sha256(model.read_bytes()).hexdigest()!=metrics['onnx_sha256']:
        raise ValueError('ONNX 与报告来自不同的运行，请重新执行 export_eval.py')
    return load_cpu(model),metrics


class LabHandler(BaseHTTPRequestHandler):
    policy = (
        "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
    )

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def reply(self, data, code=200, mime='application/json'):
        if isinstance(data,dict):
            data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        self.send_header('Content-Security-Policy', self.policy)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def do_GET(self):
        from tinyjepa.infer import demo
        if self.headers.get('Host')!=self.server.hostport:
            return self.reply({},403)
        try:
            url=urlsplit(self.path)
            if self.server.phone_path:
                if url.path!=self.server.phone_path: return self.reply({},404)
                return self.reply((WEB/'phone.html').read_bytes(),mime='text/html')
            if url.path in ROUTES:
                path=WEB/ROUTES[url.path]
                return self.reply(path.read_bytes(),mime=TYPES[path.suffix])
            if url.path=='/api/metrics': return self.reply(self.server.metrics)
            if url.path=='/api/demo':
                options=parse_qs(url.query,strict_parsing=True,max_num_fields=2)
                mode=options.get('mode',['bounce'])[0]
                seed=int(options.get('seed',['42'])[0])
                with self.server.guard:
                    data=demo(self.server.model,mode,seed)
                return self.reply(data)
            return self.reply({},404)
        except ValueError:
            self.reply({'error':'无效的模拟参数'},400)


def create_server(ip='127.0.0.1',port=0,phone=False):
    net=ThreadingHTTPServer((ip,port),LabHandler)
    net.hostport=f'{ip}:{net.server_port}'
    net.guard=threading.Lock()
    net.phone_path='/'+secrets.token_urlsafe(16) if phone else None
    if not phone:
        net.model, net.metrics=load_experiment()
    return net


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--no-browser',action='store_true',help='只显示本机网址')
    p.add_argument('--port',type=int,default=0,help='本机端口，默认自动选择')
    p.add_argument('--phone-ip',help='只分享静态小球页面，填 Mac 私有局域网 IPv4')
    p.add_argument('--check',action='store_true',help='不启动 Web，检查三类推理')
    args=p.parse_args()
    if args.phone_ip:
        from ipaddress import IPv4Address,IPv4Network
        addr=IPv4Address(args.phone_ip)
        if not any(addr in IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
            p.error('请输入 Mac 本机的局域网 IPv4 地址')
        with create_server(str(addr),args.port,True) as server:
            print('仅限可信 Wi-Fi，手机打开以下临时地址。按 Control+C 关闭。',flush=True)
            print(f'http://{server.hostport}{server.phone_path}',flush=True)
            server.serve_forever()
        return
    if args.check:
        from tinyjepa.infer import demo
        session,metrics=load_experiment()
        for mode in ('bounce','straight','occluded'):
            d=demo(session,mode,42)
            print(mode,sum(f['jepa'] is not None for f in d['frames']),'predictions')
        print('OK ·',metrics['scores']['all'])
        return
    with create_server(port=args.port) as server:
        url=f'http://{server.hostport}/'
        print('Tiny-JEPA · Mac 本地模拟，不访问机器人。',flush=True)
        print('实验仪表盘  '+url,flush=True)
        print('Control+C / Shift+F5 停止。',flush=True)
        if not args.no_browser:
            threading.Timer(.3,webbrowser.open,args=(url,)).start()
        server.serve_forever()


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except ModuleNotFoundError as exc:
        sys.exit(f"缺少依赖 {exc.name}。请选择项目的 .venv/bin/python，或按 README 准备环境。")
