# RemoveWatermark Web App

A Flask-based image/video watermark removal tool.
Workflow: upload file(s) -> draw watermark area per item -> process -> download each result.

## Features

- Image watermark removal: OpenCV `inpaint`, output `PNG` (lossless).
- Video watermark removal: FFmpeg `delogo`, output `MP4 (H.264/AAC)`.
- Browser-based rectangle selection, mapped back to original resolution.
- Batch upload support, each file has independent rectangle/processing/download.
- Upload multiple videos for a merge batch, then click merge to generate one output MP4.

## 环境要求

- Windows / macOS / Linux
- Python 3.10+
- FFmpeg（视频处理必须，且需加入 PATH）

## 安装依赖

```bash
pip install -r requirements.txt
```

## 启动

```bash
python app.py
```

打开浏览器访问：`http://127.0.0.1:5000`

## Notes

- Video is exported as MP4 with H.264/AAC for broad compatibility.
- `-crf 20` is used by default (visually high quality, but lossy).
- The selected watermark area is reconstructed by algorithm, so local details may change.
- Merged video is normalized to 1280x720 @ 30fps for stable concatenation.
