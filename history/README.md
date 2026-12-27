# History

Study notes: the versions that led to the current plugin in [`plugin/toc/`](../plugin/toc). To use toc, install
that one, not these. Both folders are frozen, so the evaluation in [PROTOCOL.md](../PROTOCOL.md) can be checked.

| Folder | Name in the evaluation | What it was |
|---|---|---|
| `toc-v1/` | `toc` | The first version. It logged sections and could fetch them, but left Claude to decide when to look. |
| `toc-v2/` | `toc@v2` | The version tested. It became the current plugin, with only a comment changed. |

## What changed from v1 to v2

- **Search first.** v1 told Claude to fetch the original when it lacked exact details. v2 tells it to search the
  originals before answering anything that depends on earlier conversation.
- **Better search.** v1 listed matching lines, up to 40. v2 also accepts several terms at once, groups matches by
  section and puts the sections with the most matches first.

On the small LoCoMo development set (302 questions from two conversations), stock Claude Code scored 80.2%, v1
79.7% and v2 81.5%. Those differences are too small to mean anything. The main results, in the
[evaluation details](../docs/EVALUATION.md#results), are for v2.

## Repeat the evaluation with the frozen copy

`harness run` looks for `toc@v2` in `plugin/toc-v2/`, so copy it there first:

```bash
cp -R history/toc-v2 plugin/toc-v2
python3 -m harness run --exp my-run --bench longmemeval --split test --subset test200 \
  --arm prompted --conditions floor,fullctx,stock,toc@v2
```
