"""FurCast backend: FastAPI application.

Run locally (from the backend folder):
    uvicorn main:app --reload
Then open http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI, HTTPException

from agent import REQUEST_COLLECTION, AssessmentStore, create_agent, logger, run_agent
from predictor import load_bundle, predict_pet
from rag import KnowledgeBase
from schemas import AgentInput, AgentOutput, AskInput, AskOutput, PetInput, PredictionOutput

app = FastAPI(
    title="FurCast API",
    description="AI Adoption Advisor for Animal Shelters: predicts how quickly a pet is likely to be adopted, "
                "answers questions from animal-welfare and adoption documents, and runs an agent that combines both.",
    version="1.3",
)

# Load the trained model and the knowledge base once, when the server starts
bundle = load_bundle()
knowledge_base = KnowledgeBase()
assessments = AssessmentStore()                     # records saved by the agent's action tool
request_log = AssessmentStore(REQUEST_COLLECTION)   # every request and its result
agent = create_agent(knowledge_base, assessments)


@app.get("/health")
def health():
    """Check that the API is running, the model is loaded and the knowledge base is indexed."""
    return {"status": "ok", "model_loaded": bundle is not None,
            "knowledge_base_chunks": knowledge_base.chunk_count}


@app.post("/predict", response_model=PredictionOutput)
def predict(pet: PetInput):
    """Predict the adoption speed of one pet."""
    result = predict_pet(pet.model_dump(), bundle)
    logger.info("[predict] class %s (%s)", result["adoption_speed"], result["label"])
    request_log.save({"endpoint": "/predict", "request": pet.model_dump(), "response": result})
    return result


@app.post("/ask", response_model=AskOutput)
def ask(body: AskInput):
    """Answer a question using the knowledge-base documents, with citations."""
    try:
        result = knowledge_base.ask(body.question)
    except Exception as error:   # e.g. missing GOOGLE_API_KEY or all Gemini models busy
        raise HTTPException(status_code=503, detail=f"The answer could not be generated: {error}")
    logger.info("[ask] %r -> %d passages retrieved", body.question, len(result["sources"]))
    request_log.save({"endpoint": "/ask", "request": {"question": body.question},
                      "response": {"answer": result["answer"],
                                   "sources": [f"{s['source']}, p. {s['page']}" for s in result["sources"]]}})
    return result


@app.post("/agent", response_model=AgentOutput)
def run_furcast_agent(body: AgentInput):
    """Send a message to the FurCast agent. It decides whether to predict, search the documents or save an assessment."""
    logger.info("[agent] request: %r", body.message)
    try:
        result = run_agent(agent, body.message, [turn.model_dump() for turn in body.history])
    except Exception as error:   # e.g. missing GOOGLE_API_KEY or all Gemini models busy
        raise HTTPException(status_code=503, detail=f"The agent could not answer: {error}")
    logger.info("[agent] tools used: %s", " -> ".join(t["tool"] for t in result["tools_used"]) or "none")
    request_log.save({"endpoint": "/agent", "request": {"message": body.message},
                      "response": {"reply": result["reply"], "tools_used": result["tools_used"]}})
    return result


@app.get("/history")
def history(limit: int = 20, search: str = ""):
    """List the most recent assessments saved by the agent. Optionally only those containing a keyword."""
    return assessments.latest(limit, search)


@app.get("/requests")
def requests_log(limit: int = 20):
    """List the most recent requests to /predict, /ask and /agent, with their results."""
    return request_log.latest(limit)