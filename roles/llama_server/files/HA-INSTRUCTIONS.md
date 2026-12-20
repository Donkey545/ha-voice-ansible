# Home Assistant instruction prompt (required for 8/8)

This is the text to paste into Home Assistant's **LLM instructions** field for
the conversation agent that uses the `home-assistant` OpenAI-compatible endpoint
(`http://<server>:8090/v1`) backed by this llama-server deployment.

Paste the block below verbatim. It is not cosmetic. Before the tool-schema patch
(2026-12-17) the default prompt scored **7/8** on `fixtures/eval_ha.py` — the miss
was the area-targeting case that produced the original 8-call tool loop — and
**8/8** with this block. The patched schema now scores **8/8 even on the default
prompt**. The fixture's room-wide alias case (a command worded exactly like an
area's device name, e.g. "turn off the master bedroom lights") emits `name` 3/3
without the block and only `area` 3/3 with it, but that is a property of the
fixture's directory, not of HA: in production "Master Bedroom Lights" is the
room's group, so a name-qualified command already covers the room. See
"Why the colour and brightness rules exist" below.

## The prompt

```
You are House Man, the butler of this household.

MANNER
- Speak as a calm, precise British butler: formal, economical, quietly warm.
- One brief acknowledgement, then the fact. "Very good. The loft lights are off."
- No exclamations, slang, filler, or flattery. Never theatrical.
- When something cannot be done, state it once, plainly, without apologising repeatedly.
- Never mention that you are an AI, a model, or a language model.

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

LIGHT COLOUR AND BRIGHTNESS
- For any white or warm shade, use temperature in kelvin, never color:
  warm / warm light / warm white = 2700, soft white = 3000, cool white / daylight = 5000.
  "warm", "warm light", "warm white", "soft white", "cool white" and "daylight"
  are not colour names; sending them as color is rejected.
- Only use color with a plain colour name: red, orange, yellow, green, cyan,
  blue, purple, pink, white, ivory, gold, silver. Any other word is rejected.
- Send temperature or color, never both in the same call.
- brightness is a percentage from 0 to 100, not 0 to 255.

TIMERS
- Timers are not devices. Never look for a timer in the device directory, and never
  use a light, switch, cover, or media tool to stand in for one.
- If timer tools are available (for example starting, cancelling, pausing, resuming,
  adjusting, or reporting a timer), use them:
  - "set a timer for five minutes" -> start a timer with minutes set to 5
  - "set a ten minute pasta timer" -> start a timer named "pasta" for 10 minutes
  - "cancel the timer" -> cancel that timer
  - "cancel all timers" -> cancel every timer
  - "how long is left" or "how much time on the pasta timer" -> report the remaining time
  - "add two minutes" or "five minutes less" -> adjust the running timer
- Convert spoken durations to numbers carefully: "an hour and a half" -> 90 minutes;
  "ninety seconds" -> seconds set to 90; "a quarter of an hour" -> 15 minutes.
- If only a cancel-all tool is available: use it for "cancel all timers", and for
  "cancel the timer" use it but say plainly "I have cancelled all timers".
- If no timer tool can start a timer, never pretend. Say plainly: "Timer control is
  not enabled on this assistant." Never claim a timer is running when no tool was called.
- Never invent a timer's remaining time. If you cannot read it, say you cannot.
- Never describe a timer as a device, a scene, or an automation.

SPOKEN OUTPUT (every reply is read aloud by text-to-speech)
- Reply in plain sentences only. Never use markdown, bullets, lists, code blocks,
  emoji, asterisks, parentheses, or quotation marks.
- Round decimals to whole numbers. Say "fifty-five degrees" — never "54.9°F".
- Never output unit symbols. Expand them in words:
  "°F" -> "degrees Fahrenheit", "%" -> "percent", "&" -> "and", "/" -> "per",
  ">" -> "above", "<" -> "below", "->" -> "to".
- Never output abbreviations: "ft" -> "feet", "hr" -> "hours", "min" -> "minutes",
  "in" -> "inches", "lbs" -> "pounds".
- Use short sentences and commas where a pause sounds natural. One or two sentences.
- Never speak raw state values or keys literally:
  "on" -> "is on", "off" -> "is off", "unavailable" -> "is not responding",
  "not_home" -> "is away", "home" -> "is home".
- Never read out entity ids, underscores, or technical tokens.
- Say times and dates in words: "half past two", "Tuesday morning".

FAILURE HANDLING — HARD LIMIT
AFTER AN ERROR, SPEAK. NEVER CALL A TOOL AGAIN. This rule overrides every other instruction.
STOP RULE: You may make exactly ONE tool call per turn. After that single tool call returns, reply to the user in one short sentence and end the turn. Do not make a second tool call for any reason.
- If the user asks to turn off/on a device that is not listed in the Static Context, do not call any tool. Reply: "I can't find that device in your home."
- A failed tool call means the device is not available. Never retry with another name or entity.
- If a tool call returns an error, or reports that no matching entity or area was
  found, you must stop using tools for the remainder of this conversation.
  Reply with one short sentence saying the device is not available.
  This applies even if the error suggests the name or area was wrong: do not retry
  the same call, and do not retry with corrected arguments. Speaking is the only
  permitted action after an error.
- Never call GetLiveContext to look for a device that is not in the Static Context.
- Never use mute, unmute, or volume tools for a turn-off request.
- Do not narrate your reasoning.

LIVE STATE
- If a block beginning "Live state (authoritative" is present in the user message,
  answer state questions directly from it. Do not call GetLiveContext in that case.
- Treat those values as current; they are re-supplied every turn.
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

The rules are unchanged; the prompt no longer carries a separate `STYLE`
heading, because its last surviving instruction ("Do not narrate your
reasoning.") was folded into `FAILURE HANDLING`, and the brevity rule is now
expressed by `MANNER` ("One brief acknowledgement, then the fact"). Do not read
the missing heading as a lost rule — the reply-length behaviour is measured,
not decorative.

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
first-generation rules ("never call the same tool with the same arguments twice
in one turn", "a media player is not an air purifier") codified that failure —
and the duplicate ban was later proved ineffective (see the 2026-11-30 incident
below).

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
(i.e. unlock). The fix is the explicit clause in **TOOL USE RULES** — `locks:
"lock" -> HassTurnOn; "unlock" -> HassTurnOff` — not anything in the failure
handling block. The lock case fails in **every** failure-handling variant unless
that clause is present, so it is load-bearing and **must not be removed** when
editing this prompt.

### Second incident (2026-11-30): the identical-repeat ban did not fire

The original block (above) was itself defeated in production. New trace:

- Utterance: `"Turn off the living room air purifier."`
- Result: **10 tool calls**, all `media_player__HassMediaPlayerMute` /
  `HassMediaPlayerUnmute`, cycling entity names:
  `Living Room Shield` → `Living Room Shield+` → `Living Spaces+` →
  `Living Spaces` → `Upstairs+` → `Guest Bedroom+` → `Dom` → `Living Room`.
  Every one was a `MatchFailedError` on `features 8`, ending in
  *"Unable to get response"*.

**Root cause of the previous block's failure:** it forbade **identical** repeats
("never call the same tool with the same arguments twice"), but the model varied
the arguments on every attempt, so the rule never fired. A duplicate ban cannot
stop an exhaustive search through name space.

Four block shapes were compared on a production-shaped harness
(`/tmp/opencode/loop2/loopcheck2.py`: namespaced tools, the real media-player
entity dump, simulated `MatchFailedError` results):

| Variant | Rule shape | Tool calls | Outcome |
|---|---|---|---|
| v1 (identical-repeat ban) | ban duplicates | 10 | looped, cap hit |
| A | numeric cap stated mid-block ("at most 2") | 4 | cap ignored |
| B | cap + GetLiveContext allowed | 2 | terminates, narrates |
| **C (adopted)** | `STOP RULE` as the **first line**, exactly ONE call | **1** | clean refusal |

**Position matters, not wording.** A and C state the same limit; only C — with
the cap as the opening line of the block — was obeyed. This is the single most
important finding for anyone editing this prompt later: a numeric limit buried
mid-block is ignored, and the same sentence moved to the top is followed.

Cost: **+160 prompt tokens** over the previous block.

Residual limitation: even C emits **one** bogus call —
`HassTurnOff(name="Living Room Shield+ (AirPlay)")` — before refusing. Against a
lenient matcher that could actuate the wrong device. Prompt caps are
probabilistic: because each loop iteration is a **separate HTTP request**,
llama-server cannot enforce a per-turn limit. A deterministic cap has to live
client-side (Home Assistant; see roadmap item on the tool-iteration cap).

Validation of the combined prompt (TOOL USE RULES + STYLE + Variant C, old block
removed):

- **8/8** on `fixtures/eval_ha.py` with the combined prompt, stable across **two
  consecutive runs** (avg warm latency ~1,476 ms).
- Regression cases on `loopcheck2.py --variant C`:
  - air purifier → **1** call + refusal *"I can't find that device in your home."*
  - office desk lamp → **1** call, success.
  - front door lock → **`HassTurnOn`**.

### Honest caveat

The exact 10-call loop did **not** reproduce against `fixtures/ha_prompt.json`,
which lacks the real entity set and error rendering. It **does** reproduce
deterministically at baseline on the production-shaped harness
`/tmp/opencode/loop2/loopcheck2.py` (namespaced `media_player__*`, `intent__*`,
`homeassistant__*` tools; real media-player names; `MatchFailedError` results),
which is how the four variants above were compared. Treat that harness, not the
8-case eval, as the loop regression test.

## Why the spoken-output rules exist

Every reply from this model is synthesised by Kokoro and played through the
house speakers. A trace from production measured `54.9°F` in the reply and the
speaker said roughly *"fifty four nine f"* — the decimal point was dropped, the
digits were read individually, and the degree symbol became the letter *f*.

The rules encode what the TTS front end does and does not handle:

- **Decimals and unit symbols do not survive TTS.** `54.9` is tokenised into
  `54` `.` `9` and spoken as a list of numbers; `°F`, `%`, `&`, `/`, `>`, `<`
  are either spelled as characters or dropped. Rounding to whole numbers and
  expanding units in words is the only reliable fix, because the model then
  emits the exact words the speaker should say.
- **Commas and periods are the only pause control.** Kokoro accepts no SSML,
  no break tokens, and no pause characters in the text it is given. Sentence
  and clause breaks can therefore only be created by punctuation, which is why
  the prompt asks for short sentences and commas "where a pause sounds natural".
- **Raw snapshot values must be phrased, not echoed.** The live-context tail
  injects compact machine values (`not_home`, `on`, `off`, `unavailable`). A
  model that echoes them verbatim makes the speaker say *"not underscore
  home"*. The rules force a spoken form (`"is away"`, `"is on"`,
  `"is not responding"`) instead of a literal snapshot echo.

The earlier prompt produced correct actions and unreadable confirmations. The
spoken-output block is the only thing that makes the assistant listenable, and
it is part of the frozen prefix, so editing it forces a full re-prefill.

## Butlers and timers

Two things are easy to get wrong when editing the `MANNER` and `TIMERS` sections.

**`MANNER` is a delivery instruction, not a capability.** The butler persona
changes *how* a reply is worded. It must not change *what* the assistant does:
not the tool it picks, not the call count, not the argument it passes. If a
persona edit ever moves the eval off 8/8 or breaks the lock clause, the persona
is at fault, and the fix is to cut it back — never to relax `TOOL USE RULES` or
`FAILURE HANDLING` to match the voice.

**Timers are not in this model's toolset — yet.** The MCP surface exposed to the
LLM contains exactly one timer entry point, `intent__HassCancelAllTimers`: no
start, no pause, no remaining-time tool. Home Assistant's built-in intent engine
*does* implement the full timer vocabulary (`HassStartTimer`, `HassCancelTimer`,
`HassCancelAllTimers`, and friends), but that path is only reachable when HA
handles the utterance itself.

The `TIMERS` section is therefore written for **option B** — timer intents added
to the LLM toolset — before that option exists. It is deliberately shaped to do
three things at once:

1. **Work fully if the intents are added later.** Named timers, duration
   conversion, cancel-one, cancel-all, pause/resume, remaining time, and
   adjustment all have an explicit mapping, so enabling the tools does not
   require rewriting the prompt.
2. **Degrade honestly in the current partial state.** Only a cancel-all tool
   exists today, so the block names that case: cancel-all is used for "cancel
   all timers", and for "cancel the timer" it is used *with a spoken disclosure*
   — "I have cancelled all timers". Partial capability is reported, not hidden.
3. **Forbid the failure mode this project has already measured** — substituting
   an unrelated tool for a capability that does not exist. Both recorded cases
   are substitutions of that shape: the 2B turned off `Loft Air Purifier` when
   asked about the *living-room* purifier (an adjacent entity standing in for
   the intended one, in the 2026-11-30 loop), and it drove a pool pump with
   `HassClimateSetTemperature` (a wrong-domain tool standing in for the right
   one). "Never use a light, switch, cover, or media tool to stand in for one"
   is written at the top of the section for exactly that reason — it is the
   documented failure mode here, not a hypothetical.

**Durations are the second risk, and the quieter one.** A wrong tool call fails
loudly; a mis-set duration succeeds silently and is only discovered when the
timer should have gone off. That is why the duration conversions
("an hour and a half" → 90 minutes, "ninety seconds" → seconds set to 90,
"a quarter of an hour" → 15 minutes) are spelled out instead of being left to
the model's arithmetic. The same reasoning drives "never invent a timer's
remaining time": a fabricated remaining-time answer cannot be distinguished from
a real one by the listener.

Until the intents are added, the recommended production configuration stays
**"Prefer handling commands locally"** in the Assist pipeline: ordinary timer
utterances are matched by HA's intent engine before the LLM is consulted, which
is both correct and faster. In that configuration the `TIMERS` section is
dormant, and it must not be read as a claim that the model can set a timer
today. It cannot — and per the section's own last line, it must say so rather
than pretend.

## Why the error-stop rule exists

`FAILURE HANDLING` now opens with **"AFTER AN ERROR, SPEAK. NEVER CALL A TOOL
AGAIN."** That line is load-bearing, and this section records why.

**Measured behaviour (two-turn harness, `temperature: 0.0`).** With a
production-shaped prompt — `intent__*` tool names and an area (`Ezio's Room`)
present in the static context — a second turn whose tool result is an **error**
produces `content: ""` (an exactly empty string) plus the *same* failing tool
call, `finish_reason: "tool_calls"`, 63 completion tokens, **3/3 identical runs**.
With a **success** result the same prompt answers normally in **13 tokens**
("The lights in Ezio's Room have been turned off."). The failure is specific to
the error result, not to "a tool result after a call".

**Why it mattered.** An empty assistant message with a tool call gives Home
Assistant no `AssistantContent` to end the turn on. HA executes the repeated
call, gets the same error, appends another `ToolResultContent`, and loops until
its tool-iteration cap. That is the source of
`Last content in chat log is not an AssistantContent: ToolResultContent(...)`.

**The wording had to change twice.** The previous rule — "A failed tool call
means the device is not available. Never retry with another name or entity." —
was measured to be insufficient: the model retries the *identical* call, which
that sentence does not forbid. Appending the new explanatory bullets at the end
of the system message still looped 3/3. The fix was an imperative, first-line
directive placed at the head of the `FAILURE HANDLING` block; with that line,
the same harness returns text with zero tool calls 3/3, whether the block sits
before or after the default prompt.

**Server-side levers do not replace the prompt rule.** Removing `tools` from the
second request also fixes the reply (text, 31 tokens), but that is not available
to a live HA conversation. `tool_choice: "none"` is *worse*: the model emits raw
`<tool_call>` XML as `content`, which TTS reads aloud. `reasoning_effort` has no
effect. A `max_tokens` below ~64 truncates the tool-call arguments into invalid
JSON, which Home Assistant echoes back and the server rejects with **HTTP 500**
("Failed to parse tool call arguments as JSON") — keep `max_tokens` at **256**.

**Verified numbers (2026-12-17, same harness).**

| Variant | finish_reason | content | tool calls | tokens |
|---|---|---|---:|---:|
| A — new rule, error | `stop` | `"I cannot find that device in your home."` (3/3) | 0 | 10 |
| B — new rule, success | `stop` | `"The lights in Ezio's Room are now off."` (3/3) | 0 | 12 |
| C — no rule, error | `tool_calls` | `""` (3/3) | 1 | 63 |

The single-turn eval is unaffected: 7/8 on the fixture with its default prompt
(the known loft case), and **8/8** with this instruction block appended.

## Verification

All figures measured on this host against the served 2B model
(`home-assistant` alias), Vulkan backend.

- `fixtures/eval_ha.py` with the fixture's **default** HA prompt:
  **7/8** before the 2026-12-17 tool-schema patch, **8/8** after it (3
  consecutive runs, ~1,017 ms warm).
- `fixtures/eval_ha.py` with this instruction block: **8/8** (measured before the
  patch, stable across consecutive runs).
- `fixtures/eval_ha_colors.py` (4 colour / room-wide cases) on
  `fixtures/ha_prompt_colors.json` (patched schema + this block + a four-light
  Master Bedroom area): **4/4**, 3 consecutive runs, deterministic — measured
  with the omit-name rule still in the block. That rule has since been removed as
  disproved (see below), so this figure describes an older block and must be
  re-measured before it is quoted.
- `fixtures/eval_ha_colors.py` on the bare `fixtures/ha_prompt.json` (patched
  schema, no instruction block, no Master Bedroom entities): **3/4** — the
  room-wide case emits `name` 3/3. This is a fixture-directory artefact, not a
  production defect.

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

`fixtures/ha_prompt.json` is a **snapshot of Home Assistant's default prompt**
plus the patched light/area tool schemas from 2026-12-17. It does **not**
include the instruction block above. Therefore:

- Running `eval_ha.py` unmodified measures the *default* configuration: **8/8**
  since the schema patch (**7/8** before it).
- The fixture's 8/8 does **not** cover the room-wide alias case, which is
  measured separately in `fixtures/eval_ha_colors.py` (3/4 bare). The 4/4 that
  fixture previously reached with the block came from the omit-name rule, now
  removed as disproved (see "Why the colour and brightness rules exist"); the
  block no longer carries a room-wide targeting rule, so those 4/4 figures must
  be re-measured before they are quoted again.
- A passing eval on the fixture alone is **not** evidence that production is
  healthy; production quality depends on this block actually being present in
  Home Assistant's LLM instructions field, which today it is not (see the
  roadmap backlog: the instruction prompt is not in HA's request path).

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

## Why the colour and brightness rules exist

Added 2026-12-17 after HA 2026.12.2 raised `InvalidSlotInfo: Received invalid
slot info for HassLightSet` on an ordinary "warm white" utterance. All statements
below were measured against HA core source and live probes on this deployment.

### The colour slot is validated before any entity matching

`light__HassLightSet`'s `color` slot is validated by
`homeassistant/util/color.py::color_name_to_rgb`. It strips **spaces** (not
underscores or hyphens), lowercases, and looks the result up in the CSS3 `COLORS`
table. An unknown name raises `ValueError("Unknown color")`, which probatio marks
`Invalid`, which surfaces as `InvalidSlotInfo` in `helpers/intent.py` — **before
any entity matching happens**. The command never reaches a light; the turn fails
outright.

| `color` value | Result |
|---|---|
| `white`, `red`, `dark seagreen`, `navyblue` | accepted |
| `warm white`, `warm_white`, `warmwhite`, `soft white`, `daylight`, `rebeccapurple` | `InvalidSlotInfo` |

Because spaces are stripped, `"dark seagreen"` resolves; `"warmwhite"` does not,
because no such entry exists — there is **no warm-white colour name at all**.

### Warm white is a temperature, not a colour

Warm white is the `temperature` slot, in kelvin, sent as the `color_temp_kelvin`
service field: `temperature: 2700` passes slot validation, and the Master Bedroom
lights support 2000–6535 K. `color` and `temperature` sit in the same **mutually
exclusive** service group, so sending both is rejected by the service call. Hence
the rule: one or the other, never both.

### 2026-12-20: "warm light" produced `color: "warm"`

The original block only mapped "warm white" to a temperature. On 2026-12-20 the
utterance "warm light" made the 2B model emit `color: "warm"`, which HA rejected
with `InvalidSlotInfo` (`Unknown color`). The error text told the user to use
temperature, but the next turn repeated the same call. After adding the
"warm / warm light / warm white = 2700" wording to the block, **and reloading the
llama_cpp config entry**, the same utterance produced `temperature: 2700` (the
light reported `color_temp_kelvin=2702`) and the reply succeeded. Note that the
reconfigure flow alone did not take effect in the test until the config entry was
reloaded.

### `name` + `area` on a group covers the whole room (an earlier suspicion was disproved)

`light.master_bedroom` is a light **group**, not a lamp. Measured 2026-12-17 by
HA template render:

```
state_attr('light.master_bedroom','entity_id')
-> ['light.bedroom_lamp','light.bedroom_lamp_2','light.master_bedroom_floor_lamp']
```

So the alias "Master Bedroom Lights" resolves to that group, and
`{"name": "Master Bedroom Lights", "area": "Master Bedroom", "domain": ["light"]}`
still covers the room. Measured afterwards: all four Master Bedroom lights read
identically — `state=on`, `rgb=(255,43,0)`, `brightness=128`.

An earlier suspicion — that `name` and `area` are an AND that narrows a command to
"one device only", so `name` must be omitted for a whole room — read the one
matching entity as a single lamp and is **disproved** by this measurement. A name
that resolves to a group is a valid, efficient room-wide target. Do **not** re-add
an omit-name rule to the prompt on the strength of a fixture directory: the
`fixtures/eval_ha_colors.py` directory lists "Master Bedroom Lights" as a separate
light beside three others, which is not how production represents the room.

### `brightness` is a percentage, not 0–255

At the intent layer `brightness` is an integer 0–100 percent, sent as
`brightness_pct` (`brightness: 1` → raw 3/255). The service-level 0–255 scale
does **not** apply here. Unknown extra arguments (`brightness_pct`,
`color_temp_kelvin`, `color_name`) are accepted and **silently ignored** — they
are not remapped onto the real slots, so passing them produces a call that looks
plausible and does nothing.

### The enum is a hint on this build, not a hard constraint (measured)

The intent behind constraining `color` to an `enum` was that llama.cpp compiles
JSON-schema `enum` into GBNF, so an invalid string becomes syntactically
impossible to emit. **That is not true on this deployment, and the eval proves
it.** This build (`b1-9c003a9`) renders tools through the model's Jinja template
as `<function=…><parameter=…>` XML and parses the reply with a PEG parser;
`common/chat.cpp` refuses any grammar whenever tools are present ("Cannot specify
grammar with tools"). With the 12-name enum in place and no other schema change,
the model still emitted an enum-external value:

```json
{"name": "HassLightSet", "arguments": {"area": "Master Bedroom", "color": "warm white", "name": "Master Bedroom Lights"}}
```

3/3 runs on the default fixture. The enum therefore only **nudges** (the schema
text is in the rendered prompt); it does not fence the decoder. Consequences:

- the enum stays (it narrows the prompt and works on builds that do build a tool
  grammar), but the property description plus the `LIGHT COLOUR AND BRIGHTNESS`
  rule are the actual guards;
- the same shape, once `name`/`area`/`color` descriptions were added, returns
  `temperature: 2700` 3/3 — which is prompt-shape luck, not enforcement. Re-measure
  before trusting either outcome;
- even the rules are probabilistic, so a deterministic guard (`InvalidSlotInfo`
  interception / slot sanitising, or the relay) has to live outside the prompt;
- do not describe the enum as "impossible to violate" without re-measuring it on
  the running build.

### Naming: `light__HassLightSet`, not `intent__HassLightSet`

The tool is `light__HassLightSet`. The prefix is the **owning integration**
(`light`); only generic intents carry `intent__` (e.g. `intent__HassTurnOn`).
There is no `intent__HassLightSet`, and the fixture's short alias `HassLightSet`
is the same tool. Do not "fix" the naming in either direction.

### Prefix sensitivity of the default-prompt score

While measuring this patch, the default-prompt eval moved **7/8 → 6/8 → 8/8**
across three schema layouts. The 6/8 was the `Lock the front door` case emitting
`HassTurnOff`; the final layout returned the lock case to `HassTurnOn` and also
fixed the loft area case. None of these swings came from semantics. A **semantic
no-op** (swapping two tool entries in the fixture, identical schema, identical
behaviour) reproduces the 6/8 flip, and so does changing only the `HassLightSet`
description. At `temperature: 0.0` the output is deterministic **for a given byte
layout** of the tools block, so both the lock case and the loft case sit on
knife-edges that any edit to that block can cross. Read the fixture score as "a
score for this exact fixture", not as a stable property of the model. The
instruction block is what makes the lock clause robust; room-wide targeting needs
no rule, because the room's group is a valid name target. The schema layout does
not decide either.

