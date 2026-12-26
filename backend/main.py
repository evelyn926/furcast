"""FurCast backend: FastAPI application.

Run locally (from the backend folder):
    uvicorn main:app --reload
Then open http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI, HTTPException

from agent import AssessmentStore, create_agent, run_agent
from predictor import load_bundle, predict_pet
from rag import KnowledgeBase
from schemas import AgentInput, AgentOutput, AskInput, AskOutput, PetInput, PredictionOutput

app = FastAPI(
    title="FurCast API",
    description="AI Adoption Advisor for Animal Shelters: predicts how quickly a pet is likely to be adopted "
                "answers questions from animal-welfare and adoption documents, and runs an agent that combines both.",
    version="1.2",
)

# Load the trained model and the knowledge base once, when the server starts
bundle = load_bundle()
knowledge_base = KnowledgeBase()
assessments = AssessmentStore()
agent = create_agent(knowledge_base, assessments)


@app.get("/health")
def health():
    """Check that the API is running, the model is loaded and the knowledge base is indexed."""
    return {"status": "ok", "model_loaded": bundle is not None,
            "knowledge_base_chunks": knowledge_base.chunk_count}


@app.post("/predict", response_model=PredictionOutput)
def predict(pet: PetInput):
    """Predict the adoption speed of one pet."""
    return predict_pet(pet.model_dump(), bundle)


@app.post("/ask", response_model=AskOutput)
def ask(body: AskInput):
    """Answer a question using the knowledge-base documents, with citations."""
    try:
        return knowledge_base.ask(body.question)
    except Exception as error:   # e.g. missing GOOGLE_API_KEY or all Gemini models busy
        raise HTTPException(status_code=503, detail=f"The answer could not be generated: {error}")


@app.post("/agent", response_model=AgentOutput)
def run_furcast_agent(body: AgentInput):
    """Send a message to the FurCast agent. It decides whether to predict, search the documents or save an assessment."""
    try:
        return run_agent(agent, body.message, [turn.model_dump() for turn in body.history])
    except Exception as error:   # e.g. missing GOOGLE_API_KEY or all Gemini models busy
        raise HTTPException(status_code=503, detail=f"The agent could not answer: {error}")


@app.get("/history")
def history(limit: int = 20, search: str = ""):
    """List the most recent assessments saved by the agent. Optionally only those containing a keyword."""
    return assessments.latest(limit, search)