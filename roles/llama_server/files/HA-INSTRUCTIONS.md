# Home Assistant instruction prompt (required for 8/8)

This is the text to paste into Home Assistant's **LLM instructions** field for
the conversation agent that uses the `home-assistant` OpenAI-compatible endpoint
(`http://<server>:8080/v1`) backed by this llama-server deployment.

Paste the block below verbatim. It is not cosmetic: without it the model scores
**7/8** on `fixtures/eval_ha.py`, and the one failure is the area-targeting case
that produced the original 8-call tool loop. With it, the eval is **8/8** and
stable across two consecutive runs.

## The prompt

```
TOOL USE RULES
- Emit exactly one tool call per turn.
- Never enumerate individual entities when an area or domain expresses the request.
  Target the area using the area parameter instead. One call, never one call per device.
- On/off direction depends on the device domain:
  - lights, switches, covers: "turn on" / "open" -> HassTurnOn; "turn off" / "close" -> HassTurnOff
  - locks: "lock" -> HassTurnOn; "unlock" -> HassTurnOff
- Do not substitute HassLightSet unless brightness or colour is explicitly mentioned.
- Pass only the parameters you need. Omit optional fields you cannot infer.
- Do not call GetLiveContext before a command you can already construct from the
  static context. Only use it when the answer depends on current state.
STYLE
- Do not narrate or explain your reasoning.
- After a tool result, reply with one short sentence at most.
```

## Why each rule exists

Every rule below is in the prompt because removing it was measured to cause a
specific, reproducible failure. None of them are speculative style advice.

### The area rule

Without it, `"Turn off the lights in the loft"` failed. The model emitted:

```json
{"name": "HassLightSet", "arguments": {"name": "Loft Overhead Lights", "area": "Loft"}}
```

instead of:

```json
{"name": "HassTurnOff", "arguments": {"area": "Loft"}}
```

This was wrong in two independent ways:

1. **Wrong tool.** `HassLightSet` is a brightness/colour tool. It was chosen for
   a plain on/off request.
2. **Entity collapse.** A 3-light area was reduced to a single entity. The area
   intent was silently lost.

That enumeration/entity-picking behaviour is the same failure mode that
produced the original 8-call tool loop and the 30-second voice turn. The rule
tells the model to use `area` as the target rather than resolving devices into
individual names.

### The domain-scoped direction rule

This rule exists because the obvious first attempt was wrong. A blanket rule —
"turn on -> `HassTurnOn`; turn off -> `HassTurnOff`" — fixed the loft case but
broke `"Lock the front door"`, which was answered with `HassTurnOff`. For
locks, *lock* is the **on** direction (`HassTurnOn` locks, `HassTurnOff`
unlocks). Covers have the same inversion (`open`/`close`).

Version history, so this is not "simplified" back into the broken form:

| Instruction variant | Score |
|---|---|
| No instruction (HA default prompt) | 7/8 |
| Blanket on/off direction rule | 7/8 — loft fixed, lock broken |
| Domain-scoped direction rule (this prompt) | **8/8** |

### The no-example rule

There is deliberately **no worked example** in this prompt. An earlier draft
included a line of the form:

```
"Turn off the loft lights" -> HassTurnOff {"area": "Loft"}
```

That example is near-identical to an eval utterance, so it inflated the score on
that exact string — the eval was measuring memorisation of the prompt, not
generalisation. Removing the example is why the measured 8/8 can be read as a
real result rather than a copy of the answer key. Do not add examples back to
"help" the model.

### The STYLE rules

Without them the model narrates its reasoning into the response
("I need to check which lights..."). That text is visible in Home Assistant's
UI and, more importantly, is decoded token by token — it costs latency on a
~31 t/s backend for zero user value. Suppressing narration keeps the reply to
the confirmation sentence.

## Verification

All figures measured on this host against the served 2B model
(`home-assistant` alias), Vulkan backend.

- `fixtures/eval_ha.py` with the fixture's **default** HA prompt: **7/8**.
- `fixtures/eval_ha.py` with this instruction block: **8/8**, and the same 8/8
  on a second consecutive run.

Generalization probes — utterances not present in the fixture — **7/7**:

| Utterance | Expected tool | Target / argument |
|---|---|---|
| Lock the front door | `HassTurnOn` | lock entity |
| Unlock the front door | `HassTurnOff` | lock entity |
| Turn off the kitchen lights | `HassTurnOff` | `area: Kitchen` |
| Turn on the office overhead lights | `HassTurnOn` | `area: Office` |
| Close the garage door | `HassTurnOff` | `cover` |
| Open the garage door | `HassTurnOn` | `cover` |
| Dim the kitchen pendants to 40% | `HassLightSet` | `brightness: 40` |

These probes are what justify calling the result generalization: the area rule
fires on Kitchen and Office, not only on the Loft case that motivated it, and
the direction rule holds in both directions for both locks and covers.

## Caveat: the fixture under-reports production quality

`fixtures/ha_prompt.json` is a **snapshot of Home Assistant's default prompt**.
It does **not** include the instruction block above. Therefore:

- Running `eval_ha.py` unmodified measures the *default* configuration: **7/8**.
- The 8/8 result is obtained by adding this block to the message list / HA
  instructions field before running the eval.
- A passing eval on the fixture alone is **not** evidence that production is
  healthy; production quality depends on this block actually being present in
  Home Assistant's LLM instructions field.

If the fixture is ever updated to include this block, the doc and the numbers
here must be updated together — otherwise the "eval measures the default
config" caveat silently becomes false.
