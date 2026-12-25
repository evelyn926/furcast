"""FurCast backend: FastAPI application.

Run locally (from the backend folder):
    uvicorn main:app --reload
Then open http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI, HTTPException

from predictor import load_bundle, predict_pet
from rag import KnowledgeBase
from schemas import AskInput, AskOutput, PetInput, PredictionOutput

app = FastAPI(
    title="FurCast API",
    description="AI Adoption Advisor for Animal Shelters: predicts how quickly a pet is likely to be adopted "
                "and answers questions from animal-welfare and adoption documents.",
    version="1.1",
)

# Load the trained model and the knowledge base once, when the server starts
bundle = load_bundle()
knowledge_base = KnowledgeBase()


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