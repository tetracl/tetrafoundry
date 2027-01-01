---
name: refinery-digest
description: Write the digest note that says what changed across the registered projects and what needs the user. Use when the user asks for the digest, and for the scheduled job refinery-digest.
---

# Digest

1. Call `refinery_digest` once. Give `since` only when the user names a period.
   Otherwise the digest starts at the time of the last one.
2. Report the result in one line: the path of the note, or that nothing changed
   and no note was written.
3. If the tool returns an error, report the error as it is. Do not write a note
   another way, and do not call the tool again.

The tool collects the facts, asks the model for texts and scores, checks every
claim and writes the note. Do not repeat its work, and do not copy the note into
the chat unless the user asks for it.
