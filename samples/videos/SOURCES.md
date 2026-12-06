# Sample videos

Inputs for the multi-stream page of the Web Demo. All are public-domain dedications (CC0 1.0) on Wikimedia Commons, re-encoded to 1080p H.264 without audio.

| File | Source | Author | License | Cut |
| --- | --- | --- | --- | --- |
| `crosswalk_1.mp4` | [DiagonalCrosswalkYongeDundas.webm](https://commons.wikimedia.org/wiki/File:DiagonalCrosswalkYongeDundas.webm) | Raysonho @ Open Grid Scheduler / Grid Engine | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) | 0–28 s |
| `crosswalk_2.mp4` | [DiagonalCrosswalkYongeDundas.webm](https://commons.wikimedia.org/wiki/File:DiagonalCrosswalkYongeDundas.webm) | Raysonho @ Open Grid Scheduler / Grid Engine | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) | 28–56 s |
| `pedestrian_area.mp4` | [Video Codec Test pedestrian area 1080p25.y4m.webm](https://commons.wikimedia.org/wiki/File:Video_Codec_Test_pedestrian_area_1080p25.y4m.webm) | Taurus Media Technik (via media.xiph.org) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) | whole, 15 s |

Encoding: `ffmpeg -an -c:v libx264 -profile:v high -level 4.0 -pix_fmt yuv420p -preset slow -crf 26 -g <fps> -sc_threshold 0 -movflags +faststart`.
