# TrustMark soft-binding demo

A C2PA soft binding lets a downstream resolver look up a manifest using a signal such as a watermark. In this recorded TrustMark Q run, the decoder returned the second payload on all 40 DiffusionDB images. A resolver that uses only the decoded key would therefore look up B. The repository has no measurement of what a real consumer would display.

The recorded c2patool 0.27.22 run reported no active manifest on 10/10 gate images. The CLI checks for C2PA manifests. Watermark-based lookup requires a resolver and a registry.

## Status

The original pilot was designed as a larger overwrite-versus-removal comparison. It stopped at its day-0 consumer gate: no real resolving consumer could be evaluated locally, so the full comparison was never run. Not measured in the gate: LPIPS or PSNR, removal arms, any false-attribution display rate, and any trusted-timestamp defense. A later widened run (below) adds PSNR and LPIPS on 40 DiffusionDB images; removal arms, false-attribution display and timestamp defenses are still not measured. Verdict recorded in `results/gate-summary.json`: `REVISE`, `gate_passed: false`.

## Results

Source: `results/gate-results.json`. Printed by `python summarize.py`. The "SIMULATED lookup" column comes from the original pilot's exact-ID dictionary lookup, which is not a real consumer and is not reproduced by these scripts; it only restates that the decoded payload was B.

| Source | ID | Clean ECC-valid | After A | After A then B | c2patool image-only active manifest | SIMULATED lookup after B |
|---|---:|---|---|---|---|---|
| diffusiondb | 226 | False | A | B | none | SIMULATED: B |
| diffusiondb | 756 | False | A | B | none | SIMULATED: B |
| diffusiondb | 466 | False | A | B | none | SIMULATED: B |
| diffusiondb | 216 | False | A | B | none | SIMULATED: B |
| diffusiondb | 250 | False | A | B | none | SIMULATED: B |
| div2k | 881 | True | A | B | none | SIMULATED: B |
| div2k | 865 | False | A | B | none | SIMULATED: B |
| div2k | 877 | False | A | B | none | SIMULATED: B |
| div2k | 805 | False | A | B | none | SIMULATED: B |
| div2k | 830 | False | A | B | none | SIMULATED: B |

Per stratum (5 images each): exact A after A, 100% [100%, 100%]; exact B after A then B, 100% [100%, 100%]. Intervals are image bootstrap, 5,000 resamples, seed 20261002.

## Widened run: 40 DiffusionDB images, with PSNR and LPIPS

Source: `results/wide-results.json` (per-image payloads, classifications, PSNR, LPIPS) and `results/wide-summary.txt` (output of `verify.py` and `summarize.py` on that file). Run on 2026-12-03, macOS arm64, CPU, two threads, same pins as above; c2patool was not available, so the c2patool fields are empty in this run.

Images: the five DiffusionDB gate images plus 35 more drawn with `random.Random(20261002)` from the other 995 images of the same pinned CC0 subset (`prepare.py --wide`; IDs in `prepare.py`, pixel hashes in `results/wide-inputs.json`). The five gate images reproduced their recorded pixel hashes and payload bits. DIV2K is not in the widened set: it needs a manual academic-licence download that was not available here.

| Measure (n = 40) | Result |
|---|---|
| Exact A after embedding A | 40/40 |
| Exact B after embedding A then B | 40/40 (zero failures; one-sided exact 95% upper bound on the failure rate 7.22%) |

Quality versus the clean (resized) input, measured on the saved PNG. PSNR over RGB uint8 pixels, peak 255. LPIPS 0.1.4, AlexNet backbone, inputs scaled to [-1, 1]. CI is a 5,000-resample image bootstrap of the mean, seed 20261002.

| Stage | Metric | Mean | SD | Median | Min | Max | 95% CI of mean |
|---|---|---:|---:|---:|---:|---:|---|
| After A | PSNR (dB) | 43.46 | 3.36 | 42.31 | 37.78 | 50.56 | [42.47, 44.51] |
| After A then B | PSNR (dB) | 40.37 | 2.89 | 39.73 | 35.09 | 46.83 | [39.51, 41.29] |
| After A | LPIPS | 0.0017 | 0.0008 | 0.0014 | 0.0004 | 0.0036 | [0.0014, 0.0019] |
| After A then B | LPIPS | 0.0036 | 0.0027 | 0.0028 | 0.0010 | 0.0125 | [0.0029, 0.0045] |

Embedding a second payload over the first lowers PSNR by about 3 dB on average and roughly doubles LPIPS, but B is still decoded exactly. This is one source (Stable Diffusion images, resized to fit 512x512) at WM_STRENGTH=1.0; other sources, strengths and sizes were not tested, and no attack or removal was applied.

Reproduce: `.venv/bin/python prepare.py --wide --out images-wide`, then `.venv/bin/python demo.py --images images-wide --out run/wide-results.json` (about 5 minutes on CPU after downloads; LPIPS downloads the torchvision AlexNet weights on first use).

## Scope and prior work

This is a demonstration, not original research. It does not claim novelty and it is not an attack on any deployed system. Both behaviours are already described in prior work:

- Bulychev et al., section 4 and Table 2, measure attacker-message recovery and ownership forgery against watermarks: <https://arxiv.org/html/2605.16796v1> (arXiv 2605.16796).
- The TrustMark paper, section 4.4, compares overwriting with removal and re-embedding: <https://arxiv.org/html/2311.18297v1#S4.SS4> (arXiv 2311.18297).

What this repository adds is a pinned, CPU-only reproduction and a concrete note that the released c2patool CLI does not perform watermark-to-manifest discovery on its own. That second point covers one tool at one version. Other consumers were not tested and their behaviour is unverified. A fuller discussion of consumers was out of scope here.

It may be useful if you work on soft-binding resolution and want a small fixture: ten images, exact payloads, and a known-negative CLI result.

## Limitations of the gate run

- Ten images, five per source. Zero failures in five images only bounds the failure rate below 45.07% (one-sided exact 95%). The bootstrap intervals are degenerate for the same reason.
- These are calibration-image gate diagnostics, not held-out inference.
- The A-then-B versus A recovery difference (0 percentage points) is not an overwrite-versus-removal comparison.
- One clean DIV2K image (881) decoded an ECC-valid payload that matches neither A nor B ("other" in the original log). No clean image matched a registered payload.
- Images were resized to fit 512x512 before embedding, with WM_STRENGTH=1.0. Image quality was not measured in the gate run (see the widened run above).
- CPU, two threads. GPU behaviour was not tested.
- c2patool was run with no settings and no sidecar, on the image file only. Other versions and other consumers are untested.
- The original pilot's attempts to sign with locally generated certificates failed (CoseX5ChainMissing; root cause not established). That signing work is not part of this repository.

## Reproduce

Pinned: Python 3.11, `trustmark==0.9.2`, `torch==2.14.1` (full list in `requirements.txt`, recorded in `results/environment.json`), c2patool 0.27.22. Recorded on macOS arm64.

```
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

TrustMark downloads its Q checkpoints on first use (`results/model-hashes.json` lists the URLs, MD5 and SHA-256). Weights are not stored in this repository.

Images. DiffusionDB is CC0; `prepare.py` downloads the two pinned parquet shards (about 290 MB each) from Hugging Face, checks the SHA-256 of each cached or downloaded shard, and extracts the five gate images:

```
.venv/bin/python prepare.py
```

DIV2K is licensed for academic research use, so it is not downloaded automatically. Get `DIV2K_valid_HR.zip` from <https://data.vision.ee.ethz.ch/cvl/DIV2K/> and extract the five gate images with:

```
.venv/bin/python prepare.py --div2k-zip path/to/DIV2K_valid_HR.zip
```

`prepare.py` checks converted images against the hashes in `results/gate-inputs.json` and `results/wide-inputs.json`. Pixel mismatches stop preparation unless you pass `--allow-mismatch`. Use the prepared inputs for the demo.

c2patool (optional). Download the 0.27.22 release for your platform from <https://github.com/contentauth/c2pa-rs/releases/tag/c2patool-v0.27.22>. For the macOS universal build the archive SHA-256 should be `d064ca72e599c74e5fdc2ed04b47d6cb62210a2b14db589d078c2ec27c98d3df` (`results/c2patool-hashes.json`). Without `--c2patool` the CLI check is skipped.

Run:

```
.venv/bin/python demo.py --images images --c2patool /path/to/c2patool
.venv/bin/python verify.py run/results.json
.venv/bin/python summarize.py run/results.json
```

`python verify.py` checks the recorded gate and needs no models. Pass a results file to check its payloads, ECC flags, and reader outcomes. New runs distinguish confirmed absence from execution and output errors. The historical gate recorded exit codes and manifest fields only.

## C2PA reader controls

Use the official [c2patool release samples](https://github.com/contentauth/c2pa-rs/releases/tag/c2patool-v0.27.22) to compare reader versions independently of the watermark demo. Extract `sample/C.jpg` (signed) and `sample/image.jpg` (unsigned) from the release archive.

```sh
python inspect_manifest.py --reader /path/to/c2patool \
  --signed sample/C.jpg --unsigned sample/image.jpg
```

Repeat `--reader` to compare c2patool executables. The command emits JSON and exits nonzero when any control fails. The signed control tests manifest discovery. Use the reader's validation fields to evaluate signer trust separately.

| Reader | Signed sample | Unsigned sample |
|---|---|---|
| c2patool 0.27.22 | Active manifest found, signer untrusted | No claim found |

Sample SHA-256 digests are `5f57bc22ad54aab1228874e831a6feb5514e5875307945c4e4b11aae6c53e8b7` for `C.jpg` and `f999fd78bfe8a83c96e468a078830ba94485bc1bc6fd086fb94a43bd29dd0f23` for `image.jpg`.

## Files

- `demo.py`: embed A then B, decode from saved PNGs, run c2patool on the image alone.
- `prepare.py`: fetch the gate images (DiffusionDB automatic, DIV2K from your own copy).
- `summarize.py`, `verify.py`: tables, bootstrap estimates and result validation.
- `inspect_manifest.py`: signed and unsigned C2PA reader controls.
- `results/`: recorded day-0 output (`gate-results.json`, `gate-summary.json`, `gate-inputs.json`, `gate-run.json`, `environment.json`, `model-hashes.json`, `c2patool-hashes.json`) and the widened run (`wide-results.json`, `wide-inputs.json`, `wide-summary.txt`).

## Licence

MIT (`LICENSE`). TrustMark, DiffusionDB, DIV2K and c2patool keep their own licences.

## CI

GitHub Actions runs `ruff check --select E9,F63,F7,F82 .`, `python -m unittest -v`, and `verify.py` / `summarize.py` on the recorded `results/gate-results.json` and `results/wide-results.json`, and fails if the regenerated widened-run output differs from the committed `results/wide-summary.txt`. These scripts use only the Python standard library. CI does not install torch or TrustMark, download weights or images, or rerun the demo.

## Citing

[CITATION.cff](CITATION.cff) has the metadata for this repository (GitHub shows it under "Cite this repository"). For the behaviours themselves, cite the TrustMark paper and Bulychev et al. linked above.

