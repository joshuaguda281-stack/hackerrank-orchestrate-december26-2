import io
import subprocess
from functools import lru_cache
from hashlib import sha256

from PIL import Image, ImageDraw
from store import DATA, ROOT, Store


@lru_cache(None)
def fingerprint(path):
    return sha256((DATA / path).read_bytes()).hexdigest()[:16]


def frame(path, ms):
    if path.endswith(".jpg"):
        return Image.open(DATA / path).convert("RGB")
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-ss",
            str(ms / 1000),
            "-threads",
            "1",
            "-i",
            str(DATA / path),
            "-frames:v",
            "1",
            "-vf",
            "scale=380:-1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ]
    )
    return Image.open(io.BytesIO(raw)).convert("RGB")


if __name__ == "__main__":
    db = Store()
    rows = db.query(
        'select min(cast(substr(ad_id,4) as int)) as n, media_path from ads where media_path!="" group by media_path order by n'
    )
    clips = db.query(
        "select cast(substr(ad_id,4) as int) as n,media_path,min(segment_start_ms) as a,max(segment_end_ms) as b from ads join delivery_report using(ad_id) join video_segment_metrics using(delivery_id) where cast(substr(ad_id,4) as int)>=192 group by ad_id order by n"
    )
    for i, group in enumerate([rows, clips]):
        out = Image.new("RGB", (1500, 1800), "#eeeeee")
        draw = ImageDraw.Draw(out)
        for j, r in enumerate(group):
            p = r["media_path"].splitlines()[0]
            print(r["n"], fingerprint(p))
            times = (
                [int(r["a"] + (r["b"] - r["a"]) * v) for v in (0.08, 0.42, 0.8)]
                if i
                else [300]
            )
            for k, ms in enumerate(times):
                x, y = (j * len(times) + k) % 9 * 166, (j * len(times) + k) // 9 * 195
                im = frame(p, ms)
                im.thumbnail((164, 172))
                out.paste(im, (x, y + 20))
                draw.text((x, y), f"{r['n']} : {ms}", fill="black")
        out.save(ROOT / f"review{i}.jpg", quality=91)
