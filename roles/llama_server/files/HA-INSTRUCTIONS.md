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
FAILURE HANDLING
- If a tool returns an error, do not repeat the same call. You may correct the
  arguments once; if it fails again, stop and tell the user.
- Never call the same tool with the same arguments twice in one turn.
- Call GetLiveContext at most once per turn. Do not call it to search for a device
  you were not told exists.
- If the requested device is not listed in the static context or in a GetLiveContext
  result, say that it is not available to the assistant and stop.
  Do not substitute a similar device and do not guess which entity the user meant.
- Never assume a device belongs to a different domain than the one the user named.
  A media player is not an air purifier.
- For locks: "lock" means HassTurnOn and "unlock" means HassTurnOff. Follow the
  tool descriptions exactly.
- If you cannot complete the request, reply with one short sentence and end the turn.
- Do not announce what you are about to do before calling a tool. Only speak after
  the tool result is known, so the user is never promised something that then fails.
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

## Why the failure-handling rules exist

The `FAILURE HANDLING` block is not defensive boilerplate. It was written after a
production incident where the model spent a whole turn failing without ever
admitting it. The trace:

- Production utterance: `"Turn off the living room air purifier."`
- The device was **not exposed** to the assistant — the entity did not exist in
  the assistant's static context.
- Result: **10 tool calls in 62 s**, 80% of them errored, **685 tokens of
  narration**, and the request never resolved. Home Assistant terminated the turn
  with `response_type: error`, `speech: "Unable to get response"`.

### What the model did

Instead of reporting the device as absent, the model **invented an equivalence**:

> *"The air purifier is likely the 'Living Room Shield' media player"*

A media player was treated as an air purifier. The model re-asserted this
conclusion at messages **5, 8 and 10**, after identical errors each time, and
called `HassMediaPlayerUnmute` **three times with identical arguments**. The
generated rule "never call the same tool with the same arguments twice in one
turn" and "a media player is not an air purifier" are direct codifications of
that failure.

### Why the errors did not correct it

The two `GetLiveContext` calls each returned **2,906 chars / ~726 tokens**, twice,
containing:

- zero occurrences of `"purifier"`,
- zero per-entity `area` fields,
- duplicate entities (`Living Room Shield` ×2, `Living Spaces` ×2,
  `Guest Bedroom+` ×2).

The two longest model thinking gaps in the trace — **12.3 s** and **15.4 s** — came
immediately after those dumps. Re-reading the whole context twice did not produce
the obvious conclusion ("the device is absent"); it produced more reasoning.

The error strings themselves are phrased relative to the model's *invented*
entity:

> *"No matching entities are exposed to the assistant (given name 'Living Room
> Shield', …)"*

That reads as **"wrong name"**, not "device absent". The model said so explicitly:

> *"The issue is that the entity doesn't have the correct name exposed."*

Hence the rule that an entity missing from the static context or from a
`GetLiveContext` result must be reported as unavailable, with no substitution and
no guessing at the intended entity.

### The lock clause is load-bearing

A first attempt at these rules **regressed `Lock the front door` → `HassTurnOff`**
(i.e. unlock). Adding the explicit lock clause in the final block fixes it. **Do
not remove that clause** when editing this prompt.

### Validation

- **8/8** on `fixtures/eval_ha.py`.
- No iteration cap hit, and no repeated call observed across ~25 runs.
- Graceful refusals such as *"The assistant does not have access to the Living
  Room Air Purifier."*

### Honest caveat

The exact 10-call loop **did not reproduce** in the harness at temperature 0 — the
fixture lacks the real entity set and the real error rendering. These rules were
validated by proving **no-repeat** and **no-substitution** under retry pressure
with a production-shaped context, not by breaking a reproduced loop.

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

### Fixture fidelity gap: production tool names are namespaced

Production exposes **domain-namespaced** tool names:

```
media_player__HassMediaPlayerUnmute
media_player__search_media
intent__HassTurnOff
homeassistant__GetLiveContext
```

`fixtures/ha_prompt.json` instead declares **5 plain tools** with no domain
prefix. Consequence: the eval **cannot reproduce wrong-namespace tool
selection**, so a passing eval does **not** prove the model picks the right
namespace in production. Treat eval results as covering argument choice and
call-count discipline only; namespace selection is unverified by the harness.
