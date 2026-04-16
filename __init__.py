import os
import sys
import torch
import numpy as np
import subprocess
import json
import struct
import re
import random
import time
import shutil
import folder_paths
from PIL import Image, ImageOps

VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.m4v', '.mpg', '.mpeg', '.3gp'}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tiff', '.tif', '.gif', '.ico', '.jfif', '.ppm', '.pgm'}


# ==================== ffmpeg 路径 ====================
def get_ffmpeg_path():
    try:
        cd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        for p in [os.path.join(cd, "ffmpeg.exe"), os.path.join(cd, "bin", "ffmpeg.exe"),
                  os.path.join(cd, "ffmpeg", "ffmpeg.exe")]:
            if os.path.isfile(p): return p
        f = shutil.which("ffmpeg")
        if f: return f
    except: pass
    return "ffmpeg"


def get_ffprobe_path():
    try:
        cd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        for p in [os.path.join(cd, "ffprobe.exe"), os.path.join(cd, "bin", "ffprobe.exe"),
                  os.path.join(cd, "ffmpeg", "ffprobe.exe")]:
            if os.path.isfile(p): return p
        f = shutil.which("ffprobe")
        if f: return f
    except: pass
    return "ffprobe"


FFMPEG = get_ffmpeg_path()
FFPROBE = get_ffprobe_path()
print(f"[B站-此生已陷] ffmpeg: {FFMPEG}")
print(f"[B站-此生已陷] ffprobe: {FFPROBE}")


# ==================== 进度条支持 ====================
_pbar_server = None
try:
    import server as _sv
    _pbar_server = _sv.PromptServer.instance
except:
    pass


def _send_progress(node_id, value, max_val):
    if _pbar_server and node_id:
        try:
            _pbar_server.send_sync("progress", {
                "node": str(node_id), "value": value, "max": max_val,
            })
        except: pass


# ==================== ffmpeg 工具 ====================
def _run_popen(cmd):
    kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kw["startupinfo"] = si
    return subprocess.Popen(cmd, **kw)


def run_cmd(cmd, timeout=60):
    try:
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "timeout": timeout}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            kw["startupinfo"] = si
        p = subprocess.run(cmd, **kw)
        return p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired: return b"", b"", -1
    except Exception as e:
        print(f"[B站-此生已陷] 命令失败: {e}"); return b"", b"", -1


# ==================== 视频信息 ====================
def get_video_info(vp):
    stdout, _, rc = run_cmd([FFPROBE, "-v", "quiet", "-print_format", "json",
                              "-show_format", "-show_streams", vp], 30)
    if rc != 0 or not stdout: return _fallback_info(vp)
    try: info = json.loads(stdout.decode("utf-8", errors="replace"))
    except: return _fallback_info(vp)
    vs = as_ = None
    for s in info.get("streams", []):
        ct = s.get("codec_type", "")
        if ct == "video" and not vs: vs = s
        elif ct == "audio" and not as_: as_ = s
    fps = 24.0
    if vs:
        for rs in [vs.get("r_frame_rate", ""), vs.get("avg_frame_rate", "")]:
            if rs and "/" in rs:
                try:
                    n, d = [float(x) for x in rs.split("/")]
                    if d > 0 and 1 < n/d < 120: fps = n/d; break
                except: continue
            elif rs:
                try:
                    v = float(rs)
                    if 1 < v < 120: fps = v; break
                except: continue
    w = int(vs.get("width", 0)) if vs else 0
    h = int(vs.get("height", 0)) if vs else 0
    total = 0
    if vs:
        try: total = int(vs.get("nb_frames", 0))
        except: pass
    dur = 0
    try: dur = float(info.get("format", {}).get("duration", 0))
    except: pass
    if dur <= 0 and vs:
        try: dur = float(vs.get("duration", 0))
        except: pass
    if total == 0 and dur > 0: total = int(dur * fps)
    ha = as_ is not None; asr, ach = 44100, 2
    if as_:
        try: asr = int(as_.get("sample_rate", 44100))
        except: pass
        try: ach = int(as_.get("channels", 2))
        except: pass
    vcodec = vs.get("codec_name", "").lower() if vs else ""
    fmt_name = info.get("format", {}).get("format_name", "").lower()
    return {"width": w, "height": h, "fps": fps, "total_frames": total,
            "has_audio": ha, "audio_sample_rate": asr, "audio_channels": ach,
            "duration": dur, "vcodec": vcodec, "format_name": fmt_name}


def _fallback_info(vp):
    _, stderr, _ = run_cmd([FFMPEG, "-i", vp, "-f", "null", "-"], 30)
    txt = ""
    try: txt = stderr.decode("utf-8", errors="replace")
    except:
        try: txt = stderr.decode("gbk", errors="replace")
        except: pass
    w, h, fps, ha, asr, ach, dur = 0, 0, 24.0, False, 44100, 2, 0
    m = re.search(r'Stream.*Video:.*?(\d{2,5})x(\d{2,5})', txt)
    if m: w, h = int(m.group(1)), int(m.group(2))
    m = re.search(r'(\d+(?:\.\d+)?)\s*fps', txt)
    if m: fps = float(m.group(1))
    if re.search(r'Stream.*Audio:', txt):
        ha = True
        m = re.search(r'Audio:.*?(\d{4,6})\s*Hz', txt)
        if m: asr = int(m.group(1))
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+)\.(\d+)', txt)
    if m:
        hh, mm, ss, ms = m.groups()
        dur = int(hh)*3600+int(mm)*60+int(ss)+int(ms)/100.0
    total = int(dur*fps) if dur > 0 else 0
    return {"width": w, "height": h, "fps": fps, "total_frames": total,
            "has_audio": ha, "audio_sample_rate": asr, "audio_channels": ach,
            "duration": dur, "vcodec": "", "format_name": ""}


# ==================== 流式帧读取 ====================
def extract_frames_streaming(vp, sw, sh, start_frame=0, max_frames=0,
                              fps=24.0, target_fps=0, tw=0, th=0,
                              expected_total=0, node_id=None):
    cmd = [FFMPEG]
    if start_frame > 0: cmd.extend(["-ss", f"{start_frame/fps:.4f}"])
    cmd.extend(["-i", vp, "-v", "quiet"])
    vf = []
    if target_fps > 0: vf.append(f"fps={target_fps}")
    if tw > 0 and th > 0: vf.append(f"scale={tw}:{th}")
    elif tw > 0: vf.append(f"scale={tw}:-2")
    elif th > 0: vf.append(f"scale=-2:{th}")
    if vf: cmd.extend(["-vf", ",".join(vf)])
    if max_frames > 0: cmd.extend(["-frames:v", str(max_frames)])
    cmd.extend(["-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])

    ow, oh = sw, sh
    if tw > 0 and th > 0: ow, oh = tw, th
    elif tw > 0:
        ow = tw; oh = int(round(sh * tw / sw))
        if oh % 2: oh += 1
    elif th > 0:
        oh = th; ow = int(round(sw * th / sh))
        if ow % 2: ow += 1

    frame_size = ow * oh * 3
    if frame_size == 0: return None, 0, 0

    est_total = expected_total
    if max_frames > 0:
        est_total = min(max_frames, est_total) if est_total > 0 else max_frames
    if est_total <= 0: est_total = 100

    proc = _run_popen(cmd)
    frames_list = []
    count = 0
    buf = b""
    CHUNK = max(frame_size * 8, 1024 * 1024)

    try:
        while True:
            data = proc.stdout.read(CHUNK)
            if not data: break
            buf += data
            while len(buf) >= frame_size:
                raw = buf[:frame_size]
                buf = buf[frame_size:]
                frame = np.frombuffer(raw, dtype=np.uint8).reshape(oh, ow, 3)
                frames_list.append(frame)
                count += 1
                if count % max(1, min(10, est_total // 20)) == 0 or count == 1:
                    _send_progress(node_id, min(count, est_total), est_total)
        proc.wait()
    except Exception as e:
        print(f"[B站-此生已陷] 流式读取异常: {e}")
        try: proc.kill()
        except: pass

    if not frames_list: return None, 0, 0

    _send_progress(node_id, est_total, est_total)
    arr = np.stack(frames_list, axis=0)
    del frames_list
    t = torch.from_numpy(arr).float().div_(255.0)
    del arr
    return t, ow, oh


# ==================== 音频 ====================
def extract_audio(vp, sr=44100, ch=2, start_frame=0, max_frames=0, fps=24.0, target_fps=0, dur=0):
    cmd = [FFMPEG]
    if start_frame > 0: cmd.extend(["-ss", f"{start_frame/fps:.4f}"])
    cmd.extend(["-i", vp, "-v", "quiet", "-vn"])
    if max_frames > 0:
        ofps = target_fps if target_fps > 0 else fps
        cmd.extend(["-t", f"{max_frames/ofps:.4f}"])
    cmd.extend(["-acodec", "pcm_f32le", "-ar", str(sr), "-ac", str(ch), "-f", "wav", "pipe:1"])
    stdout, _, _ = run_cmd(cmd, 300)
    if not stdout or len(stdout) < 100: return None
    try: return _parse_wav(stdout, sr, ch)
    except: return None


def _parse_wav(data, sr, ch):
    if len(data) < 44 or data[:4] != b'RIFF': return None
    pos = 12
    while pos < len(data) - 8:
        cid = data[pos:pos+4]; csz = struct.unpack('<I', data[pos+4:pos+8])[0]
        if cid == b'data':
            s = pos + 8; sz = min(csz, len(data) - s)
            pcm = data[s:s+sz]; pcm = pcm[:(len(pcm)//4)*4]
            a = np.frombuffer(pcm, dtype=np.float32); ns = len(a) // ch
            if ns == 0: return None
            a = a[:ns*ch].reshape(ns, ch)
            return {"waveform": torch.from_numpy(a.copy()).float().permute(1, 0).unsqueeze(0), "sample_rate": sr}
        pos += 8 + csz
        if csz % 2: pos += 1
    return None


def make_silent(dur, sr=44100, ch=2):
    return {"waveform": torch.zeros(1, ch, max(int(dur * sr), sr)), "sample_rate": sr}


# ==================== 视频预览优化 ====================
def _can_copy_stream(info, start_frame, max_frames, tfps, tw, th):
    fmt = info.get("format_name", "")
    if "mp4" not in fmt and "m4a" not in fmt and "mov" not in fmt: return False
    vcodec = info.get("vcodec", "")
    if vcodec not in ("h264", "avc", "avc1"): return False
    if tfps > 0 or tw > 0 or th > 0: return False
    return True


def create_preview(vp, info, sfps, start_frame, max_frames, tfps, tw, th, temp_dir):
    try:
        fn = f"csyx_{int(time.time()*1000)}.mp4"
        fp = os.path.join(temp_dir, fn)
        has_audio = info.get("has_audio", False)
        use_copy = _can_copy_stream(info, start_frame, max_frames, tfps, tw, th)

        if use_copy and start_frame == 0 and max_frames == 0:
            try: os.link(vp, fp)
            except (OSError, NotImplementedError): shutil.copy2(vp, fp)
            if os.path.isfile(fp) and os.path.getsize(fp) > 100:
                print(f"[B站-此生已陷] 🎬 预览(直接复制): {os.path.getsize(fp)/1024:.0f}KB")
                return fn

        cmd = [FFMPEG, "-y"]
        if start_frame > 0: cmd.extend(["-ss", f"{start_frame/sfps:.4f}"])
        cmd.extend(["-i", vp])
        ofps = tfps if tfps > 0 else sfps
        if max_frames > 0: cmd.extend(["-t", f"{max_frames/ofps:.4f}"])

        if use_copy:
            cmd.extend(["-c:v", "copy"])
            if has_audio: cmd.extend(["-c:a", "copy"])
            else: cmd.extend(["-an"])
            cmd.extend(["-movflags", "+faststart", "-v", "quiet", fp])
        else:
            vf = []
            if tfps > 0: vf.append(f"fps={tfps}")
            if tw > 0 and th > 0: vf.append(f"scale={tw}:{th}")
            elif tw > 0: vf.append(f"scale={tw}:-2")
            elif th > 0: vf.append(f"scale=-2:{th}")
            if vf: cmd.extend(["-vf", ",".join(vf)])
            cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                         "-crf", "28", "-movflags", "+faststart"])
            if has_audio: cmd.extend(["-c:a", "aac", "-b:a", "128k", "-ac", "2"])
            else: cmd.extend(["-an"])
            cmd.extend(["-v", "quiet", fp])

        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "timeout": 600}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            kw["startupinfo"] = si
        proc = subprocess.run(cmd, **kw)
        if proc.returncode != 0 or not os.path.isfile(fp) or os.path.getsize(fp) < 100:
            if use_copy:
                print("[B站-此生已陷] ⚠️ copy流失败，回退到编码")
                return _create_preview_encode(vp, has_audio, sfps, start_frame, max_frames, tfps, tw, th, temp_dir)
            return None
        mode_str = "copy流" if use_copy else "编码"
        print(f"[B站-此生已陷] 🎬 预览({mode_str}): {os.path.getsize(fp)/1024:.0f}KB")
        return fn
    except: return None


def _create_preview_encode(vp, has_audio, sfps, start_frame, max_frames, tfps, tw, th, temp_dir):
    try:
        fn = f"csyx_{int(time.time()*1000)}_enc.mp4"
        fp = os.path.join(temp_dir, fn)
        cmd = [FFMPEG, "-y"]
        if start_frame > 0: cmd.extend(["-ss", f"{start_frame/sfps:.4f}"])
        cmd.extend(["-i", vp])
        ofps = tfps if tfps > 0 else sfps
        if max_frames > 0: cmd.extend(["-t", f"{max_frames/ofps:.4f}"])
        vf = []
        if tfps > 0: vf.append(f"fps={tfps}")
        if tw > 0 and th > 0: vf.append(f"scale={tw}:{th}")
        elif tw > 0: vf.append(f"scale={tw}:-2")
        elif th > 0: vf.append(f"scale=-2:{th}")
        if vf: cmd.extend(["-vf", ",".join(vf)])
        cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                     "-crf", "28", "-movflags", "+faststart"])
        if has_audio: cmd.extend(["-c:a", "aac", "-b:a", "128k", "-ac", "2"])
        else: cmd.extend(["-an"])
        cmd.extend(["-v", "quiet", fp])
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "timeout": 600}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            kw["startupinfo"] = si
        proc = subprocess.run(cmd, **kw)
        if proc.returncode != 0 or not os.path.isfile(fp) or os.path.getsize(fp) < 100: return None
        print(f"[B站-此生已陷] 🎬 预览(回退编码): {os.path.getsize(fp)/1024:.0f}KB")
        return fn
    except: return None


# ==================== 文件扫描 ====================
def _get_input_video_files():
    files = []
    input_dir = folder_paths.get_input_directory()
    if not os.path.isdir(input_dir): return files
    for f in sorted(os.listdir(input_dir)):
        if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS: files.append(f)
    return files


def _get_input_image_files():
    files = []
    input_dir = folder_paths.get_input_directory()
    if not os.path.isdir(input_dir): return files
    for f in sorted(os.listdir(input_dir)):
        if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS: files.append(f)
    return files


# ==================== 图片加载工具 ====================
def _load_image(path):
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if hasattr(img, "n_frames") and img.n_frames > 1:
        img.seek(0)
    img = img.convert("RGB")
    img_np = np.array(img).astype(np.float32) / 255.0
    img_tensor = torch.from_numpy(img_np).unsqueeze(0)
    return img_tensor


# ==================== 前端 JS：视频节点 ====================
VIDEO_PREVIEW_JS = r"""
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    document.querySelectorAll("video[data-csyx]").forEach(v => {
        if (v.src && v.paused && v._csyx_should_play) v.play().catch(() => {});
    });
});

app.registerExtension({
    name: "B站-此生已陷.视频加载",
    async beforeRegisterNodeDef(nodeType, nodeData, appInstance) {
        if (nodeData.name !== "B站-此生已陷-视频加载节点") return;

        function forwardToCanvas(e) {
            e.preventDefault(); e.stopPropagation();
            const cvs = app?.canvas?.canvas;
            if (!cvs) return;
            if (e instanceof WheelEvent) cvs.dispatchEvent(new WheelEvent(e.type, e));
            else cvs.dispatchEvent(new MouseEvent(e.type, e));
        }

        function ensureUploadButton(node) {
            if (node._csyx_upload_btn) return;
            const w = node.addWidget("button", "选择视频上传", null, () => {
                const fi = document.createElement("input");
                fi.type = "file"; fi.accept = "video/*";
                fi.onchange = async () => {
                    if (!fi.files || !fi.files.length) return;
                    try {
                        const body = new FormData();
                        body.append("image", fi.files[0]); body.append("subfolder", ""); body.append("type", "input");
                        const resp = await api.fetchApi("/upload/image", { method: "POST", body });
                        if (resp.status === 200) {
                            const data = await resp.json(); const fname = data.name;
                            const vw = node.widgets?.find(w => w.name === "视频");
                            if (vw) {
                                const lr = await api.fetchApi("/csyx/video_list", { method: "GET" });
                                if (lr.status === 200) { vw.options.values = (await lr.json()).files || [fname]; }
                                else { if (!vw.options.values.includes(fname)) { vw.options.values.push(fname); vw.options.values.sort(); } }
                                vw.value = fname;
                            }
                            const src = api.apiURL("/view?" + new URLSearchParams({ filename: fname, subfolder: "", type: "input", format: "video/mp4" }).toString());
                            ensureVideoWidget(node); setVideoSrc(node, src);
                        }
                    } catch(e) { console.error("[B站-此生已陷] 上传失败:", e); alert("视频上传失败: " + e.message); }
                };
                fi.click();
            });
            w._csyx_orig_type = w.type; node._csyx_upload_btn = w;
        }

        function ensureVideoWidget(node) {
            if (node._csyx_video) return;
            const el = document.createElement("video");
            el.setAttribute("data-csyx", "1");
            el.loop = true; el.autoplay = true; el.playsInline = true; el.muted = true; el.crossOrigin = "anonymous";
            Object.assign(el.style, { width: "100%", display: "block", background: "transparent", objectFit: "contain", outline: "none", border: "none", borderRadius: "4px", margin: "0", padding: "0" });
            node._csyx_video = el; node._csyx_ar = 16/9; node._csyx_visible = true;
            el.addEventListener("loadedmetadata", () => { if (el.videoWidth && el.videoHeight) { node._csyx_ar = el.videoWidth / el.videoHeight; adjustHeight(node); } });
            el.addEventListener("mouseenter", () => { if (el._csyx_should_play && el.src) el.muted = false; });
            el.addEventListener("mouseleave", () => { el.muted = true; });
            ["wheel"].forEach(ev => el.addEventListener(ev, forwardToCanvas, { passive: false }));
            ["mousedown","mouseup","click","dblclick"].forEach(ev => el.addEventListener(ev, forwardToCanvas));
            el.addEventListener("contextmenu", (e) => {
                e.preventDefault(); e.stopPropagation();
                if (app?.canvas) app.canvas.processContextMenu(node, e);
            });
            const w = node.addDOMWidget("csyx_video", "custom", el, { serialize: false, hideOnZoom: false, getValue() { return null; }, setValue() {} });
            node._csyx_widget = w;
            if (w.element && w.element !== el) {
                w.element.addEventListener("wheel", forwardToCanvas, { passive: false });
                w.element.addEventListener("mousedown", forwardToCanvas);
            }
        }

        function setVideoSrc(node, src) {
            if (!node._csyx_video || !src) return;
            node.properties = node.properties || {}; node.properties._csyx_src = src;
            const el = node._csyx_video; el.src = src; el.muted = true; el.load(); el._csyx_should_play = true; el.play().catch(() => {});
        }

        function adjustHeight(node) {
            const curW = node.size?.[0] || 300; let wh = 0;
            for (const wgt of (node.widgets || [])) { if (wgt === node._csyx_widget) continue; if (wgt.type === "hidden") continue; wh += (wgt.computedHeight || 22) + 4; }
            const hdr = (typeof LiteGraph !== "undefined" && LiteGraph.NODE_TITLE_HEIGHT) || 26;
            let vh = Math.max(80, (curW - 16) / (node._csyx_ar || 16/9));
            node.setSize([curW, hdr + wh + vh + 20]);
            node.graph?.setDirtyCanvas?.(true, true); app?.graph?.setDirtyCanvas?.(true, true);
        }

        function updateWidgetVisibility(node) {
            const bt = node.widgets?.find(w => w.name === "批量模式"); const isBatch = bt ? bt.value : false;
            const bOnly = ["文件夹路径","视频编号","索引模式"]; const sOnly = ["视频","选择视频上传"];
            for (const wgt of (node.widgets || [])) {
                if (bOnly.includes(wgt.name)) { if (isBatch) wgt.type = wgt._csyx_orig_type || wgt.type; else { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; wgt.type = "hidden"; } }
                else if (sOnly.includes(wgt.name)) { if (!isBatch) wgt.type = wgt._csyx_orig_type || wgt.type; else { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; wgt.type = "hidden"; } }
            }
            adjustHeight(node);
        }

        const origCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function() {
            if (origCreated) origCreated.apply(this, arguments); const node = this;
            setTimeout(() => {
                for (const wgt of (node.widgets || [])) wgt._csyx_orig_type = wgt.type;
                const bt = node.widgets?.find(w => w.name === "批量模式");
                if (bt) { const oc = bt.callback; bt.callback = function(v) { if (oc) oc.call(this, v); updateWidgetVisibility(node); }; }
                const vs = node.widgets?.find(w => w.name === "视频");
                if (vs) { const oc2 = vs.callback; vs.callback = function(v) { if (oc2) oc2.call(this, v); if (v && v !== "无视频文件") { const src = api.apiURL("/view?" + new URLSearchParams({ filename: v, subfolder: "", type: "input", format: "video/mp4" }).toString()); ensureVideoWidget(node); setVideoSrc(node, src); } }; }
                ensureUploadButton(node); ensureVideoWidget(node); updateWidgetVisibility(node);
            }, 50);
        };

        const origExec = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function(message) {
            if (origExec) origExec.apply(this, arguments); if (!message) return;
            if (message.actual_index !== undefined) { const w = this.widgets?.find(w => w.name === "视频编号"); if (w) w.value = message.actual_index[0]; }
            ensureUploadButton(this); ensureVideoWidget(this);
            if (message.direct_preview && message.direct_preview.length > 0) {
                const i = message.direct_preview[0];
                const src = api.apiURL("/view?" + new URLSearchParams({ filename: i.filename, subfolder: i.subfolder || "", type: i.type || "input", format: "video/mp4" }).toString());
                this.properties = this.properties || {};
                this.properties._csyx_src = src;
                if (i.width) this._csyx_vw = i.width;
                if (i.height) this._csyx_vh = i.height;
                if (i.fps) this._csyx_vfps = i.fps;
                if (i.frames) this._csyx_vframes = i.frames;
                setVideoSrc(this, src);
            }
            if (message.video && message.video.length > 0) {
                const v = message.video[0];
                const src = api.apiURL("/view?" + new URLSearchParams(typeof v === "string" ? { filename: v, subfolder: "", type: "temp", format: "video/mp4" } : { filename: v.filename, subfolder: v.subfolder || "", type: v.type || "temp", format: "video/mp4" }).toString());
                this.properties = this.properties || {}; this.properties._csyx_src = src;
                if (typeof v === "object" && v) {
                    if (v.width) this._csyx_vw = v.width;
                    if (v.height) this._csyx_vh = v.height;
                    if (v.fps) this._csyx_vfps = v.fps;
                    if (v.frames) this._csyx_vframes = v.frames;
                }
                setVideoSrc(this, src);
            }
            adjustHeight(this);
        };

        const origConf = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function(config) {
            if (origConf) origConf.apply(this, arguments); const node = this;
            setTimeout(() => {
                for (const wgt of (node.widgets || [])) { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; }
                ensureUploadButton(node); ensureVideoWidget(node); updateWidgetVisibility(node);
                if (node.properties?._csyx_src) setVideoSrc(node, node.properties._csyx_src);
                adjustHeight(node);
            }, 300);
        };

        const origDraw = nodeType.prototype.onDrawForeground;
        nodeType.prototype.onDrawForeground = function(ctx) {
            if (origDraw) origDraw.apply(this, arguments);
            const el = this._csyx_video; const src = this.properties?._csyx_src;
            if (!el || !src) return;
            if (!el.src || el.src === "" || el.src === location.href) { el.src = src; el.load(); el._csyx_should_play = true; el.play().catch(() => {}); }
        };

        const origExtra = nodeType.prototype.getExtraMenuOptions;
        nodeType.prototype.getExtraMenuOptions = function(_, options) {
            if (origExtra) origExtra.apply(this, arguments);
            const vw = this._csyx_vw, vh = this._csyx_vh, vfps = this._csyx_vfps, vframes = this._csyx_vframes;
            const parts = [];
            if (vw && vh) parts.push(vw + "x" + vh);
            if (vfps) parts.push(vfps + "fps");
            if (vframes) parts.push(vframes + "frames");
            if (parts.length > 0) {
                options.unshift({ content: parts.join("@"), disabled: true });
            }
        };
    }
});
"""

# ==================== 前端 JS：图片节点 ====================
IMAGE_PREVIEW_JS = r"""
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

app.registerExtension({
    name: "CsShengYiXian.ImageLoader",
    async beforeRegisterNodeDef(nodeType, nodeData, appInstance) {
        if (nodeData.name !== "B站-此生已陷-图片加载节点") return;

        var PAD = 14;
        var GAP = 4;
        var BOTTOM_PAD = 16;

        /* ---- 纯 Canvas 绘制方案：不用 DOM widget，图片直接画在 canvas 上，保证不溢出 ---- */

        function getNodeWidth(node) {
            return (node.size && node.size[0]) ? node.size[0] : 300;
        }

        function getImgH(node) {
            var w = getNodeWidth(node);
            var ar = (node._csyx_img_ar && node._csyx_img_ar > 0) ? node._csyx_img_ar : (4 / 3);
            return Math.max(80, Math.floor((w - PAD * 2) / ar));
        }

        function adjustHeight(node) {
            if (!node) return;
            var w = getNodeWidth(node);
            var imgH = getImgH(node);
            if (!isFinite(imgH) || imgH < 80) imgH = 200;

            // 找最后一个可见 widget 的 bottom 位置
            var titleH = 26;
            if (typeof LiteGraph !== "undefined" && LiteGraph.NODE_TITLE_HEIGHT) {
                titleH = LiteGraph.NODE_TITLE_HEIGHT;
            }
            var lastBottom = titleH;
            var ws = node.widgets || [];
            for (var i = 0; i < ws.length; i++) {
                var wg = ws[i];
                if (!wg || wg.type === "hidden") continue;
                if (typeof wg.last_y === "number") {
                    var wh = (wg.computedHeight && wg.computedHeight > 0) ? wg.computedHeight : 22;
                    lastBottom = Math.max(lastBottom, wg.last_y + wh);
                }
            }
            var totalH = lastBottom + imgH + BOTTOM_PAD;
            if (!isFinite(totalH) || totalH < 100) totalH = 300;

            // 只在高度变化时调用 setSize，避免无限循环
            var curH = node.size ? node.size[1] : 0;
            if (Math.abs(curH - totalH) > 2) {
                node.setSize([w, totalH]);
            }
            if (node.graph && node.graph.setDirtyCanvas) node.graph.setDirtyCanvas(true, true);
        }

        /* 加载图片（仅用隐藏 <img> 预加载，实际绘制在 onDrawForeground 中） */
        function doLoadImage(node, filename, subfolder, type) {
            try {
                if (!node || !filename) return;
                var src = api.apiURL("/view?" + new URLSearchParams({
                    filename: filename,
                    subfolder: subfolder || "",
                    type: type || "input"
                }).toString());
                node.properties = node.properties || {};
                node.properties._csyx_img_src = src;
                node.properties._csyx_img_fname = filename;
                node.properties._csyx_img_subfolder = subfolder || "";
                node.properties._csyx_img_type = type || "input";

                // 用隐藏 img 预加载
                var img = new Image();
                img.onload = function() {
                    node._csyx_img_w = img.naturalWidth;
                    node._csyx_img_h = img.naturalHeight;
                    node._csyx_img_ar = img.naturalWidth / img.naturalHeight;
                    node._csyx_img_loaded = img;
                    node.previewMediaType = "image";
                    node.images = [{ filename: node.properties._csyx_img_fname || "", subfolder: node.properties._csyx_img_subfolder || "", type: node.properties._csyx_img_type || "input" }];
                    adjustHeight(node);
                };
                img.onerror = function() {
                    node._csyx_img_ar = 4 / 3;
                    adjustHeight(node);
                };
                img.src = src;
            } catch(e) { console.error("[csyx] loadImage error:", e); }
        }

        /* 上传按钮 */
        function ensureUploadBtn(node) {
            if (node._csyx_upload_btn) return;
            try {
                var bw = node.addWidget("button", "选择图片上传", null, function() {
                    var fi = document.createElement("input");
                    fi.type = "file"; fi.accept = "image/*";
                    fi.onchange = function() {
                        if (!fi.files || !fi.files.length) return;
                        var body = new FormData();
                        body.append("image", fi.files[0]);
                        body.append("subfolder", "");
                        body.append("type", "input");
                        api.fetchApi("/upload/image", { method: "POST", body }).then(function(resp) {
                            if (resp.status !== 200) throw new Error("status " + resp.status);
                            return resp.json();
                        }).then(function(data) {
                            var fname = data.name;
                            var ws = node.widgets || [];
                            var iw = null;
                            for (var j = 0; j < ws.length; j++) { if (ws[j].name === "图片") { iw = ws[j]; break; } }
                            if (iw && iw.options) {
                                api.fetchApi("/csyx/image_list", { method: "GET" }).then(function(lr) {
                                    if (lr.status === 200) return lr.json();
                                    return { files: [fname] };
                                }).then(function(jd) {
                                    if (jd && jd.files) iw.options.values = jd.files;
                                    iw.value = fname;
                                });
                            }
                            doLoadImage(node, fname, "", "input");
                        }).catch(function(e) {
                            console.error("[csyx] upload error:", e);
                        });
                    };
                    fi.click();
                });
                node._csyx_upload_btn = bw;
            } catch(e) { console.error("[csyx] ensureUploadBtn error:", e); }
        }

        /* 批量/单文件模式切换 */
        function syncVisibility(node) {
            try {
                var ws = node.widgets || [];
                var bt = null;
                for (var i = 0; i < ws.length; i++) { if (ws[i].name === "批量模式") { bt = ws[i]; break; } }
                var isBatch = bt ? bt.value : false;
                for (var i = 0; i < ws.length; i++) {
                    var wgt = ws[i];
                    if (wgt.name === "文件夹路径" || wgt.name === "图片编号" || wgt.name === "索引模式") {
                        if (isBatch) { wgt.type = wgt._csyx_ot || wgt.type; }
                        else { if (!wgt._csyx_ot) wgt._csyx_ot = wgt.type; wgt.type = "hidden"; }
                    } else if (wgt.name === "图片" || wgt.name === "选择图片上传") {
                        if (!isBatch) { wgt.type = wgt._csyx_ot || wgt.type; }
                        else { if (!wgt._csyx_ot) wgt._csyx_ot = wgt.type; wgt.type = "hidden"; }
                    }
                }
                requestAnimationFrame(function() { adjustHeight(node); });
            } catch(e) { console.error("[csyx] syncVisibility error:", e); }
        }

        // ========== 生命周期 ==========

        var _onCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function() {
            if (_onCreated) _onCreated.apply(this, arguments);
            var nd = this;
            setTimeout(function() {
                try {
                    var ws = nd.widgets || [];
                    for (var i = 0; i < ws.length; i++) { ws[i]._csyx_ot = ws[i].type; }
                    var bt = null;
                    for (var i = 0; i < ws.length; i++) { if (ws[i].name === "批量模式") { bt = ws[i]; break; } }
                    if (bt) {
                        var _oc = bt.callback;
                        bt.callback = function(v) { if (_oc) _oc.call(this, v); syncVisibility(nd); };
                    }
                    var is = null;
                    for (var i = 0; i < ws.length; i++) { if (ws[i].name === "图片") { is = ws[i]; break; } }
                    if (is) {
                        var _oc2 = is.callback;
                        is.callback = function(v) {
                            if (_oc2) _oc2.call(this, v);
                            if (v && v !== "无图片文件") doLoadImage(nd, v, "", "input");
                        };
                    }
                    ensureUploadBtn(nd);
                    syncVisibility(nd);
                } catch(e) { console.error("[csyx] onCreated error:", e); }
            }, 50);
        };

        var _onResize = nodeType.prototype.onResize;
        nodeType.prototype.onResize = function() {
            if (_onResize) _onResize.apply(this, arguments);
            if (this._csyx_resizing) return;
            this._csyx_resizing = true;
            var self = this;
            setTimeout(function() {
                try { adjustHeight(self); } catch(e) {}
                self._csyx_resizing = false;
            }, 10);
        };

        var _onExec = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function(msg) {
            if (_onExec) _onExec.apply(this, arguments);
            if (!msg) return;
            try {
                if (msg.actual_index !== undefined) {
                    var ws = this.widgets || [];
                    for (var i = 0; i < ws.length; i++) {
                        if (ws[i].name === "图片编号") { ws[i].value = msg.actual_index[0]; break; }
                    }
                }
                ensureUploadBtn(this);
                if (msg.images && msg.images.length > 0) {
                    var im = msg.images[0];
                    doLoadImage(this, im.filename, im.subfolder, im.type);
                } else if (msg.preview_image && msg.preview_image.length > 0) {
                    var pi = msg.preview_image[0];
                    doLoadImage(this, pi.filename, pi.subfolder, pi.type);
                }
            } catch(e) { console.error("[csyx] onExecuted error:", e); }
        };

        var _onConf = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function(cfg) {
            if (_onConf) _onConf.apply(this, arguments);
            var nd = this;
            setTimeout(function() {
                try {
                    var ws = nd.widgets || [];
                    for (var i = 0; i < ws.length; i++) { if (!ws[i]._csyx_ot) ws[i]._csyx_ot = ws[i].type; }
                    ensureUploadBtn(nd);
                    syncVisibility(nd);
                    if (nd.properties && nd.properties._csyx_img_fname) {
                        doLoadImage(nd,
                            nd.properties._csyx_img_fname || "",
                            nd.properties._csyx_img_subfolder || "",
                            nd.properties._csyx_img_type || "input");
                    }
                } catch(e) { console.error("[csyx] onConfigure error:", e); }
            }, 300);
        };

        /* onDrawForeground：纯 Canvas 绘制图片 + 分辨率文字，完全在节点边界内 */
        var _onDraw = nodeType.prototype.onDrawForeground;
        nodeType.prototype.onDrawForeground = function(ctx) {
            if (_onDraw) _onDraw.apply(this, arguments);

            // 没有加载好的图片就不画
            var img = this._csyx_img_loaded;
            if (!img || !img.complete || img.naturalWidth <= 0) return;

            var nodeW = this.size ? this.size[0] : 300;
            var imgH = getImgH(this);
            if (!isFinite(imgH) || imgH < 80) imgH = 200;

            // 找最后一个可见 widget 的 bottom 作为图片绘制起点
            var drawY = 26;
            var ws = this.widgets || [];
            for (var i = 0; i < ws.length; i++) {
                var wg = ws[i];
                if (!wg || wg.type === "hidden") continue;
                if (typeof wg.last_y === "number") {
                    var wh = (wg.computedHeight && wg.computedHeight > 0) ? wg.computedHeight : 22;
                    drawY = Math.max(drawY, wg.last_y + wh + GAP);
                }
            }

            var drawX = PAD;
            var drawW = nodeW - PAD * 2;
            var drawH = imgH;

            // 圆角裁剪区域
            ctx.save();
            ctx.beginPath();
            var r = 4;
            ctx.moveTo(drawX + r, drawY);
            ctx.lineTo(drawX + drawW - r, drawY);
            ctx.quadraticCurveTo(drawX + drawW, drawY, drawX + drawW, drawY + r);
            ctx.lineTo(drawX + drawW, drawY + drawH - r);
            ctx.quadraticCurveTo(drawX + drawW, drawY + drawH, drawX + drawW - r, drawY + drawH);
            ctx.lineTo(drawX + r, drawY + drawH);
            ctx.quadraticCurveTo(drawX, drawY + drawH, drawX, drawY + drawH - r);
            ctx.lineTo(drawX, drawY + r);
            ctx.quadraticCurveTo(drawX, drawY, drawX + r, drawY);
            ctx.closePath();
            ctx.clip();

            // 背景
            ctx.fillStyle = "#1a1a1a";
            ctx.fillRect(drawX, drawY, drawW, drawH);

            // object-fit: contain 方式绘制图片
            var imgAr = img.naturalWidth / img.naturalHeight;
            var dx = drawX, dy = drawY, dw = drawW, dh = drawH;
            if (imgAr > drawW / drawH) {
                dh = drawW / imgAr;
                dy = drawY + (drawH - dh) / 2;
            } else {
                dw = drawH * imgAr;
                dx = drawX + (drawW - dw) / 2;
            }
            try { ctx.drawImage(img, dx, dy, dw, dh); } catch(e) {}

            // 恢复裁剪，分辨率文字画在节点底部（裁剪区域外）
            ctx.restore();

            // 分辨率文字：显示在节点底部
            if (this._csyx_img_w && this._csyx_img_h) {
                var nodeH = this.size ? this.size[1] : 300;
                ctx.save();
                ctx.fillStyle = "#888";
                ctx.font = "11px sans-serif";
                ctx.textAlign = "center";
                ctx.textBaseline = "bottom";
                ctx.fillText(this._csyx_img_w + " x " + this._csyx_img_h, nodeW / 2, nodeH - 8);
                ctx.restore();
            }
        };
    }
});

"""


# ==================== 写入 JS 文件 ====================
def _write_all_js():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js")
    os.makedirs(d, exist_ok=True)
    for fname, content in [("csyx_video_preview.js", VIDEO_PREVIEW_JS),
                            ("csyx_image_preview.js", IMAGE_PREVIEW_JS)]:
        p = os.path.join(d, fname)
        need = True
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    if f.read().strip() == content.strip(): need = False
            if need:
                with open(p, "w", encoding="utf-8") as f: f.write(content)
                print(f"[B站-此生已陷] ✅ {fname} 已更新")
        except Exception as e:
            print(f"[B站-此生已陷] ⚠️ {fname} 写入失败: {e}")

_write_all_js()


# ==================== API 路由 ====================
try:
    from aiohttp import web
    import server

    @server.PromptServer.instance.routes.get("/csyx/video_list")
    async def get_video_list(request):
        return web.json_response({"files": _get_input_video_files()})

    @server.PromptServer.instance.routes.get("/csyx/image_list")
    async def get_image_list(request):
        return web.json_response({"files": _get_input_image_files()})
except Exception as e:
    print(f"[B站-此生已陷] ⚠️ API路由注册失败: {e}")


# ==================== 索引计算（共用） ====================
def _calc_index(counters, uid, suffix, vidx, mode, total):
    key = str(uid) + suffix
    if mode == "固定":
        counters.pop(key, None)
        return min(vidx, total - 1)
    if mode == "递增":
        if key not in counters: counters[key] = vidx
        else: counters[key] += 1
        return counters[key] % total
    if mode == "递减":
        if key not in counters: counters[key] = vidx
        else: counters[key] -= 1
        return counters[key] % total
    if mode == "随机":
        r = random.randint(0, total - 1)
        counters[key] = r
        return r
    return vidx % total


# ==================== 视频加载节点 ====================
class VideoLoaderNode:
    _counters = {}

    @classmethod
    def INPUT_TYPES(cls):
        vf = _get_input_video_files()
        if not vf: vf = ["无视频文件"]
        return {
            "required": {
                "批量模式": ("BOOLEAN", {"default": False}),
                "视频": (vf, {"default": vf[0]}),
                "文件夹路径": ("STRING", {"default": "", "multiline": False, "placeholder": "视频文件夹路径，如 D:/videos"}),
                "视频编号": ("INT", {"default": 0, "min": 0, "max": 99999, "step": 1, "display": "number"}),
                "索引模式": (["固定", "递增", "递减", "随机"], {"default": "递增"}),
                "帧数读取上限": ("INT", {"default": 0, "min": 0, "max": 9999999, "step": 1, "display": "number",
                    "tooltip": "0=读取全部帧，设置数值可限制最大读取帧数，减少显存占用"}),
                "起始帧": ("INT", {"default": 0, "min": 0, "max": 9999999, "step": 1, "display": "number"}),
                "跳过前X帧": ("INT", {"default": 0, "min": 0, "max": 9999999, "step": 1, "display": "number"}),
                "间隔": ("INT", {"default": 1, "min": 1, "max": 100, "step": 1, "display": "number",
                    "tooltip": "每隔N帧取1帧，可大幅减少帧数和显存占用"}),
                "强制帧率": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 120.0, "step": 0.01, "display": "number"}),
                "自定义宽度": ("INT", {"default": 0, "min": 0, "max": 8192, "step": 2, "display": "number"}),
                "自定义高度": ("INT", {"default": 0, "min": 0, "max": 8192, "step": 2, "display": "number"}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("IMAGE", "AUDIO", "VHS_VIDEOINFO", "FLOAT", "INT")
    RETURN_NAMES = ("图像", "音频", "视频信息", "输出帧率", "帧数")
    FUNCTION = "load_video"
    CATEGORY = "B站-此生已陷"
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **kwargs): return float("NaN")

    def load_video(self, **kwargs):
        batch_mode = kwargs.get("批量模式", False)
        video_file = kwargs.get("视频", "")
        folder = kwargs.get("文件夹路径", "").strip().strip('"').strip("'")
        vidx = kwargs.get("视频编号", 0)
        mode = kwargs.get("索引模式", "递增")
        mf = kwargs.get("帧数读取上限", 0)
        sf = kwargs.get("起始帧", 0)
        skip = kwargs.get("跳过前X帧", 0)
        interval = kwargs.get("间隔", 1)
        tfps = kwargs.get("强制帧率", 0.0)
        tw = kwargs.get("自定义宽度", 0)
        th = kwargs.get("自定义高度", 0)
        uid = kwargs.get("unique_id", None)

        actual_start = sf + skip
        idx = 0

        if batch_mode:
            if not folder: raise ValueError("[B站-此生已陷] ❌ 批量模式下请输入视频文件夹路径！")
            if not os.path.isdir(folder): raise ValueError(f"[B站-此生已陷] ❌ 文件夹不存在: {folder}")
            vlist = sorted([f for f in os.listdir(folder) if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS])
            if not vlist: raise ValueError(f"[B站-此生已陷] ❌ 未找到视频: {folder}")
            total = len(vlist)
            idx = _calc_index(self.__class__._counters, uid, "_v", vidx, mode, total)
            name = vlist[idx]; path = os.path.join(folder, name)
            print(f"\n[B站-此生已陷] 📹 批量模式 [{idx}/{total-1}] {name} (模式:{mode})")
        else:
            if not video_file or video_file == "无视频文件": raise ValueError("[B站-此生已陷] ❌ 请选择或上传一个视频文件！")
            path = os.path.join(folder_paths.get_input_directory(), video_file); name = video_file
            if not os.path.isfile(path): raise ValueError(f"[B站-此生已陷] ❌ 视频文件不存在: {path}")
            print(f"\n[B站-此生已陷] 📹 单文件模式: {name}")

        _send_progress(uid, 0, 100)
        info = get_video_info(path)
        sw, sh, sfps = info["width"], info["height"], info["fps"]
        if sw == 0 or sh == 0: raise ValueError(f"[B站-此生已陷] ❌ 无法读取: {name}")

        utfps = tfps if tfps > 0 else 0
        ofps = tfps if tfps > 0 else sfps
        read_max = mf if mf > 0 else 0
        est_total = info["total_frames"]
        if actual_start > 0 and est_total > 0: est_total = max(0, est_total - actual_start)
        if read_max > 0: est_total = min(read_max, est_total) if est_total > 0 else read_max

        _send_progress(uid, 1, 100)
        frames, ow, oh = extract_frames_streaming(path, sw, sh, start_frame=actual_start, max_frames=read_max,
                                                    fps=sfps, target_fps=utfps, tw=tw, th=th, expected_total=est_total, node_id=uid)
        if frames is None or frames.shape[0] == 0: raise ValueError(f"[B站-此生已陷] ❌ 提取帧失败: {name}")

        if interval > 1:
            indices = list(range(0, frames.shape[0], interval))
            frames = frames[indices]

        fc = frames.shape[0]
        _send_progress(uid, 90, 100)

        audio = None
        if info["has_audio"]:
            audio = extract_audio(path, sr=info["audio_sample_rate"], ch=info["audio_channels"],
                                  start_frame=actual_start, max_frames=read_max, fps=sfps, target_fps=utfps, dur=info["duration"])
        if audio is None: audio = make_silent(fc / ofps if ofps > 0 else 1.0)

        vinfo = {"source_fps": sfps, "source_frame_count": info["total_frames"], "source_duration": info["duration"],
                 "source_width": sw, "source_height": sh, "loaded_fps": ofps, "loaded_frame_count": fc,
                 "loaded_duration": fc/ofps if ofps > 0 else 0.0, "loaded_width": ow, "loaded_height": oh}
        print(f"[B站-此生已陷] ✅ {fc}帧 {ow}x{oh} {ofps:.2f}fps")

        ui = {"actual_index": [idx]}
        _send_progress(uid, 95, 100)

        if not batch_mode:
            ui["direct_preview"] = [{"filename": name, "subfolder": "", "type": "input", "format": "video/mp4",
                                     "width": ow, "height": oh, "fps": ofps, "frames": fc}]
        else:
            td = folder_paths.get_temp_directory(); os.makedirs(td, exist_ok=True)
            mp4 = create_preview(path, info, sfps, actual_start, read_max, tfps, tw, th, td)
            if mp4: ui["video"] = [{"filename": mp4, "subfolder": "", "type": "temp", "format": "video/mp4",
                                     "width": ow, "height": oh, "fps": ofps, "frames": fc}]

        _send_progress(uid, 100, 100)
        return {"ui": ui, "result": (frames, audio, vinfo, ofps, fc)}


# ==================== 图片加载节点 ====================
class ImageLoaderNode:
    _counters = {}

    @classmethod
    def INPUT_TYPES(cls):
        imf = _get_input_image_files()
        if not imf: imf = ["无图片文件"]
        return {
            "required": {
                "批量模式": ("BOOLEAN", {"default": False}),
                "图片": (imf, {"default": imf[0]}),
                "文件夹路径": ("STRING", {"default": "", "multiline": False, "placeholder": "图片文件夹路径，如 D:/images"}),
                "图片编号": ("INT", {"default": 0, "min": 0, "max": 99999, "step": 1, "display": "number"}),
                "索引模式": (["固定", "递增", "递减", "随机"], {"default": "递增"}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("图像",)
    FUNCTION = "load_image"
    CATEGORY = "B站-此生已陷"
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **kwargs): return float("NaN")

    def load_image(self, **kwargs):
        batch_mode = kwargs.get("批量模式", False)
        image_file = kwargs.get("图片", "")
        folder = kwargs.get("文件夹路径", "").strip().strip('"').strip("'")
        vidx = kwargs.get("图片编号", 0)
        mode = kwargs.get("索引模式", "递增")
        uid = kwargs.get("unique_id", None)
        idx = 0

        if batch_mode:
            if not folder: raise ValueError("[B站-此生已陷] ❌ 批量模式下请输入图片文件夹路径！")
            if not os.path.isdir(folder): raise ValueError(f"[B站-此生已陷] ❌ 文件夹不存在: {folder}")
            ilist = sorted([f for f in os.listdir(folder) if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS])
            if not ilist: raise ValueError(f"[B站-此生已陷] ❌ 未找到图片: {folder}")
            total = len(ilist)
            idx = _calc_index(self.__class__._counters, uid, "_i", vidx, mode, total)
            name = ilist[idx]; path = os.path.join(folder, name)
            print(f"\n[B站-此生已陷] 🖼️ 批量模式 [{idx}/{total-1}] {name} (模式:{mode})")
        else:
            if not image_file or image_file == "无图片文件": raise ValueError("[B站-此生已陷] ❌ 请选择或上传一个图片文件！")
            path = os.path.join(folder_paths.get_input_directory(), image_file); name = image_file
            if not os.path.isfile(path): raise ValueError(f"[B站-此生已陷] ❌ 图片文件不存在: {path}")
            print(f"\n[B站-此生已陷] 🖼️ 单文件模式: {name}")

        img_tensor = _load_image(path)
        h, w = img_tensor.shape[1], img_tensor.shape[2]
        print(f"[B站-此生已陷] ✅ {w}x{h}")

        ui = {"actual_index": [idx]}
        if not batch_mode:
            # Custom preview_image for the DOM widget / canvas draw
            ui["preview_image"] = [{"filename": name, "subfolder": "", "type": "input", "width": w, "height": h}]
        else:
            td = folder_paths.get_temp_directory(); os.makedirs(td, exist_ok=True)
            ext = os.path.splitext(name)[1].lower()
            temp_name = f"csyx_img_{int(time.time()*1000)}{ext}"
            try: shutil.copy2(path, os.path.join(td, temp_name))
            except Exception as e: print(f"[B站-此生已陷] ⚠️ 预览复制失败: {e}")
            if os.path.isfile(os.path.join(td, temp_name)):
                ui["preview_image"] = [{"filename": temp_name, "subfolder": "", "type": "temp", "width": w, "height": h}]

        return {"ui": ui, "result": (img_tensor,)}


# ==================== 注册 ====================
NODE_CLASS_MAPPINGS = {
    "B站-此生已陷-视频加载节点": VideoLoaderNode,
    "B站-此生已陷-图片加载节点": ImageLoaderNode,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "B站-此生已陷-视频加载节点": "B站-此生已陷-视频加载节点 🎬",
    "B站-此生已陷-图片加载节点": "B站-此生已陷-图片加载节点 🖼️",
}
WEB_DIRECTORY = "./js"
