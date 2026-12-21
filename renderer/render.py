"""Real CODEO renderer: storyboard -> scene PNGs -> FFmpeg H.264 MP4.

Validated path only. This is an animated static-scene timeline (pan across
1280x720 scenes), not Manim/Remotion/Blender and not a voice track.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
]
FONT_REG_CANDIDATES = [p.replace("-Bold", "") for p in FONT_CANDIDATES]


def _font(size: int, bold: bool = True):
    for path in FONT_CANDIDATES if bold else FONT_REG_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_duration(path: str | Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH")
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return float(json.loads(out.stdout)["format"]["duration"])


def probe_codec(path: str | Path) -> str:
    ffprobe = shutil.which("ffprobe")
    out = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_name", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=60)
    streams = json.loads(out.stdout).get("streams") or [{}]
    return streams[0].get("codec_name", "unknown")


def _ts(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def chapter_durations(count: int, total: float) -> list[float]:
    if count < 1:
        raise ValueError("storyboard has no chapters")
    each = total / count
    durations = [each] * count
    durations[-1] = total - each * (count - 1)
    return durations


def make_srt(chapters: list[dict], total: float) -> str:
    lines, t = [], 0.0
    for i, (ch, dur) in enumerate(zip(chapters, chapter_durations(len(chapters), total)), 1):
        text = str(ch.get("narration") or f"{ch.get('title','')}. {ch.get('body','')}").strip()
        lines.append(f"{i}\n{_ts(t)} --> {_ts(t + dur)}\n{text}\n")
        t += dur
    return "\n".join(lines)


def _wrap(draw, text, font, max_width, max_lines):
    words, lines, cur = str(text).split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if draw.textbbox((0, 0), trial, font=font)[2] <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines


def make_scene(chapter: dict, index: int, total_chapters: int, repo_name: str, out: Path, background=None) -> None:
    # Vertical/diagonal gradient built small, then upscaled.
    small = Image.new("RGB", (64, 36))
    px = small.load()
    for y in range(36):
        for x in range(64):
            px[x, y] = (11 + x, 13 + y // 2, 43 + (x + y) // 2)
    img = small.resize((W, H), Image.BICUBIC)
    if background:
        backdrop=Image.open(background).convert("RGB").resize((W,H))
        img=Image.blend(img,backdrop,.50)
    d = ImageDraw.Draw(img, "RGBA")
    for x in range(0, W, 64):
        d.line([(x, 0), (x, H)], fill=(120, 140, 255, 28))
    for y in range(0, H, 64):
        d.line([(0, y), (W, y)], fill=(120, 140, 255, 28))
    # Deterministic particles from chapter index (reproducible frames).
    for i in range(70):
        x = (i * 173 + index * 97) % W
        y = (i * 211 + index * 57) % H
        r = 2 + i % 4
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 51, 85, 200) if i % 3 == 0 else (125, 249, 255, 180))
    d.rectangle([0, 0, 14, H], fill=(255, 51, 85))
    d.text((56, 48), f"CODEO  ·  {chapter.get('kicker','')}", font=_font(26), fill=(255, 90, 120))
    title_font = _font(48 if len(str(chapter.get("title", ""))) > 28 else 58)
    y = 120
    for line in _wrap(d, chapter.get("title", ""), title_font, 1040, 3):
        d.text((56, y), line, font=title_font, fill=(255, 255, 255))
        y += 58
    body_font = _font(30, bold=False)
    y = max(y + 24, 300)
    for line in _wrap(d, chapter.get("body", ""), body_font, 1020, 4):
        d.text((56, y), line, font=body_font, fill=(205, 212, 255))
        y += 38
    bars = chapter.get("bars") or []
    by = 520
    for label, pct in bars[:3]:
        pct = max(0, min(100, float(pct)))
        d.rounded_rectangle([56, by, 696, by + 24], 8, fill=(34, 36, 94))
        d.rounded_rectangle([56, by, 56 + int(640 * pct / 100), by + 24], 8, fill=(125, 249, 255))
        d.text((716, by), f"{label} {pct:.0f}%", font=_font(20, bold=False), fill=(255, 255, 255))
        by += 36
    d.rounded_rectangle([56, 632, 1224, 688], 12, fill=(0, 0, 0, 170))
    caption = f"{repo_name}  ·  chapter {index + 1}/{total_chapters}"
    d.text((76, 646), caption[:96], font=_font(24, bold=False), fill=(255, 255, 255))
    img.save(out, "PNG")


def render_video(storyboard: dict, output_mp4: str | Path, duration: float,
                 work_dir: str | Path, audio_path=None, layout="pan") -> dict:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    chapters = storyboard.get("chapters") or []
    if not chapters:
        raise ValueError("storyboard has no chapters")
    if not (1 <= float(duration) <= 300):
        raise ValueError("duration must be between 1 and 300 seconds")
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    output_mp4 = Path(output_mp4)
    durations = chapter_durations(len(chapters), float(duration))
    scenes = []
    backgrounds=None
    if layout=='blender':
        executable=shutil.which('blender')
        if not executable: raise RuntimeError('Blender executable missing')
        backgrounds=work/'blender';backgrounds.mkdir(exist_ok=True)
        subprocess.run([executable,'-b','-t','2','--python',str(Path(__file__).with_name('blender_scene.py').resolve()),'--',str(backgrounds.resolve()),str(len(chapters))],check=True,capture_output=True,timeout=240)
    for i, ch in enumerate(chapters):
        p = work / f"scene_{i:02d}.png"
        make_scene(ch, i, len(chapters), storyboard.get("repo", {}).get("full", "CODEO"), p, backgrounds/f"background-{i:02}.png" if backgrounds else None)
        scenes.append(p)
    cmd = [ffmpeg, "-y", "-v", "error", "-filter_complex_threads", "2"]
    for scene, dur in zip(scenes, durations):
        cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(scene)]
    cmd += ["-i", str(audio_path)] if audio_path else ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    filters = []
    for i, dur in enumerate(durations):
        filters.append(
            (f"[{i}:v]scale=1408:792,crop=1280:720:x='64*t/{dur:.3f}':y=36," if layout in ("pan","blender") else f"[{i}:v]scale=1280:720,fade=t=in:st=0:d={min(.25,dur/3):.3f},") +
            f"fps=24,format=yuv420p,setsar=1[v{i}]"
        )
    filters.append("".join(f"[v{i}]" for i in range(len(scenes)))
                   + f"concat=n={len(scenes)}:v=1:a=0[vout]")
    encoders = subprocess.run([ffmpeg, "-hide_banner", "-encoders"],
                              capture_output=True, text=True, timeout=30).stdout
    candidates = []
    if " libx264 " in encoders:
        candidates.append(("libx264", ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]))
    if " libopenh264 " in encoders:
        candidates.append(("libopenh264", ["-c:v", "libopenh264", "-b:v", "2500k"]))
    candidates.append(("mpeg4", ["-c:v", "mpeg4", "-b:v", "2500k"]))
    base = cmd + ["-filter_complex", ";".join(filters),
                  "-map", "[vout]", "-map", f"{len(scenes)}:a"]
    tail = ["-threads", "2", "-c:a", "aac", "-b:a", "96k", "-t", f"{duration:.3f}",
            "-movflags", "+faststart", str(output_mp4)]
    codec_name, last_error = None, ""
    for name, codec in candidates:
        proc = subprocess.run(base + codec + tail, capture_output=True, text=True,
                              timeout=max(180, int(duration * 4)))
        if proc.returncode == 0:
            codec_name = name
            break
        last_error = proc.stderr.strip()[-800:]
    if codec_name is None:
        raise RuntimeError("ffmpeg failed with all encoders: " + last_error)
    if not output_mp4.exists() or output_mp4.stat().st_size == 0:
        raise RuntimeError("ffmpeg produced no output")
    measured = probe_duration(output_mp4)
    if abs(measured - float(duration)) > 0.75:
        raise RuntimeError(f"duration mismatch: requested {duration}, measured {measured}")
    return {
        "path": str(output_mp4),
        "duration_seconds": measured,
        "bytes": output_mp4.stat().st_size,
        "sha256": sha256_file(output_mp4),
        "width": W, "height": H, "fps": 24, "video_codec": probe_codec(output_mp4),
        "encoder": codec_name,
        "audio": "synchronized narration AAC" if audio_path else "silent AAC track",
        "layout": layout,
    }
