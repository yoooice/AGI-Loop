#!/usr/bin/env python
"""video_storyboard.py — 把一段视频自动拆成逐镜头的分镜表。

用法:
  python loop/perceive/video_storyboard.py <video> [--out-dir <dir>]
  python loop/perceive/video_storyboard.py <video> --uniform 8  # 再插 8 个等间隔帧兜底
  python loop/perceive/video_storyboard.py <video> --describe   # 额外让图片理解写总览并记事件

产物:
  <out-dir>/frames/shot_001.jpg ...     每个镜头的代表帧（1280x720）
  <out-dir>/contact_sheet.png          3 列九宫格预览
  <out-dir>/storyboard.json            {video, duration, shots:[{t, shot, frame}], sheet, summary}
  <out-dir>/storyboard.md              人读的分镜表（镜头时间 + 总览）

做法: ffmpeg scene 检测切点 → 每个切点抽一帧 → 拼九宫格；没有切点时按
3x3 等间隔抽样兜底。背景相近的淡入淡出可能被判成同一镜，可用 --uniform N
或 --scene-threshold 兜底。逐镜头的「台词」仍需另接 ASR，这里只负责画面分镜。
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def ffmpeg_bin(name):
    cand = Path.home() / ".dsh" / "bin" / (name + ".exe")
    if cand.exists():
        return str(cand)
    return shutil.which(name) or name


def run(cmd, timeout=300):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def probe_duration(video):
    rc, out = run([ffmpeg_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                   "-of", "default=nw=1:nk=1", "" + str(video)])
    if rc != 0:
        raise RuntimeError("ffprobe failed: " + out[-500:])
    try:
        return float(out.strip().splitlines()[0])
    except Exception:
        return 0.0


def detect_scenes(video, threshold=0.3):
    """返回切点秒数列表（不含 0）。ffmpeg showinfo 的 pts_time。"""
    rc, out = run([ffmpeg_bin("ffmpeg"), "-hide_banner", "-i", str(video),
                   "-vf", "select='gt(scene,%.3f)',showinfo" % threshold,
                   "-an", "-f", "null", "-"])
    times = []
    for m in re.finditer(r"pts_time:([0-9]+(?:\.[0-9]+)?)", out):
        t = round(float(m.group(1)), 2)
        if t not in times:
            times.append(t)
    times.sort()
    return times


def frame_at(video, t, out_path, width=1280):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rc, out = run([ffmpeg_bin("ffmpeg"), "-hide_banner", "-loglevel", "error",
                   "-ss", "%.2f" % t, "-i", str(video), "-frames:v", "1",
                   "-vf", "scale=%d:-2" % width, "-y", str(out_path)])
    if rc != 0 or not out_path.exists():
        return None
    return out_path


def make_sheet(frames, out_path, cols=3, cell_w=480, label_h=28):
    if not frames:
        return None
    imgs = []
    for t, p in frames:
        try:
            im = Image.open(p).convert("RGB")
        except Exception:
            continue
        h = int(im.height * cell_w / im.width)
        imgs.append((t, im.resize((cell_w, h))))
    if not imgs:
        return None
    rows = (len(imgs) + cols - 1) // cols
    cell_h = max(im.height for _, im in imgs)
    pad = 8
    W = cols * cell_w + (cols + 1) * pad
    H = rows * (cell_h + label_h) + (rows + 1) * pad
    sheet = Image.new("RGB", (W, H), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 20)
    except Exception:
        font = ImageFont.load_default()
    for i, (t, im) in enumerate(imgs):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + label_h + pad)
        sheet.paste(im, (x, y))
        d.text((x + 4, y + cell_h + 2), "%02d  %s  %.1fs" % (i + 1, "", t), fill=(230, 230, 230), font=font)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def build(video, out_dir, threshold=0.3, max_shots=12, describe=False, uniform=0):
    video = Path(video)
    if not video.exists():
        raise FileNotFoundError(str(video))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    duration = probe_duration(video)
    times = detect_scenes(video, threshold)
    if len(times) + 1 > max_shots:
        step = max(1.0, duration / max_shots)
        squeezed = [0.0]
        for i in range(1, max_shots):
            squeezed.append(round(i * step, 2))
        times = squeezed[1:]
    if not times:
        n = max(3, min(9, int(duration // 20) if duration > 60 else 3))
        times = [round(i * duration / n, 2) for i in range(1, n)]
    if uniform > 1:
        extra = [round(i * duration / uniform, 2) for i in range(1, uniform)]
        for t in extra:
            if all(abs(t - x) > 1.5 for x in times):
                times.append(t)
        times.sort()
    shots = [0.0] + times
    frames_dir = out_dir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    pairs = []
    entries = []
    for i, t in enumerate(shots, 1):
        p = frames_dir / ("shot_%03d.jpg" % i)
        ok = frame_at(video, t, p, width=1280)
        if ok:
            pairs.append((t, ok))
            entries.append({"shot": i, "t": t, "frame": str(ok)})
    sheet = make_sheet(pairs, out_dir / "contact_sheet.png")
    summary = ""
    event_id = ""
    if describe and sheet:
        sys.path.insert(0, str(HERE))
        try:
            import perceive
            r = perceive.ask_image(
                sheet,
                prompt="这是视频的逐镜头九宫格（按 01.. 从左到右、从上到下是时间顺序）。"
                       "请用中文简短回答：1) 一句话总览视频讲了什么；"
                       "2) 按 01、02.. 顺序列出每个镜头的主要画面内容（每镜一句）。不要输出 JSON。",
                source="video", kind="video_understand",
                extra={
                    "video": str(video),
                    "duration": round(duration, 2),
                    "shots": len(entries),
                    "sheet": str(sheet),
                    "frames": [e["frame"] for e in entries],
                },
            )
            summary = r.get("summary") or ""
            event_id = r.get("id") or ""
            perceive.append_event(r)
        except Exception as e:
            summary = "describe_failed: %s" % e
    data = {
        "video": str(video),
        "duration": duration,
        "scene_threshold": threshold,
        "shots": entries,
        "sheet": str(sheet) if sheet else "",
        "summary": summary,
        "event_id": event_id,
    }
    (out_dir / "storyboard.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["# 视频分镜表", "", f"- 视频：`{video}`", f"- 时长：{duration:.1f}s",
          f"- 镜头数：{len(entries)}", f"- 总览：{summary or '（未理解）'}", ""]
    md += ["| # | 时间 | 代表帧 |", "|---|---|---|"]
    for e in entries:
        md.append(f"| {e['shot']} | {e['t']:.1f}s | `{e['frame']}` |")
    (out_dir / "storyboard.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--scene-threshold", type=float, default=0.3)
    ap.add_argument("--max-shots", type=int, default=12)
    ap.add_argument("--describe", "--understand", dest="describe", action="store_true")
    ap.add_argument("--uniform", type=int, default=0)
    a = ap.parse_args()
    out = a.out_dir or str(HERE / "video" / Path(a.video).stem)
    data = build(a.video, out, a.scene_threshold, a.max_shots, a.describe, a.uniform)
    print(json.dumps({"video": data["video"], "duration": round(data["duration"], 2),
                      "shots": len(data["shots"]), "sheet": data["sheet"],
                      "summary": data["summary"], "event_id": data.get("event_id", "")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
