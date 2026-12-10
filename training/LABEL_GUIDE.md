# Label Guide — PPE Regions

Version: `label-guide-v1`

This guide labels PPE state on a person region crop, not on the whole frame. It does not define person detection or tracking.

## Items

| Item | Region | `present` | `absent` |
|---|---|---|---|
| `hair_cover` | head/hair | Hair fully covered by cap, net, or hood | Hair visibly uncovered |
| `gloves` | hands | Both visible hands gloved | Either visible hand ungloved |
| `mask` | nose and mouth | Mask covers nose and mouth | Nose and mouth visibly uncovered |

## Visibility

| Value | Rule |
|---|---|
| `visible` | Region is clear and large enough to judge |
| `partly_visible` | Enough of the region is visible for a tentative judgment |
| `occluded` | Region is blocked; label state `not_assessable` |
| `too_small` | Region is too small to judge; label state `not_assessable` |

## Rules

- Label `not_assessable` when the region is occluded, blurred, too small, or ambiguous. Never convert uncertainty into `absent`.
- Label `not_applicable` only when the item does not apply to the person/task.
- Keep one label per item per frame crop.
- Keep all frames from the same `clip_id` in one split to prevent leakage.
- Record source authorization, annotator, and review status outside this repository.

## Quality gates

Before using a dataset for model selection:

1. Freeze the label guide version.
2. Double-annotate a held-out sample and record agreement.
3. Resolve disagreements and re-label affected clips.
4. Verify no clip crosses train/validation/test splits.
5. Record checksums and approval in `training/DATASET.md`.
