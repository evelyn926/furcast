"""FurCast backend: FastAPI application.

Run locally (from the backend folder):
    uvicorn main:app --reload
Then open http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI

from predictor import load_bundle, predict_pet
from schemas import PetInput, PredictionOutput

app = FastAPI(
    title="FurCast API",
    description="AI Adoption Advisor for Animal Shelters: predicts how quickly a pet is likely to be adopted.",
    version="1.0",
)

# Load the trained model once, when the server starts
bundle = load_bundle()


@app.get("/health")
def health():
    """Check that the API is running and the model is loaded."""
    return {"status": "ok", "model_loaded": bundle is not None}


@app.post("/predict", response_model=PredictionOutput)
def predict(pet: PetInput):
    """Predict the adoption speed of one pet."""
    return predict_pet(pet.model_dump(), bundle)
