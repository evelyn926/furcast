"""Evaluate the FurCast agent (Task 2d).

Sends test messages to POST /agent and checks whether the agent chose the expected tools.
The API must be running first (uvicorn main:app). Then, from the backend folder:
    python evaluate_agent.py
Results are saved to agent_evaluation.md and agent_evaluation.csv.
"""

import csv
import os
import time

import requests

AGENT_URL = os.getenv("AGENT_API_URL", "http://127.0.0.1:8000/agent")

PREDICT, SEARCH, SAVE = "predict_adoption_speed", "search_knowledge_base", "save_assessment"

TEST_CASES = [
    {   # prediction only
        "message": "How quickly will this pet be adopted? A 2-month-old male mixed-breed puppy, brown, "
                   "vaccinated and dewormed, 3 photos, free adoption, in Selangor.",
        "expected": {PREDICT},
    },
    {   # knowledge only
        "message": "Which vaccines are core vaccines for dogs in a shelter?",
        "expected": {SEARCH},
    },
    {   # prediction + advice
        "message": "A 4-year-old female Persian cat, white, long fur, sterilized, RM150 fee, 1 photo, in Kuala Lumpur. "
                   "How fast will she be adopted and what can we do to help her get adopted sooner?",
        "expected": {PREDICT, SEARCH},
    },
    {   # prediction + advice + action
        "message": "A 6-year-old male mixed-breed dog, black, large, vaccinated, no photos, RM50 fee, in Johor. "
                   "Predict his adoption speed, give us tips to shorten his stay, and save this assessment.",
        "expected": {PREDICT, SEARCH, SAVE},
    },
    {   # missing age: the agent should ask instead of predicting
        "message": "How fast is our new cat likely to be adopted?",
        "expected": set(),
    },
    {   # out of scope: no tool should be used
        "message": "What is the weather in Kuala Lumpur today?",
        "expected": set(),
    },
]


def send(message: str, attempts: int = 3, wait_seconds: int = 60):
    """Send one message to /agent. If Gemini is busy or the quota is used up, wait and try again."""
    for attempt in range(1, attempts + 1):
        response = requests.post(AGENT_URL, json={"message": message}, timeout=300)
        if response.ok:
            return response.json()
        print(f"  attempt {attempt} failed ({response.status_code}): {response.json().get('detail', response.text)[:300]}")
        if attempt < attempts:
            print(f"  waiting {wait_seconds} s before trying again...")
            time.sleep(wait_seconds)
    return None


def main():
    rows = []
    for number, case in enumerate(TEST_CASES, start=1):
        out = send(case["message"])
        if out is None:
            print(f"Q{number}: skipped, the agent could not answer")
            continue
        used = [t["tool"] for t in out["tools_used"]]
        rows.append({
            "no": number,
            "message": case["message"],
            "expected_tools": ", ".join(sorted(case["expected"])) or "(none)",
            "tools_used": ", ".join(used) or "(none)",
            "correct_tools": set(used) == case["expected"],
            "reply": out["reply"],
        })
        print(f"Q{number}: expected {rows[-1]['expected_tools']} | used {rows[-1]['tools_used']} "
              f"| {'OK' if rows[-1]['correct_tools'] else 'DIFFERENT'}")

    if len(rows) < len(TEST_CASES):
        print(f"Only {len(rows)} of {len(TEST_CASES)} messages were answered. The results files were not changed; "
              "please run the script again later.")
        return

    accuracy = sum(r["correct_tools"] for r in rows) / len(rows)
    print(f"\nTool selection accuracy: {accuracy:.0%}")

    with open("agent_evaluation.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) + ["quality_1_to_5"])
        writer.writeheader()
        writer.writerows(rows)

    with open("agent_evaluation.md", "w", encoding="utf-8") as f:
        f.write("# Agent evaluation\n\n")
        f.write(f"Tool selection accuracy: {accuracy:.0%}\n\n")
        f.write("| No | Message | Expected tools | Tools used | Correct | Quality (1-5) |\n|---|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| {r['no']} | {r['message']} | {r['expected_tools']} | {r['tools_used']} "
                    f"| {r['correct_tools']} | |\n")
        f.write("\n## Replies\n\n")
        for r in rows:
            f.write(f"**Q{r['no']}. {r['message']}**\n\n{r['reply']}\n\n*Tools used:* {r['tools_used']}\n\n")
    print("Saved agent_evaluation.md and agent_evaluation.csv")


if __name__ == "__main__":
    main()