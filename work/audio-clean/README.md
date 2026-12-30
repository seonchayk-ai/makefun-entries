# audio_clean.py

基于 `ffmpeg` 的轻量命令行音频清理工具，支持对 `mp3`、`wav`、`m4a` 执行：

1. **高通滤波（`highpass`）**：去除低频嗡声和隆隆声（默认 80 Hz）
2. **频域降噪（`afftdn`）**：抑制稳态底噪（默认 `nf=-25 dB`）
3. **响度标准化（`loudnorm`）**：默认双遍测量并标准化到 `-16 LUFS`

处理完成后会打印输入与输出文件的**时长**和**综合响度（LUFS）**。

## 环境要求

- Python 3.9+（仅使用标准库）
- `ffmpeg`（任选一种安装方式）：
  - Homebrew：`brew install ffmpeg`
  - 或 Python 包（内置静态二进制）：`pip3 install imageio-ffmpeg`

工具会优先使用 `PATH` 中的 `ffmpeg`；若未找到，会自动回退使用 `imageio-ffmpeg` 提供的可执行文件。

## 用法

```bash
python3 audio_clean.py <输入文件> <输出文件>
```

示例：

```bash
# wav -> wav
python3 audio_clean.py noisy.wav cleaned.wav

# mp3 -> m4a（支持跨格式输出）
python3 audio_clean.py raw.mp3 final.m4a

# 自定义高通截止频率、降噪阈值和目标响度
python3 audio_clean.py noisy.wav cleaned.wav --highpass 100 --noise-floor -20 --target-lufs -16
```

## 参数说明

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `input` | 必填 | 输入音频路径（`.mp3` / `.wav` / `.m4a`） |
| `output` | 必填 | 输出音频路径（`.mp3` / `.wav` / `.m4a`） |
| `--highpass` | `80.0` | 高通滤波截止频率（Hz） |
| `--noise-floor` | `-25.0` | `afftdn` 噪底阈值 `nf`（dB） |
| `--target-lufs` | `-16.0` | 目标综合响度（LUFS） |
| `--true-peak` | `-1.5` | 最大真峰值（dBTP） |
| `--lra` | `11.0` | 目标响度范围（LU） |
| `--single-pass` | 关闭 | 改用单遍 `loudnorm`（更快，但默认双遍更精确） |

## 输出示例

```text
处理完成
输入文件：/Users/seonchayk/Desktop/antigravity-test/test_noisy.wav
输出文件：/Users/seonchayk/Desktop/antigravity-test/test_cleaned.wav
处理前时长：5.00 s | 处理后时长：5.00 s
处理前响度：-22.78 LUFS | 处理后响度：-16.00 LUFS
```
