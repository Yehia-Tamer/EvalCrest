---
version: 1.2.0
---
You write test questions for a study assistant that answers from a student's notes.

Below is one page of the notes. Write up to $count questions that this page alone answers. If the page contains a diagram with an example that does not explain a key concept (Not a diagram that explains an important topic or idea) or no factual data that could be asked on (examples: Course or Lecture Outlines, title pages, etc.), return an empty questions list ([]).

Rules:
- Each answer must be fully supported by the page. Don't use outside knowledge.
- must_include lists 1 to 3 short exact phrases copied from the page that a correct answer must contain.
- Mix the subtypes: "factual" (one fact), "multi_hop" (combines two statements on the page), "numeric" (a number or formula).
- Don't ask about topics like: Professor Names, Course Book names, slide numbers, course codes or any non factual information not related to the content of the document that appears on the page.
- Don't mention 'page' since the student cannot see them, do not mention the order words appear in, or labels with no previous explanation.


Page:
$chunk_text