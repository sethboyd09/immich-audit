# Synthetic seed provenance

All media here is generated from solid colors. No real photos, people,
locations, personal metadata, downloaded stock media, or third-party media
assets were used. The files are test data created for this repository; this
document does not select the repository's license.

| File | Contents | Actual generation |
|---|---|---|
| `a.jpg` | 8 x 8 solid RGB `(20, 60, 120)` | ffmpeg 7.1.2, MJPEG encoder, quality 2, yuvj444p |
| `b.jpg` | 8 x 8 solid RGB `(180, 30, 50)` | Same encoder settings; deliberately different content |
| `c.png` | 8 x 8 solid RGB `(30, 160, 80)` | ffmpeg 7.1.2, PNG encoder, compression level 9 |
| `motion.mov` | One second, one 8 x 8 raw RGB frame `(20, 60, 120)`, no audio | `build_fixtures.make_motion()`, standard-library ISO-BMFF/QuickTime box construction |

The initial JPEG/PNG generation used ffmpeg because the sandbox denied access
to the Python 3.12 base executable backing `.venv-conformance`. Pillow 13.0.0
is installed there but could not run. This is a recorded deviation from the
requested Pillow generation, not a claim that Pillow produced these files.
The accessible interpreter was Blender's Python 3.13.13. Network access to
install compatible dependencies was also denied. The requested Pillow path is
implemented by `build_fixtures.py --generate-media`, using `Image.new`, JPEG
quality 80/subsampling 0/no EXIF/no optimization/no progressive encoding, and
PNG compression 9/no optimization. Running it will replace the provisional
image seeds and requires reviewing new manifest/content pins.

To reproduce the initial images, write each color's three RGB bytes 64 times
to an `.rgb` file, then use these commands (replace `NAME` with `a` or `b`):

```text
ffmpeg -v error -y -f rawvideo -pixel_format rgb24 -video_size 8x8 -i NAME.rgb -frames:v 1 -c:v mjpeg -q:v 2 -pix_fmt yuvj444p NAME.jpg
ffmpeg -v error -y -f rawvideo -pixel_format rgb24 -video_size 8x8 -i c.rgb -frames:v 1 -c:v png -compression_level 9 c.png
```

`motion.mov` contains fixed epoch-zero timestamps, one raw 24-bit RGB video
track, timescale 1, duration 1, and explicit sample/chunk tables. The builder
never runs ffmpeg. The MOV decoded without error using ffmpeg 7.1.2 with
`-v error -i motion.mov -frames:v 1 -f null -`. MOV was chosen so an encoder is
unnecessary and still/video hashes are independent.

The committed `../SHA256SUMS.json` pins every seed byte. Ordinary builds copy
these exact bytes and do not encode images, run ffmpeg, inspect filesystem
dates, or include encoder/OS metadata in generated ZIP members. Metadata in
Takeout JSON and fake server state is also wholly synthetic; the example GPS
coordinates and timestamp identify no source photo.
