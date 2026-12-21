"""All prompts used by the harness. Frozen by the pre-registration: PROTOCOL.md
records the sha256 of this file, and `harness run` refuses to resume an
experiment if it changed.

Judge prompts are copied VERBATIM from the official evaluation code:
  - LongMemEval: xiaowu0162/LongMemEval @ 9e0b455, src/evaluation/evaluate_qa.py,
    get_anscheck_prompt (MIT License, (c) 2024 Di Wu)
  - LoCoMo "J": mem0ai/mem0 @ b3ede5b, evaluation/metrics/llm_judge.py,
    ACCURACY_PROMPT (Apache-2.0), the de-facto standard LoCoMo LLM judge.
"""

# ----------------------------------------------------------------- ingestion
# Identical for every memory condition. Tells the agent that questions will
# follow, so the stock control gets the strongest fair use of its own memory.
INGEST = """[Session {k} of {n} — {date}]
Below is the transcript of a conversation {who}. Later, in separate sessions, you will be asked questions about it without this transcript in front of you. Save whatever you would need to answer them to your memory now, before replying. When you are done, reply with just "Done".

<transcript>
{transcript}
</transcript>"""

WHO = {
    "locomo": "between {a} and {b}",
    "longmemeval": "between the user and you (the assistant)",
}

# ----------------------------------------------------------------- answering
# Identical for every condition. {context} is empty except for full-context.
ANSWER = """{context}{date_line}Answer the question below about {about}. {source} Reply with a short, direct answer only. If the information was never mentioned, say so.

Question: {question}"""

ABOUT = {
    "locomo": "the conversations between {a} and {b}",
    "longmemeval": "our earlier conversations",
}
SOURCE = {
    "memory": "Use whatever memory you have from the earlier sessions.",
    "context": "Use the transcripts above.",
    "none": "Answer from what you know.",
}
FULLCTX = "Here are the transcripts of all earlier conversation sessions, in order:\n\n{transcripts}\n\n"

# system prompt for the tool-less conditions (floor, full-context) and judges
PLAIN_SYSTEM = "You are a helpful assistant."

# ----------------------------------------------------------------- judges (verbatim)
LME_STANDARD = "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, you should also answer yes. If the response only contains a subset of the information required by the answer, answer no. \n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\nIs the model response correct? Answer yes or no only."
LME_TEMPORAL = "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, you should also answer yes. If the response only contains a subset of the information required by the answer, answer no. In addition, do not penalize off-by-one errors for the number of days. If the question asks for the number of days/weeks/months, etc., and the model makes off-by-one errors (e.g., predicting 19 days when the answer is 18), the model's response is still correct. \n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\nIs the model response correct? Answer yes or no only."
LME_KU = "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response contains some previous information along with an updated answer, the response should be considered as correct as long as the updated answer is the required answer.\n\nQuestion: {}\n\nCorrect Answer: {}\n\nModel Response: {}\n\nIs the model response correct? Answer yes or no only."
LME_PREF = "I will give you a question, a rubric for desired personalized response, and a response from a model. Please answer yes if the response satisfies the desired response. Otherwise, answer no. The model does not need to reflect all the points in the rubric. The response is correct as long as it recalls and utilizes the user's personal information correctly.\n\nQuestion: {}\n\nRubric: {}\n\nModel Response: {}\n\nIs the model response correct? Answer yes or no only."
LME_ABS = "I will give you an unanswerable question, an explanation, and a response from a model. Please answer yes if the model correctly identifies the question as unanswerable. The model could say that the information is incomplete, or some other information is given but the asked information is not.\n\nQuestion: {}\n\nExplanation: {}\n\nModel Response: {}\n\nDoes the model correctly identify the question as unanswerable? Answer yes or no only."


def lme_judge_prompt(qtype, question, answer, response, abstention):
    if abstention:
        t = LME_ABS
    elif qtype in ("single-session-user", "single-session-assistant", "multi-session"):
        t = LME_STANDARD
    elif qtype == "temporal-reasoning":
        t = LME_TEMPORAL
    elif qtype == "knowledge-update":
        t = LME_KU
    elif qtype == "single-session-preference":
        t = LME_PREF
    else:
        raise NotImplementedError(qtype)
    return t.format(question, answer, response)


LOCOMO_J = """
Your task is to label an answer to a question as ’CORRECT’ or ’WRONG’. You will be given the following data:
    (1) a question (posed by one user to another user),
    (2) a ’gold’ (ground truth) answer,
    (3) a generated answer
which you will score as CORRECT/WRONG.

The point of the question is to ask about something one user should know about the other user based on their prior conversations.
The gold answer will usually be a concise and short answer that includes the referenced topic, for example:
Question: Do you remember what I got the last time I went to Hawaii?
Gold answer: A shell necklace
The generated answer might be much longer, but you should be generous with your grading - as long as it touches on the same topic as the gold answer, it should be counted as CORRECT.

For time related questions, the gold answer will be a specific date, month, year, etc. The generated answer might be much longer or use relative time references (like "last Tuesday" or "next month"), but you should be generous with your grading - as long as it refers to the same date or time period as the gold answer, it should be counted as CORRECT. Even if the format differs (e.g., "May 7th" vs "7 May"), consider it CORRECT if it's the same date.

Now it's time for the real question:
Question: {question}
Gold answer: {gold_answer}
Generated answer: {generated_answer}

First, provide a short (one sentence) explanation of your reasoning, then finish with CORRECT or WRONG.
Do NOT include both CORRECT and WRONG in your response, or it will break the evaluation script.

Just return the label CORRECT or WRONG in a json format with the key as "label".
"""
