# TrustMark soft-binding demo

[![ci](https://github.com/euisuh/trustmark-soft-binding-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/euisuh/trustmark-soft-binding-demo/actions/workflows/ci.yml)

TrustMark is the invisible watermark that C2PA "soft binding" uses to find a manifest again after metadata is stripped: decode the ID from the pixels, look it up in a resolver. This repository shows that embedding a second payload over the first replaces it: B is decoded exactly after A then B in 40/40 DiffusionDB images, at a mean PSNR of about 40 dB, so a lookup resolves to whoever embedded last. c2patool 0.27.22 does not discover manifests from the image alone (it reported no claim for the unsigned sample), so the weak point is the resolver layer, not the CLI.

Why it matters: a soft-binding resolver that trusts the decoded ID alone can be pointed at an attacker's manifest by re-embedding, with no visible change to the image.

All numbers are recorded CPU-only TrustMark Q results plus signed/unsigned C2PA reader controls. This is a reproduction of known behaviour (see Scope and prior work), not a new attack.

## Quickstart

These four commands need only the Python standard library and check the committed results; no install is needed. To re-run the embedding yourself, `pip install -r requirements.txt` (torch is large) and see "Reproduce" below.

```sh
python verify.py
python summarize.py results/gate-results.json
python verify.py results/wide-results.json
python summarize.py results/wide-results.json
```

## Results

Adapted from the [recorded output of `python summarize.py`](results/gate-summary.txt). The "SIMULATED lookup" column comes from the original pilot's exact-ID dictionary lookup and restates that the decoded payload was B.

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

Per stratum (5 images each): exact A after A 5/5; exact B after A then B 5/5. With n=5 and no failures, the exact (Clopper-Pearson) 95% interval for the success rate is [47.82%, 100%], and the one-sided exact 95% upper bound on the failure rate is 45.07%: five images do not show the rate is near 100%.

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

## Toy resolver

- **What it is:** `resolver.py` is a minimal manifest store keyed by decoded TrustMark ID, not the C2PA Soft Binding Resolution API. `test_demo.py` shows the overwrite forgery at lookup level: after B overwrites A, the image resolves to B's manifest. `resolve_all` only returns duplicate registrations of the *same* ID, so it misses the overwrite (A and B are different IDs).
- **Mitigation:** `resolve_checked(bits, image=...)` computes a 64-bit difference hash (`dhash`, 8×8 grayscale, needs Pillow) of the queried image and returns `(manifest, registered_at, [(registered_at, manifest), ...])`: earlier registrations under a different ID whose hash is within Hamming distance `t` (default 10). Look-alikes are not time-filtered, so an attacker who registered first is visible by timestamp. `register(..., image=img)` hashes inside the resolver; a caller-supplied `fingerprint=` exists only for recorded results that carry no pixels and can be forged by a real client.
- **Known limits:** `dhash` has no flip or crop invariance; `test_demo.py` shows a mirrored re-embed evades it. Treat it as a baseline, not a defence against an adaptive attacker.
- **Measurement status:** `demo.py` records a `dhash` per stage; `verify.py` then requires `resolve_checked` to surface manifest-A for every recorded A-then-B image, and requires `dhash` on both watermarked stages of a row or neither. `summarize.py` prints the detection rate and cross-image false-conflict rate at t=10. The committed `results/wide-results.json` predates the field, so those rates are **not measured yet**: re-run `demo.py` on the 40 images (about 5 minutes on CPU, needs `trustmark`) and commit the result. `test_real_trustmark.py` runs `resolve_checked` and checks the t=10 distance on real encoder output in CI. Pass several results files to `verify.py`; every path is checked.

## Scope and prior work

This is a demonstration, not original research. It does not claim novelty and it is not an attack on any deployed system. Both behaviours are already described in prior work:

- Bulychev et al., section 4 and Table 2, measure attacker-message recovery and ownership forgery against watermarks: <https://arxiv.org/html/2605.16796v1> (arXiv 2605.16796).
- The TrustMark paper, section 4.4, compares overwriting with removal and re-embedding: <https://arxiv.org/html/2311.18297v1#S4.SS4> (arXiv 2311.18297).

What this repository adds is a pinned, CPU-only reproduction and a concrete note that the released c2patool CLI does not perform watermark-to-manifest discovery on its own. That second point covers one tool at one version. Other consumers were not tested and their behaviour is unverified. A fuller discussion of consumers was out of scope here.

It may be useful if you work on soft-binding resolution and want a small fixture: ten images, exact payloads, and a known-negative CLI result.

## Limitations of the gate run

- The original pilot used an internal day-0 gate for evaluating a real resolving consumer. No such consumer was available locally, so the pilot recorded `REVISE` and `gate_passed: false` in `results/gate-summary.json`. Consumer display, removal arms, and timestamp defenses remain unmeasured.
- Ten images, five per source. Zero failures in five images only bounds the failure rate below 45.07% (one-sided exact 95%). A bootstrap on five all-success images would give a degenerate [100%, 100%], so success rates use exact Clopper-Pearson intervals; the bootstrap is kept for PSNR and LPIPS only.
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

On Linux, install the pinned CPU wheels before installing `requirements.txt`. The `real-trustmark` CI job installs exactly this recipe on Linux CPU and runs a one-image synthetic A-then-B smoke test; the full 40-image run is not recorded on Linux. [PyTorch installation guide](https://pytorch.org/get-started/locally/)

```sh
python3.11 -m venv .venv
.venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.1+cpu torchvision==0.29.1+cpu
.venv/bin/pip install -r requirements.txt
```

The demo uses the SHA-256 pins in `results/model-hashes.json` to validate the cached or downloaded Q configuration and checkpoints before TrustMark loads them. Weights are not stored in this repository.

Images. DiffusionDB is CC0; `prepare.py` downloads the two pinned parquet shards (about 290 MB each) from Hugging Face, checks the SHA-256 of each cached or downloaded shard, and extracts the five gate images:

```
.venv/bin/python prepare.py
```

DIV2K is licensed for academic research use, so it is not downloaded automatically. Get `DIV2K_valid_HR.zip` from <https://data.vision.ee.ethz.ch/cvl/DIV2K/> and extract the five gate images with:

```
.venv/bin/python prepare.py --div2k-zip path/to/DIV2K_valid_HR.zip
```

`prepare.py` caps each DIV2K ZIP member at 32 MiB and checks original gate image hashes before decoding. It checks converted images against the hashes in `results/gate-inputs.json` and `results/wide-inputs.json`. `--allow-mismatch` permits a converted pixel mismatch only.

c2patool (optional). Download the 0.27.22 release for your platform from <https://github.com/contentauth/c2pa-rs/releases/tag/c2patool-v0.27.22>. For the macOS universal build the archive SHA-256 should be `d064ca72e599c74e5fdc2ed04b47d6cb62210a2b14db589d078c2ec27c98d3df` (`results/c2patool-hashes.json`). Without `--c2patool` the CLI check is skipped.

Run:

```
.venv/bin/python demo.py --images images --c2patool /path/to/c2patool
.venv/bin/python verify.py run/results.json
.venv/bin/python summarize.py run/results.json
```

`--limit N` processes only the first N images. For names like `my-photo-1.png`, the final numeric suffix is the image ID and the preceding text is the source. With no numeric suffix, the full stem is the source and the ID is empty. Each completed image atomically replaces the output JSON with the results so far. An interrupted run leaves its last complete checkpoint, which a new run replaces when it finishes its first image.

`python verify.py` checks the recorded gate and needs no models. Pass a results file to check its payloads, ECC flags, and reader outcomes. With `--c2patool`, `demo.py` records the reader's `--version` output per stage, and `verify.py` accepts a fresh run's `absent` result only from `c2patool 0.27.22`. New runs distinguish confirmed absence from execution and output errors. Integrity checks (schema, classification, key and ID, reader evidence, PSNR/LPIPS fields absent, null or finite) always run; `verify.py` reports exact A and exact B counts and only fails on missing recovery for the historical gate or with `--require-exact`. PSNR is stored as `null` for identical images. LPIPS is required: `demo.py` exits if `lpips` is missing, and `verify.py` rejects a null LPIPS on a watermarked stage.

Before constructing the model, `demo.py` downloads or replaces any pinned Q-model file in the package's `models/` directory that does not match its SHA-256 pin, so no unverified TrustMark checkpoint is unpickled (the torchvision AlexNet weights that LPIPS downloads are not hash-pinned; torch 2.14 loads them with `weights_only=True`); it re-hashes them again after loading. `verify.py results/wide-results.json` also requires the image keys to equal those in `results/wide-inputs.json`; `summarize.py` reports rows with null PSNR/LPIPS and excludes them from that metric. `test_real_trustmark.py` checks this against the real `trustmark==0.9.2`; it is skipped locally and runs in the `real-trustmark` CI job (weekly, manual and pull requests). The `models/` location is confirmed by [that job's run 51438949930](https://github.com/euisuh/trustmark-soft-binding-demo/actions/runs/51438949930). It also re-runs the A-then-B overwrite on a synthetic 256×256 image with the real model and runs the whole suite, including the PSNR test. The historical gate recorded exit codes and manifest fields only.

## C2PA reader controls

Use the official [c2patool release samples](https://github.com/contentauth/c2pa-rs/releases/tag/c2patool-v0.27.22) to compare reader versions independently of the watermark demo. Extract `sample/C.jpg` (signed) and `sample/image.jpg` (unsigned) from the release archive.

```sh
python inspect_manifest.py --reader /path/to/c2patool \
  --signed sample/C.jpg --unsigned sample/image.jpg > results/reader-controls.json
```

Repeat `--reader` to compare c2patool executables. Use `--format markdown` for a table of versions and control outcomes. The default JSON includes diagnostics and signer validation fields. Both formats exit nonzero when any control fails. Other versions that phrase absence differently report `error`. The controls measure embedded manifest discovery.

| Reader | Signed sample | Unsigned sample |
|---|---|---|
| c2patool 0.27.22 | Active manifest found, signer untrusted | No claim found |
| [c2patool 0.29.1](https://github.com/contentauth/c2patool/releases/tag/v0.29.1) | Active manifest found, signer untrusted | No claim found |

Both versions used the same 0.27.22 samples on macOS arm64. `python verify.py` checks the pinned 0.27.22 record in [results/reader-controls.json](results/reader-controls.json). Sample SHA-256 digests are in [results/c2patool-hashes.json](results/c2patool-hashes.json).

## Files

- `demo.py`: embed A then B, decode from saved PNGs, run c2patool on the image alone.
- `prepare.py`: fetch the gate images (DiffusionDB automatic, DIV2K from your own copy).
- `summarize.py`, `verify.py`: tables, bootstrap estimates and result validation.
- `resolver.py`: toy manifest store keyed by decoded ID (see Toy resolver).
- `test_demo.py`, `test_real_trustmark.py`: unit tests with stubbed TrustMark, and a model-pinning test against the real package (skipped without it).
- `inspect_manifest.py`: signed and unsigned C2PA reader controls.
- `results/`: recorded day-0 output (`gate-results.json`, `gate-summary.json`, `gate-inputs.json`, `gate-run.json`, `environment.json`, `model-hashes.json`, `c2patool-hashes.json`) and the widened run (`wide-results.json`, `wide-inputs.json`, `wide-summary.txt`).

## Licence

MIT (`LICENSE`). TrustMark, DiffusionDB, DIV2K and c2patool keep their own licences.

## CI

GitHub Actions runs `ruff check --select E9,F63,F7,F82 .`, `python -m unittest -v`, and the recorded result and summary checks on Python 3.11–3.13. CI compares regenerated output with `results/gate-summary.txt` and `results/wide-summary.txt`, and a unit test checks that the README quality table matches `results/wide-summary.txt`. The `real-trustmark` job downloads checkpoints, so it runs on pull requests, the weekly schedule and manual dispatch (not plain pushes), with a 30-minute timeout. The demo integration test uses Pillow to round-trip PNGs and stubs TrustMark, torch, and the c2patool subprocess.

## Citing

Use [CITATION.cff](CITATION.cff) for repository citation metadata. Cite the exact revision you ran. The original gate and widened-run artifacts are available at a fixed revision. [Archived results at 8ec1032](https://github.com/euisuh/trustmark-soft-binding-demo/tree/8ec1032b1b5ac243c1c23a2fd38ba20c27491e9c/results)
