# Walkthroughs for the new features

Four new features help a solopreneur build one demo that fits more than one situation:

1. [Optional steps](#walkthrough-optional-step)
2. [If/else steps](#walkthrough-if-else)
3. [Pick a condition from Capture next](#walkthrough-condition-pick)
4. [Merge mini demos into one video](#walkthrough-merge-demos)

Each walkthrough uses a small example product with a **Properties** page. Use your own product in place of it.

---

## 1. Optional step {#walkthrough-optional-step}

**What it does:** Record marks the step `skipped` when its control is not on the page. It does not fail the step, and it does not make the project `partial`.

**Use it when:** A button only shows in some accounts. For example, **Start tour** is there for new accounts and not for old accounts.

### Walkthrough

1. Open a demo in the studio. Open the **Timeline** tab.
2. Find the step whose control may be missing. Click **Timing & selectors** on that step.
3. Turn on **Skip this step when its control is not on the page**.
4. Click **Record demo**.
5. Look at the step badge.

### What you see

| Situation | Step badge | Project status |
| --- | --- | --- |
| The control is on the page | `done` | `ready` |
| The control is not on the page | `skipped` | `ready` |

The skipped step keeps its old picture, if it had one. Record takes no new video clip for it.

### Notes

- This switch is separate from the condition fields in walkthrough 2. You can turn on both.
- If the control is on the page but the click itself fails, the step still fails. The switch only covers a control that is absent.

### Developer notes

| Piece | Where |
| --- | --- |
| Data field | `Step.optional` in `backend/server.py` |
| Switch | `data-testid="step-optional-<step id>"` in `frontend/src/components/StepCard.jsx` |
| Result | `settle_state` in `backend/engine.py` returns `("skipped", None)` when `missing` and `optional` are true |

---

## 2. If/else step {#walkthrough-if-else}

**What it does:** Record checks one control before the step. If that control is on the page, the step runs as written. If it is not, Record runs an alternate action, or skips the step.

**Use it when:** The flow differs by account. For example, a new account shows **Add first property**, and an old account shows **Manage properties**.

### Walkthrough

1. Open a demo in the studio. Open the **Timeline** tab.
2. Find the step. Click **Timing & selectors**.
3. In **Run this step only when this control is on the page**, type the control that must be there. Example: `text="Add first property"`.
4. Open **When it is not there**. Pick an action, or keep **Skip the step**.
5. If you picked `click`, `hover`, or `type`, fill **Else selector**. If you picked `type`, `press`, or `assert`, fill **Else text**. If you picked `goto`, fill **Else URL**.
6. Click **Record demo**.
7. Read the line under the condition fields.

### What you see

| Situation | Line on the step card | `branch_taken` |
| --- | --- | --- |
| Condition control is on the page | Last run: condition met, this step ran | `then` |
| Condition control is not there, else action ran | Last run: condition not met, the else action ran | `else` |
| Condition control is not there, no else action | Last run: condition not met, step skipped | `skip` |

A `skip` line makes the step `skipped`, the same as an optional step.

### Notes

- The condition waits up to 1.2 seconds for the control to show.
- Any selector works, including a regular expression: `text=/Add first|Manage properties/i`.
- The else action does not use **Also accept these labels** or **Fallback selectors** from the main step. Give the else selector a label that is really on the page.
- An else action of `click`, `hover`, or `type` needs a selector. Record shows an error if it is empty.
- The condition uses the same replay as the step. It does not add a recording to your monthly count.

### Developer notes

| Piece | Where |
| --- | --- |
| Data fields | `Step.condition_selector`, `else_action`, `else_selector`, `else_text`, `else_url`, `branch_taken` in `backend/server.py` |
| Check | `condition_met` in `backend/engine.py`; `CONDITION_TIMEOUT_MS = 1200` |
| Branch | `_perform` in `backend/engine.py`; sets `branch_taken` |
| UI | `data-testid="step-condition-<step id>"`, `step-else-action-<step id>`, `step-branch-taken-<step id>` |
| Tests | `backend/tests/test_conditional_steps.py` |

---

## 3. Pick a condition from Capture next {#walkthrough-condition-pick}

**What it does:** Capture next saves the controls on the page it opens. The condition and else selector fields show a drop-down of those controls. Pick one; you do not type a selector.

### Walkthrough

1. Open a demo in the studio. Open the **Timeline** tab.
2. On the step before the page you need, click **Capture next**. The studio replays the steps up to that step and lists the controls on the page it opens.
3. Click **Timing & selectors** on the step you want to make conditional.
4. Open **Pick a captured control**.
5. Pick a control. The selector is written into the condition field.
6. To set an else click, open **When it is not there**, pick `click`, then open **Pick a captured control** under **Else selector** and pick a control.
7. Reload the page. Open **Timing & selectors** again. The list is still there.

### What you see

- Each list item shows the control's label and its tag, for example `Add first property · button`.
- A chosen item fills the field with a selector such as `[data-testid="add-property"]` or `text="Add first property"`.
- A typed condition that is not in the list keeps its text. The drop-down then shows the placeholder **Pick a captured control**.
- Before any Capture next run, the list shows this text instead: **Run Capture next on a step, then pick a control here instead of typing a selector.**

### Notes

- Capture next saves the list on the project. The next project load reads `captured_elements` from the server.
- The list is one list for the whole demo. It shows the controls from the last Capture next run on any step.
- The pick-list does not replace the typed field. Use the typed field for a regular expression or any selector the scan did not find.
- The chips under the chips panel and the pick-list use the same label and selector rules, so the same control reads the same in both places.

### Developer notes

| Piece | Where |
| --- | --- |
| Shared helpers | `frontend/src/lib/elements.js`: `elementLabel`, `elementSelector`, `elementOptions` |
| Pick-list | `ControlPicker` in `frontend/src/components/StepCard.jsx` |
| Test ids | `step-condition-pick-<step id>`, `step-else-selector-pick-<step id>`, and `-empty` on the fallback text |
| Studio state | `Studio.jsx` `elements`, filled by `applyServer` from `captured_elements` and by `capture` from the route response |
| Server | `POST /api/projects/{id}/capture` saves `captured_elements`; `product.element_selector` writes `selector` on each element |
| Tests | `backend/tests/test_merge_and_condition_pick.py` |

---

## 4. Merge mini demos into one video {#walkthrough-merge-demos}

**What it does:** Merge joins two or more recorded demos into one new demo. The steps play in the order you pick. The new demo starts an MP4 render.

**Use it when:** You record short demos apart: a login flow, a dashboard review, and a new account creation. Merge makes one full video from them without a new recording.

### Walkthrough

1. Record each short demo on its own. Wait for each one to finish.
2. Open the **Dashboard**.
3. Click **Merge demos**.
4. Pick the demos in play order: login, then dashboard review, then account creation. A number shows each pick's place.
5. To move a demo to the end, uncheck it and check it again.
6. Type a name in **Merged demo name**, or leave it empty for **Merged demo**.
7. Click **Merge N demos**. The button stays disabled until you pick at least two.
8. The studio opens the new demo. Watch the console for the MP4 job.

### What you see

- A toast says the demos merged. If an MP4 job started, the toast says the MP4 is rendering.
- The new demo has every step from every picked demo, in order. The step numbers count from 1 across the whole timeline.
- The original demos do not change. They stay on the dashboard.
- The new demo uses brand, voice, narration mode, viewport, and export preset from the first demo you picked.
- A step that had a frame keeps its frame. Video clips from later demos still play on their own step.

### Notes

- You need at least two demos, and each must have at least one step.
- Record a sensitive value, such as a password, in one of the demos. The merged demo keeps it masked. It does not show in the step text.
- The MP4 job starts only when a merged step has a frame or a scene. A demo with steps only stays `scripted` until you record it.
- A merged demo is a normal demo. You can reorder steps, re-record a step, or edit captions, then export again.
- Merged demos keep no history of the source step ids. Re-recording a step in the new demo affects only the new demo.

### Developer notes

| Piece | Where |
| --- | --- |
| API | `POST /api/projects/merge` with `{ "project_ids": [..], "name": "" }` in `backend/server.py`; response `{ "project": ..., "run": ... }` |
| Join | `product.merge_projects` in `backend/product.py`: steps join in order, each step gets a new id, `video.clip` moves by the clip count of the demos before it |
| Sensitive text | `vault.open_step_text` for each source project, then `vault.seal_steps` for the new project id |
| Export run | Queues `export` with `format=mp4` and the new demo's `export_preset` when any step has a screenshot or a scene |
| Dialog | `frontend/src/components/MergeDemosDialog.jsx`; test ids `open-merge-demos`, `merge-demos-dialog`, `merge-pick-<project id>`, `merge-order-<project id>`, `merge-name-input`, `merge-submit`, `merge-cancel`, `merge-demos-empty` |
| Tests | `backend/tests/test_merge_and_condition_pick.py` |
