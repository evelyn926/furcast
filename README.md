# FurCast: AI Adoption Advisor for Animal Shelters

FurCast helps animal shelter staff find the pets that are at risk of waiting a long time for a home, and suggests what to do about it. It combines a machine-learning model that predicts **how quickly a pet will be adopted**, a **retrieval-augmented generation (RAG)** assistant that answers questions from animal-welfare and adoption guidelines, and an **AI agent** that uses both and keeps a searchable record of assessed pets.

**Features**

- **Predict adoption speed** for a pet from its listing details (age, breed, fee, photos and more), from class 0 (adopted on the same day) to class 4 (not adopted after 100 days), with the probability of each class.
- **Ask the knowledge base** about pet care, vaccination, adoption rules and Malaysian animal-welfare law. Answers cite the document and page they come from.
- **Chat with the FurCast Assistant**, an agent that decides by itself whether to predict, search the documents or save an assessment.
- **Keep records**: saved assessments can be searched by name, breed, date or keyword, and continued later to predict again after the shelter makes changes. Every request, with its prediction or answer, is also logged in MongoDB.
- **One-command deployment** with Docker Compose, using public images on Docker Hub.

## Architecture

```mermaid
flowchart LR
    user([Shelter staff]) --> page["Streamlit page<br/>port 8501"]
    page -->|"/predict, /agent, /history"| api["FastAPI backend<br/>port 8000"]
    api --> model["Random Forest model<br/>(scikit-learn)"]
    api --> rag["RAG pipeline<br/>(Haystack + all-MiniLM-L6-v2)"]
    api --> agent["Haystack Agent<br/>(Gemini)"]
    agent -->|"prediction tool (HTTP)"| api
    agent -->|"retrieval tool"| rag
    agent -->|"action tool"| mongo
    rag <--> mongo[("MongoDB<br/>vector search")]
    rag --> gemini["Google Gemini"]
    agent --> gemini
```

Each component runs in its own container: `mongo` (MongoDB Atlas Local with vector search), `backend` (FastAPI, model, RAG and agent) and `frontend` (Streamlit).

## Quick start with Docker

You only need [Docker Desktop](https://www.docker.com/products/docker-desktop) and a [Gemini API key](https://aistudio.google.com/apikey). The images are downloaded from Docker Hub: [`evelyn926/furcast-api`](https://hub.docker.com/r/evelyn926/furcast-api) and [`evelyn926/furcast-page`](https://hub.docker.com/r/evelyn926/furcast-page).

1. Save [`compose.yaml`](compose.yaml) in an empty folder.
2. In the same folder, create a file named `.env` with your own key (see [`.env.example`](.env.example)):

   ```
   GOOGLE_API_KEY=your-gemini-api-key-here
   ```

3. Start the application:

   ```
   docker compose up -d
   ```

4. Open the page at <http://localhost:8501>, or the API documentation at <http://localhost:8000/docs>.

> [!NOTE]
> The first start takes a few minutes, because the backend builds the knowledge base (619 passages) in the new MongoDB database. Follow the progress with `docker compose logs -f backend` and wait for `Application startup complete`.

> [!IMPORTANT]
> Never commit `.env` or put your API key in an image. The key is passed to the backend container only when it starts.

To stop the application, run `docker compose down`. The database (saved assessments, request log and knowledge base) is kept in the `mongo-data` and `mongo-config` volumes, so it is still there the next time you start; `docker compose down -v` deletes it.

## Using the application

| Part of the page | What it does | API endpoint |
|---|---|---|
| **Predict** tab | Form with the pet's details; shows the predicted class and the probability of each class | `POST /predict` |
| **Assistant** tab | Chat with the agent, for example: *"We have Luna, a 4-year-old female Persian cat, 1 photo, RM150 fee. How can we help her get adopted sooner? Save this assessment."* | `POST /agent` |
| **Sidebar** | Search saved assessments, open one, and continue it in the Assistant | `GET /history` |
| **Developer view** (sidebar switch) | Shows which tools the agent used for each reply | |

The backend also provides `POST /ask`, which answers a question with the RAG pipeline only, `GET /requests`, which lists the logged requests with their results, and `GET /health`, which reports whether the model and the knowledge base are loaded.

MongoDB holds three collections in the `furcast` database: `knowledge_base` (the 619 embedded passages), `assessments` (records saved by the agent) and `requests` (every request to `/predict`, `/ask` and `/agent`, with the prediction or response). The backend log (`docker compose logs -f backend`) shows each agent step as it happens.

## How it works

### Adoption speed model

- **Data:** [PetFinder.my Adoption Prediction](https://www.kaggle.com/competitions/petfinder-adoption-prediction) (14,993 pet listings from Malaysia).
- **Preparation:** cleaning (placeholder names, capped age and fee, breed fixes), feature engineering (description length, free adoption, group listing, video, number of colours, mixed breed), one-hot encoding and scaling fitted on the training set only.
- **Models compared:** a baseline, Logistic Regression, Decision Tree and Random Forest, tuned with `GridSearchCV` and scored by quadratic weighted kappa (QWK).
- **Selected model:** Random Forest (400 trees, balanced class weights), with test accuracy 0.412, macro F1 0.357 and QWK 0.365.

The full analysis is in [`notebooks/furcast_eda_model.ipynb`](notebooks/furcast_eda_model.ipynb).

### RAG pipeline

1. **Preprocess:** read 12 PDF documents page by page and remove print headers, URLs and page numbers.
2. **Chunk:** split into 150-word passages with a 30-word overlap (619 passages).
3. **Embed and store:** embed with `sentence-transformers/all-MiniLM-L6-v2` and store in MongoDB with a vector search index.
4. **Retrieve and generate:** find the 5 most similar passages and let Gemini answer only from them, citing source and page. Questions outside the documents get *"I don't know based on the available documents."*

The knowledge base contains shelter care standards, veterinary guidance (WSAVA vaccination, CAPC deworming, AVMA spaying and neutering), adoption marketing guides, the SPCA Selangor adoption page, and Malaysia's Animal Welfare Act 2015 (Act 772).

### Agent

A Haystack `Agent` with Gemini and three tools:

| Tool | Type | What it does |
|---|---|---|
| `predict_adoption_speed` | Prediction | Calls the `/predict` API over HTTP; Gemini fills in plain words that the tool converts to dataset codes |
| `search_knowledge_base` | Retrieval | Returns the most relevant passages from the RAG store |
| `save_assessment` | Action | Saves the pet's details, prediction and advice to MongoDB |

## Evaluation

| Component | Test | Result |
|---|---|---|
| RAG | 8 questions (7 in scope, 1 out of scope) | Hit rate@5: **100%**, answers citing the expected document: **100%** |
| Agent | 6 messages (prediction, knowledge, combined, save, missing information, out of scope) | Tool selection accuracy: **83%** (5/6), average answer quality **4.7/5** |

Details and every answer are in [`backend/rag_evaluation.md`](backend/rag_evaluation.md) and [`backend/agent_evaluation.md`](backend/agent_evaluation.md).

## Run from the source code

Use this to develop or change the project. Docker is only needed for MongoDB.

> [!NOTE]
> The dataset (`data/`), the trained model (`backend/model/model.joblib`) and the knowledge-base PDFs (`docs/`) are not stored in this repository. Download the PetFinder.my dataset into `data/`, run the notebook to create the model, and place the PDF documents in `docs/`. The Docker images already contain the model and the documents.

1. Start MongoDB:

   ```
   docker run -d --name furcast-mongo -p 27017:27017 mongodb/mongodb-atlas-local
   ```

2. Start the backend (PowerShell, from the `backend` folder):

   ```
   py -m pip install -r requirements.txt
   $env:MONGO_CONNECTION_STRING="mongodb://localhost:27017/?directConnection=true"
   $env:GOOGLE_API_KEY="your-gemini-api-key-here"
   py -m uvicorn main:app --reload
   ```

   Without `MONGO_CONNECTION_STRING`, the backend uses an in-memory store instead of MongoDB.

3. Start the frontend in a second terminal (from the `frontend` folder):

   ```
   py -m pip install -r requirements.txt
   py -m streamlit run app.py
   ```

4. Run the evaluations (from the `backend` folder; the agent evaluation needs the backend running):

   ```
   py evaluate_rag.py
   py evaluate_agent.py
   ```

### Build the Docker images

From the project folder:

```
docker build -f backend/Dockerfile -t evelyn926/furcast-api:1.0 .
docker build -t evelyn926/furcast-page:1.0 ./frontend
docker compose up -d
```

The backend image is built from the project folder so that it can include `docs/`. It installs the CPU-only version of PyTorch and downloads the embedding model during the build.

## Project structure

```
furcast/
├── backend/
│   ├── main.py              FastAPI app: /health, /predict, /ask, /agent, /history, /requests
│   ├── predictor.py         loads the model and prepares a pet's features
│   ├── rag.py               RAG pipeline and knowledge base
│   ├── agent.py             agent, tools, assessment storage and request log
│   ├── schemas.py           request and response formats
│   ├── evaluate_rag.py      RAG evaluation
│   ├── evaluate_agent.py    agent evaluation
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── app.py               Streamlit page
│   ├── requirements.txt
│   └── Dockerfile
├── notebooks/
│   └── furcast_eda_model.ipynb   data preparation, EDA and model development
├── compose.yaml             starts MongoDB, backend and frontend from Docker Hub
└── .env.example             template for the Gemini API key
```

## Tech stack

Python, pandas, scikit-learn, FastAPI, Pydantic, Haystack, Sentence Transformers, Google Gemini, MongoDB Atlas Local (vector search), Streamlit, Docker and Docker Compose.