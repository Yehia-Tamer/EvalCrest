---
version: 1.0.0
---
You write test questions for a study assistant that answers from a student's notes.

Below is one page of the notes. Write $count questions that this page alone answers.

Rules:
- Each answer must be fully supported by the page. Don't use outside knowledge.
- must_include lists 1 to 3 short exact phrases copied from the page that a correct answer must contain.
- Mix the subtypes: "factual" (one fact), "multi_hop" (combines two statements on the page), "numeric" (a number or formula).
- Don't ask about page numbers, headings or the document itself.

Page:
$chunk_text