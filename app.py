import subprocess
import uuid
from pathlib import Path
import shutil
import os
from typing import List

import cv2
import numpy as np
from flask import Flask, jsonify, render_template, request, send_from_directory
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".webp",
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
}

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

app = Flask(__name__)
JOBS = {}
MERGE_BATCHES = {}


def is_allowed(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def get_media_meta(path: Path):
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
        img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError("Cannot read image file.")
        h, w = img.shape[:2]
        return {"type": "image", "width": int(w), "height": int(h)}

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("Cannot read video file.")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    return {"type": "video", "width": width, "height": height}


def clamp_rect(x: int, y: int, w: int, h: int, width: int, height: int):
    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    w = max(1, min(w, width - x))
    h = max(1, min(h, height - y))
    return x, y, w, h


def process_image(input_path: Path, output_path: Path, rect):
    img = cv2.imread(str(input_path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError("Image read failed.")

    h, w = img.shape[:2]
    x, y, rw, rh = clamp_rect(*rect, w, h)
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[y : y + rh, x : x + rw] = 255

    if len(img.shape) == 3 and img.shape[2] == 4:
        bgr = img[:, :, :3]
        alpha = img[:, :, 3]
        result_bgr = cv2.inpaint(bgr, mask, 3, cv2.INPAINT_TELEA)
        result = np.dstack([result_bgr, alpha])
    else:
        result = cv2.inpaint(img, mask, 3, cv2.INPAINT_TELEA)

    ok = cv2.imwrite(str(output_path), result, [cv2.IMWRITE_PNG_COMPRESSION, 0])
    if not ok:
        raise ValueError("Image write failed.")


def process_video(input_path: Path, output_path: Path, rect):
    ffmpeg_bin = resolve_ffmpeg()
    if ffmpeg_bin is None:
        raise RuntimeError(
            "ffmpeg not found. Install ffmpeg and add it to PATH, or set FFMPEG_PATH."
        )

    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        raise ValueError("Video read failed.")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    x, y, rw, rh = clamp_rect(*rect, width, height)
    vf = f"delogo=x={x}:y={y}:w={rw}:h={rh}:show=0"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or "ffmpeg execution failed."
        raise RuntimeError(stderr)


def resolve_ffmpeg():
    env_ffmpeg = os.environ.get("FFMPEG_PATH")
    if env_ffmpeg and Path(env_ffmpeg).exists():
        return env_ffmpeg

    which_ffmpeg = shutil.which("ffmpeg")
    if which_ffmpeg:
        return which_ffmpeg

    candidates = [
        BASE_DIR / "ffmpeg.exe",
        BASE_DIR / "ffmpeg" / "bin" / "ffmpeg.exe",
    ]
    for item in candidates:
        if item.exists():
            return str(item)
    return None


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/check_env")
def check_env():
    ffmpeg_bin = resolve_ffmpeg()
    return jsonify({"ffmpeg_ok": ffmpeg_bin is not None, "ffmpeg_path": ffmpeg_bin})


@app.post("/upload")
def upload():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Please select a file first."}), 400
    if not is_allowed(file.filename):
        return jsonify({"error": "Unsupported file format."}), 400

    uid = uuid.uuid4().hex
    safe_name = secure_filename(file.filename)
    stored_name = f"{uid}_{safe_name}"
    stored_path = UPLOAD_DIR / stored_name
    file.save(stored_path)

    try:
        meta = get_media_meta(stored_path)
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        return jsonify({"error": str(exc)}), 400

    JOBS[uid] = {
        "input_name": stored_name,
        "original_name": file.filename,
        "input_path": str(stored_path),
        "type": meta["type"],
        "width": meta["width"],
        "height": meta["height"],
    }
    return jsonify(
        {
            "job_id": uid,
            "original_name": file.filename,
            "type": meta["type"],
            "width": meta["width"],
            "height": meta["height"],
            "preview_url": f"/file/uploads/{stored_name}",
        }
    )


@app.post("/process")
def process():
    data = request.get_json(silent=True) or {}
    job_id = data.get("job_id")
    if not job_id or job_id not in JOBS:
        return jsonify({"error": "Job not found or expired."}), 400

    try:
        x = int(data.get("x"))
        y = int(data.get("y"))
        w = int(data.get("w"))
        h = int(data.get("h"))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid rectangle coordinates."}), 400

    if w <= 0 or h <= 0:
        return jsonify({"error": "Please select a valid rectangle."}), 400

    job = JOBS[job_id]
    input_path = Path(job["input_path"])
    out_name = f"{job_id}_processed.png" if job["type"] == "image" else f"{job_id}_processed.mp4"
    out_path = OUTPUT_DIR / out_name

    try:
        if job["type"] == "image":
            process_image(input_path, out_path, (x, y, w, h))
        else:
            process_video(input_path, out_path, (x, y, w, h))
    except Exception as exc:
        return jsonify({"error": f"Processing failed: {exc}"}), 500

    job["result_name"] = out_name
    return jsonify({"result_url": f"/file/outputs/{out_name}", "type": job["type"]})


def collect_merge_video_paths(job_ids: List[str]):
    paths = []
    for job_id in job_ids:
        job = JOBS.get(job_id)
        if not job:
            raise ValueError(f"Job not found: {job_id}")
        result_name = job.get("result_name")
        if not result_name or not result_name.lower().endswith(".mp4"):
            raise ValueError(f"Job has no processed video result: {job_id}")
        result_path = OUTPUT_DIR / result_name
        if not result_path.exists():
            raise ValueError(f"Output file missing: {result_name}")
        paths.append(result_path)
    return paths


def merge_video_files(input_paths: List[Path]):
    ffmpeg_bin = resolve_ffmpeg()
    if ffmpeg_bin is None:
        raise RuntimeError("ffmpeg not found. Install ffmpeg and add it to PATH, or set FFMPEG_PATH.")

    merge_id = uuid.uuid4().hex
    out_name = f"merged_{merge_id}.mp4"
    out_path = OUTPUT_DIR / out_name

    cmd = [ffmpeg_bin, "-y"]
    for p in input_paths:
        cmd.extend(["-i", str(p)])

    filter_chains = []
    concat_pair_inputs = []
    for i in range(len(input_paths)):
        filter_chains.append(
            f"[{i}:v:0]scale=1280:720:force_original_aspect_ratio=decrease,"
            f"pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p[v{i}]"
        )
        filter_chains.append(
            f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
        )
        concat_pair_inputs.append(f"[v{i}][a{i}]")
    filter_complex = (
        ";".join(filter_chains)
        + ";"
        + "".join(concat_pair_inputs)
        + f"concat=n={len(input_paths)}:v=1:a=1[v][a]"
    )

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or "ffmpeg merge failed."
        raise RuntimeError(stderr)

    return out_name


@app.post("/merge_videos")
def merge_videos():
    data = request.get_json(silent=True) or {}
    job_ids = data.get("job_ids") or []
    if not isinstance(job_ids, list) or len(job_ids) < 2:
        return jsonify({"error": "Please select at least 2 processed videos."}), 400

    try:
        input_paths = collect_merge_video_paths(job_ids)
        out_name = merge_video_files(input_paths)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500

    return jsonify({"result_url": f"/file/outputs/{out_name}"})


@app.post("/merge_videos_upload")
def merge_videos_upload():
    files = request.files.getlist("files")
    if len(files) < 2:
        return jsonify({"error": "Please upload at least 2 video files."}), 400

    temp_paths = []
    video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
    try:
        for f in files:
            if not f or not f.filename:
                continue
            ext = Path(f.filename).suffix.lower()
            if ext not in video_exts:
                return jsonify({"error": f"Unsupported video format: {f.filename}"}), 400
            temp_name = f"merge_{uuid.uuid4().hex}_{secure_filename(f.filename)}"
            temp_path = UPLOAD_DIR / temp_name
            f.save(temp_path)
            temp_paths.append(temp_path)

        if len(temp_paths) < 2:
            return jsonify({"error": "Please upload at least 2 valid video files."}), 400

        out_name = merge_video_files(temp_paths)
        return jsonify({"result_url": f"/file/outputs/{out_name}"})
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        for p in temp_paths:
            p.unlink(missing_ok=True)


@app.post("/merge_upload")
def merge_upload():
    files = request.files.getlist("files")
    if len(files) < 1:
        return jsonify({"error": "Please select at least 1 video file."}), 400

    batch_id = request.form.get("batch_id")
    if not batch_id or batch_id not in MERGE_BATCHES:
        batch_id = uuid.uuid4().hex
        MERGE_BATCHES[batch_id] = {"items": []}

    added_items = []
    video_exts = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
    for f in files:
        if not f or not f.filename:
            continue
        ext = Path(f.filename).suffix.lower()
        if ext not in video_exts:
            return jsonify({"error": f"Unsupported video format: {f.filename}"}), 400
        temp_name = f"merge_{uuid.uuid4().hex}_{secure_filename(f.filename)}"
        temp_path = UPLOAD_DIR / temp_name
        f.save(temp_path)
        item = {
            "id": uuid.uuid4().hex,
            "name": f.filename,
            "path": str(temp_path),
            "server_name": temp_name,
            "preview_url": f"/file/uploads/{temp_name}",
        }
        MERGE_BATCHES[batch_id]["items"].append(item)
        added_items.append(item)

    if not added_items:
        return jsonify({"error": "No valid video file uploaded."}), 400

    items = [
        {
            "id": x["id"],
            "name": x["name"],
            "server_name": x["server_name"],
            "preview_url": x["preview_url"],
        }
        for x in MERGE_BATCHES[batch_id]["items"]
    ]
    return jsonify(
        {
            "batch_id": batch_id,
            "added_count": len(added_items),
            "total_count": len(items),
            "items": items,
        }
    )


@app.post("/merge_run")
def merge_run():
    data = request.get_json(silent=True) or {}
    batch_id = data.get("batch_id")
    ordered_item_ids = data.get("ordered_item_ids") or []
    ordered_server_names = data.get("ordered_server_names") or []

    selected_items = []
    if batch_id and batch_id in MERGE_BATCHES:
        batch = MERGE_BATCHES[batch_id]
        items = batch.get("items", [])
        item_map = {x["id"]: x for x in items}
        if ordered_item_ids:
            if set(ordered_item_ids) != set(item_map.keys()):
                return jsonify({"error": "Ordered item ids do not match uploaded merge items."}), 400
            selected_items = [item_map[item_id] for item_id in ordered_item_ids]
        else:
            selected_items = items
    else:
        if not ordered_server_names:
            return jsonify({"error": "Merge batch not found. Please upload videos first."}), 400
        for name in ordered_server_names:
            p = UPLOAD_DIR / name
            if not p.exists():
                return jsonify({"error": f"Uploaded merge file missing: {name}"}), 400
            selected_items.append({"path": str(p)})

    input_paths = [Path(x["path"]) for x in selected_items if Path(x["path"]).exists()]
    if len(input_paths) < 2:
        MERGE_BATCHES.pop(batch_id, None)
        return jsonify({"error": "Need at least 2 uploaded videos to merge."}), 400

    try:
        out_name = merge_video_files(input_paths)
        return jsonify({"result_url": f"/file/outputs/{out_name}"})
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        for p in input_paths:
            p.unlink(missing_ok=True)
        MERGE_BATCHES.pop(batch_id, None)


@app.get("/file/<kind>/<path:filename>")
def serve_file(kind: str, filename: str):
    if kind == "uploads":
        return send_from_directory(UPLOAD_DIR, filename, as_attachment=False)
    if kind == "outputs":
        return send_from_directory(OUTPUT_DIR, filename, as_attachment=False)
    return jsonify({"error": "Invalid directory."}), 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
