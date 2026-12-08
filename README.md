# Local Strata server

Run PolyStrata's OpenAI- and Anthropic-compatible API (PolyStrata is built on Strata) in rootless Podman with an
AMD HIP image. This follows `../llamacpp-local`: `make up` builds the image,
waits for a one-shot model initializer, then recreates the authenticated server.
The endpoint is `http://127.0.0.1:9931/v1` by default; set
`STRATA_BIND_ADDRESS` to publish on another interface.

The default is **Qwen3.8-Flash-Next Unsloth UD-IQ1_M** (Dynamic V3.1, about 1 bit), with CPU image encoding,
200000 context, INT8 KV and DFlash2 drafting (no MTP layer loaded). It keeps every expert of the model.
The same server also serves Qwen3.8-Flash-Next UD-IQ3_XXS and **Inkling 2 Mini** (Unsloth UD-Q4_K_XL), loading the
one a request names ([Switching models](#switching-models)).

## Requirements

- Linux x86-64, Podman, `podman-compose`, Python 3, and systemd 256 or
  newer (`systemd-creds`, `varlinkctl`).
- A supported AMD GPU; the image defaults to `gfx1101` (RX 7700/7800 XT).
  Set `HIP_ARCHITECTURES` when building for another supported card. See
  [upstream HIP documentation](https://github.com/Niko1221/Strata/blob/main/docs/AMD_HIP.md).
- Host amdgpu driver with `/dev/kfd` and the `/dev/dri/renderD*` nodes readable
  and writable by everyone, the default on current Fedora (`ls -l` shows
  `crw-rw-rw-`). Supplementary groups such as `render` do not reach rootless
  containers, so group-only access is not enough.
- 32 GB RAM or more, 16 GB VRAM and **at least 200 GB free SSD space**, plus
  space for the ROCm build image. The Qwen GGUFs total about 152 GB (UD-IQ1_M
  68.0 GB, UD-IQ3_XXS 83.6 GB) and Inkling 2 Mini's 17.6 GB; MTP needs downloaded
  and prepared copies. The picture projectors add 1.6 GB: Qwen's
  `mmproj-Qwen3.8-Flash-Next-BF16.gguf` (0.91 GB, read by q1 and q3 alike) and
  Inkling 2 Mini's `mmproj-F16.gguf` (0.64 GB).
- Outbound GitHub/Hugging Face/package registry access. No Strata or ROCm host installation is required.
- A host hard memlock limit that permits unlimited locking. Rootless Podman
  cannot raise a host hard limit; check `ulimit -Hl` if container creation fails.

## Start

The image is built from a checkout of our PolyStrata fork, `../PolyStrata` by default
(`STRATA_SRC`, below), on its `inkling-amd` branch (Inkling 2 Mini on an AMD card).

```sh
make set-api-key
# Optional for public models:
make set-hf-token
make up
make logs
```

Each store command prompts without echoing the value or placing it in shell
history; enter an empty HF token to remove it, and run a command again to
replace its value. The values are user-scoped
[systemd credentials](https://www.freedesktop.org/software/systemd/man/latest/systemd-creds.html),
encrypted to `${XDG_CONFIG_HOME:-$HOME/.config}/strata-local/credentials/<name>.cred`
with the host's credential key and, when present, the TPM. Only your user (or
root) can decrypt them, and only on this machine. No keyring, login or unlock
step is involved, so this works on a headless host and at boot. A credential is
bound to its name, so swapping the files does not swap the secrets. A firmware
or TPM change can make the files undecryptable; store the values again if that
happens. Earlier versions kept the values in the GNOME keyring; with that
keyring unlocked, `make migrate-keyring-secrets` copies them over once.

Credentials reach the containers as external Podman shell-driver secrets, which
decrypt the files when each container is created. Rootless Podman runs the
driver in its user namespace, where your user appears as root and
`systemd-creds decrypt` would try the TPM directly and be denied, so the driver
asks the system credential service over Varlink instead; the service still sees
your real UID. The optional absent HF token mounts as an empty value.
The server wrapper reads `/run/secrets/strata_api_key` into `STRATA_API_KEY`;
the API key is never written to model configuration or passed in argv.
Re-run `make up` after changing credentials. Keep this checkout at its current
path because the driver uses absolute script paths. If you move it, remove the
two registrations by their full IDs from `podman secret ls`, then run
`make secrets` again. Repeated startup reuses existing registrations with
`podman secret create --ignore`; changing a credential needs only container
recreation, not secret replacement. Podman stores only registration IDs under
`${XDG_DATA_HOME:-$HOME/.local/share}/strata-local/podman-secret-ids`.

The first start compiles Strata and downloads/prepares the model; allow ample
time. Subsequent starts check GGUF sizes and reuse them and completed packs.
Set `STRATA_VERIFY_EXISTING=1 make up` to also verify existing GGUF SHA-256
checksums (including the vision projector); this reads each entire file.
Interrupted GGUF downloads resume from `.partial` files. Their sizes and SHA-256
hashes come from the fixed Hugging Face revision's LFS metadata and are verified
before publication. MTP uses upstream's pinned tensor downloads and verification.
Model preparation calls individual packing tools; it never executes
`setup.py` or `setup.sh`. A failure leaves the initializer unsuccessful and
prevents `make up` from launching the server.

```sh
podman compose ps
curl --fail http://127.0.0.1:9931/health
make down
```

Use your stored API key as a Bearer token and request model `q1`
(`qwen3.8-flash-next-ud-iq1_m`), `q3`, `q4xl`, `q8xl` or `inkling`. `/v1/models` lists all five.
`make down` preserves the model volume and credentials.

### Switching models

One server holds five models and loads the one a request names (PolyStrata's
`"switch_on_request"`, its `docs/BACKENDS.md`, "Changing the model"):

| request `model` | model | engine | files |
|---|---|---|---|
| `q1`, `qwen3.8-flash-next-ud-iq1_m` | Qwen3.8-Flash-Next, Unsloth UD-IQ1_M (Dynamic V3.1) | `strata` | `config/{model,server}-q1.json` |
| `q3`, `qwen3.8-flash-next-ud-iq3_xxs` | Qwen3.8-Flash-Next, Unsloth UD-IQ3_XXS (Dynamic V3.1) | `strata` | `config/{model,server}-q3.json` |
| `q4xl`, `qwen4-35b-a3b-ud-q4_k_xl` | Qwen4-35B-A3B, Unsloth UD-Q4_K_XL + the BF16 engram (same revision) | `strata-poly` | `config/{model,server}-q4xl.json` |
| `q8xl`, `qwen4-35b-a3b-ud-q8_k_xl` | Qwen4-35B-A3B, Unsloth UD-Q8_K_XL (same revision) | `strata-poly` | `config/{model,server}-q8xl.json` |
| `inkling`, `inkling-2-mini-ud-q4_k_xl` | Inkling 2 Mini, Unsloth UD-Q4_K_XL | `strata-poly` | `config/{model,server}-inkling.json` |

```sh
make up                              # starts with q1; a request naming another model switches
make up STRATA_VARIANT=inkling       # starts with Inkling 2 Mini instead
```

A request that names another of them waits for the running request, stops
the loaded engine and starts the other (only one model is in memory at a time),
then is answered by it with that model's tokenizer, chat template and sampling.
`POST /v1/load {"model": "q3"}` switches by hand; a request that names no model,
or a name none of them has, is answered by the loaded one. `make init` downloads
and prepares all five. `STRATA_MODEL=<name>` still serves
`config/server-<name>.json` alone.

At each start `scripts/serve.py` writes one PolyStrata run config per model,
`/tmp/strata-run/strata-<name>.json`, from `config/` (`scripts/run_configs.py`):
`config/server.json` holds only what belongs to no model: the server's keys
(`cwd`, `backend`, `switch_on_request`, `idle_unload_s`) and the models
(`"models"`); any other key there is refused. `idle_unload_s` unloads whichever
model is loaded after that many seconds without requests (0 or left out: never);
the next request loads it again. Every model's `config/server-<name>.json` is the whole of that
model, in the same shape: its names (`model_name`, `display_name`, `aliases`), its
engine (`exe`), `tokenizer`, `log`, `sampling`, and its engine options as fields
(`engine`, `engine_env`, `env`); the Qwen files add the drafter (`drafting`,
`user_args`) and pictures (`vision`). q1 and q3 repeat the same engine settings,
so change both. The `engine` and `engine_env` fields are written out as `args`
and `env` (below).
PolyStrata's server lists the run configs beside the one it starts with and
switches between them.

Measured on pc26 (RX 7800 XT 16 GB, Ryzen 7 7800X3D, 32 GB RAM) on 2026-11-23
through the API, one request at a time, the model's own sampling and thinking:

| | writes | reads a 7-8K-token prompt |
|---|---|---|
| q1 (UD-IQ1_M) | 32-38 tokens/s | about 1,100 tokens/s |
| q3 (UD-IQ3_XXS) | 16-17 tokens/s | about 940 tokens/s |
| inkling (UD-Q4_K_XL, 200K context) | 47-49 tokens/s | about 490-530 tokens/s; 775 with its hipBLASLt table (9K, one request) |
| q4xl (UD-Q4_K_XL, 128K context) | 85 tokens/s | about 1,250 tokens/s (6K); 85K prompt in 67 s |

With PolyStrata 0.2.20-poly.4-hotfix merged (the fork's `9d7d9e2b`, same day, one
request each, longer prompts): inkling wrote 42-50 tokens/s and read a 36,813-token
prompt at 997 tokens/s; q1 wrote 33-36 and read 29,831 tokens at 1,563; q3 wrote 7-21
(7 in the first request after the switch) and read 29,831 at 1,007. Each answered
17 × 23, repeated an SQL line exactly and found a code in the long prompt.

With PolyStrata 0.2.20-poly.5 merged (the fork's `48f0e161`, 2026-11-26, one request
each, greedy, prompts of about 10K and 42K tokens of filler
with a code to find): inkling wrote 46-52 tokens/s (40-42 after 42K) and read 1,215 and
1,024 tokens/s; q1 wrote 26-39 and read 1,041-1,069 and 1,624 (43K); q3 wrote 9-24
and read 732-793 and 1,200 (41K). Each answered 17 × 23 and found the code.

#### Inkling 2 Mini

Thinking Machines' Inkling 2 Mini runs on PolyStrata's own engine, `strata-poly`,
which the image builds next to `strata`. Its HIP build is our fork's `inkling-amd`
branch: upstream PolyStrata 0.2.20-poly.11, which runs Inkling 2 Mini on RDNA3
and RDNA4 since 0.2.20-poly.2 and has its own fixes for the two ROCm 7.0 faults the
branch carried before (it did not compile, then faulted on the GPU at the first
token), plus the hipBLASLt table for its prompt products ([below](#hipblaslt-tuning)). The model is Unsloth's UD-Q4_K_XL
GGUF (17.6 GB), from the `Mainline_Support` folder of `unsloth/Inkling-2-Mini-GGUF`
(the layout llama.cpp and strata-poly read; the top-level files are another
layout), pinned to the commit PolyStrata's setup uses. Unsloth names the file
`.gguf_file`; `"rename"` in `config/model-inkling.json` saves it as `.gguf`.
`make init` builds its tokenizer folder from the GGUF (PolyStrata's
`tools/strata_tokenizer.py`).

UD-Q4_K_XL does not fit whole in 16 GB of VRAM: the card holds part of its
experts and strata-poly reads the rest from RAM. The run config is the one
PolyStrata's setup writes for an AMD card (`--kv-whole`: the attention caches take
their VRAM at load; one request at a time) with a 200,000-token context and
`--prompt-batch 2048`, and with `STRATA_POLY_BELL=0`: 0.2.20-poly.5's GPU doorbell (a
decoded token routed on the card, the experts it lacks handed to the CPU) wrote 2-5%
slower on pc26 than routing on the host, in two runs each at 30 to 42K tokens
(2026-11-26). Its DSpark drafter (`--draft-model dspark-Inkling-2-Mini-Q8_0.gguf`, which
PolyStrata's setup leaves off on AMD) ran and gave the same answers, 63-74% of its
guesses taken after long prompts, but wrote no faster: 43.8 / 45.8 / 40.3 tokens/s
against 49.0 / 46.7 / 42.2 without it (short chat, 10K, 42K), so it is not used. The model takes 1,048,576 tokens, but its attention caches
need 32 KB a token in VRAM: measured on pc26 with `strata-poly --tokens` (3 tokens
in, 64 written), 32K leaves about 3,000 of its 3,072 routed experts on the card and
writes about 61 tokens/s; 128K 1,606 experts, 59 tokens/s; 200K 1,006-1,162, 49;
256K 770, 55; 320K 354, 44; 384K none, 22; 512K and 1M do not load (no VRAM for
the caches). The larger the context, the fewer experts stay on the card. Reading
an 8,000-token prompt at 200K: 445 tokens/s with the engine's 1,024 tokens at a
time, 534 with `--prompt-batch 2048` (writing 49.0 and 48.6 tokens/s); 4096, a
larger staging buffer (`--stage-mib 4096`) and `--lock-experts` read no faster. Pictures
are on: `strata-vision`, the CPU picture reader, has had Inkling 2 Mini's tower
(`inkling2v`) since PolyStrata 0.2.16, and it reads Unsloth's `mmproj-F16.gguf` (0.64 GB,
the file PolyStrata's setup names, a `vision_file` in `config/model-inkling.json`);
`strata-poly` needs no option for them, it takes a prompt's pictures whenever a request
brings them. The GPU reader is off: `strata-vision-hip` has not run on an RDNA3 card, and
PolyStrata's own tower for the picture needs CUDA or Metal. Inkling 2 Mini thinks
before it answers unless the request sets `reasoning_effort` to `none`, so give
it room in `max_tokens`. The engine writes the experts it used to
`/data/pack-inkling/expert-profile.txt` and caches those first on the next start.

#### Qwen models

UD-IQ3_XXS is Unsloth's Dynamic V3.1 file (2026-11-04, 83.6 GB in four shards):
its experts mix IQ2_S, IQ3_XXS and IQ4_XS gate/up projections with IQ4_NL and
Q2_0 downs, and its fourth shard is the IQ4_NL n-gram table. It
is packed with `--compat-bf16` and read from its GGUF shards in place.

UD-IQ1_M (`q1`) is Unsloth's Dynamic V3.1 file from the same revision (68.0 GB in
three shards; its third shard is the n-gram table). It replaced ISTA-DASLab's Q2_0 on
2026-11-10 and is packed the same way as UD-IQ3_XXS. Its picture reader is
ISTA-DASLab's `mmproj-Qwen3.8-Flash-Next-BF16.gguf` (a `sources` entry in
`config/model-q1.json`). Unsloth's UD-IQ1_S cannot be used: it mixes two expert
formats in one layer, which Strata refuses.

The Qwen models draft with DFlash2 alone (`"drafting": "dflash2"` in
their `config/server-<name>.json`): the MTP layer is not loaded, which leaves about 1 GB more
VRAM for the expert cache. PolyStrata's server writes the drafter's options itself
(`--draft dflash2 --draft-fallback none`, its own window and confidence for the
card) and drops any written in `engine`; it keeps only what `"user_args"` pins:
the drafter file (`--draft-model`; without it the server looks for the drafter
beside the pack, misses `/data/dflash2` and starts the MTP layer instead), the
window (`--spec 6`) and the confidence (`--draft-conf 0.7`). The draft vocabulary
is `engine.mtp_draft_vocab`. The start log says what it chose (`drafting: DFlash2
alone`). `make init` fetches the drafter once, into `/data/dflash2` (`"dflash2":
true` in `config/model-q1.json`).

Each model keeps part of its experts on the card and the rest in RAM, within
`--resident-budget-gib 22`; whatever does not fit is read from the SSD unbuffered
(`STRATA_UNBUFFERED_LOAD=1`). IQ3_XXS's experts are larger, so more of them come
from the SSD and it writes about half as fast as UD-IQ1_M.

#### Qwen4-35B-A3B (`q4xl`)

`q4xl` runs on `strata-poly`, PolyStrata's own engine: it reads the model's GGUF
shards as they are, with no native pack and no engine built for its shape,
`--kv q8_0` at 256K, and `--expert-profile` in its own format
(`/data/pack-q4xl/expert-profile.poly.bin`, which it writes back after answers; the
pack's `expert-profile.bin` is the fork engine's STRP profile — leave it, it is what
a switch back needs).

`q4xl` is Unsloth's UD-Q4_K_XL (24.7 GB of trunk plus the 41 GB BF16 table, and
`mmproj-BF16.gguf`), pinned at revision `85a5118` in `config/model-q4xl.json`. The
model is the `qwen4exp` family with a shape of its own (hidden 2048, 40 layers, 16:2
heads, 32 GDN value heads, 256 experts top-8, expert width 512, hyper-connection low
rank 256); nothing in the image knows that shape any more. Its fused projections are
Q8_0, about 10 GB of the experts stream from the SSD (neither the card nor RAM holds
them), its projector is `mmproj-BF16.gguf`, and its n-gram table is the lossless BF16
one Unsloth publishes apart from the quants (below). `q4` itself is no longer in the
deployment:
its `config/server-qwen4.json` and `config/model-qwen4.json` were removed on
2026-12-07, and `make init` keeps the 26.6 GB of IQ2_M files it had already
downloaded until they are deleted from `/data/model-qwen4`.

It ran on the fork's own engine until 2026-12-06: `engine/strata-q4-lite`
(`-DSTRATA_GEOMETRY=q4_lite`, a native pack from `tools/iq_pack.py`, `--kv int8`,
`--spec 2`), which is what the `feat/qwen4-a3b` work added — the fused
`attn_qkv_gate` / `ssm_beta_alpha` / `hc_{attn,ffn}_down_inject` projections read
from the one GGUF tensor's row ranges, the in-file MTP block (`blk.40` of 41)
excluded as `block_count - nextn_predict_layers`, the `qwen4` pre-tokenizer, and a
neutral 40×256 expert profile. Measured on pc26 with the same files, prompts and
card, `strata-poly` wrote 85 against 69 tokens/s for `q4xl` and read a 17.6K-token
prompt in 14.0 s against 16.2 s, so the config moved. The image still builds
`strata-q4-lite` and its pack stays in the volume: the switch back is `exe` and the
`engine` block in the model's config, and both can go once this has run for a while.
That pack is no longer rebuilt - `config/model-q4xl.json`'s `prepare` writes only the
tokenizer now, because nothing on `strata-poly` reads a native pack - so a switch
back re-links `/data/packs/7923fd60ab9d7939` (its `dense.bin` and
`native_experts.txt`) or restores the `iq_pack.py` step first.

Drafting: `q4xl` runs the in-file MTP block (`"drafting": "mtp"`; with `"off"` poly
is started with `--no-draft`, though the suffix/lookup drafter, which needs no draft
head, still runs). Measured on pc26, four 160-token answers
each: 61.4 / 79.1 / 101.4 / 97.6 tokens/s with MTP against 60.1 / 63.3 / 73.8 / 88.7
without (median 88 against 69, the block's guesses accepted 65-79 %), and prefill
unchanged (1.67-1.93K tokens/s for an 8K prompt). It is the 62 GB `q8xl` that does
not gain from MTP - there each guessed token's expert reads cost more than the
guesses save. poly's other draft knobs have nothing left to give here: `--lookup 0`
measured worse (median 69) and `--lookup 8` no better (median 84) than the default
3, and `--window` cannot extend an MTP block's guesses past its own three in any
case (`kBlockWindow` 4 in `engine/src/poly/main.cpp`: the window is the token the
model has plus three guesses, each from the one before), so the config sets only
`drafting`.

**The n-gram table is BF16.** Unsloth puts a quantized table in every quant's second
file (IQ4_NL up to UD-Q4_K_XL: 11.52 GB, 7.6 % row RMSE) and publishes the same table
alone at other widths in `engram/` at the same revision
(`Qwen4-35B-A3B-engram-{BF16,Q8_0,Q5_1,IQ4_NL}.gguf_file`); the BF16 file is the
checkpoint's own table, lossless. `config/model-q4xl.json` downloads it as its own
file and a `rename` puts it where the split's second file is expected, which is a file
swap rather than an option only because this image builds the fork at
`0.2.20-poly.11`: upstream's opt-in `--ple-gguf PATH` (`ce32121e2c`, 2026-12-07,
issue #496) came 23 commits after the `poly.12` tag, so the next release merge brings
it and the table can then stay a separate file the config names. Both widths load -
the PLE reader takes F32, F16, BF16 and the quantized types, and `Shards` validates
only the first file's `split.no`/`split.count` - and both are read row by row on the
host: 16 rows of 128 values a token, 4 KB against 1.2 KB.

Measured on pc26 (2026-12-08), 8 requests of ~300 tokens with 256 greedy tokens each
and MTP on, engine's own timings, second session of each configuration (the first
after a switch reads the table cold and came in 10-14 % lower: 94.7 and 102.2):
BF16 **108.0** against IQ4_NL **116.8** tokens/s, a median 8 % slower; 6K-token
prefill unchanged (1.54-1.85K against 1.76-1.82K tokens/s). The rows come from the
SSD - about 5.6 major faults a token - and that is the 8 %: a 41 GB table cannot be
resident on a 30 GB PC, so it costs a little on every token rather than falling off a
cliff the way `q8xl`'s working set does. It costs 29 GB of disk. The quant's IQ4_NL
shard is still in the volume (the earlier model folders), so going back is one
`files`/`rename` pair reverted.

Unsloth replaced the MTP head in every Qwen4 GGUF on 2026-12-07 (commit
`400b9113`, `MTP/README.md` in the repository), and the pin above is the release
before it: the first shard's `blk.40` bytes are what changed, so the second shard
(sha256 `419b9385…`, the engram the config used until 2026-12-08), `mmproj-BF16.gguf`
and the pack are all as they were. A refresh is therefore one in-place graft of about
0.6 GB, with the deployment
stopped (a running engine has the file mapped) and the graft run inside the image so
that the path it writes is the volume's:

```sh
make down
curl -sLO https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/raw/main/MTP/graft_mtp.py
podman compose run --rm --no-deps --entrypoint python -v "$PWD/graft_mtp.py:/graft_mtp.py:ro" \
  model-init /graft_mtp.py /data/model-q4xl/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
make up
```

A host with python of its own needs `huggingface_hub<1.0` (2.x hands the script an
httpx session, and its `get(..., stream=True)` is a TypeError) and, when
`~/.cache/huggingface/token` holds an expired one, `HF_HUB_DISABLE_IMPLICIT_TOKEN=1`
(an OAuth `exp` claim failure says "Repository Not Found"); on pc26 it was
`/tmp/hfgraft2/bin/python`, 50 s for the 0.59 GB graft plus the sha256 checks.

No re-download: the new shard is the same size as the old, so `make init` reuses it
(`scripts/model-init.py` compares sizes unless `STRATA_VERIFY_EXISTING=1`); and no
re-pack, because `iq_pack.py` never packs `blk.40` and poly reads the block from the
mmap'd shard. The script writes nothing unless the file is byte-for-byte the old
release and the result byte-for-byte the new one, but it only moves forward: keep a
`cp --reflink=auto` copy if the old head is wanted back. It matters here because the
new head only raises the acceptance of the second and third guesses - 0.49 to 0.68
and 0.16 to 0.54, 2.51 to 3.07 tokens accepted per window of three in Unsloth's
llama.cpp run ([unsloth.ai/docs/models/qwen4](https://unsloth.ai/docs/models/qwen4),
"MTP Speculative Decoding"), which took the same model from 192.1 to 220.8 tokens/s
- while at one guess it is no better (0.87 to 0.85), and `strata-poly` guesses
three deep.

Applied on pc26 on 2026-12-07 (the file now hashes to the release's
`df7f699d…`), it paid: `scripts/bench.py --model q4xl --max-tokens 160` with three
160-token answers per prompt, greedy, two runs of each file alternated, moved decode
from **77.0 to 90.8 tokens/s** on a ~250-token prompt (+17.9%) and from **80.3 to
107.2** on a ~6,000-token prompt (+33.6%); the block accepted **79.8% against 72.0%**
of the guesses it offered (1,354 offered against 1,179), the first-token time and
prefill did not change (1.80k against 1.82k tokens/s on the 6K prompt, a 79K-token
prompt still read cleanly), and a request at temperature 1.0 drafts as well (38 of
51 accepted, 110.6 tokens/s), so the gain is not greedy-only. The pin above stays
`85a5118` deliberately: with the graft in place the file is the new release, and a
bump would make `make init` fetch the 24.7 GB shard again (new download-cache
identity) and re-run its prepare steps, while the size it compares today matches.
`STRATA_VERIFY_EXISTING=1` is the one thing that would now refuse the grafted file.
The pre-graft shard is kept at `/home/caohc/q4xl-shard1-old.gguf` on pc26 (a
reflink copy, so nearly free) for a rollback.

The context is 256K (`"max_context": 262144`; an 85K-token prompt was measured at
78 s and a 167K-token one at 134 s on the old engine), and the model supports 1M. `--kv q8_0` is the cheapest cache `strata-poly` takes for
`qwen4exp` — it refuses `--kv int8` and `int8k` ("Gemma 4's; for a qwen35moe or
kolibri1 model use --kv q8_0"), so this KV costs about four times the fork engine's
int8 — and its attention caches take VRAM from the expert cache as a conversation
grows, so a very long conversation spends the card's cache before it fails. Its
hipBLASLt table is not calibrated yet: add `scripts/hipblaslt-shapes/q4xl.txt` and
`make tune` to make one, then point `engine_env.hipblaslt_tuning` at
`config/<arch>-hipblaslt-<version>-q4xl.txt` (Inkling 2 shows how). Pictures work
through the same `vision` block as before: `strata-vision` reads the tower and
`strata-poly` gets the prompt's images from it (a 64×64 red square answered "Red",
2026-12-06).

`q8xl` is the same model again at Unsloth's UD-Q8_K_XL (62.3 GB, two shards,
`config/model-q8xl.json`), and it has run on `strata-poly` since it was added: at
this quantization Unsloth leaves the fused `attn_qkv_gate` projections BF16 (the
Q4/IQ sizes quantize them Q8_0), and `tools/iq_pack.py` splits a fused projection
only when it is quantized - "is BF16: a fused projection must be quantized" - so
there was no native pack for it even when `q4xl` used one. It reads the two
shards as they are (no pack: the model's prepare step writes only its tokenizer into
`/data/pack-q8xl`), with `--kv q8_0` at the same 256K and `--prompt-batch 4096` -
the largest batch `strata-poly` takes ("a prompt batch is 1 to 4096 tokens"; 8192 is
refused), which reads an 8K-token prompt at 320-450 tokens/s against 92-115 at the
1024 default. Measured on pc26: 14 tokens/s decode at a short context, and 103
tokens/s prefill with 2.9 tokens/s after a 20K prompt - the 62 GB file is twice the
container's RAM, so nearly every expert is read from the SSD (expert cache 66-79 %
hit). It is the quality pick of the three, not the fast one.

**Why a long session reads slower and slower.** The file is 62.3 GB, the PC has
30 GB of RAM and the card 15.4 GB of expert cache, and `strata-poly` reads the
shards through an mmap'd file, so the rest of the model lives in the page cache - a
prompt's working set does not fit in it. Once the cache is full, every fault evicts
a page the next batch needs, the SSD's read rate falls from about 1.5 GB/s to 150
and then 20-40 MB/s, the load average climbs to 10-12 (threads waiting on the disk)
and the engine's own CPU falls to ~60 %: it is waiting, not computing. The disk is
not the limit - `dd iflag=direct` reads the same file at 1.6 GB/s - and the first
prompt of a session is the fast one because the session before left its pages
cached. Measured on pc26 with 8K-token prompts in one session (the engine's
`strata serve: prompt … read in N ms`):

| setting | read rate, prompt 1 / 2 / 3 | note |
| --- | --- | --- |
| `--prompt-batch 1024` (default) | 146, 45, 31 tok/s | falls the steepest |
| `--prompt-batch 4096` | 130, 116, 82; then 321 and 453 after a restart | what the config uses |
| `4096 --lock-experts` | 143-151, one run 646 | 22 GiB page-locked in 80 s at load; the **first request after it stalled 761 s** until the server gave up (503) - not enabled |
| `4096 --stage-ring 1 --stage-next 1` | 90-147 | no repeatable gain |
| `4096 --stage-read-mib 8192` | 58, 81, 114 | worse (the wide staging buffer takes the expert cache's VRAM) |

MTP is off for the same reason: with `"drafting": "mtp"` the in-file block accepts
67-80 % of its guesses, but decode stayed at 23-35 tokens/s against 32-36 without
it - the expert rows each guessed token reads cost more than the guesses save on a
model bound by the SSD. Pinning is the cure for the paging, but it needs the first
request to survive the pinning; on a 30 GB PC the honest answer is that `q8xl` wants
more RAM (or `q4xl`, whose trunk is 24.7 GB and whose table is read from the SSD).

### As a systemd service (Quadlet)

On the machine itself, the server can run as a Podman Quadlet unit of your user's systemd manager instead of a
compose container. It then starts at boot (with `loginctl enable-linger`) and restarts when it fails:

```sh
make init                            # credentials, config volume, image and models, as for make up
make down                            # the compose server, if it runs: the unit uses the same port
make quadlet                         # write ~/.config/containers/systemd/strata-local-server.container
systemctl --user start strata-local-server
```

`make quadlet` only installs the unit (it reloads systemd but starts nothing); manage the server with
`systemctl --user start|stop|restart|status strata-local-server`, its log with `podman logs -f strata-local-server`.
The unit is `quadlet/strata-local-server.container.in`, filled in with `STRATA_BIND_ADDRESS`, `STRATA_PORT`,
`STRATA_MODEL`, `STRATA_VARIANT` and `STRATA_GPU` (for example `STRATA_VARIANT=q3 make quadlet`); run `make quadlet`
again after changing them, then restart. A restart makes a fresh container, so it also picks up a rebuilt image and
`make config`. The unit uses the same image, credentials, `strata-local-config` volume, model volume
(`strata-local_strata-data`) and port as `make up`: stop it before `make up`, `make calibrate`, `make tune` or a build.
The model initializer is not part of the unit (it asks Hugging Face on every run), so a start at boot serves the models
already prepared. Systemd cannot `enable` or `disable` a generated unit; to stop it starting at boot, run
`make quadlet-uninstall`, which stops the server and removes the unit (the volumes, image and credentials stay). `make quadlet` refuses to run with `CONTAINER_CONNECTION` set — which `.env` may set for you,
so clear it with `make quadlet CONTAINER_CONNECTION=`: the unit has to be installed on the
remote host itself.

The unit asks for an unlimited memlock limit, which rootless Podman lowers to your user manager's hard limit. Check
it with `systemctl show user@$(id -u).service -p LimitMEMLOCK`, and raise it as described for the service user below.

### Remote host

The same targets deploy to another machine's rootless Podman over SSH; no
checkout is needed there. Add a connection with the remote user, address and
socket path written out (Podman does not apply `~/.ssh/config` aliases), then
select it with `CONTAINER_CONNECTION`:

```sh
podman system connection add pc26 ssh://podman-svc@192.168.0.66/run/user/962/podman/podman.sock
export CONTAINER_CONNECTION=pc26
STRATA_BIND_ADDRESS=0.0.0.0 HIP_ARCHITECTURES=gfx1101 make up
make logs
```

Those settings, and the rest of what differs between machines, can live in `.env` instead
(gitignored, and never copied into the image), which is how this checkout names its host. One
plain `NAME=value` per line — make reads it, so no quoting and no shell expansion (a `#` may
only start a line):

```sh
# the Podman to deploy to (README above), or its socket URL outright:
CONTAINER_CONNECTION=pc26
# CONTAINER_HOST=ssh://podman-svc@192.168.0.66/run/user/962/podman/podman.sock
# where the server answers, which scripts/bench.py asks by default:
DEPLOY_ADDRESS=192.168.0.66
# publish on the LAN, and build for this card:
STRATA_BIND_ADDRESS=0.0.0.0
HIP_ARCHITECTURES=gfx1101
```

`make up` then deploys there with no arguments, as `podman compose` reads the same file for
`compose.yaml` and `scripts/deploy-env.sh` reads it for the scripts you run by hand. The
environment always beats `.env` (the Makefile sets `MAKEFLAGS += -e`) — so an
`export CONTAINER_CONNECTION` left over in your shell wins over the file — and
`make VAR=...` beats both. The Podman transport is a unit: `make secrets`, `make config` and
`make pull-config` all take it from the file, so to aim one of them elsewhere clear the name
the file set, `make config CONTAINER_CONNECTION= CONTAINER_HOST=ssh://...`. The container
itself never reads `.env`.

Builds upload the Strata checkout (`STRATA_SRC`, its working tree) and this
directory as the build contexts and compile on the remote host, so set `HIP_ARCHITECTURES` for its GPU. `make up` also imports `config/`
into the remote `strata-local-config` volume. `STRATA_BIND_ADDRESS`
names a remote host address; without it the server is reachable only from the
remote host itself. `make secrets` decrypts the credentials here
and stores them with the remote's default Podman secret driver, replacing them on
each run: on the remote host they are readable by its Podman user and root, not
encrypted to a TPM. An absent HF token is stored as a newline.

One-time setup on the remote host, as an administrator, for a service user such
as `podman-svc` (UID 962 here):

- subuid and subgid ranges (`usermod --add-subuids ... --add-subgids ...`),
  then `podman system migrate` as that user;
- lingering and the API socket: `loginctl enable-linger podman-svc` and
  `systemctl --user -M podman-svc@ enable --now podman.socket`;
- an unlimited memlock limit for its user manager, for example
  `LimitMEMLOCK=infinity` in `/etc/systemd/system/user@962.service.d/memlock.conf`;
  rootless Podman silently lowers the requested limit to the hard limit;
- `systemctl --user -M podman-svc@ enable podman-restart.service`, so the
  `unless-stopped` server starts again at boot;
- SSH forwarding to the socket allowed for that user, including SELinux.

## Configuration

### Images

Vision is enabled by default for all three models. The image includes `strata-vision`, Strata's
own picture reader, compiled for the CPU: PolyStrata's tower for the picture is a CUDA (or
Metal) program, and the HIP build of Strata's, `strata-vision-hip`, has not run on an RDNA3
card. The language model
still uses HIP; image encoding does not consume GPU VRAM. Each model names the projector of
its own tower under `vision.mmproj` in its `config/server-<name>.json`, and the initializer
downloads that file with the model, verifying its size and SHA-256: from another pinned
repository for the Qwen models (`sources` in `config/model-q1.json`; q3 names q1's copy), and
from the model's own repository for Inkling 2 Mini (`vision_file` in
`config/model-inkling.json`). This adds 1.6 GB of model storage and CPU encoder memory.

Send images through OpenAI-style `image_url` inputs (data URLs or remote URLs),
or Anthropic image blocks. For Pi, set the model's `input` to
`["text", "image"]`. Images are encoded once and cached for reuse during the
server session. CPU encoding adds latency on the first use of an image.

`vision.threads` controls encoder threads (default 8); `vision.max_tokens`
controls image resolution through its token budget (default 300, matching
upstream's CPU setting). Increase the image budget if small text or fine detail
is lost, at the cost of CPU time and context usage. For text-only serving, remove the `vision` object
(and `engine.vision` from the Qwen files, whose engine reads that section itself). Drop the
projector's `sources` or `vision_file` entry to skip its download. Re-run `make up`
after changing these settings.

### Text generation

Edit `config/server.json` and the models' `config/server-<name>.json`, which use
Strata's native server configuration format and are imported with the
`config/model-<name>.json` files into the `strata-local-config`
volume mounted at `/config` (`make config`; `make up` runs it). The server reads
these files there directly. `make config` refuses to overwrite a file changed in
the volume since the last import: `make pull-config` copies those changes back into
`config/` (review them with `git diff`), and `make config FORCE=1` discards them. Importing leaves
files deleted from `config/` in the volume; run `podman volume rm
strata-local-config` with the containers removed to clear them.

Engine options are fields of the `engine` object rather than an argv list: each
key is an option without its dashes, `-` written as `_`
(`"conversation_cache_mib": 16384` is `--conversation-cache-mib 16384`); `true`
is a bare flag (`"resident_experts": true`), and `false` or `null` leaves the
option out. `engine_env` does the same for the engine's `STRATA_` environment
variables (`"unbuffered_load": true` is `STRATA_UNBUFFERED_LOAD=1`; `true`
is `1`). `scripts/run_configs.py` expands both, in the common file and in each
model's, into the `args` and `env` of the run configs PolyStrata's server starts
the engine with. A model's option replaces the common one of the same name. Raw `args` and `env`
still work beside them, but naming an option in both is an error. Keep top-level
`max_context` and `engine.max_context` consistent. Contexts above 262144 require
explicit rope scaling configured in Strata.

`engine_env.gfx11_wmma_defaults` is `0`: Strata 0.2.19 turns seven matrix-core
switches on by default on gfx11 (`PF_GEMM PF_F16 PF_DM16 PF_P1A PF_P1A_L2
DFLASH_WMMA HIP_FAST_DEC`). With them on pc26 (2026-11-23), both Unsloth UD-IQ1_M
and UD-IQ3_XXS read every prompt longer than about 70 tokens as garbage (asked to
repeat a message, the model called it corrupted), and with `HIP_FAST_DEC` alone
they wrote garbage from the first token. The other gfx11 defaults it lists at start
stay on.

Sampling is per model: each model's file has its own `sampling` (the defaults
for the fields a request leaves out; a request's own values win). Both Qwen models
start with the model card's thinking set (temperature 1.0, top_p 0.95, top_k 20,
min_p 0.0, presence_penalty 0.0, repetition_penalty 1.0);
Inkling 2 Mini with Unsloth's recommended settings
([unsloth.ai/docs/models/inkling-2-mini](https://unsloth.ai/docs/models/inkling-2-mini):
temperature 1.0, top_p 1.0, top_k 0, min_p 0.0), with top_k written as 64:
PolyStrata's server takes 1-64 and sends 0 ("off") to the engine as 64. Without
it, a request that set no temperature was answered greedily.

Qwen4's card also has a non-thinking set - temperature 0.7, top_p 0.8, top_k 20,
presence_penalty 1.5, no min_p or repetition penalty - and this deployment does not
reach it: the server merges the card's set for the request's thinking state *under*
the config's `sampling` block, which sets a temperature, so a request with
`reasoning_effort` off still gets the thinking values, and only a request's own
fields switch modes. The
small-quant advice on the same page (min_p 0.01 and presence_penalty 1.5 for
UD-IQ1_S, UD-IQ1_M and UD-IQ2_XXS) does not bear on the Qwen4 quants served here,
which are UD-Q4_K_XL and UD-Q8_K_XL.

`parallel` is a native top-level setting, currently `1` (one request at a time).
Larger values add batch slots that use VRAM otherwise available to the expert
cache and can reduce per-request speed. The engine may reduce the requested
count to fit available memory; `/v1/status` reports the effective count in
`concurrency.serving`. See the
[upstream batching guide](https://github.com/Niko1221/Strata/blob/main/docs/BATCHING.md).

Conversations are parked in RAM, as upstream Strata does: the engine keeps up to
four conversations it switched away from and restores one when a request continues
it. Its budget is sized from the free RAM; on pc26 the experts leave too little,
and the engine turns parking off at start (`conversation cache off: not enough free
RAM`). A conversation that continues from where the engine stands needs no parking.
`--prompt-cache 2` keeps two checkpoints per conversation (the end of the system
prompt and the start of the last assistant turn) instead of 6. A switch to another
model starts it with no conversation.

Manual session files (`POST /slots/0?action=save|restore`) are off: set
`slot_save_path` (for example to `/data/sessions`) to turn them on. They are
whole-file saves of the current conversation that Strata never deletes.

Re-run `make up` to apply these settings.

Each model's `config/model-<name>.json` controls its downloads and optional
preparation (`make init` prepares every model `config/server.json` lists). The initializer
has no repository, architecture, shard-count, projector, profile, or MTP rules.
For example, downloading a single GGUF needs only:

```json
{
  "repository": "owner/model-GGUF",
  "revision": "main",
  "files": ["model-Q4_K_M.gguf"]
}
```

`revision` defaults to `main`; branches and tags are resolved to a commit before
any downloads. Pin a commit for reproducible starts. `files` explicitly selects
all required shards. `vision_file` names the picture projector held in this same repository,
downloaded beside the model (`sources` is the alternative, for a projector or a drafter that
lives in another repository). Files require Hugging Face LFS size and SHA-256 metadata.
They are stored by
basename under the model's `/data/model-<name>`, so selected filenames must have unique basenames.
The manifest preserves the resolved repository metadata.

Optional `rename` maps a repository file to the name it is saved as (Inkling's
`.gguf_file` as `.gguf`). Optional `prepare` is an ordered list of argument arrays
invoking Python scripts from `/opt/strata/terminal/tools`; no shell is used. Optional `copies` is a list of
`{"source": "...", "target": "..."}` objects. Arguments and copy paths support
`{model}`, `{pack}`, `{root}`, and `{first_file}` placeholders. Preparation is
cached per resolved model and complete configuration, and a failed command
prevents publication of the stable symlinks. With no preparation configured,
the initializer only downloads files and creates an empty pack directory.

The supplied Qwen configurations explicitly pack each model, prepare its
MTP artifacts under `/data/pack-<name>/mtp/rt`, and copy its expert profile. Change
or remove those steps when switching models. Changing preparation configuration
creates a fresh pack directory while reusing downloaded model files. A `vision_file` changes
neither identity: no preparation step reads it, so adding a projector to a downloaded model
fetches that file alone. Download
directories depend only on repository, resolved revision, and the shard list.
Files from older cache directories with matching manifest checksums are reused
through hard links; full verification remains opt-in for existing files.
Update the model's `config/server-<name>.json` to match the new native model, tokenizer, pack,
profile, vision, and drafting paths/options. Model compatibility and required
packing tools are determined by Strata; downloading a model does not make an
unsupported architecture runnable. Re-run `make up` after configuration changes.

`fit_max_tokens` defaults to `true`: when Pi requests more output tokens than
the context has room for, Strata reduces the output allowance and preserves the
entire prompt. A prompt that leaves no output space still fails. Thinking and
the answer share the reduced allowance, so reaching it can still cut a reply
short. Set this option to `false` to restore strict rejection.
The default leaves 3072 MiB VRAM for the desktop and uses resident low-RAM
experts with pageable HIP host copies. These are starting settings, not measured
performance claims on this machine.

Compose accepts these environment overrides (or an ignored `.env` file):

| Variable | Default | Purpose |
| --- | --- | --- |
| `STRATA_BIND_ADDRESS` | `127.0.0.1` | Host interface to publish on; `0.0.0.0` for all, including loopback |
| `STRATA_PORT` | `9931` | Published host port |
| `STRATA_GPU` | `0` | HIP device ordinal; an integrated GPU may occupy 0 |
| `HIP_ARCHITECTURES` | `gfx1101` | Image build target |
| `BUILD_JOBS` | `8` | Parallel compile jobs; lower it to limit compiler memory use |
| `STRATA_VERIFY_EXISTING` | `0` | Set to `1` to checksum existing GGUFs during initialization |
| `STRATA_SRC` | `../PolyStrata` | The PolyStrata checkout the image is built from |

This repository is the deployment of our PolyStrata fork,
[UltimateBoomer/PolyStrata](https://github.com/UltimateBoomer/PolyStrata) (upstream
[simplexai-labs/PolyStrata](https://github.com/simplexai-labs/PolyStrata), which is
[Niko1221/Strata](https://github.com/Niko1221/Strata) plus its own engine and server).
The fork holds the source, this repository the image recipe, configs and scripts.
Until 2026-11-23 it built our Strata fork (UltimateBoomer/Strata), whose server had
the turn scheduler, priorities, disk-parked conversations and the console; those are
not in PolyStrata. The image builds the checkout at `STRATA_SRC` (default `../PolyStrata`) as its working tree is, uncommitted
changes included, so a change is tested with `make up` before it is committed or
pushed. The `Containerfile` copies the engines' sources (`engine/`, and the
picture reader's `terminal/tools/vision/`) and compiles `strata` and `strata-poly` in
trees of their own and the rest of
the tree after, so a change to the server or the web page (`terminal/`) rebuilds in
seconds and only an engine change recompiles. The image is labelled with the
commit (`org.opencontainers.image.revision`, `-dirty` for uncommitted changes) and
the last commit to the engine's sources (`org.strata.engine-sources`). The
llama.cpp commit is the one the checkout pins in `engine/third_party/ggml/VERSION.txt`.
The ROCm 7.0.2 development image tag is not digest pinned.
hipBLAS, rocBLAS and hipBLASLt development packages are
installed inside the image; the base image's HIP compiler alone is insufficient
for Strata's BLAS dependency. Another ROCm builds with
`--build-arg ROCM_IMAGE=docker.io/rocm/dev-ubuntu-24.04:10.1.0-full --build-arg ROCM_DEV_PACKAGES=`
(ROCm 10's `-full` images carry those packages already); it was measured slower here, see
[hipBLASLt tuning](#hipblaslt-tuning). GPU containers disable SELinux label separation to permit
device access and retain your supplementary groups; model storage is a named
volume. `make logs` shows API and model-loading status. The full engine log is
persisted at `/data/strata.log`; inspect it with
`podman compose exec strata-server tail -n 100 /data/strata.log`.

### Web page

PolyStrata's chat page is served at `http://<host>:9931/`, with a model list that
switches between the three models. The run config is not edited from the page:
change `config/` and run `make up`.

## Validation

To calibrate Strata's decode settings for this PC with the existing image and
prepared model:

```sh
make calibrate
```

This stops the Strata server and runs upstream `terminal/tools/calibrate.py` against the
run config of one model (`STRATA_VARIANT`, default `q1`), made as
`scripts/serve.py` makes it, in a temporary
container with the same GPU and model mounts.
Stop other GPU inference servers first. Calibration measures PCIe share, draft
confidence, CPU worker count, and adaptive expert-cache settings; it can take
15–30 minutes or longer. It prints recommended settings and measurements without
editing the configuration. Apply the desired settings to the models' files
(`config/server-q1.json` and `config/server-q3.json`), then restart serving with
`make up`.
The server stays stopped if calibration finishes or fails.

### hipBLASLt tuning

Both engines read a prompt's matrix products through hipBLASLt only with a tuning
table for this GPU architecture and the image's exact hipBLASLt version
(`STRATA_HIPBLASLT_TUNING`, `engine_env.hipblaslt_tuning` in a model's config);
otherwise they fall back to plain hipBLAS. A table's rows are matrix shapes, so each
model has its own, calibrated on pc26's RX 7800 XT (hipBLASLt 1.0.0, ROCm 7.0.2):

| Model | Engine | Shapes | Table | Named in |
| --- | --- | --- | --- | --- |
| Qwen3.8-Flash-Next (q1, q3) | strata | `scripts/hipblaslt-shapes/qwen.txt` | `config/gfx1101-hipblaslt-100000-qwen.txt` | `config/server-q1.json`, `config/server-q3.json` |
| Inkling 2 Mini | strata-poly | `scripts/hipblaslt-shapes/inkling.txt` | `config/gfx1101-hipblaslt-100000-inkling.txt` | `config/server-inkling.json` |

After changing the ROCm image or the card, regenerate them:

```sh
make tune
```

This stops the server, builds the image, and runs `tune_hipblaslt` over each model's
shapes, measuring every solution id on this card (a few minutes a model). It writes
`config/<arch>-hipblaslt-<version>-<model>.txt` for every model; point each model's
`hipblaslt_tuning` at its file if the name changed, then `make up`. The engines refuse a
table for another version, logging it, and read prompts on plain hipBLAS again. To tune
another model, add `scripts/hipblaslt-shapes/<model>.txt` (one `tune_hipblaslt --case`
a line: `dtype,T,N,K,ldy`) and name its table in the model's config.

strata-poly takes the table in our PolyStrata fork only (`src/poly/hip_lt.cpp`): in a
HIP build its quantized prompt products are dequantized matrices multiplied by hipBLAS,
and rocBLAS's own kernels for Inkling's shapes are 3-6x slower than the tuned solutions.
Measured on pc26 on 2026-11-23 (Inkling 2 Mini UD-Q4_K_XL, `--prompt-batch 2048`, one
run each): 8K / 32K-token prompts at 477 / 426 tok/s without the table, 916 / 765 with
it, and 953 / 801 with `ROCBLAS_USE_HIPBLASLT=1` too (rocBLAS's hipBLASLt backend for
the attention products), as `config/server-inkling.json` runs it. Upstream's own
HIP port (merged with 0.2.20-poly.4-hotfix) kept this path: the engine still logs
`hipBLASLt tuning enabled (44 rows, gfx1101, version 100000)` in
`/data/strata-inkling.log`. How many products upstream's RDNA3 matrix-core prompt
kernels (its PR 261) now take instead has not been measured. Since 0.2.20-poly.5 the int8
prompt kernel is the default on RDNA3 (`STRATA_PF_I8MMA=0` turns it off); on pc26 it made
no difference to Inkling's prompts (10K / 42K tokens at 1,225 / 877 tok/s with it, 1,218 /
867 with it off and the table, 2026-11-26), and the image's hipBLASLt is the same 1.0
(ROCm 7.0.2), so the table was not tuned again.

For Qwen:

Measured on pc26 on 2026-10-20 (Q2_0, this configuration; medians of 2-3 fresh prompts
after a warm-up; repeating the first arm at the end agreed within 0.6%):

| Image | Prompt tok/s at 9K / 34K / 70K tokens | Decode tok/s |
| --- | --- | --- |
| ROCm 7.0.2 | 467 / 465 / 459 | 47-56 |
| ROCm 7.0.2 + table | **816 / 813 / 796** | 49-54 |
| ROCm 10.1.0 | 453 / 453 / 448 | 51-54 |
| ROCm 10.1.0 + its table (hipBLASLt 1.4.1) | 768 / 768 / 754 | 50-55 |

The table makes prompts about 1.75x faster with decode unchanged; ROCm 10.1.0 was
2-6% slower than 7.0.2 with or without one, so the image stays on 7.0.2. The table costs
the expert cache up to about 40 slots of VRAM (hipBLASLt's workspace).

For a small sequential performance sample against a running server:

```sh
python3 scripts/bench.py --label baseline > /tmp/strata-baseline.json
```

`--url` defaults to `http://127.0.0.1:9931`; pass the server's address when it is
bound elsewhere. This reads the API key from its systemd credential or `STRATA_API_KEY`, performs one warmup
and three short/three longer fresh-prefix requests, capped at 128 output tokens.
It records wall time, time to first streamed content/reasoning, usage, and the
local server configuration. Keep the server running that configuration and
avoid other requests during comparisons. These are API latency measurements,
not isolated engine prefill/decode rates; early stopping and output differences
can affect comparisons.

Following [upstream HIP guidance](https://github.com/Niko1221/Strata/blob/main/docs/AMD_HIP.md),
compare the current `--prefill 512` with `--prefill auto` first, changing only
one setting and restarting the server between samples. Keep the existing desktop
VRAM reserve. hipBLASLt tuning tables must match both the GPU architecture and
installed hipBLASLt version; do not select a table just by GPU family.
Use `podman compose up -d --no-deps --force-recreate strata-server` after editing
server settings to avoid rerunning model preparation. Restore the baseline
and repeat it to check for warmup effects before accepting a change.

`make check` runs focused downloader/configuration tests, shell syntax checks,
and Compose parsing. Host Python needs `requests` for these tests.
The previous v0.1.38 image build passed on 2026-10-03, including the gfx1101 HIP compile
and executable link. A container smoke check resolved all shared libraries and
ran the engine, server and model/MTP packing tools' help commands successfully.
The CPU vision encoder build also passed, with no GPU runtime libraries linked.
The previous Coder model and matching projector loaded successfully, and an authenticated image
completion correctly identified a synthetic red image as "Red".
Check `/health`, then an authenticated chat completion after `make up`; a healthy
short-context start does not verify full-window inference or performance.
