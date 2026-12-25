// Optional recording of the annotated canvas only. No camera or microphone access.
const MAX_BYTES = 20 * 1024 * 1024;
const LOG_DIR = /^results\/follow\/\d{8}-\d{6}-[a-f0-9]{8}$/;

async function saveClip(log, clip) {
  if (!LOG_DIR.test(log) || location.protocol !== "http:" || location.hostname !== "127.0.0.1") {
    throw Error("没有本机记录目录");
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  const options = {mode:"same-origin", redirect:"error", cache:"no-store", signal:controller.signal};
  try {
    const state = await fetch("/api/console", options);
    if (!state.ok) throw Error("无法确认本机控制台");
    const {token, log:current} = await state.json();
    if (typeof token !== "string" || !token) throw Error("无法确认本机控制台");
    if (current !== undefined && current !== log) throw Error("跟随记录已变化");
    const result = await fetch("/api/control/video", {
      ...options, method:"POST", body:clip,
      headers:{"Content-Type":clip.type, "X-Microduck-Token":token, "X-Microduck-Log":log}
    });
    const {saved, error} = await result.json();
    if (!result.ok || error || typeof saved !== "string" || !saved) throw Error("未确认保存");
    return saved;
  } finally {
    clearTimeout(timeout);
  }
}

export function trialVideo(view, checkbox, statusEl) {
  let trial = null, download = null;
  const say = message => { statusEl.textContent = message; };
  checkbox.autocomplete = "off";
  checkbox.checked = false;
  say("默认不录像。勾选后只录本轮标记画面，无声音。");

  function offerDownload(clip, log) {
    const link = document.createElement("a");
    const stem = log ? log.split("/").pop() : "follow-" + Date.now();
    link.download = stem + (clip.type === "video/mp4" ? ".mp4" : ".webm");
    download = URL.createObjectURL(clip);
    link.href = download;
    link.textContent = "下载本轮录像";
    say("未确认录像已写入本机目录，请在关闭网页前手动保存。");
    statusEl.append(" ", link);
  }

  function release(t) {
    clearTimeout(t.limit);
    clearTimeout(t.fallback);
    for (const track of t.stream.getTracks()) track.stop();
  }

  async function finish(t) {
    if (trial !== t || t.saving) return;
    t.saving = true;
    release(t);
    try {
      if (t.failed || !t.bytes) {
        say(t.failed || "未录到视频帧。请检查相机画面。");
        return;
      }
      say("录像保存中，请保持页面打开。");
      const clip = new Blob(t.chunks, {type:t.mime});
      // A stop can race the response that identifies the run. Never guess its path.
      if (!t.log) await new Promise(resolve => {
        const timer = setTimeout(resolve, 1800);
        t.bound = () => { clearTimeout(timer); resolve(); };
      });
      try {
        say("录像已保存 · " + await saveClip(t.log, clip));
      } catch {
        offerDownload(clip, t.log);
      }
    } finally {
      trial = null;
      checkbox.checked = checkbox.disabled = false;
    }
  }

  function end() {
    const t = trial;
    if (!t || t.stopping || t.saving) return;
    t.stopping = true;
    clearTimeout(t.limit);
    t.fallback = setTimeout(() => {
      t.failed = "浏览器结束录像超时，未保存视频。";
      finish(t);
    }, 4000);
    try {
      if (t.recorder.state !== "inactive") t.recorder.stop();
    } catch {
      t.failed = "录制未正常结束，未保存视频。";
      finish(t);
    }
  }

  function begin() {
    if (trial) return false;
    if (!checkbox.checked) return true;
    if (download) URL.revokeObjectURL(download);
    download = null;
    let stream;
    try {
      const format = ["video/webm;codecs=vp8", "video/webm", "video/mp4"]
        .find(type => MediaRecorder.isTypeSupported(type));
      if (!format) throw Error("没有可用的编码器");
      stream = view.captureStream(10);
      const recorder = new MediaRecorder(stream, {mimeType:format, videoBitsPerSecond:1500000});
      const t = {stream, recorder, chunks:[], bytes:0, mime:format.split(";")[0], log:""};
      recorder.ondataavailable = ({data}) => {
        if (trial !== t || t.failed || t.saving || !data.size) return;
        t.bytes += data.size;
        if (t.bytes > MAX_BYTES) {
          t.failed = "录像超过 20 MiB，未保存视频。";
          t.chunks = [];
          end();
        } else t.chunks.push(data);
      };
      recorder.onerror = () => {
        if (trial !== t || t.saving) return;
        t.failed = "浏览器录制失败，未保存视频。";
        end();
      };
      recorder.onstop = () => finish(t);
      trial = t;
      recorder.start(1000);
      t.limit = setTimeout(() => { if (trial === t) end(); }, 24000);
      checkbox.disabled = true;
      say("正在录制带标记的画面 · 无声 · 最长 24 秒");
      return true;
    } catch {
      if (stream) for (const track of stream.getTracks()) track.stop();
      trial = null;
      say("无法开始录像，本次未启动跟随。可取消录像选项再试。");
      return false;
    }
  }

  function bind(log) {
    if (!trial || trial.log || typeof log !== "string" || !LOG_DIR.test(log)) return;
    trial.log = log;
    trial.bound?.();
  }
  return {begin, bind, end};
}
