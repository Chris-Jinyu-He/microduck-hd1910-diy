"""No hardware required. Test the real-camera RGB bridge with synthetic bytes."""
import base64
import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from live import LiveHandler, Worker
from track import decode_rgb, BallHandler, preview
from tests.test_ball import scene


class RGBBridgeTests(unittest.TestCase):
    frame = scene((44, 65, 9, (238, 235, 235))).tobytes()
    path = '/api/frame?source=camera&seq=1&ms=1000&rotation=270'
    selection = '96855adb-878d-4414-b505-ebccf80c70e1'
    epoch = 1798206000000

    def test_summary_only_metadata(self):
        path = self.path + '&zoom=100&left=0&top=0&x=44&y=65'
        req = decode_rgb(path + f'&selection={self.selection}&captured_ms={self.epoch}', self.frame)
        self.assertEqual(json.loads(json.dumps(req)), decode_rgb(path, self.frame))
        result = dict(ms=4.2)
        BallHandler.annotate(req, result, {}, self.epoch/1000+.01)
        self.assertEqual((result['selection'], result['captured_ms'], result['ms']),
                         (self.selection, self.epoch, 4.2))
        handler = object.__new__(BallHandler)
        with patch.object(LiveHandler, 'reply') as sent:
            for method in ('POST', 'GET'):
                handler.command = method
                handler.reply(result)
                for key in ('selection', 'captured_ms'):
                    self.assertEqual(key in sent.call_args[0][0], method == 'GET')

    def test_invalid_metadata(self):
        sel = '&selection=' + self.selection
        stamp = f'&captured_ms={self.epoch}'
        for q in (sel, stamp, sel+sel+stamp, sel+stamp+stamp, '&selection=abc'+stamp,
                  sel.upper().replace('SELECTION','selection')+stamp,
                  sel.replace('4414','1414')+stamp, sel+'&captured_ms=1798206000',
                  sel+stamp+'.0', sel+'&captured_ms=-1'):
            with self.subTest(q=q), self.assertRaises(ValueError):
                decode_rgb(self.path+q, self.frame)

    def test_capture_freshness_and_reselection(self):
        def step(i, prev, captured, selection=self.selection):
            path = self.path.replace('seq=1', f'seq={i}')
            req = decode_rgb(path + f'&selection={selection}&captured_ms={self.epoch+captured}', self.frame)
            row = dict(detection=dict(x=92,y=64,radius=9,confidence=.93),current=[46,32],
                       pred=[46,32],speed=1,locked=True,missed=0)
            now = (self.epoch+i*200+10)/1000
            BallHandler.annotate(req, row, prev, now)
            return dict(row, seq=i, received=now)
        prev = {}
        for i in range(4):
            prev = step(i, prev, i*200)
        self.assertEqual(prev['cue'], '向右微转')
        self.assertEqual(step(4, prev, 800, 'a'+self.selection[1:])['stable'], 1)
        self.assertEqual(step(4, prev, 600)['stable'], 1)
        for captured in (100, 820):
            stale = step(4, prev, captured)
            self.assertIsNone(stale['frame_xy'])
            self.assertEqual(stale['stable'], 0)

    def test_decode(self):
        self.assertEqual(decode_rgb('/api/reset', b''), {'reset': True})
        result = decode_rgb(self.path + '&x=44&y=65', self.frame)
        self.assertEqual(base64.b64decode(result.pop('rgb')), self.frame)
        self.assertEqual(result, dict(source='camera', seq=1, ms=1000, rotation=270, seed=[44, 65],
                                      zoom=100, left=0, top=0))
        self.assertNotIn('seed', decode_rgb(self.path, self.frame))

    def test_reject(self):
        for url in [self.path + bad for bad in ('&x=5', '&y=1', '&x=0&y=128', '&x=-1&y=30',
                    '&ms=2', '&yaw=1')] + [self.path.replace('camera', 'demo'),
                    self.path.replace('270', '45'), '/api/move', '/api/reset']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                decode_rgb(url, self.frame)
        with self.assertRaises(ValueError):
            decode_rgb(self.path, self.frame[:-1])

    def test_zoom_guard(self):
        for view in ('&zoom=50&left=0&top=0', '&zoom=400&left=104&top=0', '&zoom=100',
                     '&zoom=200&left=-1&top=54'):
            with self.assertRaises(ValueError):
                decode_rgb(self.path + view, self.frame)

    def test_hint_observation_only(self):
        req = decode_rgb(self.path + '&zoom=400&left=84&top=48', self.frame)
        r = dict(detection=dict(x=24, y=64, radius=9, confidence=.93),
                 pred=[13,32], current=[12,32], speed=1, locked=True, missed=0)
        prev = {}
        for i in range(4):
            p = preview(dict(req,seq=i), r, prev, i*.2)
            self.assertEqual(p['frame_xy'], [90,64])
            self.assertEqual(p['cue'], '向右微转' if i==3 else '等待稳定')
            prev = dict(p,seq=i,received=i*.2)
        for update in (dict(missed=1),dict(speed=8),dict(pred=None),dict(detection=None)):
            self.assertNotIn('微转',preview(dict(req,seq=4),dict(r,**update),prev,.8)['cue'])
        self.assertEqual(preview(dict(req,seq=4),r,prev,1.6)['stable'],1)
        self.assertEqual(preview(dict(req,seq=4,rotation=90),r,prev,.8)['stable'],0)

    def test_round_trip_local(self):
        w = Worker(local=True, color=True)
        self.addCleanup(w.close)
        for i in range(6):
            path = f'/api/frame?source=camera&seq={i}&ms={i*200}&rotation=270'
            req = decode_rgb(path + ('&x=44&y=65' if not i else ''), self.frame)
            result = w.exchange(req)
            BallHandler.annotate(req, result, {}, i*.2)
            self.assertTrue(result['locked'])
            self.assertEqual(result['current'], [22, 32.5])
            self.assertFalse(set(BallHandler.summary_keys).difference(result))
        self.assertEqual(result['n'], 2)
        self.assertEqual(w.exchange({'reset': True}), {'reset': True})


if __name__ == '__main__':
    unittest.main()
