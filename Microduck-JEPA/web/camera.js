// Receive-only LAN client for the mediad protocol used by Studio 2026.12.9.
// The only metadata method sent is media.video. No robotd or servo connection.
export function receiveCamera(endpoint, video, onAngle, fail) {
  if (!endpoint) throw Error("请先填写本机连接配置。");
  const ws = new WebSocket(endpoint);
  let done = false, asked = false, session = null, pc, pending = [], serial = Promise.resolve();
  const valid = x => typeof x === "string" && x.length > 0 && x.length <= 256;
  const send = data => { if (!done && ws.readyState === 1) ws.send(JSON.stringify(data)); };
  const peer = data => send({type:"peer", sessionId:session, ...data});
  function close() {
    if (done) return;
    if (session) send({type:"endSession", sessionId:session});
    done = true;
    ws.close();
    if (pc) {
      pc.getReceivers().forEach(r => r.track?.stop());
      pc.close();
    }
    video.pause();
    video.srcObject = null;
  }
  const stop = message => { if (!done) { close(); fail(message); } };
  function startPeer() {
    pc = new RTCPeerConnection({iceServers:[]});
    pc.onicecandidate = ev => {
      const c = ev.candidate;
      if (c) peer({ice:{candidate:c.candidate, sdpMLineIndex:c.sdpMLineIndex}});
    };
    pc.ontrack = ev => {
      if (done || ev.track.kind !== "video") { ev.track.stop(); return; }
      video.srcObject = new MediaStream([ev.track]);
      video.play().catch(() => stop("无法播放视频，请使用 Chrome 重试"));
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") stop("视频连接失败，先在 Studio 检查相机");
    };
    let metadata = false;
    pc.ondatachannel = ({channel}) => {
      if (done || metadata) { channel.close(); return; }
      metadata = true;
      const info = () => {
        if (done || channel.readyState !== "open") return;
        channel.onopen = null;
        channel.send(JSON.stringify({id:"frame-size", jsonrpc:"2.0", method:"media.video", params:{}}));
      };
      channel.onopen = info;
      if (channel.readyState === "open") info();
      channel.onmessage = ev => {
        if (done || typeof ev.data !== "string" || ev.data.length > 65536) return;
        try {
          const msg = JSON.parse(ev.data);
          const degrees = msg.id === "frame-size" ? msg.result?.rotate :
            msg.method === "media.video" ? msg.params?.rotate : null;
          if ([0,90,180,270].includes(degrees)) onAngle(degrees);
        } catch { /* Missing metadata can be corrected in the viewer. */ }
      };
    };
  }
  async function signal(m) {
    if (done) return;
    if (m.type === "welcome") { send({type:"list"}); return; }
    if (m.type === "list" && !asked) {
      const choices = m.producers?.filter(p => valid(p?.id) && typeof p.meta?.release === "string"
        && /^\d+$/.test(String(p.meta.api_version)) && (!p.meta.kind || p.meta.kind === "microduck"));
      if (choices?.length !== 1) return stop("未找到唯一的 Microduck 视频源");
      asked = true;
      send({type:"startSession", peerId:choices[0].id});
    } else if (m.type === "sessionStarted" && asked && !pc && valid(m.sessionId)) {
      session = m.sessionId;
      startPeer();
    } else if (m.type === "peer" && pc && m.sessionId === session) {
      if (m.sdp?.type === "offer" && typeof m.sdp.sdp === "string" && m.sdp.sdp.length <= 131072) {
        await pc.setRemoteDescription(m.sdp);
        if (done) return;
        for (const ice of pending.splice(0)) await pc.addIceCandidate(ice);
        const answer = await pc.createAnswer();
        if (done) return;
        await pc.setLocalDescription(answer);
        peer({sdp:{type:"answer",sdp:answer.sdp}});
      } else if (m.ice && typeof m.ice.candidate === "string" && m.ice.candidate.length <= 8192
                 && Number.isInteger(m.ice.sdpMLineIndex)) {
        if (pc.remoteDescription) await pc.addIceCandidate(m.ice);
        else if (pending.length < 128) pending.push(m.ice);
      }
    } else if (["error","sessionRejected","endSession"].includes(m.type)) {
      stop("视频会话已结束，请先检查 Studio 画面");
    }
  }
  ws.onmessage = ev => {
    if (typeof ev.data !== "string" || ev.data.length > 262144) return stop("信令有误");
    serial = serial.then(() => signal(JSON.parse(ev.data))).catch(() => stop("协商失败，请核对 mediad 的版本"));
  };
  ws.onclose = ws.onerror = () => stop("未连接到相机信令服务，请检查本机配置和主板服务。");
  return close;
}
