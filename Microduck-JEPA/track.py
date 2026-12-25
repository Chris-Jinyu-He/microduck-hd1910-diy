"""实验三 · 实机相机与点选跟踪。只收视频与推理数据，不提供运动接口。"""
import argparse
import base64
import sys
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

from live import LiveHandler, Worker, serve
from tinyjepa.gaze import Preview


class RGBFrame(dict):
    """Only dict entries go over the JSON worker pipe. Keep browser metadata local."""
    captured_ms = None
    selection = None


def decode_rgb(path, body):
    if path == '/api/reset' and not body:
        return {'reset': True}
    url = urlsplit(path)
    if url.path != '/api/frame' or len(body) != 128 * 128 * 3 or url.fragment:
        raise ValueError('RGB 选区长度或路径错误')
    params = parse_qs(url.query, strict_parsing=True, max_num_fields=11, keep_blank_values=True)
    required = {'source', 'seq', 'ms', 'rotation'}
    if 'zoom' in params:
        required.update(('zoom', 'left', 'top'))
    if 'selection' in params or 'captured_ms' in params:
        required.update(('selection', 'captured_ms'))
    if (set(params) not in (required, required | {'x', 'y'}) or
            any(len(v) != 1 for v in params.values()) or params['source'] != ['camera']):
        raise ValueError('参数错误')
    frame = RGBFrame()
    if 'selection' in params:
        selection = params.pop('selection')[0]
        ident = UUID(selection)
        stamp = params.pop('captured_ms')[0]
        if str(ident) != selection or ident.version != 4:
            raise ValueError('无效点选标识')
        if len(stamp) != 13 or not stamp.isascii() or not stamp.isdigit() or stamp[0] == '0':
            raise ValueError('需要 Unix 毫秒时间戳')
        frame.selection, frame.captured_ms = selection, int(stamp)
    numbers = {k: int(v[0]) for k, v in params.items() if k != 'source'}
    if not (0 <= numbers['seq'] < 2**31 and 0 <= numbers['ms'] < 2**53
            and numbers['rotation'] in (0, 90, 180, 270)):
        raise ValueError('无效帧号、时间戳或旋转角')
    if 'x' in numbers:
        seed = [numbers.pop('x'), numbers.pop('y')]
        if not all(0 <= n < 128 for n in seed):
            raise ValueError('点选超出画面')
        numbers['seed'] = seed
    z = numbers.setdefault('zoom', 100)
    if z not in (50, 100, 200, 400):
        raise ValueError('无效倍率')
    for name in ('left', 'top'):
        start = numbers.setdefault(name, 0)
        if (z == 50 and start != -64) or (z >= 100 and not 0 <= start <= 128 - 12800 // z):
            raise ValueError('无效选区')
    frame.update(source='camera', rgb=base64.b64encode(body).decode('ascii'), **numbers)
    return frame


def preview(req, row, prev, now):
    """Only a visual hint, in the original frame. Never emit servo commands."""
    view = {k: req[k] for k in ('rotation', 'zoom', 'left', 'top')}
    hint = dict(**view, frame_xy=None, stable=0, cue='等待目标')
    captured = getattr(req, 'captured_ms', None)
    selection = getattr(req, 'selection', None)
    if captured is not None and not 0 <= now * 1000 - captured < 450:
        hint['cue'] = '画面过期'
        return hint
    p = row.get('detection')
    if not (row.get('locked') and p and row.get('current') and row.get('missed') == 0):
        return hint
    x, y = (req[k] + p[c] * 100 / req['zoom'] for k, c in [('left','x'), ('top','y')])
    hint['frame_xy'] = [x, y]
    hint['cue'] = '等待稳定'
    if (p['confidence'] < .80 or not 3 < x < 125 or not 3 < y < 125 or
            any(min(p[c], 128-p[c]) <= p['radius']+1 for c in ('x', 'y'))):
        return hint
    if req['rotation'] != 270:
        hint['cue'] = '安装方向待核对'
        return hint
    same = (prev.get('frame_xy') and 'seed' not in req and
            selection == prev.get('selection') and
            (captured is None or (prev.get('captured_ms') is not None and
                                  0 < captured - prev['captured_ms'] < 380)) and
            all(prev.get(k) == v for k,v in view.items()) and
            prev.get('seq') == req['seq']-1 and 0 < now-prev['received'] < .38 and
            abs(x-prev['frame_xy'][0]) <= 2 and abs(y-prev['frame_xy'][1]) <= 2)
    hint['stable'] = 1 + (prev.get('stable', 0) if same else 0)
    if hint['stable'] >= 4 and row.get('pred') and row.get('speed') is not None and row['speed'] < 3:
        forecast = req['left'] + 2*row['pred'][0]*100/req['zoom']
        if abs(x-64) <= 5:
            hint['cue'] = '居中 · 保持'
        elif (x-64)*(forecast-64) > 0:
            hint['cue'] = '向左微转' if x < 64 else '向右微转'
    return hint


class BallHandler(LiveHandler):
    files = {'/': 'track.html', '/track': 'track.html', '/track.js': 'track.js',
             '/track.css': 'track.css', '/camera.js': 'camera.js', '/live.css': 'live.css',
             '/trial-video.js': 'trial-video.js'}
    decode = staticmethod(decode_rgb)
    frame_size = 128 * 128 * 3
    summary_keys = LiveHandler.summary_keys + (
        'current', 'pred', 'detection', 'direction', 'speed', 'processing_ms', 'locked',
        'missed', 'hits', 'received_frames', 'losses', 'rotation', 'zoom', 'left', 'top',
        'frame_xy', 'stable', 'cue', 'captured_ms', 'selection')

    @staticmethod
    def annotate(request, result, previous, now):
        result.update(preview(request, result, previous, now))
        result.update(captured_ms=getattr(request, 'captured_ms', None),
                      selection=getattr(request, 'selection', None))

    def observe(self, request, summary, result):
        srv = self.server
        if 'seed' in request or not srv.summary:
            srv.gaze_preview = Preview()
        state, yaw = srv.gaze_preview.update(summary, summary['received'])
        for output in (result, summary):
            output.update(preview_status=state, preview_yaw_deg=yaw)

    def reply(self, data, code=200, mime='application/json'):
        # LiveHandler has already copied these fields into /api/summary.
        if self.command == 'POST' and isinstance(data, dict):
            data = {k: v for k, v in data.items() if k not in ('captured_ms', 'selection')}
        return super().reply(data, code, mime)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--local', action='store_true', help='相机仍来自机器鸭，在 Mac 推理')
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args()
    worker = Worker(local=args.local, color=True)
    try:
        serve(worker, not args.no_browser, BallHandler, '/track')
    finally:
        worker.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, ValueError, OSError) as exc:
        sys.exit('跟踪未能启动 · ' + str(exc))
