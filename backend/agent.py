"""FurCast agent (Task 2d).

A Haystack Agent that reads a message from shelter staff and decides which tools to call:

  1. predict_adoption_speed  (prediction tool)  calls the FurCast /predict API over HTTP
  2. search_knowledge_base   (retrieval tool)   searches the knowledge-base documents (the RAG store)
  3. save_assessment         (action tool)      saves the pet, prediction and advice to the database

Saved assessments:
  - If the MONGO_CONNECTION_STRING environment variable is set, they go to MongoDB
    (database "furcast", collection "assessments").
  - Otherwise they are kept in memory and are lost when the server stops.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Annotated, Literal

import requests
from haystack.components.agents import Agent
from haystack.dataclasses import ChatMessage
from haystack.tools import tool

from rag import MONGO_DB, create_llm, using_mongodb

# Address of the /predict endpoint. In Docker Compose this is set to the backend container's address.
PREDICT_API_URL = os.getenv("PREDICT_API_URL", "http://127.0.0.1:8000/predict")
ASSESSMENT_COLLECTION = "assessments"
REQUEST_COLLECTION = "requests"      # log of every request to /predict, /ask and /agent
MAX_AGENT_STEPS = 8   # stop the agent if it keeps calling tools without answering
logger = logging.getLogger("uvicorn.error")   # messages appear in the uvicorn / docker logs

# ------------------------------------------------------------------ codes used by the model
# Readable words that Gemini can fill in, translated to the PetFinder.my codes used by /predict
PET_TYPES = {"dog": 1, "cat": 2}
GENDERS = {"male": 1, "female": 2, "mixed group": 3}
# The model only knows the 10 most common breeds; every other breed is treated as "Other"
BREEDS = {
    "Mixed Breed": 307, "Domestic Short Hair": 266, "Domestic Medium Hair": 265, "Tabby": 299,
    "Domestic Long Hair": 264, "Siamese": 292, "Persian": 285, "Labrador Retriever": 141,
    "Shih Tzu": 205, "Poodle": 179, "Other": 0,
}
COLORS = {"black": 1, "brown": 2, "golden": 3, "yellow": 4, "cream": 5, "gray": 6, "white": 7}
SIZES = {"small": 1, "medium": 2, "large": 3, "extra large": 4}
FUR_LENGTHS = {"short": 1, "medium": 2, "long": 3}
YES_NO = {"yes": 1, "no": 2, "not sure": 3}
HEALTH = {"healthy": 1, "minor injury": 2, "serious injury": 3}
STATES = {
    "Johor": 41336, "Kedah": 41325, "Kelantan": 41367, "Kuala Lumpur": 41401, "Labuan": 41415,
    "Melaka": 41324, "Negeri Sembilan": 41332, "Pahang": 41335, "Perak": 41330, "Perlis": 41380,
    "Pulau Pinang": 41327, "Sabah": 41345, "Sarawak": 41342, "Selangor": 41326, "Terengganu": 41361,
}

# Choices Gemini can pick from (written out in full, so that the editor can check the types)
Color = Literal["black", "brown", "golden", "yellow", "cream", "gray", "white"]
Answer = Literal["yes", "no", "not sure"]
BreedName = Literal["Mixed Breed", "Domestic Short Hair", "Domestic Medium Hair", "Tabby", "Domestic Long Hair",
                    "Siamese", "Persian", "Labrador Retriever", "Shih Tzu", "Poodle", "Other"]
StateName = Literal["Johor", "Kedah", "Kelantan", "Kuala Lumpur", "Labuan", "Melaka", "Negeri Sembilan", "Pahang",
                    "Perak", "Perlis", "Pulau Pinang", "Sabah", "Sarawak", "Selangor", "Terengganu"]


# ------------------------------------------------------------------ assessment storage
class AssessmentStore:
    """Saves records to a MongoDB collection, or to a list in memory when MongoDB is not configured.

    Used for the saved assessments ("assessments") and for the request log ("requests").
    """

    def __init__(self, collection_name: str = ASSESSMENT_COLLECTION):
        self.collection = None
        self.memory: list[dict] = []
        if using_mongodb():
            from pymongo import MongoClient
            client = MongoClient(os.environ["MONGO_CONNECTION_STRING"])
            self.collection = client[MONGO_DB][collection_name]

    def save(self, record: dict) -> str:
        record = {**record, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if self.collection is not None:
            return str(self.collection.insert_one(record).inserted_id)
        record["_id"] = str(len(self.memory) + 1)
        self.memory.append(record)
        return record["_id"]

    def latest(self, limit: int = 20, search: str = "") -> list[dict]:
        """Most recent assessments first. If search is given, only those that contain it (any case)."""
        fields = ["created_at", "pet_name", "breed", "pet_summary", "pet_details", "prediction_label", "advice"]
        if self.collection is not None:
            query = {"$or": [{f: {"$regex": re.escape(search), "$options": "i"}} for f in fields]} if search else {}
            records = list(self.collection.find(query).sort("created_at", -1).limit(limit))
        else:
            records = [r for r in reversed(self.memory)
                       if not search or any(search.lower() in str(r.get(f, "")).lower() for f in fields)][:limit]
        return [{**r, "_id": str(r["_id"])} for r in records]


# ------------------------------------------------------------------ the agent
SYSTEM_PROMPT = """You are FurCast, an assistant for animal shelter staff in Malaysia.
You help staff understand how quickly a pet is likely to be adopted and what they can do about it.

Use your tools:
- predict_adoption_speed: when the message describes a pet and asks how fast it will be adopted.
  The pet type and age are required. If either is missing, ask for it instead of guessing.
  For other details that are not given, use the default values, and tell the user which ones you assumed.
- search_knowledge_base: for any question about pet care, health, adoption rules, animal welfare law
  or ways to help a pet get adopted. Base your advice only on the passages it returns, and cite them
  in the form (Source: <source>, p. <page>).
- save_assessment: only when the user asks you to save or record the assessment, after you have the
  prediction and the advice. Include all the pet details you used for the prediction.

If the conversation starts with a previously saved assessment, reuse its pet details and apply only the
changes the user mentions (for example more photos or a lower fee). If its details were not saved, ask for them.

Adoption speed classes: 0 = same day, 1 = within 1 week, 2 = within 1 month, 3 = within 3 months,
4 = not adopted after 100 days.
If a question is not about pets, adoption or shelters, say that you can only help with those topics.
Keep answers short and practical."""


def create_agent(knowledge_base, store: AssessmentStore) -> Agent:
    """Build the agent. The tools use the knowledge base and the assessment store given here."""

    @tool
    def predict_adoption_speed(
        pet_type: Annotated[Literal["dog", "cat"], "Dog or cat"],
        age_months: Annotated[int, "Age in months (a 2-year-old pet is 24)"],
        gender: Annotated[Literal["male", "female", "mixed group"], "Gender; 'mixed group' for a litter of both"] = "male",
        breed: Annotated[BreedName, "Breed; use 'Other' for any breed not in the list"] = "Mixed Breed",
        main_color: Annotated[Color, "Main colour"] = "black",
        second_color: Annotated[Literal[Color, "none"], "Second colour, 'none' if it has only one colour"] = "none",
        maturity_size: Annotated[Literal["small", "medium", "large", "extra large"], "Size when fully grown"] = "medium",
        fur_length: Annotated[Literal["short", "medium", "long"], "Fur length"] = "short",
        vaccinated: Annotated[Answer, "Is the pet vaccinated?"] = "not sure",
        dewormed: Annotated[Answer, "Is the pet dewormed?"] = "not sure",
        sterilized: Annotated[Answer, "Is the pet spayed or neutered?"] = "not sure",
        health: Annotated[Literal["healthy", "minor injury", "serious injury"], "Health condition"] = "healthy",
        quantity: Annotated[int, "Number of pets in the listing"] = 1,
        fee_rm: Annotated[float, "Adoption fee in RM, 0 if free"] = 0,
        state: Annotated[StateName, "Malaysian state of the shelter"] = "Selangor",
        photo_count: Annotated[int, "Number of photos in the listing"] = 0,
        video_count: Annotated[int, "Number of videos in the listing"] = 0,
        name: Annotated[str, "Name of the pet, empty if it has none"] = "",
        description: Annotated[str, "Description of the pet from the listing"] = "",
    ) -> str:
        """Predict how quickly a pet will be adopted (class 0 = same day to 4 = not adopted after 100 days)
        by calling the FurCast prediction API."""
        logger.info("[agent] tool predict_adoption_speed: %s, %s months, %s", pet_type, age_months, breed)
        pet = {
            "Type": PET_TYPES[pet_type], "Name": name, "Age": age_months,
            "Breed1": BREEDS.get(breed, 0), "Breed2": 0, "Gender": GENDERS[gender],
            "Color1": COLORS[main_color], "Color2": COLORS.get(second_color, 0), "Color3": 0,
            "MaturitySize": SIZES[maturity_size], "FurLength": FUR_LENGTHS[fur_length],
            "Vaccinated": YES_NO[vaccinated], "Dewormed": YES_NO[dewormed], "Sterilized": YES_NO[sterilized],
            "Health": HEALTH[health], "Quantity": quantity, "Fee": fee_rm, "State": STATES[state],
            "VideoAmt": video_count, "PhotoAmt": photo_count, "Description": description,
        }
        response = requests.post(PREDICT_API_URL, json=pet, timeout=30)
        response.raise_for_status()
        return json.dumps(response.json())

    @tool
    def search_knowledge_base(
        query: Annotated[str, "What to look up, e.g. 'how to reduce length of stay for adult cats'"],
    ) -> str:
        """Search the shelter knowledge base (animal care guidelines, adoption marketing guides,
        SPCA Selangor adoption rules and the Animal Welfare Act 2015) and return the most relevant passages."""
        logger.info("[agent] tool search_knowledge_base: %r", query)
        passages = knowledge_base.search(query)
        if not passages:
            return "No relevant passages found."
        return "\n\n".join(f"[Source: {p['source']}, p. {p['page']}]\n{p['content']}" for p in passages)

    @tool
    def save_assessment(
        pet_summary: Annotated[str, "Short description of the pet, e.g. '3-month-old female mixed-breed puppy'"],
        pet_details: Annotated[str, "All the details used for the prediction, e.g. 'dog, 3 months, female, "
                                    "Mixed Breed, black and white, medium size, short fur, vaccinated: yes, "
                                    "dewormed: yes, sterilized: not sure, healthy, 1 pet, fee RM0, Selangor, "
                                    "2 photos, 0 videos'"],
        adoption_speed: Annotated[int, "Predicted adoption speed class, 0 to 4"],
        prediction_label: Annotated[str, "Meaning of the predicted class, as returned by the prediction tool"],
        advice: Annotated[str, "The advice given to the shelter, with its sources"],
        pet_name: Annotated[str, "Name of the pet, empty if it has none"] = "",
        breed: Annotated[str, "Breed of the pet"] = "",
    ) -> str:
        """Save an assessment of a pet (its details, prediction and advice) to the shelter's records."""
        logger.info("[agent] tool save_assessment: %s (class %s)", pet_name or pet_summary, adoption_speed)
        assessment_id = store.save({
            "pet_name": pet_name, "breed": breed, "pet_summary": pet_summary, "pet_details": pet_details,
            "adoption_speed": adoption_speed, "prediction_label": prediction_label, "advice": advice,
        })
        return f"Assessment saved with id {assessment_id}."

    agent = Agent(
        chat_generator=create_llm(),
        tools=[predict_adoption_speed, search_knowledge_base, save_assessment],
        system_prompt=SYSTEM_PROMPT,
        max_agent_steps=MAX_AGENT_STEPS,
    )
    agent.warm_up()
    return agent


def run_agent(agent: Agent, message: str, history: list[dict] | None = None) -> dict:
    """Send one message to the agent, with the earlier turns of the conversation if any.

    Returns its reply and the tools it called for this message, in order.
    """
    earlier = [ChatMessage.from_user(t["content"]) if t["role"] == "user" else ChatMessage.from_assistant(t["content"])
               for t in (history or [])]
    result = agent.run(messages=earlier + [ChatMessage.from_user(message)])
    tools_used = [   # the earlier turns are plain text, so only this message's tool calls are found
        {"tool": call.tool_name, "arguments": call.arguments}
        for msg in result["messages"]
        for call in (msg.tool_calls or [])
    ]
    return {"message": message, "reply": result["last_message"].text or "", "tools_used": tools_used}


if __name__ == "__main__":
    # Quick test (the API must be running for the prediction tool): python agent.py "your message"
    import sys
    from rag import KnowledgeBase

    agent = create_agent(KnowledgeBase(), AssessmentStore())
    text = " ".join(sys.argv[1:]) or (
        "We have a 3-month-old female mixed-breed puppy named Bella, black and white, vaccinated and dewormed, "
        "2 photos, free adoption, in Selangor. How fast is she likely to be adopted and how can we help her?")
    out = run_agent(agent, text)
    print("Tools used:", [t["tool"] for t in out["tools_used"]])
    print("\nReply:\n" + out["reply"])