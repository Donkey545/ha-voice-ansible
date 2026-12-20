# ha-voice-ansible

Ansible provisioning for the Home Assistant Assist voice stack on a single
Ubuntu 24.04 host (Ryzen 5 PRO 5650GE + Radeon Vega 7 / `gfx90c`). It captures
four sibling repositories, which remain the source of truth for the reasoning,
measurements and patches:

| Role | Source repo | What it provisions |
|---|---|---|
| `llama_server` | `ha-voice-llama-server` | llama.cpp built for `znver3` + Vulkan, systemd unit on `:8090` |
| `tts_phonon` | upstream `ptts-openai-server` (Gradium Phonon 31M) | Digest-pinned Phonon TTS Wyoming container on `:10500`, model cache in the `tts-phonon-cache` volume; removes the retired `wyoming-kokoro-torch` container |
| `kokoro_tts` (legacy, no longer in `site.yml`) | `ha-voice-kokoro` | Patched Kokoro TTS Wyoming container on `:10500`, models in `~/models` (kept for rollback) |
| `wyoming_stt` | `ha-voice-wyoming-stt` | Parakeet TDT ONNX ASR container on `:10300`, weights in `~/parak` |
| `rocm_gfx90c` | `ha-voice-rocm-gfx90c` | **Opt-in** `amdgpu.noretry=1` and optional TheRock gfx90c userspace |

The roles are idempotent: every task either converges or reports `ok`.

---

## Prerequisites

On the control machine:

- Ansible core 2.16+ (`ansible-playbook --version`)
- The `community.docker` collection:

  ```bash
  ansible-galaxy collection install -r requirements.yml
  ```

  Without a system install, a user-local venv is enough:

  ```bash
  python3 -m venv /tmp/ansible-venv
  /tmp/ansible-venv/bin/pip install ansible-core
  /tmp/ansible-venv/bin/ansible-galaxy collection install -r requirements.yml
  ```

On the target host:

- Ubuntu 24.04, SSH access with sudo (`become` is enabled in `site.yml`).
- `amd64`, 6+ cores recommended; the build uses `-march=znver3`.
- Network access to GitHub, Docker Hub, GHCR and (optionally) AMD's nightly
  repository.
- The GGUF model placed manually at `/opt/models/Qwen3.5-2B-MTP-Q4_K_M.gguf`
  (see below). This **must** be the MTP build — the plain
  `Qwen3.5-2B-Q4_K_M.gguf` has no MTP head and cannot use the enabled
  speculative decoding.
- Model caches for TTS/STT: the `tts-phonon-cache` Docker volume (Phonon,
  downloaded on first start), `~/models` (Kokoro, rollback) and `~/parak`
  (Parakeet) are preserved and used if present.

Copy the inventory and edit the host:

```bash
cp inventory.example.ini inventory.ini
$EDITOR inventory.ini
```

`inventory.ini` is git-ignored.

---

## Run

Everything:

```bash
ansible-playbook -i inventory.ini site.yml
```

Check what would run without touching the host:

```bash
ansible-playbook -i inventory.example.ini site.yml --list-tasks
ansible-playbook -i inventory.ini site.yml --check --diff   # --check is best-effort
```

Run one component by tag:

```bash
ansible-playbook -i inventory.ini site.yml --tags llama
ansible-playbook -i inventory.ini site.yml --tags phonon   # also matches tag `tts`
ansible-playbook -i inventory.ini site.yml --tags stt
ansible-playbook -i inventory.ini site.yml --tags rocm   # still requires rocm_enable
```

The llama role builds from source (several minutes). Re-running it is cheap:
the clone, CMake configure and build are guarded, so only changes rebuild.

### The GGUF model is a manual step

`llama_server` deliberately **does not download** model weights. Before running
the `llama` tag:

```bash
# from your workstation
scp Qwen3.5-2B-MTP-Q4_K_M.gguf dlopriore@usrv:/tmp/
ssh dlopriore@usrv
sudo install -m 0644 /tmp/Qwen3.5-2B-MTP-Q4_K_M.gguf /opt/models/
```

The role asserts the file exists and is non-zero, with an actionable failure
message if it is missing. It also asserts that `build.ninja` contains
`-march=znver3` and that `llama-server` links `libvulkan`; a CPU-only or
non-Vulkan build fails the play rather than serving from a wrong binary.

### MTP speculative decoding: model swap + one mandatory flag

`llama_model_file` is the **MTP** build (`Qwen3.5-2B-MTP-Q4_K_M.gguf`, 25
blocks, 4 `nextn` tensors). The older `Qwen3.5-2B-Q4_K_M.gguf` has **0 nextn
tensors**, so `--spec-type draft-mtp` has no head to draft with — swapping the
flag alone does nothing. Point both `-m` and `-md` at the MTP file: the draft
model is the target itself, so weight pages are shared (~+1.2 GB, ~3.5 GB
resident total).

```yaml
llama_spec_type: draft-mtp
llama_spec_draft_n_max: 2
llama_spec_draft_backend_sampling: true
```

- `llama_spec_type: none` removes all three spec arguments and renders a unit
  identical to the pre-MTP one.
- Earlier `llama-cli` tg32 measurements at `n_max=3` measured **25.71 t/s**
  with backend sampling versus **41.35 t/s** without it; the unit now runs
  `n_max=2` with `--spec-draft-backend-sampling`, which scores 8/8 in
  `fixtures/eval_ha.py` at ~980 ms average warm latency.
- Do not raise `llama_spec_draft_n_max` above 3: 6 measures **0.84x**.
- Measured result: 1.34x greedy / ~1.17x at temperature 0.7; median tool-call
  latency **1,500 ms → 966 ms** with unchanged accuracy.
- The tokenizers match exactly (248,320 tokens, 247,587 byte-identical merges),
  and the plain Qwen3.5-0.8B model is **not** a useful drafter here (0.86x at
  best).

Full measurements, sweep and verification steps:
`ha-voice-llama-server/docs/MTP.md`.

After applying, confirm the installed unit and the running server, not just the
repo copy:

```bash
systemctl cat llama-server | grep -E "MTP|spec-type|spec-draft"
journalctl -u llama-server -b --no-pager | grep -iE "spec|draft"
```

Verify the server:

```bash
curl -fsS http://127.0.0.1:8090/health
curl -fsS http://127.0.0.1:8090/v1/models
```

### Base-prefill slot save path

The unit passes `--slot-save-path {{ llama_slot_save_path }}` (default
`/var/cache/llama/slots`; override `llama_slot_save_path` in defaults/group
vars). The role creates `/var/cache/llama` (`0755`) and the slot directory
(`0750`) owned by `llama:llama` before installing the unit, because
llama-server throws at startup if the slot directory is missing and
`ProtectSystem=strict` makes the rest of the filesystem read-only. A saved slot
for the ~10k-token Home Assistant prefix is ~168 MiB. Save it after warming one
real HA query (`ha-voice-prefill/scripts/save_base_slot.sh ha-base.slot`); it
skips the prefill on the next restore but not the ~35 s model weight load.
Re-save after any prompt/tools/model/KV/MTP change; stale slots fail safe to
full prefill.

---

## ROCm (`gfx90c`): opt-in and reboot-gated

**`rocm_enable` defaults to `false`.** The ROCm role does nothing unless it is
explicitly enabled, for example in `group_vars/all.yml` or with `-e`:

```bash
ansible-playbook -i inventory.ini site.yml --tags rocm -e rocm_enable=true
```

Optional TheRock userspace (≈2.1 GiB download, ≈8.7 GiB extracted):

```bash
ansible-playbook -i inventory.ini site.yml --tags rocm \
  -e rocm_enable=true -e rocm_install_therock=true
```

What the role does when enabled:

1. Reads `/sys/module/amdgpu/parameters/noretry`.
2. If it is not `1`, backs up `/etc/default/grub` to `/etc/default/grub.bak`
   (never overwriting an existing backup), inserts
   `amdgpu.noretry=1` into `GRUB_CMDLINE_LINUX_DEFAULT` idempotently, and runs
   `update-grub`.
3. Prints a loud **REBOOT REQUIRED** banner from a handler.

**The role never reboots.** The parameter only takes effect after a manual
reboot because `amdgpu` loads from the initramfs. A reboot also interrupts the
Vulkan `llama-server`, so the decision stays with a human. After rebooting:

```bash
cat /sys/module/amdgpu/parameters/noretry   # must print 1
ansible-playbook -i inventory.ini site.yml --tags rocm -e rocm_enable=true
```

`rocminfo` is then checked for `gfx90c`; a missing device is reported as a
warning, not a failure, so the play can finish before the reboot.

Do **not** set `HSA_OVERRIDE_GFX_VERSION`. On `gfx90c` it can produce silently
wrong numerical results. The staged `verify-gpu.sh` refuses to run with it set.

---

## Rollback notes

- **llama-server:** `systemctl disable --now llama-server`. The unit lives at
  `/etc/systemd/system/llama-server.service`; remove it and
  `systemctl daemon-reload` to fully revert. Re-run `--tags llama` to restore.
- **Phonon TTS -> Kokoro rollback:** the `wyoming-kokoro-torch:warm2` image
  and `/home/dlopriore/models` are left in place. Stop/remove `tts-phonon` and
  start the old container (or `ansible-playbook -i inventory.ini site.yml
  --tags kokoro` if the legacy role is restored):

  ```bash
  docker rm -f tts-phonon
  docker run -d --name wyoming-kokoro-torch --restart unless-stopped \
    -p 0.0.0.0:10500:10210 -v /home/dlopriore/models:/models \
    wyoming-kokoro-torch:warm2 /usr/local/bin/wyoming-kokoro-torch --debug \
    --streaming --uri tcp://0.0.0.0:10210 --voice bm_george --data-dir /models
  ```

  The `tts-phonon-cache` volume can be kept or removed afterwards.
  Separately, the Kokoro patch lives only in `wyoming-kokoro-torch:warm*`;
  starting the upstream tag (`debackerl/wyoming-kokoro-torch:v3.2.0-cpu`) would
  silently restore the slow ~1.9 s per-connection model load.
- **Wyoming STT:** `docker rm -f wyoming-onnx-asr`. Weights in `~/parak` are
  not in the image; back that directory up separately.
- **ROCm:** restore `/etc/default/grub.bak` over `/etc/default/grub`, run
  `update-grub`, and reboot. Disabling `rocm_enable` stops the role from making
  further changes but does not undo an existing kernel parameter. A TheRock
  install in `~/rocm-gfx90c` can simply be deleted; nothing references it by
  default.

---

## Layout

```
ansible.cfg                  inventory path, yaml callback, auto_silent python
requirements.yml             community.docker
inventory.example.ini        single-host example
site.yml                     one play, tagged roles (llama, tts, stt, rocm)
group_vars/all.yml           shared user/home/model paths
roles/llama_server/          llama.cpp build, assertions, systemd unit
roles/tts_phonon/            Gradium Phonon 31M container (digest-pinned) + cache volume
roles/kokoro_tts/            legacy patched Kokoro role (not in site.yml; rollback only)
roles/wyoming_stt/            Parakeet container + reference compose.yaml
roles/rocm_gfx90c/           opt-in noretry/TheRock + REBOOT REQUIRED handler
```

`roles/llama_server/files/` also carries the HA prompt fixtures (`ha_prompt.json`,
`eval_ha.py`) for end-to-end tool-call checks, plus
`HA-INSTRUCTIONS.md` — the instruction block that must be pasted into Home
Assistant's **LLM instructions** field (7/8 → 8/8 on the eval). It is a
reference copy; the canonical version lives in
`ha-voice-llama-server/docs/HA-INSTRUCTIONS.md`.

---

## Validation performed

```bash
ansible-playbook --syntax-check -i inventory.example.ini site.yml
ansible-playbook -i inventory.example.ini site.yml --list-tasks
```

Neither command contacts a host. The project was not executed against the live
server: the goal was to provision from a fresh host without disturbing the
running services.
