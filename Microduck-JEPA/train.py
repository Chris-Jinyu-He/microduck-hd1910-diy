"""Train a self-supervised predictive model, then fit a separate linear position probe."""
import argparse
import csv
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from tinyjepa.data import windows, observation, render
from tinyjepa.model import TinyJEPA, objective, update_ema

ROOT = Path(__file__).resolve().parent


def choose_device(name):
    if name == 'auto':
        name = 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'
    if name == 'mps' and not torch.backends.mps.is_available():
        raise RuntimeError("MPS 不可用，请用 --device cpu 或在本机终端里运行")
    return torch.device(name)


def training_frames(count, per):
    clips, visible = windows('train', count, per)
    images = torch.empty((len(clips),4,32,32), dtype=torch.float32)
    rng = np.random.default_rng(1138)
    # The simulator knows coordinates, but training receives images only.
    for i in range(0, len(clips), 128):
        s = slice(i,i+128)
        xy = clips[s][:, [0,1,2,4]]
        seen = np.column_stack([visible[s], np.ones(len(xy), bool)])
        pix = torch.from_numpy(render(xy,seen,rng))
        images[s] = F.avg_pool2d(pix,2)
    return images


@torch.no_grad()
def probe(model, data, labels, val_frames, val_truth, device):
    # Labels only calibrate a 64→2 least-squares map on held-out synthetic frames.
    # This path has no gradient, is NOT passed to the predictor and never updates its encoder.
    model.eval()
    features = torch.cat([model.encoder(x.to(device)).cpu() for x in data.split(192)]).numpy()
    X = np.column_stack([features,np.ones(len(features))])
    reg = np.eye(X.shape[1])*.01
    reg[-1,-1] = 0.
    # Use explicit contractions for small Gram matrices on macOS Accelerate.
    if not np.isfinite(X).all():
        raise FloatingPointError("Non-finite encoder features")
    gram = np.einsum("ni,nj->ij", X, X, optimize=False)
    cross = np.einsum("ni,nj->ij", X, labels, optimize=False)
    beta = np.linalg.solve(gram+reg, cross).astype("f")
    if not np.isfinite(beta).all():
        raise FloatingPointError("Non-finite position probe")
    model.readout.weight.copy_(torch.from_numpy(beta[:-1].T.copy()).to(device))
    model.readout.bias.copy_(torch.from_numpy(beta[-1]).to(device))
    pred = torch.cat([model(x.to(device)).cpu() for x in val_frames.split(128)]).numpy()
    return float(np.linalg.norm(pred-val_truth, axis=1).mean())


def train(args):
    start = time.monotonic()
    torch.manual_seed(1225)
    torch.set_num_threads(4)
    device = choose_device(args.device)
    print(f"设备 {device}  ·  {args.sequences} 条训练轨迹  ·  每条 {args.windows} 个窗口", flush=True)
    model = TinyJEPA().to(device)
    teacher = model.teacher()
    init = {k:v.clone().detach().cpu() for k,v in model.encoder.named_parameters()}
    data = training_frames(args.sequences, args.windows).to(device)
    pc,_ = windows('probe', 1200)
    probe_x = torch.from_numpy(render(pc[:,0],np.ones(len(pc),bool),np.random.default_rng(402))[:,None])
    val, vis = windows('val',1000)
    val_x = torch.from_numpy(observation(val,vis,np.random.default_rng(669)))
    optimizer = torch.optim.AdamW([{'params': model.encoder.parameters(),'lr':.0008},
                                   {'params': model.predictor.parameters(),'lr':.003}],weight_decay=.0001)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs,eta_min=.00012)
    history=[]
    modeldir,results = ROOT/'models', ROOT/'results'
    for d in (modeldir,results): d.mkdir(exist_ok=True)
    for epoch in range(1,args.epochs+1):
        model.train()
        total = torch.zeros((),device=device)
        order = torch.randperm(len(data)).to(device)
        for idx in order.split(args.batch):
            if len(idx) < 2: continue
            batch = data.index_select(0,idx)
            optimizer.zero_grad(set_to_none=True)
            loss = objective(model,teacher,batch)
            loss.backward()
            optimizer.step()
            update_ema(teacher,model.encoder)
            total += loss.detach()*len(idx)
        sched.step()
        avg = float(total.item()) / len(data)
        err = probe(model,probe_x,pc[:,0],val_x,val[:,4],device)
        if not np.isfinite(avg+err): raise ValueError('Non-finite training result')
        history.append(dict(epoch=epoch,loss=round(avg,9),probe_mae=round(err,5)))
        print(f"epoch {epoch:02d}/{args.epochs}    JEPA loss {avg:.7f}    val {err:.3f} px    {time.monotonic()-start:.1f}s",flush=True)
    shift = float(sum((p.detach().cpu()-init[n]).square().sum().item()
                       for n,p in model.encoder.named_parameters())**.5)
    run = dict(epochs=args.epochs,device=str(device),n_train=args.sequences,n_windows=args.windows,
               seed=1225,batch=args.batch,n_val=1000,n_probe=1200,history=history,
               time_s=round(time.monotonic()-start,2),encoder_parameter_change_l2=shift,
               parameters=sum(p.numel() for p in model.parameters()),torch_version=str(torch.__version__))
    state = {'model':model.cpu().state_dict(),'run':run}
    tmp=modeldir/'tiny_jepa.pt.tmp'
    torch.save(state,tmp)
    tmp.replace(modeldir/'tiny_jepa.pt')
    (results/'training.json').write_text(json.dumps(run,indent=2)+'\n',encoding='utf-8')
    with (results/'training.csv').open('w',newline='') as f:
        w=csv.DictWriter(f, fieldnames=list(history[0]));w.writeheader();w.writerows(history)
    print(f"训练完成 · {run['parameters']:,} 个参数 · {run['time_s']} 秒。下一步 python export_eval.py")


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device',choices=('auto','mps','cpu','cuda'),default='auto')
    p.add_argument('--epochs',type=int,default=30)
    p.add_argument('--sequences',type=int,default=10000)
    p.add_argument('--windows',type=int,default=4)
    p.add_argument('--batch',type=int,default=256)
    a=p.parse_args()
    if not (1<=a.windows<=12 and a.epochs>0 and a.sequences>=2 and a.batch>=2):
        p.error("Invalid training sizes")
    train(a)
