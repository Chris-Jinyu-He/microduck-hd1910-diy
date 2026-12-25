"""Export opset 17, verify parity on all held-out windows, compare two baselines."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
import torch

from tinyjepa.data import windows, observation, baselines, categories
from tinyjepa.model import TinyJEPA
from tinyjepa.infer import load_cpu,infer

ROOT = Path(__file__).resolve().parent
OUT = ROOT/'results'
MD = ROOT/'models'


def evaluate():
    torch.set_num_threads(3)
    data=torch.load(MD/'tiny_jepa.pt',map_location='cpu',weights_only=True)
    model=TinyJEPA().eval()
    model.load_state_dict(data['model'])
    report=data['run'].copy()
    tmp=MD/'candidate.onnx'
    torch.onnx.export(model,torch.zeros((1,3,64,64)),str(tmp),
                      input_names=['frames'],output_names=['xy'],opset_version=17,
                      dynamic_axes={'frames':{0:'batch'},'xy':{0:'batch'}},dynamo=False)
    onnx.checker.check_model(str(tmp))
    cpu=load_cpu(tmp)
    clips,visible=windows('test',1000)
    truth=clips[:,4]
    pix=observation(clips,visible,np.random.default_rng(24680))
    with torch.no_grad():
        ref=np.concatenate([model(torch.from_numpy(x)).numpy() for x in np.array_split(pix,20)])
    pred=np.concatenate([infer(cpu,x) for x in np.array_split(pix,20)])
    delta=np.abs(pred-ref)
    if not np.isfinite(delta).all() or delta.max()>.001:
        raise RuntimeError('Numerical parity failed')
    still,linear=baselines(clips[:,:3],visible)
    predictions=dict(jepa=pred,linear=linear,still=still)
    errors={k:np.linalg.norm(v-truth,axis=1) for k,v in predictions.items()}
    cat=categories(clips,visible)
    report.update(n_test=len(pix),scores={},parity_max_abs=float(delta.max()),
                  parity_mean_abs=float(delta.mean()),onnx_bytes=tmp.stat().st_size,
                  onnx_sha256=hashlib.sha256(tmp.read_bytes()).hexdigest(),opset=17)
    for name,mask in cat.items():
        values={k:float(v[mask].mean()) for k,v in errors.items()}
        report['scores'][name]=dict(n=int(mask.sum()),**values)
        print(f"{name:10} n={mask.sum():4}   JEPA {values['jepa']:.3f} px   linear {values['linear']:.3f} px   still {values['still']:.3f} px")
    print(f"PyTorch / ONNX maximum coordinate delta {delta.max():.8f} px, ONNX {tmp.stat().st_size} bytes")
    OUT.mkdir(exist_ok=True)
    tmp.replace(MD/'tiny_jepa.onnx')
    # Ship only a small, fixed replay set to keep the board's working set low.
    np.savez_compressed(MD/'sample.npz',frames=pix[:96],truth=truth[:96],pred=pred[:96])
    with (OUT/'test_predictions.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['case','group','truth_x','truth_y','jepa_x','jepa_y','linear_x','linear_y',
                    'still_x','still_y','err_jepa','err_linear','err_still'])
        for i,p in enumerate(truth):
            group=next(k for k in ('straight','bounce','occluded') if cat[k][i])
            w.writerow([i,group,*p,*pred[i],*linear[i],*still[i],*[errors[k][i] for k in predictions]])
    (OUT/'metrics.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
    lines=['# Tiny-JEPA · 仿真实验结果','',
           f"训练 {report['n_train']:,} 条轨迹，每条采样 {report['n_windows']} 个窗口，独立测试 1,000 条。输入 3 帧，预测 400 ms 后的位置。",'',
           '| 轨迹类型 | 样本 | JEPA | 匀速外推 | 原地不动 |','|---|---:|---:|---:|---:|']
    for key,label in [('all','总体'),('straight','直线'),('bounce','反弹'),('occluded','遮挡')]:
        s=report['scores'][key]
        lines.append(f"| {label} | {s['n']} | {s['jepa']:.3f} | {s['linear']:.3f} | {s['still']:.3f} |")
    lines+=['','表中是 64 × 64 画面上的平均欧氏误差，单位为像素，越低越好。两种基线均能使用可见帧的真实位置。匀速法将越界预测截断到边缘，没有加入反弹定律。直线与反弹分组仅统计历史三帧都可见的样本，遮挡组包含历史中一帧缺失的所有情况。','','本次结果反映同一模拟器下新轨迹的表现。不同球形、背景、曝光、相机延迟以及真实设备的推理速度仍需实测。','',
            f"模型参数 {report['parameters']:,}。ONNX 文件 {report['onnx_bytes']:,} 字节。与 CPU PyTorch 对照的最大绝对坐标差 {report['parity_max_abs']:.8f} 像素。",'',
            '[逐条测试数据](test_predictions.csv) · [训练曲线数据](training.csv) · [完整指标](metrics.json)']
    (OUT/'实验报告.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


if __name__=='__main__':
    evaluate()
