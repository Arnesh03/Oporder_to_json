# Span-grounded mapping: from paragraphs to the ten tables

This describes the `grounded` extraction strategy — what it does, why it is built this way, what
it measures, and where it does not work. It is the answer to two questions the earlier pipeline
could not answer at all:

1. can the ten DB-from-Op-Order tables be filled from OO33 accurately, and
2. for any given value in those tables, **which paragraph of the order did it come from?**

## The problem with asking the model to read the whole order

`app/table_agents.py` makes ten calls, one per table, and gives each the entire order. On OO33,
scored against the hand-checked gold, that produces:

| | precision | recall | F1 | field accuracy | time |
|---|---|---|---|---|---|
| ten passes over the whole order | 83.1% | 69.9% | 75.0% | 37.3% | 375 s |

Its failures are not random. They are three specific things:

* **It invents rows.** `AreaDefining` is the clearest case: nothing in the design stops a pass
  from emitting an area that no paragraph names.
* **It guesses coded fields.** A 4-billion-parameter model does not reliably classify `Task`
  from a list of three codes; across three earlier runs of OO33 it returned a near-constant code
  regardless of the row.
* **It cannot say where anything came from.** The order goes in as one string. By the time the
  model answers, every paragraph boundary has been thrown away, so no value can be traced back.

## The stance this strategy takes instead

An Op Order is not free prose. Its outline is a grammar.

> `Phase 1.   Capture Kigali North by 0100 hrs 11 Feb 2025.`
> — sitting under `EXECUTION › A Company › Tasks`

That line states the unit in the heading above it, the phase in its own prefix, the action in its
verb, and the time in a form a regular expression reads exactly. None of that needs a model, and
a model is the worst available tool for it. What *does* need a model is the open vocabulary:
which words name the objective, where one sentence holds two tasks, how a paragraph of situation
prose divides into formations and their tasks.

So the pipeline is three stages, in this order:

1. **Parse** — `app/doc_blocks.py` segments the order into numbered paragraphs, each with its
   heading path. `app/grounded.py:route` then sends each group of sibling paragraphs to the
   tables its *position* can feed. `EXECUTION › A Company › Grouping` feeds `Grouping`; the same
   sentence under `Tasks` would feed `Tasking`.
2. **Propose** — per (group, table), the model is asked only for the free-text attributes, over
   that group's paragraphs alone. The prompt is a few hundred characters instead of the whole
   order, and the model is required to name the paragraph each row came from.
3. **Verify** — every value the model returns must occur in the paragraph it cited, or it is
   dropped. Coded, numeric and time attributes are then computed from that paragraph. An
   attribute nothing supports stays empty, which is the specification's own stance.

Stage 3 is also where the provenance comes from. Because a value was accepted only by being
found in a paragraph, the pipeline can say, for every cell of every table, which paragraph it
came from — and which paragraphs produced nothing.

### Two gates worth naming

**The span check.** A proposed value is kept only if its paragraph supports it. Two tests are
used: contiguous containment for a value that should appear verbatim (a name, a place, a time),
and *order-preserving token subsequence* for a clause lifted out of a longer sentence. The second
matters because "induct 223 Armoured Brigade to a Projection Area" yields the task "induct to a
Projection Area", which drops the unit in the middle: a contiguous test would reject a correct
answer, while a bag-of-words test would accept a reordered one.

**Deferral.** A paragraph that says the order will say something later — "Artillery grouping and
tasks will be discussed separately", "Grouping. Orders later." — states no value. It is routed
like its neighbours and then produces nothing, which the mapping reports as a distinct outcome
from being unroutable.

## What it measures on OO33

Against `assets/examples/OO33_unprotected/OO33_unprotected.json`, with `qwen3:4b` on Ollama:

| table | gold rows | predicted | P | R | F1 | field accuracy |
|---|---|---|---|---|---|---|
| MetaData | 1 | 1 | 100 | 100 | 100 | 100 |
| PrelimOpsInfo | 2 | 2 | 100 | 100 | 100 | 100 |
| PhaseInfo | 2 | 2 | 100 | 100 | 100 | 100 |
| Tasking | 14 | 14 | 100 | 100 | 100 | 100 |
| Grouping | 12 | 12 | 100 | 100 | 100 | 100 |
| AreaDefining | 7 | 7 | 100 | 100 | 100 | 100 |
| UnitData | 10 | 10 | 100 | 100 | 100 | 100 |
| SitInfo | 1 | 1 | 100 | 100 | 100 | 100 |
| OwnSitInfo | 6 | 6 | 100 | 100 | 100 | 100 |
| ComdElectr | 0 | 0 | — | — | — | — |
| **overall** | **55** | **55** | **100** | **100** | **100** | **100** |

Schema-valid, 0 errors, 20 warnings (all of them the open `Task` set: an action the specification
does not list is recorded as text, which the lexicon permits). About 86 s on an idle machine.

Of 62 body paragraphs, **35 are mapped and 27 are not**, each of the 27 with a stated reason —
section preambles, placeholders ("This section will contain details of…"), deferrals, and content
for which the ten tables simply have no attribute (terrain, logistics, radio frequencies).
`ComdElectr` is empty because COMMAND AND ELECTRONICS names no headquarters, phase or location:
an empty table is the correct answer, not a failure.

**Where the values come from** is reported per run. On OO33: 98 by rule, 80 computed, 32 from a
heading, 21 from the model — and 1 value the model proposed was refused by the span check
(it answered `Artillery FOO` for a paragraph that reads *Artillery Forward Observation Officer
(FOO) for Phase 1 only*; the rule then produced the full form). The split is the point, not a
disclaimer: it is a measurement of how much of an order is grammar and how much is prose.

**Citations.** 98.3% of the paragraphs the hand-marked gold cites are also cited by the record
(`OO33_unprotected.provenance.json` holds the hand-marked set).

## All six orders

| order | F1 | field accuracy | valid | times filled | DTG unsupported |
|---|---|---|---|---|---|
| **OO33_unprotected** | **100.0** | **100.0** | ✓ 0 errors | 20 | **0** |
| BN_OPORD_EASYMED_1 | 83.0 | 58.2 | ✓ 0 errors | 9 | 0 |
| BN_OPORD_EASY_1 | 82.0 | 48.3 | ✓ 0 errors | 4 | 0 |
| BN_OPORD_EASY_2 | 82.0 | 48.3 | ✓ 0 errors | 4 | 0 |
| BN_OPORD_EASY_3 | 81.5 | 57.1 | ✓ 0 errors | 4 | 0 |
| BN_OPORD_EASYMED_2 | 71.9 | 52.0 | ✓ 0 errors | 8 | 0 |
| **mean** | **84.1** | **60.6** | | | |

## Date-time groups

`app/dtg.py` is one grammar used by every attribute the specification types `DTG`, so
`Tasking.DTG`, `PrelimOpsInfo.DTG`, `AreaDefining.DTG`, `UnitData.DTG` and the `FromDTG`/`ToDTG`
pair in `Grouping` all recognise the same forms. The first version required the literal "hrs",
which missed every `Z`-suffixed time — the form all five five-paragraph orders use — so their
`DTG` attribute came out empty.

Two decisions: the value is **the order's own words** with the introducer dropped and nothing
reformatted, so a reader can find the same characters in the paragraph; and `TimingType` comes
from the **introducer, not the time**, because `not later than 0600Z` is a deadline (1) and
`not before 0600Z` is an earliest start (2).

`scripts/test_dtg.py` holds 32 cases — every form in the corpus, plus `H+2`, `D-Day`, `12/04/25`
and `from 0600Z to 1200Z`, and four that must yield **nothing** (`for 24 hours of operations`,
`60-80 personnel`), because a false DTG puts a value in the record the order never gave.

`scripts/audit_dtg.py` checks a finished record against its order and separates three outcomes:
a time whose value is **not in the paragraph it cites**; a paragraph stating a time **no
attribute picked up**; and a time the specification has **nowhere to put**. OO33 has three of
the last kind and none of the first two — `PhaseInfo` has no time attribute, so the two phase
deadlines cannot be represented, and neither can the EBNLT in `SITUATION > Own`.

## Routing: hand-written rules against a learned model

`app.grounded.route` is a table of section names, which is exact on the orders it was written
against and silent on anything worded differently. `app/neural_router.py` is the comparison: a
frozen MiniLM encoder over the paragraph and its heading path, plus seven structural scalars,
into a trained 128-unit layer and a sigmoid over the ten tables.

| protocol | learned F1 | rules F1 | learned exact-set | rules exact-set |
|---|---|---|---|---|
| leave-one-**document**-out (6 folds) | **82.9** | 52.8 | **82.5%** | 47.1% |
| leave-one-**format**-out (2 folds) | 28.7 | **56.5** | 40.3% | **46.8%** |

The two rows disagree, and the second is the one to believe. Five of the six orders are the same
five-paragraph template with different place names, so holding one out leaves four siblings in
training and the model is tested on a shape it has already learned. Grouping the folds by format
removes the siblings — and the learned router then loses to the rules roughly two to one, in
both directions.

Two further reasons the first row is not what it looks like. Only OO33's labels are hand-marked;
the other five come from this pipeline's own verified output, so in those folds the model is
scored against a teacher that also produced the labels, while in the OO33 fold it is scored
against a human — and that is the one fold it loses. And adding the sixth order made the OO33
fold *worse*, 35.6 to 32.0: more of the over-represented format bought nothing on the one that
was under-represented.

So the rules remain the default. `OPORD_ROUTER` selects `rules`, `neural` or `union`, and the
learned router stays a measured alternative until it beats the table on a format neither has
seen.

## The gold, and why the other five orders score differently

`scripts/build_oo33_gold.py` builds OO33's gold and **refuses to write it** unless every cited
paragraph exists and every quoted value actually occurs in it. The gold is therefore checkable
rather than asserted: run the script and it either reproduces the file or names the row that no
longer holds.

`scripts/gold_groundedness.py` measures the same property of every gold in the corpus — how much
of it can be found in the order it was made from:

| order | string cells | verbatim | as words | absent |
|---|---|---|---|---|
| OO33_unprotected | 161 | 100% | 0% | **0%** |
| BN_OPORD_EASY_1 | 53 | 74% | 6% | **21%** |
| BN_OPORD_EASY_2 | 53 | 74% | 6% | **21%** |
| BN_OPORD_EASY_3 | 53 | 74% | 4% | **23%** |
| BN_OPORD_EASYMED_1 | 60 | 72% | 7% | **22%** |
| BN_OPORD_EASYMED_2 | 60 | 63% | 5% | **32%** |

The five `BN_OPORD` gold files were migrated from the v1 nested records rather than annotated
against the order, and they carry that record's paraphrase: `SuccessSignal` values that read like
a staff officer's summary, a `StartLoc` of `AXIS BLUE` where the order says no such thing. **A
fifth to a third of their values appear nowhere in their order, in any form.**

This is a ceiling, not an excuse. An extractor that refuses ungrounded values cannot reach those
cells; an extractor that paraphrases is rewarded for it. Any comparison of the two strategies on
those five orders is measuring faithfulness to a gold that is itself unfaithful, and re-annotating
them against the specification — already an open item on this project — has to come before the
numbers mean anything.

## Reading the mapping in the console

`webapp/` serves the mapping as the result of a grounded run: the order paragraph by paragraph on
the left, the ten tables cell by cell on the right.

* Each paragraph shows the tables it fed and, beneath it, every `Table.Attribute` it produced.
  A paragraph that produced nothing is dimmed and carries the reason.
* Each filled cell shows the id of the paragraph it was read from and a coloured dot for how it
  was obtained — by rule, computed, from a heading, or by the model.
* Clicking either side marks the other and scrolls to it.
* Values the span check refused are listed in full, with the reason. That table is the mechanism
  working, not a list of bugs.

## Running it

```bash
uv run python scripts/run_grounded.py OO33_unprotected
```

```bash
uv run python scripts/build_oo33_gold.py
```

```bash
uv run python scripts/gold_groundedness.py
```

## Limits

* **It is tuned to orders whose outline it can parse.** Two layouts are handled: Word outline
  styles (OO33) and numbered five-paragraph headings (`1. Situation`, `a. Enemy Forces.`). An
  order that uses neither segments as one block and extracts almost nothing. The whole-order
  strategy degrades more gracefully there and is kept for that reason.
* **Routing is a fixed table of section names.** A section the table does not know maps to no
  tables at all, and the mapping says so rather than guessing.
* **100% on OO33 is a fit to OO33.** The rules were written while looking at this order; the
  gold was written by hand against it, and two of its conventions were revised once for internal
  consistency (recorded in the gold builder's docstring). It demonstrates that the ten tables
  *can* be filled exactly and traceably from a real order — it is not a claim about unseen ones.
* **The coded attributes are classifications, not quotations**, so the span check cannot cover
  them. They are computed from the paragraph's verb by a stated rule instead, and the open `Task`
  set means an unlisted action is recorded as text rather than forced into a code.
