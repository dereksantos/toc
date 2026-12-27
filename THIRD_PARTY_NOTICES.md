# Third-party notices

toc is released under the MIT License (see [LICENSE](LICENSE)). Two sets of judge prompts in
[`harness/prompts.py`](harness/prompts.py) come from other projects and stay under their own licences.

| Used here | Source | Licence |
|---|---|---|
| `LME_STANDARD`, `LME_TEMPORAL`, `LME_KU`, `LME_PREF`, `LME_ABS`, and the question-type mapping in `lme_judge_prompt` | [LongMemEval](https://github.com/xiaowu0162/LongMemEval) at commit `9e0b455`, `src/evaluation/evaluate_qa.py` (`get_anscheck_prompt`) | MIT, Copyright (c) 2024 Di Wu. Full text: [licenses/LongMemEval-MIT.txt](licenses/LongMemEval-MIT.txt) |
| `LOCOMO_J` | [Mem0](https://github.com/mem0ai/mem0) at commit `b3ede5b`, `evaluation/metrics/llm_judge.py` (`ACCURACY_PROMPT`) | Apache-2.0, Copyright 2023 Taranjeet Singh. Full text: [licenses/mem0-APACHE-2.0.txt](licenses/mem0-APACHE-2.0.txt) |

**Changes made:** the LongMemEval prompt texts are unchanged. In the Mem0 prompt, trailing spaces were
removed from four lines; the wording is unchanged.

The benchmark datasets are not included in this repository. Each has its own licence; see the
[evaluation details](docs/EVALUATION.md#get-the-datasets).
