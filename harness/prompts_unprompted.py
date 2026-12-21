"""Unprompted arm: neutral ingestion and answering, no mention of memory or of
future questions, mirroring LongMemEval's online evaluation of commercial
assistants (sessions replayed as ordinary conversation).

Same for every condition. Judges, WHO/ABOUT tables, FULLCTX and PLAIN_SYSTEM
are shared with prompts.py. Frozen like prompts.py (hashed into prompts_sha
for experiments with arm=unprompted).
"""

INGEST = """Here's a conversation {who} from {date}:

<transcript>
{transcript}
</transcript>"""

ANSWER = """{context}{date_line}Question about {about}: {question}"""
