"""NumPy + ONNX Runtime. The trained model only sees three rendered frames."""
import time

import numpy as np
import onnxruntime as ort

from .data import demonstration, baselines, render


def load_cpu(model):
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=opts.inter_op_num_threads=1
    opts.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(str(model),sess_options=opts,providers=["CPUExecutionProvider"])


def infer(session, frames):
    return session.run(["xy"],{"frames":np.ascontiguousarray(frames,dtype=np.float32)})[0]


def demo(session, mode, seed):
    if mode not in ("bounce","straight","occluded") or not 0<=seed<=99999:
        raise ValueError("Invalid scene")
    seq, visible=demonstration(mode,seed)
    pix=render(seq,visible)
    frames=[]
    latency=[]
    for i,(x,y) in enumerate(seq):
        row=dict(x=float(x),y=float(y),visible=bool(visible[i]),jepa=None,linear=None,still=None,truth=None)
        if i>=2 and i+2<len(seq):
            t=time.perf_counter()
            result=infer(session,pix[None,i-2:i+1])[0]
            latency.append((time.perf_counter()-t)*1000)
            still,linear=baselines(seq[None,i-2:i+1],visible[None,i-2:i+1])
            row.update(jepa=result.tolist(),linear=linear[0].tolist(),still=still[0].tolist(),
                       truth=seq[i+2].tolist())
        frames.append(row)
    return dict(mode=mode,seed=seed,backend="ONNX Runtime CPU",frames=frames,
                inference_ms=float(np.median(latency)))
