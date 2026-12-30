#!/usr/bin/env python3
"""CLI tool to denoise, high-pass filter, and normalize audio with ffmpeg."""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional, Tuple

SUPPORTED_EXTENSIONS = {".mp3", ".wav", ".m4a"}
CODEC_ARGS = {
    ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    ".wav": ["-c:a", "pcm_s16le"],
    ".m4a": ["-c:a", "aac", "-b:a", "192k"],
}
ALLOWED_LOSSY_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)

DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
SAMPLE_RATE_RE = re.compile(r"Audio:.*?,\s*(\d+)\s*Hz")
JSON_BLOCK_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


def find_ffmpeg() -> str:
    """Locate ffmpeg executable on PATH or via imageio-ffmpeg fallback."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    raise RuntimeError(
        "未找到 ffmpeg。请先安装 ffmpeg（例如：brew install ffmpeg），"
        "或安装 Python 包（pip3 install imageio-ffmpeg）。"
    )


def run_ffmpeg(ffmpeg: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg and raise a readable error on failure."""
    cmd = [ffmpeg, "-hide_banner", "-nostdin", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 执行失败（退出码 {proc.returncode}）：\n{proc.stderr.strip()}")
    return proc


def probe_media_info(ffmpeg: str, file_path: Path) -> Tuple[Optional[float], Optional[int]]:
    """Extract duration (seconds) and sample rate (Hz) using ffmpeg stderr."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "format=duration:stream=sample_rate",
                "-of",
                "json",
                str(file_path),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout)
                duration = float(data["format"]["duration"]) if data.get("format", {}).get("duration") else None
                streams = data.get("streams") or []
                sample_rate = int(streams[0]["sample_rate"]) if streams and streams[0].get("sample_rate") else None
                return duration, sample_rate
            except (KeyError, ValueError, TypeError, json.JSONDecodeError):
                pass

    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-i", str(file_path)],
        capture_output=True,
        text=True,
    )
    duration: Optional[float] = None
    sample_rate: Optional[int] = None
    m_dur = DURATION_RE.search(proc.stderr)
    if m_dur:
        hours, minutes, seconds = int(m_dur.group(1)), int(m_dur.group(2)), float(m_dur.group(3))
        duration = hours * 3600 + minutes * 60 + seconds
    m_sr = SAMPLE_RATE_RE.search(proc.stderr)
    if m_sr:
        sample_rate = int(m_sr.group(1))
    return duration, sample_rate


def pick_output_sample_rate(ext: str, input_sr: Optional[int]) -> int:
    """Choose a compatible output sample rate for loudnorm output."""
    if input_sr is None:
        return 44100
    if ext == ".wav":
        return input_sr
    if input_sr in ALLOWED_LOSSY_RATES:
        return input_sr
    return min(ALLOWED_LOSSY_RATES, key=lambda r: abs(r - input_sr))


def measure_loudness(
    ffmpeg: str,
    file_path: Path,
    target_lufs: float,
    true_peak: float,
    lra: float,
    pre_filters: Optional[list[str]] = None,
) -> Dict[str, str]:
    """Measure integrated loudness and loudnorm stats via ffmpeg loudnorm JSON output."""
    filters = list(pre_filters or [])
    filters.append(f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}:print_format=json")
    proc = run_ffmpeg(
        ffmpeg,
        [
            "-i",
            str(file_path),
            "-af",
            ",".join(filters),
            "-f",
            "null",
            "-",
        ],
    )
    matches = JSON_BLOCK_RE.findall(proc.stderr)
    if not matches:
        raise RuntimeError(f"无法从 ffmpeg 输出中解析响度信息：\n{proc.stderr.strip()}")
    return json.loads(matches[-1])


def is_finite_measurement(value: str) -> bool:
    try:
        return math.isfinite(float(value))
    except (ValueError, TypeError):
        return False


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "未知"
    return f"{seconds:.2f} s"


def format_lufs(value: Optional[str]) -> str:
    if value is None:
        return "未知"
    try:
        num = float(value)
        if not math.isfinite(num):
            return str(value)
        return f"{num:.2f} LUFS"
    except ValueError:
        return str(value)


def clean_audio(
    input_path: Path,
    output_path: Path,
    highpass_hz: float = 80.0,
    noise_floor_db: float = -25.0,
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    lra: float = 11.0,
    single_pass: bool = False,
) -> None:
    if not input_path.is_file():
        raise FileNotFoundError(f"输入文件不存在：{input_path}")

    in_ext = input_path.suffix.lower()
    out_ext = output_path.suffix.lower()
    if in_ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的输入格式：{in_ext or '(无扩展名)'}，仅支持 mp3/wav/m4a。")
    if out_ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的输出格式：{out_ext or '(无扩展名)'}，仅支持 mp3/wav/m4a。")

    ffmpeg = find_ffmpeg()
    in_duration, in_sr = probe_media_info(ffmpeg, input_path)
    out_sr = pick_output_sample_rate(out_ext, in_sr)

    # Measure raw input loudness before any processing
    raw_stats = measure_loudness(ffmpeg, input_path, target_lufs, true_peak, lra)

    pre_filters = [
        f"highpass=f={highpass_hz}",
        f"afftdn=nf={noise_floor_db}",
    ]

    if single_pass:
        loudnorm_filter = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}"
    else:
        filtered_stats = measure_loudness(
            ffmpeg,
            input_path,
            target_lufs,
            true_peak,
            lra,
            pre_filters=pre_filters,
        )
        if all(
            is_finite_measurement(filtered_stats.get(k, ""))
            for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        ):
            loudnorm_filter = (
                f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}"
                f":measured_I={filtered_stats['input_i']}"
                f":measured_TP={filtered_stats['input_tp']}"
                f":measured_LRA={filtered_stats['input_lra']}"
                f":measured_thresh={filtered_stats['input_thresh']}"
                f":offset={filtered_stats['target_offset']}"
                f":linear=true"
            )
        else:
            loudnorm_filter = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA={lra}"

    af_chain = ",".join([*pre_filters, loudnorm_filter])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    run_ffmpeg(
        ffmpeg,
        [
            "-y",
            "-i",
            str(input_path),
            "-af",
            af_chain,
            "-ar",
            str(out_sr),
            *CODEC_ARGS[out_ext],
            str(output_path),
        ],
    )

    out_duration, _ = probe_media_info(ffmpeg, output_path)
    out_stats = measure_loudness(ffmpeg, output_path, target_lufs, true_peak, lra)

    print("处理完成")
    print(f"输入文件：{input_path}")
    print(f"输出文件：{output_path}")
    print(f"处理前时长：{format_duration(in_duration)} | 处理后时长：{format_duration(out_duration)}")
    print(
        f"处理前响度：{format_lufs(raw_stats.get('input_i'))} | "
        f"处理后响度：{format_lufs(out_stats.get('input_i'))}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="使用 ffmpeg 对音频执行高通滤波去低频嗡声、afftdn 降噪及 -16 LUFS 响度标准化。"
    )
    parser.add_argument("input", type=Path, help="输入音频路径（支持 mp3 / wav / m4a）")
    parser.add_argument("output", type=Path, help="输出音频路径（支持 mp3 / wav / m4a）")
    parser.add_argument(
        "--highpass",
        type=float,
        default=80.0,
        help="高通滤波截止频率（Hz），默认 80.0",
    )
    parser.add_argument(
        "--noise-floor",
        type=float,
        default=-25.0,
        help="afftdn 降噪噪底阈值 nf（dB），默认 -25.0",
    )
    parser.add_argument(
        "--target-lufs",
        type=float,
        default=-16.0,
        help="目标综合响度（LUFS），默认 -16.0",
    )
    parser.add_argument(
        "--true-peak",
        type=float,
        default=-1.5,
        help="最大真峰值（dBTP），默认 -1.5",
    )
    parser.add_argument(
        "--lra",
        type=float,
        default=11.0,
        help="目标响度范围 LRA（LU），默认 11.0",
    )
    parser.add_argument(
        "--single-pass",
        action="store_true",
        help="使用单遍 loudnorm（速度更快，但精度略低于默认的双遍模式）",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        clean_audio(
            input_path=args.input,
            output_path=args.output,
            highpass_hz=args.highpass,
            noise_floor_db=args.noise_floor,
            target_lufs=args.target_lufs,
            true_peak=args.true_peak,
            lra=args.lra,
            single_pass=args.single_pass,
        )
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
