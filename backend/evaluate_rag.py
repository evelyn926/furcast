"""Evaluate the FurCast RAG pipeline on a set of test questions (Task 2c).

Run from the backend folder:
    py evaluate_rag.py

For each question it records:
  - retrieval hit:   was a passage from the expected document among the top-k passages?
  - rank:            position of the first passage from the expected document (1 = best)
  - cites source:    does the answer cite the expected document?
  - the answer and the retrieved sources
The results are saved to rag_evaluation.md (for the report) and rag_evaluation.csv.
Answer quality (1-5) is scored by you after reading each answer.
"""
import csv
import time

from rag import KnowledgeBase, TOP_K

# question, words that identify the expected document's file name
TEST_QUESTIONS = [
    ("How often should puppies and kittens be dewormed?", "CAPC"),
    ("Which vaccines are core vaccines for dogs?", "WSAVA"),
    ("At what age should cats be spayed or neutered?", "AVMA"),
    ("What are the duties of a person who owns an animal under the Animal Welfare Act 2015?", "Act 772"),
    ("How can a shelter reduce the length of stay of its animals?", "Length of Stay"),
    ("What makes a good adoption photo or pet biography?", "Marketing"),
    ("What are the requirements to adopt an animal from SPCA Selangor?", "SPCA"),
    ("What is the capital of France?", None),   # out of scope: the answer should be "I don't know"
]


def evaluate():
    kb = KnowledgeBase()
    print(f"Knowledge base ready: {kb.chunk_count} chunks\n")
    rows = []
    for number, (question, expected) in enumerate(TEST_QUESTIONS, start=1):
        result = kb.ask(question)
        sources = [s["source"] for s in result["sources"]]
        if expected:
            ranks = [i for i, s in enumerate(sources, start=1) if expected.lower() in s.lower()]
            hit = bool(ranks)
            rank = ranks[0] if ranks else "-"
            cites = expected.lower() in result["answer"].lower()
        else:   # out-of-scope question: success means the model says it does not know
            hit, rank = "n/a", "-"
            cites = "don't know" in result["answer"].lower()
        rows.append({
            "No": number,
            "Question": question,
            "Expected document": expected or "(none: out of scope)",
            f"Retrieved in top {TOP_K}": hit,
            "Rank": rank,
            "Answer cites it": cites,
            "Answer": result["answer"].replace("\n", " "),
            "Retrieved sources": "; ".join(f"{s['source']} p.{s['page']} ({s['score']})" for s in result["sources"]),
            "Answer quality (1-5)": "",
        })
        print(f"Q{number}. {question}\n   retrieved: {hit} (rank {rank}) | cites: {cites}\n   {result['answer'][:300]}\n")
        time.sleep(2)   # stay within the free Gemini rate limit

    in_scope = [r for r in rows if r["Expected document"] != "(none: out of scope)"]
    hit_rate = sum(r[f"Retrieved in top {TOP_K}"] is True for r in in_scope) / len(in_scope)
    cite_rate = sum(r["Answer cites it"] is True for r in in_scope) / len(in_scope)
    print(f"Hit rate@{TOP_K}: {hit_rate:.0%}   Answers citing the expected document: {cite_rate:.0%}")

    with open("rag_evaluation.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    with open("rag_evaluation.md", "w", encoding="utf-8") as f:
        f.write(f"# RAG evaluation\n\nHit rate@{TOP_K}: {hit_rate:.0%}  \n"
                f"Answers citing the expected document: {cite_rate:.0%}\n\n")
        f.write("| No | Question | Expected document | Retrieved | Rank | Cites | Quality (1-5) |\n|---|---|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| {r['No']} | {r['Question']} | {r['Expected document']} | {r[f'Retrieved in top {TOP_K}']} "
                    f"| {r['Rank']} | {r['Answer cites it']} | |\n")
        f.write("\n## Answers\n")
        for r in rows:
            f.write(f"\n**Q{r['No']}. {r['Question']}**\n\n{r['Answer']}\n\n*Retrieved:* {r['Retrieved sources']}\n")
    print("Saved rag_evaluation.md and rag_evaluation.csv")


if __name__ == "__main__":
    evaluate()