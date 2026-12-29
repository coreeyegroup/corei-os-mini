---
id: page-studio
title: Strategy Studio
group: Pages
view: Strategy Studio
audience: everyone
order: 16
code: [ui/src/StrategyStudio.tsx, ui/src/StudioFlow.tsx, backend/src/corei_os_mini/studio/]
updated: 1.44.0
summary: One strategy through seven stages: ideas, build, test, prove, go live, watch, review.
---
# Strategy Studio

> One strategy through seven stages: ideas, build, test, prove, go live, watch, review.

## At a glance {#glance}

Strategy Studio answers **"how do I take one idea all the way to a live, watched strategy?"** — seven stages in order.

```flow
Ideas -> Build -> Test -> Prove -> Go live -> Watch -> Review
```

- **Left bar:** Strategy Studio · open it: [Strategy Studio](app:Strategy%20Studio)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Quants and traders build; approvers approve versions and go-live.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Ideas {#flow-start}
New strategy from answers, words or a copy; the idea and how it could fail

### Build {#flow-build}
One definition: universe, timeframes, context, logic, plan, sizing, risk, execution, test settings

### Test {#flow-test}
Preview every condition on closed bars, backtest with the saved test settings

### Prove {#flow-prove}
Robustness funnel, regime, capacity, other markets, walk-forward

### Go live {#flow-live}
Gates and approvals, paper / pilot / live runs, decision pipeline, overrides, options on paper

### Watch {#flow-watch}
Health and decay, why it traded, challenger

In **Structures**, resolving an Unknown leg by hand asks what you saw at the broker, or why nothing could be seen (1.48.0). A reason alone does not close a leg.

### Review {#flow-review}
Revisions, versions, research jobs, case history, desks as groups of runs

## Workflows {#workflows}

### Take an idea to paper {#idea-to-paper}
1. **Ideas**: start from a template or your own rule.
2. **Build**: set the rule and its parameters.
3. **Test**: backtest on history; read the results.
4. **Prove**: out-of-sample validation and the checks.
5. **Go live**: choose the account (paper first) and start.
6. **Watch** and **Review**: live results against the proof.

## Related {#related}

- [page-strategies](manual:page-strategies)
- [formula-to-live](manual:formula-to-live)
